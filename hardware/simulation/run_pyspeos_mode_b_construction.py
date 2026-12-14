#!/usr/bin/env python3
"""Build, export, and trace a reduced Mode B descattering optical path in Speos."""

from __future__ import annotations

import argparse
import hashlib
from html import escape
import json
import math
from pathlib import Path
import platform
import re
import shutil
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = (
    SPEOS_ROOT / "mode_b_descattering_construction_config_v1.json"
)
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".py", ".svg", ".txt"}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def repository_relative(path: Path, label: str) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT)
    except ValueError as exc:
        raise ValueError(f"{label} must be inside the repository: {path}") from exc
    return str(relative).replace("\\", "/")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")


def artifact_metadata(path: Path, role: str) -> dict[str, Any]:
    return {
        "role": role,
        "path": repository_relative(path, role),
        "file_size": path.stat().st_size,
        "sha256": sha256(path),
    }


def result_metadata(result: Any, artifact_dir: Path) -> dict[str, Any]:
    if not result.HasField("path"):
        raise RuntimeError("Speos construction proof requires local result paths")
    source_path = Path(result.path)
    artifact_path = artifact_dir / source_path.name
    if source_path.resolve() != artifact_path.resolve():
        shutil.copyfile(source_path, artifact_path)
    metadata = artifact_metadata(artifact_path, "solver_result")
    metadata["transport"] = "local_path"
    return metadata


def solver_report_metrics(path: Path, expected_rays: int) -> dict[str, Any]:
    report = path.read_text(encoding="utf-8")

    def integer_value(label: str) -> int:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", report, flags=re.IGNORECASE
        )
        if match is None:
            raise RuntimeError(f"Speos HTML report is missing metric: {label}")
        return int(match.group(1).replace(",", ""))

    def watt_value(label: str) -> float:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d.eE+-]+) Watt",
            report,
            flags=re.IGNORECASE,
        )
        if match is None:
            raise RuntimeError(f"Speos HTML report is missing radiometric metric: {label}")
        return float(match.group(1))

    required_tokens = (
        "SOURCE_MODE_B_NORMALIZED",
        "WINDOW_NBK7",
        "WATER_MEDIUM_EXTINCTION_PROXY",
        "TARGET_WHITE_LAMBERTIAN",
        "SENSOR_FORWARD_PATH",
        "SENSOR_BACKWARD_IRRADIANCE",
        "VOP: Optic (Index 1.333, Absorption 0.0010637)",
    )
    missing_tokens = [token for token in required_tokens if token not in report]
    if missing_tokens:
        raise RuntimeError(
            "Speos HTML report is missing active-model tokens: " + ", ".join(missing_tokens)
        )

    metrics = {
        "emitted_rays": integer_value("Number of emitted rays"),
        "stopped_by_max_impacts": integer_value("Stopped by max impacts"),
        "total_errors": integer_value("Total number of errors"),
        "sensor_count": integer_value("Number of sensors"),
        "stopped_power_w": watt_value("Power of stopped rays"),
        "active_model_tokens_verified": True,
    }
    if metrics["emitted_rays"] != expected_rays:
        raise RuntimeError(
            f"Speos emitted-ray count mismatch: expected {expected_rays}, "
            f"got {metrics['emitted_rays']}"
        )
    if metrics["sensor_count"] != 2:
        raise RuntimeError(f"Speos sensor count mismatch: expected 2, got {metrics['sensor_count']}")
    if metrics["total_errors"] != 0:
        raise RuntimeError(
            f"Speos HTML report contains {metrics['total_errors']} propagation errors"
        )
    return metrics


def close(actual: float, expected: float, tolerance: float, label: str) -> None:
    if abs(actual - expected) > tolerance:
        raise ValueError(f"{label}: expected {expected}, got {actual}")


