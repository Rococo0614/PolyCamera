#!/usr/bin/env python3
"""Run the independent TT03 dual-spot polarization sensitivity matrix."""

from __future__ import annotations

import argparse
import csv
import gzip
import itertools
import json
import math
from pathlib import Path
import platform
import re
import shutil
import subprocess
import time
from typing import Any

import numpy as np

from run_pyspeos_v7_l0_matrix import (
    add_mesh_body,
    add_rectangle_source_face,
    artifact_metadata,
    imported_context,
    load_json,
    normalized,
    orthogonal_face_axes,
    repository_relative,
    sha256,
    solver_report_metrics,
    target_geometry,
    target_records,
    write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt03_dual_spot_polarization_config_v2.json"


def merged_config(path: Path) -> dict[str, Any]:
    config = load_json(path)
    base_record = config.pop("base_config", None)
    if base_record is None:
        return config
    base_path = (REPO_ROOT / base_record).resolve()
    repository_relative(base_path, "base config")
    if not base_path.is_file():
        raise ValueError(f"base config does not exist: {base_path}")

    def merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
        result = dict(base)
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = merge(result[key], value)
            else:
                result[key] = value
        return result

    return merge(load_json(base_path), config)


def add_oriented_rectangle(
    root: Any,
    name: str,
    center: np.ndarray,
    x_axis: np.ndarray,
    y_axis: np.ndarray,
    normal: np.ndarray,
    size_mm: list[float],
) -> Any:
    half_x, half_y = float(size_mm[0]) / 2.0, float(size_mm[1]) / 2.0
    points = [
        center - half_x * x_axis - half_y * y_axis,
        center + half_x * x_axis - half_y * y_axis,
        center + half_x * x_axis + half_y * y_axis,
        center - half_x * x_axis + half_y * y_axis,
    ]
    body = root.create_body(name=f"{name}_GEOMETRY")
    face = body.create_face(name=f"{name}_FACE")
    face.vertices = [float(value) for point in points for value in point]
    face.facets = [0, 1, 2, 0, 2, 3]
    face.normals = [float(value) for _ in points for value in normal]
    return face


def configure_polarizer(
    project: Any,
    face: Any,
    name: str,
    center: np.ndarray,
    x_axis: np.ndarray,
    y_axis: np.ndarray,
    normal: np.ndarray,
    size_mm: list[float],
    plugin_path: Path,
    parameter_path: Path,
    mapping_rotation_deg: float,
) -> Any:
    optical_property = project.create_optical_property(name=name)
    optical_property.set_volume_none()
    optical_property.geometries = [face]
    layer = optical_property.create_texture_layer()
    layer._sop_template.plugin.plugin_sop_file_uri = str(plugin_path)
    layer._sop_template.plugin.parameters_file_uri = str(parameter_path)
    layer._sync_sop_properties()
    if layer._sop_template.WhichOneof("type") != "plugin":
        raise RuntimeError(f"{name} did not activate the plugin SOP")
    mapping = layer.set_anisotropy_map().set_uv_mapping_planar()
    mapping.axis_system = [
        *center.astype(float).tolist(),
        *normal.astype(float).tolist(),
        *y_axis.astype(float).tolist(),
        *x_axis.astype(float).tolist(),
    ]
    mapping.u_length = float(size_mm[0])
    mapping.v_length = float(size_mm[1])
    mapping.rotation = float(mapping_rotation_deg)
    optical_property.commit()
    return optical_property


def configure_sensor(
    project: Any,
    name: str,
    center: np.ndarray,
    x_axis: np.ndarray,
    y_axis: np.ndarray,
    z_axis: np.ndarray,
    integration_direction: np.ndarray,
    size_mm: list[float],
    samples: list[int],
) -> Any:
    from ansys.speos.core.sensor import SensorIrradiance

    sensor = project.create_sensor(name=name, feature_type=SensorIrradiance)
    sensor.set_type_radiometric()
    sensor.set_illuminance_type_planar()
    sensor.axis_system = [
        *center.astype(float).tolist(),
        *x_axis.astype(float).tolist(),
        *y_axis.astype(float).tolist(),
        *z_axis.astype(float).tolist(),
    ]
    sensor.integration_direction = integration_direction.astype(float).tolist()
    sensor.dimensions.x_start = -float(size_mm[0]) / 2.0
    sensor.dimensions.x_end = float(size_mm[0]) / 2.0
    sensor.dimensions.x_sampling = int(samples[0])
    sensor.dimensions.y_start = -float(size_mm[1]) / 2.0
    sensor.dimensions.y_end = float(size_mm[1]) / 2.0
    sensor.dimensions.y_sampling = int(samples[1])
    sensor.set_layer_type_polarization()
    sensor.result_file_name = name
    sensor.commit()
    return sensor


def sellmeier_index(material: dict[str, Any], wavelength_nm: float) -> float:
    wavelength_um = wavelength_nm / 1000.0
    wavelength_squared = wavelength_um**2
    index_squared = 1.0 + sum(
        coefficient_b * wavelength_squared / (wavelength_squared - coefficient_c)
        for coefficient_b, coefficient_c in zip(
            material["sellmeier_B"], material["sellmeier_C_um2"]
        )
    )
    return math.sqrt(index_squared)


def relative_span(values: list[float]) -> float:
    if not values:
        raise ValueError("cannot calculate a relative span for an empty sequence")
    mean = math.fsum(values) / len(values)
    if mean <= 0.0:
        raise ValueError("relative-span reference mean must be positive")
    return (max(values) - min(values)) / mean


def integrated_stokes(file_record: dict[str, Any]) -> dict[str, Any]:
    flux = {layer["name"]: float(layer["integrated_flux_w"]) for layer in file_record["layers"]}
    s0 = flux["S0"]
    if s0 <= 0.0:
        return {
            "integrated_stokes_w": flux,
            "q": None,
            "u": None,
            "v": None,
            "degree_of_linear_polarization": None,
            "degree_of_polarization": None,
        }
    q, u, v = flux["S1"] / s0, flux["S2"] / s0, flux["S3"] / s0
    return {
        "integrated_stokes_w": flux,
        "q": q,
        "u": u,
        "v": v,
        "degree_of_linear_polarization": math.hypot(q, u),
        "degree_of_polarization": math.hypot(q, u, v),
    }


def numerical_gates(
    metrics: dict[str, Any], solver: dict[str, Any]
) -> tuple[str, list[dict[str, Any]]]:
    error_fraction = metrics["total_errors"] / metrics["emitted_rays"]
    power_balance = abs(
        metrics["generated_power_w"]
        - metrics["absorbed_power_w"]
        - metrics["radiated_power_w"]
        - metrics["error_power_w"]
        - metrics["stopped_power_w"]
    )
    observations = [
        ("emitted_rays", "eq", metrics["emitted_rays"], solver["stop_condition_rays"]),
        ("total_errors", "lte", metrics["total_errors"], solver["maximum_total_errors"]),
        ("error_fraction", "lte", error_fraction, solver["maximum_error_fraction"]),
        ("error_power_w", "lte", metrics["error_power_w"], solver["maximum_error_power_w"]),
        (
            "volume_body_not_closed_errors",
            "lte",
            metrics["volume_body_not_closed_errors"],
            solver["maximum_volume_body_not_closed_errors"],
        ),
        (
            "stopped_by_max_impacts",
            "lte",
            metrics["stopped_by_max_impacts"],
            solver["maximum_stopped_by_max_impacts"],
        ),
        ("stopped_power_w", "lte", metrics["stopped_power_w"], solver["maximum_stopped_power_w"]),
        ("generated_power_w", "close", metrics["generated_power_w"], solver["generated_power_w"]),
        (
            "source_emitted_power_w",
            "close",
            metrics["source_emitted_power_w"],
            solver["generated_power_w"],
        ),
        (
            "power_balance_absolute_error_w",
            "lte",
            power_balance,
            solver["power_balance_absolute_tolerance_w"],
        ),
    ]
    gates = []
    for name, comparator, observed, threshold in observations:
        if comparator == "eq":
            passed = observed == threshold
        elif comparator == "lte":
            passed = observed <= threshold
        elif comparator == "close":
            passed = abs(observed - threshold) <= solver["power_balance_absolute_tolerance_w"]
        else:
            raise AssertionError(comparator)
        gates.append(
            {
                "gate": name,
                "comparator": comparator,
                "observed": observed,
                "threshold": threshold,
                "status": "passed" if passed else "failed",
            }
        )
    error_counts = {
        "2D tangency": metrics["two_d_tangency_errors"],
        "Volume body not closed": metrics["volume_body_not_closed_errors"],
    }
    known_errors = metrics["total_errors"] == sum(
        error_counts[name] for name in solver["allowed_propagation_error_classes"]
    )
    gates.append(
        {
            "gate": "all_errors_are_predeclared_classes",
            "comparator": "eq",
            "observed": known_errors,
            "threshold": True,
            "status": "passed" if known_errors else "failed",
        }
    )
    status = "passed" if all(gate["status"] == "passed" for gate in gates) else "failed"
    return status, gates


def validate_config(config: dict[str, Any]) -> None:
    if config["experiment"]["wavelength_nm"] != 500.0:
        raise ValueError("the installed example polarizers are constrained to the 500 nm test point")
    if config["parent_case"]["case_index"] != 44:
        raise ValueError("the polarization experiment must remain anchored to frozen L0 case 44")
    angles = [0, 45, 90, 135]
    expected_cases = list(itertools.product(angles, repeat=2))
    actual_cases = [
        (case["spot_0_angle_deg"], case["spot_1_angle_deg"]) for case in config["cases"]
    ]
    if actual_cases != expected_cases or len({case["case_id"] for case in config["cases"]}) != 16:
        raise ValueError("cases must be the source-0-major 4x4 Cartesian angle matrix")
    if sorted(int(angle) for angle in config["polarizer_definitions"]) != angles:
        raise ValueError("polarizer definitions must contain exactly 0/45/90/135 degrees")
    if config["acceptance"]["required_layer_names"] != ["S0", "S1", "S2", "S3"]:
        raise ValueError("the experiment requires exact S0/S1/S2/S3 layers")
    samples = config["experiment"]["camera_proxy"]["samples"]
    if any(int(value) <= 0 or int(value) % 4 for value in samples):
        raise ValueError("camera proxy samples must be positive and divisible by the 4x4 color-polar period")


def rewrite_extractor_paths(payload: dict[str, Any], label: str) -> None:
    for file_record in payload["files"]:
        file_record["path"] = repository_relative(Path(file_record["path"]), label)


def write_gzip_json(path: Path, payload: dict[str, Any]) -> None:
    with gzip.open(path, "wt", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, sort_keys=True, allow_nan=False, separators=(",", ":"))
        stream.write("\n")


def write_case_csv(path: Path, case_results: list[dict[str, Any]]) -> None:
    fields = [
        "case_id",
        "spot_0_angle_deg",
        "spot_1_angle_deg",
        "monitor_0_s0_w",
        "monitor_1_s0_w",
        "total_monitor_s0_w",
        "camera_s0_w",
        "camera_q",
        "camera_u",
        "camera_v",
        "camera_dolp",
        "camera_dop",
        "camera_s0_per_monitor_w",
        "camera_positive_s0_samples",
        "solver_total_errors",
        "solver_seed",
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for case in case_results:
            monitors = case["monitor_metrics"]
            camera = case["camera_metrics"]
            writer.writerow(
                {
                    "case_id": case["case_id"],
                    "spot_0_angle_deg": case["spot_0_angle_deg"],
                    "spot_1_angle_deg": case["spot_1_angle_deg"],
                    "monitor_0_s0_w": monitors["SOURCE_SPOT_0"]["integrated_stokes_w"]["S0"],
                    "monitor_1_s0_w": monitors["SOURCE_SPOT_90"]["integrated_stokes_w"]["S0"],
                    "total_monitor_s0_w": case["total_post_polarizer_monitor_s0_w"],
                    "camera_s0_w": camera["integrated_stokes_w"]["S0"],
                    "camera_q": camera["q"],
                    "camera_u": camera["u"],
                    "camera_v": camera["v"],
                    "camera_dolp": camera["degree_of_linear_polarization"],
                    "camera_dop": camera["degree_of_polarization"],
                    "camera_s0_per_monitor_w": case["camera_s0_per_post_polarizer_monitor_w"],
                    "camera_positive_s0_samples": camera["positive_s0_sample_count"],
                    "solver_total_errors": case["solver_report"]["total_errors"],
                    "solver_seed": case["solver_report"]["main_seed_hex"],
                }
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the dedicated configured result directory if it already exists",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = merged_config(config_path)
    validate_config(config)
    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"v7_tt03_dual_spot_polarization_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated TT03 polarization result child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "v7_tt03_dual_spot_polarization_results_"
    ):
        parser.error("audit must be a versioned TT03 polarization results JSON in speos")
    repository_relative(config_path, "config")
    repository_relative(audit_path, "audit")
    repository_relative(artifact_dir, "artifact directory")

    dependencies = {
        name: (REPO_ROOT / path).resolve() for name, path in config["dependencies"].items()
    }
    missing_dependencies = [name for name, path in dependencies.items() if not path.is_file()]
    if missing_dependencies:
        parser.error("missing repository dependencies: " + ", ".join(missing_dependencies))
    for name, expected_hash in config["frozen_sha256"].items():
        observed_hash = sha256(dependencies[name])
        if observed_hash != expected_hash:
            parser.error(
                f"frozen dependency hash changed for {name}: {observed_hash} != {expected_hash}"
            )

    installed = config["installed_assets"]
    plugin_path = Path(installed["plugin_sop"]).resolve()
    parameter_paths = {
        name: Path(path).resolve() for name, path in installed["parameter_files"].items()
    }
    viewer_python = Path(installed["viewer_python"]).resolve()
    viewer_directory = Path(installed["viewer_directory"]).resolve()
    installed_paths = {
        "plugin_sop": plugin_path,
        "viewer_python": viewer_python,
        "viewer_directory": viewer_directory,
        **{f"parameter_{name}": path for name, path in parameter_paths.items()},
    }
    missing_installed = [name for name, path in installed_paths.items() if not path.exists()]
    if missing_installed:
        parser.error("missing installed assets: " + ", ".join(missing_installed))

    l0_config = load_json(dependencies["l0_config"])
    optical_v1 = load_json(dependencies["optical_baseline_v1"])
    partition_manifest = load_json(dependencies["partition_manifest"])
    parent_audit = load_json(dependencies["parent_case_audit"])
    malus_result = load_json(dependencies["malus_result"])
    fresnel_result = load_json(dependencies["fresnel_result"])
    if parent_audit["case_id"] != config["parent_case"]["case_id"]:
        parser.error("the frozen parent audit no longer identifies the configured case")
    if parent_audit["execution_status"] != "completed" or parent_audit[
        "numerical_quality_status"
    ] != "passed":
        parser.error("the frozen parent case is not a completed numerical pass")
    if malus_result["execution_status"] != "passed" or fresnel_result["execution_status"] != "passed":
        parser.error("Malus and Fresnel prerequisite gates must both be passed")

    pose_record = next(
        record
        for record in partition_manifest["pose_contexts"]
        if record["turntable_station_id"] == config["parent_case"]["turntable_station_id"]
    )
    context_glb = dependencies["tt03_context_glb"]
    if context_glb.stat().st_size != pose_record["file_size"] or sha256(context_glb) != pose_record[
        "sha256"
    ]:
        parser.error("TT03 context GLB differs from the partition manifest")

    experiment = config["experiment"]
    camera_config = experiment["camera_proxy"]
    camera_baseline = optical_v1["camera"]
    if camera_config.get("reference_active_raster_mm", camera_config["size_mm"]) != camera_baseline[
        "active_raster_mm"
    ]:
        parser.error("camera proxy must preserve the frozen active-raster reference")
    lens_diameter = optical_v1["lenses"]["mode_a_reference"]["mechanical_fit"][
        "current_cad_placeholder_mm"
    ][0]
    if camera_config.get("reference_lens_envelope_diameter_mm") is not None and (
        not math.isclose(camera_config["reference_lens_envelope_diameter_mm"], lens_diameter)
        or camera_config["size_mm"] != [lens_diameter, lens_diameter]
    ):
        parser.error("camera collection plane no longer matches the frozen lens-envelope diameter")
    camera_view = normalized(l0_config["camera_proxy"]["view_axis_world"])
    expected_camera_center = np.asarray(camera_config["lens_front_world_mm"], dtype=float) + float(
        camera_config["scene_side_offset_mm"]
    ) * camera_view
    if not np.allclose(expected_camera_center, camera_config["center_world_mm"], atol=1e-9):
        parser.error("camera proxy center is inconsistent with the lens-front offset")
    material_index = sellmeier_index(
        optical_v1["materials"]["MAT_GLASS_NBK7_SMOOTH"], experiment["wavelength_nm"]
    )
    if not math.isclose(material_index, experiment["nbk7_refractive_index"], abs_tol=1e-12):
        parser.error("configured 500 nm NBK7 index differs from the frozen Sellmeier model")

    spots = l0_config["sources"]["spot_pair"]
    if spots["radiant_flux_each_w"] != experiment["source_radiant_flux_each_w"]:
        parser.error("source flux no longer matches the frozen spot-pair parent")
    if len(spots["centers_world_mm"]) != 2 or len(spots["emission_axes_world"]) != 2:
        parser.error("the frozen parent must provide exactly two spot sources")

    if artifact_dir.exists():
        if not args.overwrite:
            parser.error(f"artifact directory already exists; use --overwrite: {artifact_dir}")
        shutil.rmtree(artifact_dir)
    artifact_dir.mkdir(parents=True)
    cases_dir = artifact_dir / "cases"
    cases_dir.mkdir()
    context_material_path = artifact_dir / output["context_material"]
    context_material_path.parent.mkdir(parents=True)

    input_hashes = {
        "config": sha256(config_path),
        "runner": sha256(Path(__file__).resolve()),
        **{name: sha256(path) for name, path in dependencies.items()},
        "plugin_sop": sha256(plugin_path),
        **{f"parameter_{name}": sha256(path) for name, path in parameter_paths.items()},
    }
    report: dict[str, Any] = {
        "audit_id": config.get(
            "audit_id", "polycamera-v7-tt03-dual-spot-polarization-results-v1"
        ),
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": repository_relative(config_path, "config"),
        "input_sha256": input_hashes,
        "hash_convention": (
            "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
        ),
        "execution_status": "not_run",
        "last_completed_stage": "inputs_validated",
        "parent_case": config["parent_case"],
        "resolved_inputs": {
            "context_glb": pose_record,
            "target_mesh": l0_config["target_mesh"],
            "spot_pair": spots,
            "camera_proxy": camera_config,
            "material": {
                "material_id": config["parent_case"]["material_id"],
                "wavelength_nm": experiment["wavelength_nm"],
                "refractive_index": material_index,
                "bulk_absorption_per_mm": experiment["nbk7_bulk_absorption_per_mm"],
            },
        },
        "solver": config["solver"],
        "acceptance": config["acceptance"],
        "case_results": [],
        "artifacts": [],
    }

    def complete_stage(stage: str) -> None:
        report["last_completed_stage"] = stage
        print(f"Completed stage: {stage}", flush=True)

    speos = None
    project = None
    try:
        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.simple_scattering_surface import (
            SimpleScatteringMode,
            SimpleScatteringSurfaceFile,
        )
        from ansys.speos.core.kernel.job import ProtoJob
        from ansys.speos.core.source import SourceSurface

        report["software"] = {
            "ansys_release": config["ansys_release"],
            "ansys_speos_core_version": core.__version__,
            "solver_python": platform.python_version(),
            "xmp_reader_python": str(viewer_python),
        }
        SimpleScatteringSurfaceFile(
            description="PolyCamera v7 TT03 polarization context black absorber",
            mode=SimpleScatteringMode.reflection,
            absorption=100.0,
            lambertian=0.0,
            gaussian=0.0,
        ).save(context_material_path)
        complete_stage("context_material_written")

        source_exponent = math.log(0.5) / math.log(
            math.cos(math.radians(float(spots["half_power_half_angle_deg"])))
        )
        source_frames = []
        for source_id, center_values, axis_values in zip(
            experiment["source_ids"], spots["centers_world_mm"], spots["emission_axes_world"]
        ):
            normal = normalized(axis_values)
            x_axis, y_axis = orthogonal_face_axes(normal)
            source_frames.append(
                {
                    "source_id": source_id,
                    "center": np.asarray(center_values, dtype=float),
                    "normal": normal,
                    "x_axis": x_axis,
                    "y_axis": y_axis,
                }
            )
        report["resolved_inputs"]["source_frames"] = [
            {
                "source_id": frame["source_id"],
                "center_world_mm": frame["center"].tolist(),
                "axis_x_world": frame["x_axis"].tolist(),
                "axis_y_world": frame["y_axis"].tolist(),
                "emission_axis_world": frame["normal"].tolist(),
            }
            for frame in source_frames
        ]
        report["resolved_inputs"]["source_cosine_exponent"] = source_exponent

        target = target_records(
            config["parent_case"]["target_geometry_id"],
            l0_config["target_mesh"],
            float(config["parent_case"]["commanded_angle_deg"]),
        )
        target_speos_geometry = target_geometry(target, config["parent_case"]["target_geometry_id"])
        report["resolved_inputs"]["target_geometry"] = {
            "triangle_count": len(target),
            "vertex_count": len(target_speos_geometry["vertices"]),
            "face_count": len(target_speos_geometry["faces"]),
            "closed_mesh_topology": target_speos_geometry["closed_mesh_topology"],
            "bounds_mm": [
                *target["vertices"].reshape((-1, 3)).min(axis=0).astype(float).tolist(),
                *target["vertices"].reshape((-1, 3)).max(axis=0).astype(float).tolist(),
            ],
        }

        speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
        complete_stage("rpc_launched")
        all_xmp_paths: list[Path] = []
        camera_xmp_paths: list[Path] = []

        for sequence, case in enumerate(config["cases"], start=1):
            started = time.time()
            case_id = case["case_id"]
            case_dir = cases_dir / case_id
            case_dir.mkdir()
            case_result: dict[str, Any] = {
                **case,
                "execution_status": "not_run",
                "numerical_quality_status": "not_evaluated",
                "artifacts": [],
            }
            try:
                project = Project(speos=speos, path=context_glb)
                if project.root_part is None:
                    raise RuntimeError("TT03 context GLB import produced no root part")
                context_bodies, context_summary = imported_context(project.root_part)
                expected_context = {
                    "body_count": config["acceptance"]["expected_context_body_count"],
                    "face_count": config["acceptance"]["expected_context_face_count"],
                    "triangle_count": config["acceptance"]["expected_context_triangle_count"],
                }
                if any(context_summary[key] != value for key, value in expected_context.items()):
                    raise RuntimeError(f"TT03 context topology differs from the frozen contract: {context_summary}")
                context_property = project.create_optical_property(name="OP_CONTEXT_BLACK")
                context_property.set_volume_none()
                context_property.set_surface_library().file_uri = context_material_path
                context_property.geometries = context_bodies
                context_property.commit()

                target_body = add_mesh_body(
                    project.root_part, "TARGET_PROCEDURAL_NBK7", target_speos_geometry
                )
                source_faces = []
                polarizer_faces = []
                polarizer_centers = []
                for frame in source_frames:
                    launch_center = frame["center"] + float(
                        spots["numerical_launch_offset_mm"]
                    ) * frame["normal"]
                    source_name = f"{frame['source_id']}_POLARIZED"
                    source_faces.append(
                        add_rectangle_source_face(
                            project.root_part,
                            source_name,
                            launch_center,
                            frame["normal"],
                            spots["emitting_face_mm"],
                        )
                    )
                    polarizer_center = frame["center"] + float(
                        experiment["polarizer_center_offset_from_source_datum_mm"]
                    ) * frame["normal"]
                    polarizer_centers.append(polarizer_center)
                    polarizer_faces.append(
                        add_oriented_rectangle(
                            project.root_part,
                            f"POLARIZER_{frame['source_id']}",
                            polarizer_center,
                            frame["x_axis"],
                            frame["y_axis"],
                            frame["normal"],
                            experiment["polarizer_size_mm"],
                        )
                    )
                project.root_part.commit()

                target_property = project.create_optical_property(name="OP_MAT_GLASS_NBK7_500NM")
                target_property.set_surface_opticalpolished()
                target_volume = target_property.set_volume_optic()
                target_volume.index = material_index
                target_volume.absorption = float(experiment["nbk7_bulk_absorption_per_mm"])
                target_property.geometries = [target_body]
                target_property.commit()

                polarizer_angles = [case["spot_0_angle_deg"], case["spot_1_angle_deg"]]
                for frame, face, center, angle in zip(
                    source_frames, polarizer_faces, polarizer_centers, polarizer_angles
                ):
                    definition = config["polarizer_definitions"][str(angle)]
                    configure_polarizer(
                        project=project,
                        face=face,
                        name=f"OP_POLARIZER_{frame['source_id']}_A{int(angle):03d}",
                        center=center,
                        x_axis=frame["x_axis"],
                        y_axis=frame["y_axis"],
                        normal=frame["normal"],
                        size_mm=experiment["polarizer_size_mm"],
                        plugin_path=plugin_path,
                        parameter_path=parameter_paths[definition["parameter_file_key"]],
                        mapping_rotation_deg=definition["mapping_rotation_deg"],
                    )

                sources = []
                monitors = []
                monitor_names = []
                for frame, source_face in zip(source_frames, source_faces):
                    source = project.create_source(
                        name=f"{frame['source_id']}_POLARIZED", feature_type=SourceSurface
                    )
                    source.set_exitance_constant().geometries = [(source_face, False)]
                    source.flux.set_radiant()
                    source.flux.value = float(experiment["source_radiant_flux_each_w"])
                    source.spectrum.set_monochromatic().wavelength = float(
                        experiment["wavelength_nm"]
                    )
                    intensity = source.intensity.set_cos()
                    intensity.n = source_exponent
                    intensity.total_angle = float(spots["total_angle_deg"])
                    source.commit()
                    sources.append(source)

                    monitor_name = f"MONITOR_{frame['source_id']}"
                    monitor_center = frame["center"] + float(
                        experiment["post_polarizer_monitor_offset_from_source_datum_mm"]
                    ) * frame["normal"]
                    monitors.append(
                        configure_sensor(
                            project=project,
                            name=monitor_name,
                            center=monitor_center,
                            x_axis=frame["x_axis"],
                            y_axis=frame["y_axis"],
                            z_axis=frame["normal"],
                            integration_direction=-frame["normal"],
                            size_mm=experiment["post_polarizer_monitor_size_mm"],
                            samples=experiment["post_polarizer_monitor_samples"],
                        )
                    )
                    monitor_names.append(monitor_name)

                camera_x = normalized(camera_config["axis_x_world"])
                camera_y = normalized(camera_config["axis_y_world"])
                camera_z = normalized(camera_config["axis_z_world"])
                if not np.allclose(np.cross(camera_x, camera_y), camera_z, atol=1e-9):
                    raise RuntimeError("camera proxy axes are not right-handed")
                camera_sensor = configure_sensor(
                    project=project,
                    name="CAMERA_PROXY_STOKES",
                    center=np.asarray(camera_config["center_world_mm"], dtype=float),
                    x_axis=camera_x,
                    y_axis=camera_y,
                    z_axis=camera_z,
                    integration_direction=camera_z,
                    size_mm=camera_config["size_mm"],
                    samples=camera_config["samples"],
                )

                simulation_name = f"V7POL_{sequence:02d}_{case_id}"
                simulation = project.create_simulation(name=simulation_name)
                simulation.source_paths = sources
                simulation.sensor_paths = [*monitors, camera_sensor]
                simulation.stop_condition_rays_number = int(config["solver"]["stop_condition_rays"])
                simulation.max_impact = int(config["solver"]["max_impacts"])
                simulation.commit()
                results = simulation.compute_CPU(threads_number=int(config["solver"]["threads"]))
                if simulation.job_link is None:
                    raise RuntimeError("Speos compute returned without a job link")
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                case_result["solver_job_state"] = state
                if state != "FINISHED":
                    raise RuntimeError(f"Speos job ended in state {state}")

                xmp_paths = []
                html_paths = []
                for result in results:
                    if not result.HasField("path"):
                        raise RuntimeError("Speos returned a non-local result")
                    result_source = Path(result.path)
                    if result_source.suffix.lower() == ".html":
                        destination = case_dir / "solver_report.html"
                        html_paths.append(destination)
                    elif result_source.suffix.lower() == ".xmp":
                        destination = case_dir / result_source.name
                        xmp_paths.append(destination)
                    else:
                        raise RuntimeError(f"unexpected Speos result type: {result_source.name}")
                    if result_source.resolve() != destination.resolve():
                        shutil.copyfile(result_source, destination)
                if len(xmp_paths) != 3 or len(html_paths) != 1:
                    raise RuntimeError(
                        f"case {case_id} expected three XMP and one HTML result, got "
                        f"{len(xmp_paths)} XMP and {len(html_paths)} HTML"
                    )
                xmp_by_stem = {path.stem: path for path in xmp_paths}
                expected_sensor_names = {*monitor_names, "CAMERA_PROXY_STOKES"}
                if set(xmp_by_stem) != expected_sensor_names:
                    raise RuntimeError(
                        f"case {case_id} XMP names differ from sensors: {sorted(xmp_by_stem)}"
                    )

                html_metrics = solver_report_metrics(html_paths[0])
                numerical_status, gates = numerical_gates(html_metrics, config["solver"])
                case_result["solver_report"] = html_metrics
                case_result["numerical_gates"] = gates
                case_result["numerical_quality_status"] = numerical_status
                if numerical_status != "passed":
                    raise RuntimeError(f"case {case_id} failed numerical quality gates")
                html_text = html_paths[0].read_text(encoding="utf-8")
                required_html_tokens = [
                    "TARGET_PROCEDURAL_NBK7",
                    "CAMERA_PROXY_STOKES",
                    *monitor_names,
                    *[f"{frame['source_id']}_POLARIZED" for frame in source_frames],
                    "context_black_absorber",
                    "SOP: Optical Polished",
                    "VOP: Optic",
                    plugin_path.stem,
                ]
                if any(token not in html_text for token in required_html_tokens):
                    raise RuntimeError("Speos HTML is missing a required active scene token")
                for angle in polarizer_angles:
                    parameter_name = parameter_paths[
                        config["polarizer_definitions"][str(angle)]["parameter_file_key"]
                    ].name
                    if parameter_name not in html_text:
                        raise RuntimeError(f"Speos HTML is missing polarizer parameters {parameter_name}")
                expected_scene = {
                    "source_count": 2,
                    "geometry_body_count": config["acceptance"]["expected_scene_body_count"],
                    "geometry_face_count": config["acceptance"]["expected_scene_face_count"],
                    "geometry_triangle_count": config["acceptance"]["expected_scene_triangle_count"],
                }
                if any(html_metrics[key] != value for key, value in expected_scene.items()):
                    raise RuntimeError(
                        f"Speos HTML scene counts differ from the committed scene: {expected_scene}"
                    )

                case_result["context_import"] = context_summary
                case_result["xmp_paths"] = {
                    "SOURCE_SPOT_0": repository_relative(
                        xmp_by_stem["MONITOR_SOURCE_SPOT_0"], "spot-0 monitor XMP"
                    ),
                    "SOURCE_SPOT_90": repository_relative(
                        xmp_by_stem["MONITOR_SOURCE_SPOT_90"], "spot-90 monitor XMP"
                    ),
                    "camera_proxy": repository_relative(
                        xmp_by_stem["CAMERA_PROXY_STOKES"], "camera proxy XMP"
                    ),
                }
                case_artifacts = [
                    artifact_metadata(path, f"{case_id}_{path.stem.lower()}_xmp")
                    for path in xmp_paths
                ]
                case_artifacts.append(artifact_metadata(html_paths[0], f"{case_id}_solver_html"))
                case_result["artifacts"] = case_artifacts
                case_result["execution_status"] = "solver_passed_pending_xmp_acceptance"
                all_xmp_paths.extend(xmp_paths)
                camera_xmp_paths.append(xmp_by_stem["CAMERA_PROXY_STOKES"])
            finally:
                case_result["duration_seconds"] = round(time.time() - started, 3)
                if project is not None:
                    try:
                        project.delete()
                    finally:
                        project = None
                report["case_results"].append(case_result)
            print(
                f"[{sequence:02d}/16] {case_id}: {case_result['execution_status']} / "
                f"{case_result['numerical_quality_status']}",
                flush=True,
            )

        speos.close()
        speos = None
        complete_stage("all_16_cpu_cases_completed")

        integrated_metrics_path = artifact_dir / output["integrated_xmp_metrics"]
        integrated_extraction = subprocess.run(
            [
                str(viewer_python),
                str(dependencies["xmp_extractor"]),
                *[str(path) for path in all_xmp_paths],
                "--output",
                str(integrated_metrics_path),
                "--viewer-directory",
                str(viewer_directory),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=600,
        )
        if integrated_extraction.returncode != 0:
            raise RuntimeError(
                "integrated XMP extraction failed: "
                + (integrated_extraction.stderr.strip() or integrated_extraction.stdout.strip())
            )
        integrated_metrics_payload = load_json(integrated_metrics_path)
        rewrite_extractor_paths(integrated_metrics_payload, "integrated XMP")
        integrated_metrics_payload["provenance"] = {
            "extractor": repository_relative(dependencies["xmp_extractor"], "XMP extractor"),
            "extractor_sha256": input_hashes["xmp_extractor"],
        }
        write_json(integrated_metrics_path, integrated_metrics_payload)

        pixel_summary_path = artifact_dir / output["camera_pixel_summary"]
        dofp_maps_path = artifact_dir / output["camera_dofp_maps"]
        pixel_extraction = subprocess.run(
            [
                str(viewer_python),
                str(dependencies["stokes_pixel_extractor"]),
                *[str(path) for path in camera_xmp_paths],
                "--summary-output",
                str(pixel_summary_path),
                "--maps-output",
                str(dofp_maps_path),
                "--viewer-directory",
                str(viewer_directory),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=600,
        )
        if pixel_extraction.returncode != 0:
            raise RuntimeError(
                "per-pixel Stokes extraction failed: "
                + (pixel_extraction.stderr.strip() or pixel_extraction.stdout.strip())
            )
        pixel_summary_payload = load_json(pixel_summary_path)
        rewrite_extractor_paths(pixel_summary_payload, "camera pixel XMP")
        pixel_summary_payload["provenance"] = {
            "extractor": repository_relative(
                dependencies["stokes_pixel_extractor"], "Stokes pixel extractor"
            ),
            "extractor_sha256": input_hashes["stokes_pixel_extractor"],
        }
        write_json(pixel_summary_path, pixel_summary_payload)
        with gzip.open(dofp_maps_path, "rt", encoding="utf-8") as stream:
            dofp_maps_payload = json.load(stream)
        rewrite_extractor_paths(dofp_maps_payload, "camera DoFP map XMP")
        dofp_maps_payload["provenance"] = pixel_summary_payload["provenance"]
        write_gzip_json(dofp_maps_path, dofp_maps_payload)
        complete_stage("integrated_and_pixel_stokes_extracted")

        integrated_by_path = {
            file_record["path"]: file_record for file_record in integrated_metrics_payload["files"]
        }
        pixel_by_path = {
            file_record["path"]: file_record for file_record in pixel_summary_payload["files"]
        }
        required_layers = config["acceptance"]["required_layer_names"]
        for case_result in report["case_results"]:
            monitor_metrics = {}
            for source_id in experiment["source_ids"]:
                xmp_path = case_result["xmp_paths"][source_id]
                xmp_record = integrated_by_path[xmp_path]
                layer_names = [layer["name"] for layer in xmp_record["layers"]]
                if (
                    not xmp_record["is_radiometric"]
                    or xmp_record["is_spectral"]
                    or not xmp_record["is_polarization_separated"]
                    or layer_names != required_layers
                ):
                    raise RuntimeError(f"{case_result['case_id']} {source_id} XMP metadata changed")
                if any(
                    abs(layer["integration_native_difference_w"])
                    > config["acceptance"]["maximum_xmp_integration_difference_w"]
                    for layer in xmp_record["layers"]
                ):
                    raise RuntimeError(f"{case_result['case_id']} {source_id} XMP integration mismatch")
                metrics = integrated_stokes(xmp_record)
                source_index = experiment["source_ids"].index(source_id)
                angle = case_result[f"spot_{source_index}_angle_deg"]
                expected_stokes = config["polarizer_definitions"][str(angle)][
                    "expected_monitor_normalized_stokes"
                ]
                if metrics["integrated_stokes_w"]["S0"] < config["acceptance"][
                    "minimum_monitor_s0_flux_w"
                ]:
                    raise RuntimeError(f"{case_result['case_id']} {source_id} monitor power is too low")
                if metrics["degree_of_linear_polarization"] < config["acceptance"][
                    "minimum_monitor_dolp"
                ]:
                    raise RuntimeError(f"{case_result['case_id']} {source_id} monitor DoLP is too low")
                errors = {
                    component: abs(metrics[{"S1": "q", "S2": "u", "S3": "v"}[component]] - value)
                    for component, value in expected_stokes.items()
                }
                metrics["expected_normalized_stokes"] = expected_stokes
                metrics["normalized_stokes_absolute_error"] = errors
                if max(errors.values()) > config["acceptance"][
                    "maximum_monitor_normalized_stokes_absolute_error"
                ]:
                    raise RuntimeError(
                        f"{case_result['case_id']} {source_id} monitor Stokes axis is outside tolerance"
                    )
                if abs(metrics["v"]) > config["acceptance"][
                    "maximum_monitor_normalized_abs_s3"
                ]:
                    raise RuntimeError(f"{case_result['case_id']} {source_id} monitor S3 is too large")
                monitor_metrics[source_id] = metrics

            camera_path = case_result["xmp_paths"]["camera_proxy"]
            camera_record = integrated_by_path[camera_path]
            layer_names = [layer["name"] for layer in camera_record["layers"]]
            if (
                not camera_record["is_radiometric"]
                or camera_record["is_spectral"]
                or not camera_record["is_polarization_separated"]
                or layer_names != required_layers
            ):
                raise RuntimeError(f"{case_result['case_id']} camera XMP metadata changed")
            if any(
                abs(layer["integration_native_difference_w"])
                > config["acceptance"]["maximum_xmp_integration_difference_w"]
                for layer in camera_record["layers"]
            ):
                raise RuntimeError(f"{case_result['case_id']} camera XMP integration mismatch")
            camera_metrics = integrated_stokes(camera_record)
            pixel_metrics = pixel_by_path[camera_path]
            if camera_metrics["integrated_stokes_w"]["S0"] < config["acceptance"][
                "minimum_camera_s0_flux_w"
            ]:
                raise RuntimeError(f"{case_result['case_id']} camera proxy power is too low")
            if pixel_metrics["positive_s0_sample_count"] < config["acceptance"][
                "minimum_camera_positive_s0_sample_count"
            ]:
                raise RuntimeError(f"{case_result['case_id']} camera proxy has no positive samples")
            if camera_metrics["degree_of_polarization"] > config["acceptance"][
                "maximum_camera_integrated_dop"
            ]:
                raise RuntimeError(f"{case_result['case_id']} camera integrated DoP is nonphysical")
            pixel_count = math.prod(pixel_metrics["pixel_dimensions"])
            physicality_fraction = pixel_metrics["physicality_violation_sample_count"] / pixel_count
            if physicality_fraction > config["acceptance"][
                "maximum_camera_pixel_physicality_violation_fraction"
            ]:
                raise RuntimeError(
                    f"{case_result['case_id']} camera pixel physicality violations exceed tolerance"
                )
            camera_metrics.update(
                {
                    "positive_s0_sample_count": pixel_metrics["positive_s0_sample_count"],
                    "negative_s0_sample_count": pixel_metrics["negative_s0_sample_count"],
                    "physicality_violation_sample_count": pixel_metrics[
                        "physicality_violation_sample_count"
                    ],
                    "physicality_violation_fraction": physicality_fraction,
                    "ideal_analyzer_integrated_flux_w": pixel_metrics[
                        "ideal_analyzer_integrated_flux_w"
                    ],
                    "negative_analyzer_sample_counts": pixel_metrics[
                        "negative_analyzer_sample_counts"
                    ],
                }
            )
            total_monitor_s0 = math.fsum(
                metrics["integrated_stokes_w"]["S0"] for metrics in monitor_metrics.values()
            )
            case_result["monitor_metrics"] = monitor_metrics
            case_result["camera_metrics"] = camera_metrics
            case_result["total_post_polarizer_monitor_s0_w"] = total_monitor_s0
            case_result["camera_s0_per_post_polarizer_monitor_w"] = (
                camera_metrics["integrated_stokes_w"]["S0"] / total_monitor_s0
            )

        total_monitor_values = [
            case["total_post_polarizer_monitor_s0_w"] for case in report["case_results"]
        ]
        total_power_span = relative_span(total_monitor_values)
        source_angle_spans = {}
        source_cross_talk_spans = {}
        for source_index, source_id in enumerate(experiment["source_ids"]):
            means_by_angle = {}
            for angle in [0, 45, 90, 135]:
                values = [
                    case["monitor_metrics"][source_id]["integrated_stokes_w"]["S0"]
                    for case in report["case_results"]
                    if case[f"spot_{source_index}_angle_deg"] == angle
                ]
                means_by_angle[str(angle)] = math.fsum(values) / len(values)
                source_cross_talk_spans[f"{source_id}_A{angle:03d}"] = relative_span(values)
            source_angle_spans[source_id] = {
                "mean_s0_w_by_angle": means_by_angle,
                "relative_span": relative_span(list(means_by_angle.values())),
            }
        maximum_source_angle_span = max(
            item["relative_span"] for item in source_angle_spans.values()
        )
        maximum_cross_talk_span = max(source_cross_talk_spans.values())
        if total_power_span > config["acceptance"][
            "maximum_total_post_polarizer_power_relative_span"
        ]:
            raise RuntimeError("total post-polarizer monitor power is not angle-invariant")
        if maximum_source_angle_span > config["acceptance"][
            "maximum_single_source_angle_power_relative_span"
        ]:
            raise RuntimeError("single-source post-polarizer power is not angle-invariant")
        if maximum_cross_talk_span > config["acceptance"][
            "maximum_single_source_cross_talk_power_relative_span"
        ]:
            raise RuntimeError("source monitor power changes when only the other source angle changes")

        pairwise_distances = []
        for first, second in itertools.combinations(report["case_results"], 2):
            first_camera, second_camera = first["camera_metrics"], second["camera_metrics"]
            distance = math.hypot(
                first_camera["q"] - second_camera["q"],
                first_camera["u"] - second_camera["u"],
            )
            pairwise_distances.append(
                {
                    "first_case_id": first["case_id"],
                    "second_case_id": second["case_id"],
                    "linear_stokes_distance": distance,
                }
            )
        maximum_pairwise_distance = max(
            item["linear_stokes_distance"] for item in pairwise_distances
        )
        if maximum_pairwise_distance < config["acceptance"][
            "minimum_camera_pairwise_linear_stokes_distance"
        ]:
            raise RuntimeError("camera proxy did not show a distinguishable linear-Stokes response")
        camera_s0_values = [
            case["camera_metrics"]["integrated_stokes_w"]["S0"]
            for case in report["case_results"]
        ]
        camera_modulation_depth = (max(camera_s0_values) - min(camera_s0_values)) / (
            max(camera_s0_values) + min(camera_s0_values)
        )
        report["acceptance_results"] = {
            "case_matrix_completeness": "passed_16_of_16",
            "total_post_polarizer_power_relative_span": total_power_span,
            "single_source_angle_power": source_angle_spans,
            "maximum_single_source_angle_power_relative_span": maximum_source_angle_span,
            "single_source_cross_talk_power_relative_spans": source_cross_talk_spans,
            "maximum_single_source_cross_talk_power_relative_span": maximum_cross_talk_span,
            "maximum_camera_pairwise_linear_stokes_distance": maximum_pairwise_distance,
            "camera_s0_modulation_depth": camera_modulation_depth,
            "polarization_sensitivity_gate": "passed",
        }
        report["camera_pairwise_linear_stokes_distances"] = pairwise_distances
        for case_result in report["case_results"]:
            case_result["execution_status"] = "passed"

        csv_path = artifact_dir / output["case_results_csv"]
        write_case_csv(csv_path, report["case_results"])
        case_index = []
        for case_result in report["case_results"]:
            case_audit_path = cases_dir / case_result["case_id"] / "audit.json"
            write_json(case_audit_path, case_result)
            case_index.append(
                {
                    "case_id": case_result["case_id"],
                    "spot_0_angle_deg": case_result["spot_0_angle_deg"],
                    "spot_1_angle_deg": case_result["spot_1_angle_deg"],
                    "execution_status": case_result["execution_status"],
                    "numerical_quality_status": case_result["numerical_quality_status"],
                    "audit_path": repository_relative(case_audit_path, "case audit"),
                    "audit_sha256": sha256(case_audit_path),
                }
            )

        aggregate_artifacts = [
            artifact_metadata(context_material_path, "context_black_material"),
            artifact_metadata(csv_path, "case_results_csv"),
            artifact_metadata(integrated_metrics_path, "integrated_stokes_metrics"),
            artifact_metadata(pixel_summary_path, "camera_pixel_metrics"),
            artifact_metadata(dofp_maps_path, "camera_dofp_maps"),
        ]
        manifest_path = artifact_dir / output["manifest"]
        manifest = {
            "result_id": config.get(
                "result_id", "polycamera-v7-tt03-dual-spot-polarization-v1"
            ),
            "schema_version": 1,
            "date": config["date"],
            "execution_status": "passed",
            "evidence_class": "qualitative_normalized_polarization_sensitivity",
            "claim_boundary": config["claim_boundary"],
            "config_path": repository_relative(config_path, "config"),
            "input_sha256": input_hashes,
            "case_count": len(case_index),
            "case_index": case_index,
            "acceptance_results": report["acceptance_results"],
            "artifacts": aggregate_artifacts,
        }
        write_json(manifest_path, manifest)
        report["artifacts"] = [
            *aggregate_artifacts,
            artifact_metadata(manifest_path, "aggregate_manifest"),
        ]
        report["manifest_path"] = repository_relative(manifest_path, "aggregate manifest")
        report["execution_status"] = "passed"
        report["solver_license_checkout"] = "demonstrated_by_16_completed_cpu_computes"
        report["xmp_reader_license_checkout"] = "demonstrated_by_integrated_and_pixel_stokes_extraction"
        complete_stage("acceptance_passed")
    except Exception as exc:  # pragma: no cover - depends on licensed workstation
        report["execution_status"] = "failed"
        report["failure_type"] = type(exc).__name__
        report["failure"] = str(exc)
    finally:
        if project is not None:
            try:
                project.delete()
            except Exception:
                pass
        if speos is not None:
            try:
                speos.close()
            except Exception:
                pass
        write_json(audit_path, report)

    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0 if report["execution_status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