def validate_config(
    config: dict[str, Any],
    baseline: dict[str, Any],
    mode_b: dict[str, Any],
    sensitivity: dict[str, Any],
) -> None:
    coordinates = config["coordinates"]
    window_box = coordinates["window_box"]
    medium_box = coordinates["medium_box"]
    source = config["source"]
    medium = config["medium"]
    water = baseline["media"]["water"]
    water_scene = baseline["scenes"]["REMOTE_POLAR_DESCATTERING_WATER"]
    window = baseline["windows"][water_scene["window_id"]]

    close(
        window_box["maximum_mm"][2] - window_box["minimum_mm"][2],
        window["thickness_mm"],
        1e-9,
        "window thickness",
    )
    close(
        window_box["minimum_mm"][2],
        water_scene["air_gap_mm"],
        1e-9,
        "window front distance",
    )
    close(
        medium_box["maximum_mm"][2] - medium_box["minimum_mm"][2],
        water["path_length_mm"],
        1e-9,
        "water path length",
    )
    close(
        medium["path_length_mm"], water["path_length_mm"], 1e-9, "medium manifest path"
    )
    close(
        medium["refractive_index"], water["refractive_index"], 1e-12, "water index"
    )
    close(
        mode_b["remote_water_optical_path_mm"],
        water["path_length_mm"],
        1e-9,
        "Mode B CAD water path",
    )
    if coordinates["source_plane"]["size_mm"] != sensitivity["source_model"][
        "emitting_face_mm"
    ]:
        raise ValueError("source plane size disagrees with the TSPOT4 sensitivity input")
    if source["half_power_half_angle_deg"] not in sensitivity["source_model"][
        "beam_half_power_half_angles_deg"
    ]:
        raise ValueError("source beam bound is absent from the sensitivity input")

    wavelength = source["wavelength_nm"]
    wavelength_index = water["wavelength_grid_nm"].index(wavelength)
    expected_absorption = water["pure_water_absorption_m-1"][wavelength_index]
    state = next(
        item for item in water["states"] if item["medium_scene_id"] == medium["state_id"]
    )
    expected_scattering = (
        water["molecular_scattering_m-1"][wavelength_index]
        + state["particulate_b550_m-1"] * (wavelength / 550.0) ** -1.0
    )
    close(
        medium["absorption_m-1_at_550nm"],
        expected_absorption,
        1e-12,
        "water absorption",
    )
    close(
        medium["scattering_m-1_at_550nm"],
        expected_scattering,
        1e-12,
        "water scattering",
    )
    close(
        medium["runtime_total_extinction_m-1_at_550nm"],
        expected_absorption + expected_scattering,
        1e-12,
        "runtime total extinction",
    )
    if baseline["solver_baseline"]["execution_status"] != "not_run" or any(
        scene["execution_status"] != "not_run" for scene in baseline["scenes"].values()
    ):
        raise ValueError("full A/B solver baseline and scenes must remain not_run")


def add_rectangle(
    body: Any,
    name: str,
    vertices: list[tuple[float, float, float]],
    normal: tuple[float, float, float],
) -> Any:
    face = body.create_face(name=name)
    face.vertices = [coordinate for vertex in vertices for coordinate in vertex]
    face.facets = [0, 1, 2, 0, 2, 3]
    face.normals = list(normal) * 4
    return face


def add_plane(
    root: Any,
    name: str,
    center: list[float],
    size: list[float],
    normal_z: float,
) -> tuple[Any, Any]:
    cx, cy, cz = center
    half_x, half_y = size[0] / 2.0, size[1] / 2.0
    if normal_z > 0:
        vertices = [
            (cx - half_x, cy - half_y, cz),
            (cx + half_x, cy - half_y, cz),
            (cx + half_x, cy + half_y, cz),
            (cx - half_x, cy + half_y, cz),
        ]
    else:
        vertices = [
            (cx - half_x, cy - half_y, cz),
            (cx - half_x, cy + half_y, cz),
            (cx + half_x, cy + half_y, cz),
            (cx + half_x, cy - half_y, cz),
        ]
    body = root.create_body(name=name)
    face = add_rectangle(body, f"{name}_FACE", vertices, (0.0, 0.0, normal_z))
    return body, face


def add_box(root: Any, name: str, minimum: list[float], maximum: list[float]) -> Any:
    x0, y0, z0 = minimum
    x1, y1, z1 = maximum
    body = root.create_body(name=name)
    faces = [
        (
            "FRONT",
            [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)],
            (0.0, 0.0, -1.0),
        ),
        (
            "BACK",
            [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
            (0.0, 0.0, 1.0),
        ),
        (
            "LEFT",
            [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)],
            (-1.0, 0.0, 0.0),
        ),
        (
            "RIGHT",
            [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
            (1.0, 0.0, 0.0),
        ),
        (
            "BOTTOM",
            [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
            (0.0, -1.0, 0.0),
        ),
        (
            "TOP",
            [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)],
            (0.0, 1.0, 0.0),
        ),
    ]
    for suffix, vertices, normal in faces:
        add_rectangle(body, f"{name}_{suffix}", vertices, normal)
    return body


def configure_sensor(project: Any, name: str, sensor_config: dict[str, Any]) -> Any:
    from ansys.speos.core.sensor import SensorIrradiance

    center = sensor_config["center_mm"]
    size = sensor_config["size_mm"]
    samples = sensor_config["samples"]
    sensor = project.create_sensor(name=name, feature_type=SensorIrradiance)
    sensor.set_type_radiometric()
    sensor.set_illuminance_type_planar()
    sensor.axis_system = [
        center[0],
        center[1],
        center[2],
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]
    sensor.integration_direction = sensor_config["integration_direction"]
    sensor.dimensions.x_start = -size[0] / 2.0
    sensor.dimensions.x_end = size[0] / 2.0
    sensor.dimensions.x_sampling = samples[0]
    sensor.dimensions.y_start = -size[1] / 2.0
    sensor.dimensions.y_end = size[1] / 2.0
    sensor.dimensions.y_sampling = samples[1]
    sensor.set_layer_type_none()
    sensor.commit()
    return sensor


def diagram_svg(config: dict[str, Any], execution_status: str) -> str:
    source = config["source"]
    medium = config["medium"]
    solver = config["solver"]
    status_text = (
        "CPU TRACE COMPLETED" if execution_status == "passed" else "MODEL BUILD NOT COMPLETED"
    )
    status_color = "#2e705e" if execution_status == "passed" else "#b7353d"
    status_fill = "#eaf4f1" if execution_status == "passed" else "#fbebec"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900" viewBox="0 0 1600 900">
<metadata>{escape(config["manifest_id"])}; construction proof only; not a validated descattering result</metadata>
<defs>
  <linearGradient id="water" x1="0" x2="1"><stop offset="0" stop-color="#eaf6fa"/><stop offset="1" stop-color="#cdeaf2"/></linearGradient>
  <marker id="forward" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#d47a21"/></marker>
  <marker id="return" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#315f8d"/></marker>
  <style>
    text{{font-family:"Microsoft YaHei UI","Noto Sans CJK SC",Arial,sans-serif;fill:#252229}}
    .title{{font-size:34px;font-weight:750}} .sub{{font-size:25px;font-weight:700}}
    .body{{font-size:21px;font-weight:550;fill:#524d56}} .small{{font-size:18px;font-weight:550;fill:#77717b}}
    .mono{{font-family:"JetBrains Mono",Consolas,monospace;font-size:17px}}
  </style>
</defs>
<rect width="1600" height="900" fill="#ffffff"/>
<text x="42" y="48" class="sub" style="fill:#660874">SPEOS MODEL CONSTRUCTION PROOF</text>
<text x="42" y="92" class="title">Mode B scalar descattering optical path</text>
<text x="42" y="126" class="body">Built and traced topology, not a calibrated polarization-descattering result</text>

<rect x="55" y="230" width="220" height="250" rx="12" fill="#eaf1f8" stroke="#315f8d" stroke-width="3"/>
<circle cx="166" cy="330" r="53" fill="#ffffff" stroke="#315f8d" stroke-width="4"/>
<circle cx="166" cy="330" r="24" fill="#eaf1f8" stroke="#315f8d" stroke-width="3"/>
<text x="165" y="418" text-anchor="middle" class="sub" style="fill:#315f8d">Backward sensor</text>
<text x="165" y="449" text-anchor="middle" class="small">all backward-going paths</text>

<rect x="82" y="510" width="168" height="86" rx="8" fill="#fff7e5" stroke="#d47a21" stroke-width="3"/>
<text x="166" y="546" text-anchor="middle" class="sub" style="fill:#a85d16">SourceSurface</text>
<text x="166" y="575" text-anchor="middle" class="small">{source["radiant_flux_w"]:g} W, {source["wavelength_nm"]:g} nm, +/-{source["half_power_half_angle_deg"]:g} deg</text>

<rect x="360" y="218" width="58" height="338" fill="#e8eef7" stroke="#667a9a" stroke-width="3"/>
<text x="389" y="590" text-anchor="middle" class="sub">N-BK7</text>
<text x="389" y="619" text-anchor="middle" class="small">10 mm flat port</text>

<rect x="470" y="190" width="700" height="390" rx="8" fill="url(#water)" stroke="#3e91a8" stroke-width="3"/>
<text x="820" y="235" text-anchor="middle" class="sub" style="fill:#24788f">Scalar extinction volume proxy</text>
<text x="820" y="267" text-anchor="middle" class="body">{escape(medium["state_id"])} | 1000 mm | n={medium["refractive_index"]:g}</text>
<text x="820" y="299" text-anchor="middle" class="small">runtime extinction={medium["runtime_total_extinction_m-1_at_550nm"]:g} m^-1 | intended HG g={medium["anisotropy_g"]:g} archived offline</text>
<circle cx="640" cy="380" r="7" fill="#70b9cb"/><circle cx="760" cy="335" r="5" fill="#70b9cb"/><circle cx="880" cy="430" r="8" fill="#70b9cb"/><circle cx="1010" cy="350" r="6" fill="#70b9cb"/>

<rect x="1285" y="220" width="90" height="335" fill="#f2eaf3" stroke="#660874" stroke-width="4"/>
<text x="1330" y="590" text-anchor="middle" class="sub" style="fill:#660874">Target</text>
<text x="1330" y="619" text-anchor="middle" class="small">Lambertian proxy</text>
<rect x="1215" y="230" width="18" height="315" fill="#eaf4f1" stroke="#2e705e" stroke-width="2" stroke-dasharray="8 6"/>
<text x="1224" y="668" text-anchor="middle" class="small">forward sensor</text>

<path d="M250 548 C470 500 790 450 1280 390" fill="none" stroke="#d47a21" stroke-width="7" marker-end="url(#forward)"/>
<path d="M1285 410 C950 520 565 535 245 365" fill="none" stroke="#315f8d" stroke-width="7" marker-end="url(#return)"/>
<path d="M820 444 Q760 590 680 650" fill="none" stroke="#70b9cb" stroke-width="3" stroke-dasharray="10 8"/>
<path d="M920 370 Q860 220 790 160" fill="none" stroke="#70b9cb" stroke-width="3" stroke-dasharray="10 8"/>
<text x="815" y="471" text-anchor="middle" class="body" style="fill:#a85d16">forward illumination</text>
<text x="770" y="552" text-anchor="middle" class="body" style="fill:#315f8d">backward irradiance (all paths)</text>
<text x="815" y="650" text-anchor="middle" class="small" style="fill:#24788f">dashed paths: intended scattering topology, not solved by the runtime proxy</text>

<rect x="55" y="700" width="450" height="105" rx="8" fill="{status_fill}" stroke="{status_color}" stroke-width="3"/>
<text x="80" y="742" class="sub" style="fill:{status_color}">{status_text}</text>
<text x="80" y="777" class="body">Direct CPU, {solver["stop_condition_rays"]} rays, {solver["threads"]} thread</text>
<rect x="535" y="700" width="1010" height="105" rx="8" fill="#fbf9fb" stroke="#b7aab9" stroke-width="2"/>
<text x="560" y="738" class="mono">SourceSurface -&gt; polished window -&gt; extinction volume -&gt; Lambertian target + two irradiance sensors</text>
<text x="560" y="774" class="body">Evidence: exported .speos model + material files + XMP maps + HTML solver report + hashed audit JSON</text>
<rect x="55" y="833" width="1490" height="44" fill="#fbebec"/>
<text x="800" y="862" text-anchor="middle" class="body" style="fill:#b7353d">NOT VALIDATED: source polarization, Mueller scattering, lens/camera response, CNR, restoration quality, or full CAD occlusion</text>
</svg>
'''


def write_diagram(path: Path, config: dict[str, Any], execution_status: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(diagram_svg(config, execution_status))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    diagram_path = (REPO_ROOT / output["diagram"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    simulation_name = "ModeB_Descattering_Construction_Proof"
    output_file_keys = (
        "model_file_name",
        "medium_file_name",
        "target_file_name",
        "forward_result_file_name",
        "backward_result_file_name",
        "solver_report_file_name",
    )
    try:
        config_record = repository_relative(config_path, "config")
        repository_relative(audit_path, "audit")
        repository_relative(diagram_path, "diagram")
        repository_relative(artifact_dir, "artifact directory")
    except ValueError as exc:
        parser.error(str(exc))
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"mode_b_descattering_construction_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated Mode B child of speos/results")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "mode_b_descattering_construction_"
    ):
        parser.error("audit must be a Mode B construction JSON in hardware/simulation/speos")
    if audit_path.suffix.lower() != ".json":
        parser.error("audit output must use the .json suffix")
    if diagram_path.parent != SPEOS_ROOT.resolve() or not diagram_path.name.startswith(
        "mode_b_descattering_optical_path_"
    ):
        parser.error("diagram must be a Mode B optical-path SVG in hardware/simulation/speos")
    if diagram_path.suffix.lower() != ".svg":
        parser.error("diagram output must use the .svg suffix")
    output_suffixes = {
        "model_file_name": ".speos",
        "medium_file_name": ".material",
        "target_file_name": ".simplescattering",
        "forward_result_file_name": ".xmp",
        "backward_result_file_name": ".xmp",
        "solver_report_file_name": ".html",
    }
    reserved_windows_names = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }
    for key in output_file_keys:
        file_name = output.get(key, "")
        if (
            not file_name
            or Path(file_name).name != file_name
            or re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9][A-Za-z0-9_-]*)+",
                file_name,
            )
            is None
            or Path(file_name).suffix.lower() != output_suffixes[key]
            or file_name.split(".", 1)[0].upper() in reserved_windows_names
        ):
            parser.error(f"{key} must be a safe {output_suffixes[key]} file name")

    dependency_paths = {
        key: (REPO_ROOT / relative_path).resolve()
        for key, relative_path in config["dependencies"].items()
    }
    try:
        for key, dependency_path in dependency_paths.items():
            repository_relative(dependency_path, f"dependency {key}")
    except ValueError as exc:
        parser.error(str(exc))
    managed_output_paths = {artifact_dir / output[key] for key in output_file_keys}
    if len(managed_output_paths) != len(output_file_keys):
        parser.error("Mode B artifact file names must be unique")
    protected_inputs = {
        config_path,
        Path(__file__).resolve(),
        *dependency_paths.values(),
    }
    if (
        audit_path in protected_inputs
        or diagram_path in protected_inputs
        or managed_output_paths.intersection(protected_inputs)
        or any(artifact_dir == path.parent or artifact_dir in path.parents for path in protected_inputs)
    ):
        parser.error("Mode B outputs must not collide with config, script, or dependency inputs")

    baseline = load_json(dependency_paths["optical_baseline"])
    mode_b = load_json(dependency_paths["mode_b_geometry"])
    sensitivity = load_json(dependency_paths["sensitivity_config"])
    validate_config(config, baseline, mode_b, sensitivity)

    input_hashes = {
        "config": sha256(config_path),
        "script": sha256(Path(__file__).resolve()),
    }
    for key, dependency_path in dependency_paths.items():
        input_hashes[key] = sha256(dependency_path)

    report: dict[str, Any] = {
        "audit_id": "polycamera-mode-b-descattering-construction-v1",
        "date": config["date"],
        "scene_id": config["scene_id"],
        "execution_status": "not_run",
        "evidence_class": "speos_model_construction_and_cpu_trace_proof",
        "validated_descattering_result": False,
        "full_ab_scene_status": "not_run",
        "claim_boundary": config["claim_boundary"],
        "config_path": config_record,
        "input_sha256": input_hashes,
        "hash_convention": "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions",
        "model_inventory": {
            "geometry_bodies": [
                "SOURCE_ACTIVE_PLANE",
                "WINDOW_NBK7",
                "WATER_MEDIUM_EXTINCTION_PROXY",
                "TARGET_WHITE_LAMBERTIAN",
            ],
            "sources": ["SOURCE_MODE_B_NORMALIZED"],
            "sensors": ["SENSOR_FORWARD_PATH", "SENSOR_BACKWARD_IRRADIANCE"],
            "optical_properties": [
                "OP_WINDOW_NBK7",
                "OP_WATER_MEDIUM_EXTINCTION_PROXY",
                "OP_TARGET_WHITE_LAMBERTIAN",
            ],
            "simulation": simulation_name,
        },
        "inputs": {
            "source": config["source"],
            "window": config["window"],
            "medium": config["medium"],
            "target": config["target"],
            "solver": config["solver"],
        },
        "capability_boundary": {
            "intended_hg_material": "offline_file_generated_not_active_in_scene",
            "local_hg_vop_commit": "blocked_by_rpc_server_disconnect",
            "runtime_medium": "homogeneous_volume_optic_total_extinction_proxy",
            "volumetric_backscatter_result": "not_available",
            "backward_sensor_scope": "all_backward_paths_no_target_sequence_filter",
        },
        "artifacts": [],
        "last_completed_stage": "inputs_validated",
    }

    def complete_stage(name: str) -> None:
        report["last_completed_stage"] = name
        print(f"Completed stage: {name}", flush=True)

    speos = None
    try:
        import ansys.speos.core as core
        from ansys.speos.core import Body, Part, Project, launcher
        from ansys.speos.core.input_files.material import (
            MaterialDispersionCurve,
            MaterialFile,
            VolumeScatteringHenyeyGreenstein,
        )
        from ansys.speos.core.input_files.simple_scattering_surface import (
            SimpleScatteringMode,
            SimpleScatteringSurfaceFile,
        )
        from ansys.speos.core.source import SourceSurface

        artifact_dir.mkdir(parents=True, exist_ok=True)
        managed_artifacts = [artifact_dir / output[key] for key in output_file_keys]
        native_export_path = artifact_dir / f"{simulation_name}.speos"
        for stale_artifact in [*managed_artifacts, native_export_path]:
            if not stale_artifact.exists():
                continue
            if stale_artifact == native_export_path and stale_artifact.is_dir():
                shutil.rmtree(stale_artifact)
            elif stale_artifact.is_file():
                stale_artifact.unlink()
            else:
                raise RuntimeError(f"refusing to remove unexpected directory: {stale_artifact}")
        target_output = Path(output["target_file_name"])
        reload_dependency_pattern = f"{target_output.stem}_*{target_output.suffix}"
        for stale_dependency in artifact_dir.glob(reload_dependency_pattern):
            if not stale_dependency.is_file():
                raise RuntimeError(
                    f"refusing to remove unexpected reload dependency: {stale_dependency}"
                )
            stale_dependency.unlink()
        medium_path = artifact_dir / output["medium_file_name"]
        target_path = artifact_dir / output["target_file_name"]
        medium = config["medium"]
        source_config = config["source"]
        MaterialFile(
            description="PolyCamera intended WATER_MEDIUM scalar HG definition, offline only",
            dispersion=MaterialDispersionCurve(
                wavelengths=[source_config["wavelength_nm"]],
                indices=[medium["refractive_index"]],
            ),
            absorption_wavelengths=[source_config["wavelength_nm"]],
            absorption_values=[medium["absorption_m-1_at_550nm"] / 1000.0],
            scattering_wavelengths=[source_config["wavelength_nm"]],
            scattering_values=[medium["scattering_m-1_at_550nm"] / 1000.0],
            scattering=VolumeScatteringHenyeyGreenstein(
                anisotropies=[medium["anisotropy_g"]]
            ),
        ).save(medium_path)
        SimpleScatteringSurfaceFile(
            description="PolyCamera ideal white Lambertian construction target",
            mode=SimpleScatteringMode.reflection,
            absorption=config["target"]["absorption_percent"],
            lambertian=config["target"]["lambertian_percent"],
            gaussian=0.0,
        ).save(target_path)
        complete_stage("material_files_written")

        speos = launcher.launch_local_speos_rpc_server(version="261")
        complete_stage("rpc_launched")
        project = Project(speos=speos)
        root = project.create_root_part(
            description="Reduced Mode B optical-path construction proof",
            metadata={"evidence_class": "construction_proof"},
        )
        coordinates = config["coordinates"]
        _, source_face = add_plane(
            root,
            "SOURCE_ACTIVE_PLANE",
            coordinates["source_plane"]["center_mm"],
            coordinates["source_plane"]["size_mm"],
            1.0,
        )
        window_body = add_box(
            root,
            "WINDOW_NBK7",
            coordinates["window_box"]["minimum_mm"],
            coordinates["window_box"]["maximum_mm"],
        )
        medium_body = add_box(
            root,
            "WATER_MEDIUM_EXTINCTION_PROXY",
            coordinates["medium_box"]["minimum_mm"],
            coordinates["medium_box"]["maximum_mm"],
        )
        target_body, target_face = add_plane(
            root,
            "TARGET_WHITE_LAMBERTIAN",
            coordinates["target_plane"]["center_mm"],
            coordinates["target_plane"]["size_mm"],
            -1.0,
        )
        root.commit()
        complete_stage("geometry_committed")

        window_property = project.create_optical_property(name="OP_WINDOW_NBK7")
        window_property.set_surface_opticalpolished()
        window_property.set_volume_optic().index = config["window"][
            "refractive_index_550nm"
        ]
        window_property.geometries = [window_body]
        window_property.commit()
        complete_stage("window_material_committed")

        medium_property = project.create_optical_property(
            name="OP_WATER_MEDIUM_EXTINCTION_PROXY"
        )
        medium_property.set_surface_opticalpolished()
        runtime_medium = medium_property.set_volume_optic()
        runtime_medium.index = medium["refractive_index"]
        runtime_medium.absorption = (
            medium["runtime_total_extinction_m-1_at_550nm"] / 1000.0
        )
        medium_property.geometries = [medium_body]
        medium_property.commit()
        complete_stage("medium_material_committed")

        target_property = project.create_optical_property(name="OP_TARGET_WHITE_LAMBERTIAN")
        target_property.set_volume_none()
        target_property.set_surface_library().file_uri = target_path
        target_property.geometries = [target_face]
        target_property.commit()
        complete_stage("target_material_committed")

        source = project.create_source(
            name="SOURCE_MODE_B_NORMALIZED",
            feature_type=SourceSurface,
            metadata={"role": "normalized_construction_source"},
        )
        source.set_exitance_constant().geometries = [(source_face, False)]
        source.flux.set_radiant()
        source.flux.value = source_config["radiant_flux_w"]
        source.spectrum.set_monochromatic().wavelength = source_config["wavelength_nm"]
        exponent = math.log(0.5) / math.log(
            math.cos(math.radians(source_config["half_power_half_angle_deg"]))
        )
        intensity = source.intensity.set_cos()
        intensity.n = exponent
        intensity.total_angle = source_config["total_emission_angle_deg"]
        source.commit()
        complete_stage("source_committed")

        forward_sensor = configure_sensor(
            project, "SENSOR_FORWARD_PATH", coordinates["forward_sensor"]
        )
        backward_sensor = configure_sensor(
            project, "SENSOR_BACKWARD_IRRADIANCE", coordinates["backward_sensor"]
        )
        complete_stage("sensors_committed")

        simulation = project.create_simulation(
            name=simulation_name,
            metadata={
                "evidence_class": "construction_proof",
                "validated_result": "false",
            },
        )
        simulation.source_paths = [source]
        simulation.sensor_paths = [forward_sensor, backward_sensor]
        simulation.stop_condition_rays_number = config["solver"]["stop_condition_rays"]
        simulation.max_impact = config["solver"]["max_impacts"]
        simulation.commit()
        complete_stage("simulation_committed")
        if native_export_path.is_dir():
            shutil.rmtree(native_export_path)
        elif native_export_path.exists():
            native_export_path.unlink()
        simulation.export(artifact_dir)
        model_path = artifact_dir / output["model_file_name"]
        if native_export_path.is_dir():
            nested_export = native_export_path / native_export_path.name
            if not nested_export.is_file():
                raise RuntimeError(f"Speos nested model export is missing: {nested_export}")
            shutil.copyfile(nested_export, model_path)
            shutil.rmtree(native_export_path)
        elif native_export_path.is_file():
            shutil.move(native_export_path, model_path)
        else:
            raise RuntimeError(f"Speos native model export is missing: {native_export_path}")
        complete_stage("model_exported")

        results = simulation.compute_CPU(threads_number=config["solver"]["threads"])
        complete_stage("cpu_compute_returned")
        if not results:
            raise RuntimeError("Speos construction proof completed without result artifacts")
        solver_artifacts = [result_metadata(result, artifact_dir) for result in results]
        if not model_path.is_file():
            raise RuntimeError(f"Speos model export is missing: {model_path}")
        expected_solver_files = {
            output["forward_result_file_name"],
            output["backward_result_file_name"],
            output["solver_report_file_name"],
        }
        actual_solver_files = {Path(artifact["path"]).name for artifact in solver_artifacts}
        if actual_solver_files != expected_solver_files:
            raise RuntimeError(
                "Speos solver artifact set mismatch: "
                f"expected {sorted(expected_solver_files)}, got {sorted(actual_solver_files)}"
            )
        report["artifacts"] = [
            artifact_metadata(model_path, "speos_model"),
            artifact_metadata(medium_path, "offline_intended_hg_medium_material"),
            artifact_metadata(target_path, "target_surface_material"),
            *solver_artifacts,
        ]
        report["solver_report"] = solver_report_metrics(
            artifact_dir / output["solver_report_file_name"],
            config["solver"]["stop_condition_rays"],
        )
        if (
            report["solver_report"]["stopped_by_max_impacts"]
            > config["solver"]["maximum_stopped_by_max_impacts"]
        ):
            raise RuntimeError("Speos max-impact stop count exceeds the construction threshold")
        if (
            report["solver_report"]["stopped_power_w"]
            > config["solver"]["maximum_stopped_power_w"]
        ):
            raise RuntimeError("Speos stopped power exceeds the construction threshold")
        files_before_reload = {path.resolve() for path in artifact_dir.iterdir()}
        reloaded_project = Project(speos=speos, path=model_path)

        def reloaded_feature(name: str) -> Any:
            matches = reloaded_project.find(name=name)
            if len(matches) != 1:
                raise RuntimeError(
                    f"Reloaded Speos export expected one {name} feature, got {len(matches)}"
                )
            return matches[0]

        def geometry_body_name(geometry: Any) -> str:
            native_path = (
                geometry.to_native_link()
                if hasattr(geometry, "to_native_link")
                else str(geometry)
            )
            return native_path.split("/", 1)[0].split(":", 1)[0]

        def linked_feature_name(feature: Any) -> str:
            return getattr(feature, "_name", str(feature)).split(":", 1)[0]

        reloaded_bodies = sorted(
            [
                feature._name.split(":", 1)[0]
                for feature in reloaded_project.find(
                    name=".*", name_regex=True, feature_type=Part
                )
                if isinstance(feature, Body)
            ]
        )
        reloaded_source = reloaded_feature("SOURCE_MODE_B_NORMALIZED")
        reloaded_simulation = reloaded_feature(simulation_name)
        optical_bindings = {
            property_name: sorted(
                [
                    geometry_body_name(geometry)
                    for geometry in reloaded_feature(property_name).geometries
                ]
            )
            for property_name in report["model_inventory"]["optical_properties"]
        }
        source_geometries = reloaded_source.set_exitance_constant().geometries
        reload_verification = {
            "body_names": reloaded_bodies,
            "optical_property_geometry_bodies": optical_bindings,
            "source_geometry_bodies": sorted(
                [geometry_body_name(geometry.geo_path) for geometry in source_geometries]
            ),
            "source_reverse_normals": [
                geometry.reverse_normal for geometry in source_geometries
            ],
            "simulation_sources": sorted(
                linked_feature_name(feature) for feature in reloaded_simulation.source_paths
            ),
            "simulation_sensors": sorted(
                linked_feature_name(feature) for feature in reloaded_simulation.sensor_paths
            ),
        }
        expected_reload_verification = {
            "body_names": sorted(report["model_inventory"]["geometry_bodies"]),
            "optical_property_geometry_bodies": {
                "OP_WINDOW_NBK7": ["WINDOW_NBK7"],
                "OP_WATER_MEDIUM_EXTINCTION_PROXY": [
                    "WATER_MEDIUM_EXTINCTION_PROXY"
                ],
                "OP_TARGET_WHITE_LAMBERTIAN": ["TARGET_WHITE_LAMBERTIAN"],
            },
            "source_geometry_bodies": ["SOURCE_ACTIVE_PLANE"],
            "source_reverse_normals": [False],
            "simulation_sources": report["model_inventory"]["sources"],
            "simulation_sensors": sorted(report["model_inventory"]["sensors"]),
        }
        if reload_verification != expected_reload_verification:
            raise RuntimeError("Reloaded Speos export topology or feature bindings changed")
        reload_generated_files = [
            path
            for path in artifact_dir.iterdir()
            if path.resolve() not in files_before_reload
        ]
        for generated_file in reload_generated_files:
            if not generated_file.is_file() or not generated_file.match(
                reload_dependency_pattern
            ):
                raise RuntimeError(
                    f"Speos model reload generated an unexpected path: {generated_file}"
                )
            generated_file.unlink()
        report["model_reload_verification"] = reload_verification
        report["model_reload_status"] = "passed_topology_and_bindings"
        report["model_reload_generated_files_removed"] = len(reload_generated_files)
        complete_stage("export_reload_verified")
        report["software"] = {
            "ansys_release": "261",
            "ansys_speos_core_version": core.__version__,
            "python": platform.python_version(),
        }
        report["execution_status"] = "passed"
        report["solver_license_checkout"] = "demonstrated_by_completed_cpu_compute"
        report["construction_proof_status"] = "construction_proof_cpu_compute_passed"
    except Exception as exc:  # pragma: no cover - depends on licensed workstation
        report["execution_status"] = "failed"
        report["construction_proof_status"] = "failed"
        report["failure_type"] = type(exc).__name__
        report["failure"] = str(exc)
    finally:
        if speos is not None:
            speos.close()
        write_diagram(diagram_path, config, report["execution_status"])
        if diagram_path.is_file():
            report["artifacts"].append(artifact_metadata(diagram_path, "optical_path_diagram"))
        write_json(audit_path, report)

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["execution_status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
