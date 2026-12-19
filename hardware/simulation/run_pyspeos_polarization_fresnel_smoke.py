#!/usr/bin/env python3
"""Validate 45-degree Fresnel reflectance and DoLP in Speos."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "polarization_fresnel_smoke_config_v1.json"
XMP_EXTRACTOR = Path(__file__).parent / "extract_speos_xmp.py"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".py", ".svg", ".txt"}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")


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


def artifact_metadata(path: Path, role: str) -> dict[str, Any]:
    return {
        "role": role,
        "path": repository_relative(path, role),
        "file_size": path.stat().st_size,
        "sha256": sha256(path),
    }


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


def add_box(root: Any, name: str, minimum: list[float], maximum: list[float]) -> Any:
    x0, y0, z0 = minimum
    x1, y1, z1 = maximum
    body = root.create_body(name=name)
    faces = [
        ("BOTTOM", [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], (0, 0, -1)),
        ("TOP", [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0, 0, 1)),
        ("LEFT", [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], (-1, 0, 0)),
        ("RIGHT", [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], (1, 0, 0)),
        ("FRONT", [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0, -1, 0)),
        ("BACK", [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)], (0, 1, 0)),
    ]
    for suffix, vertices, normal in faces:
        add_rectangle(body, f"{name}_{suffix}", vertices, normal)
    return body


def vector_add(a: list[float], b: list[float], scale: float) -> tuple[float, float, float]:
    return tuple(a[index] + scale * b[index] for index in range(3))


def build_rays(config: dict[str, Any]) -> list[Any]:
    from ansys.speos.core.input_files.ray_file import Ray

    source = config["source"]
    count_x, count_y = source["ray_grid"]
    size_x, size_y = source["emitting_size_mm"]
    rays = []
    for y_index in range(count_y):
        offset_y = ((y_index + 0.5) / count_y - 0.5) * size_y
        for x_index in range(count_x):
            offset_x = ((x_index + 0.5) / count_x - 0.5) * size_x
            position = vector_add(source["center_mm"], source["transverse_x"], offset_x)
            position = vector_add(list(position), source["transverse_y"], offset_y)
            rays.append(
                Ray(
                    position=position,
                    direction=tuple(source["direction"]),
                    wavelength=config["interface"]["wavelength_nm"],
                    energy=1.0,
                )
            )
    return rays


def configure_sensor(project: Any, config: dict[str, Any]) -> Any:
    from ansys.speos.core.sensor import SensorIrradiance

    sensor_config = config["sensor"]
    sensor = project.create_sensor(name="SENSOR_FRESNEL_REFLECTION", feature_type=SensorIrradiance)
    sensor.set_type_radiometric()
    sensor.set_illuminance_type_planar()
    sensor.axis_system = [
        *sensor_config["center_mm"],
        *sensor_config["axis_x"],
        *sensor_config["axis_y"],
        *sensor_config["axis_z"],
    ]
    sensor.integration_direction = sensor_config["integration_direction"]
    sensor.dimensions.x_start = -sensor_config["size_mm"][0] / 2.0
    sensor.dimensions.x_end = sensor_config["size_mm"][0] / 2.0
    sensor.dimensions.x_sampling = sensor_config["samples"][0]
    sensor.dimensions.y_start = -sensor_config["size_mm"][1] / 2.0
    sensor.dimensions.y_end = sensor_config["size_mm"][1] / 2.0
    sensor.dimensions.y_sampling = sensor_config["samples"][1]
    sensor.set_layer_type_polarization()
    sensor.commit()
    return sensor


def fresnel_theory(config: dict[str, Any]) -> dict[str, float]:
    interface = config["interface"]
    n1 = interface["incident_index"]
    n2 = interface["transmitted_index"]
    theta_i = math.radians(interface["incidence_angle_deg"])
    sin_theta_t = n1 * math.sin(theta_i) / n2
    theta_t = math.asin(sin_theta_t)
    cos_i = math.cos(theta_i)
    cos_t = math.cos(theta_t)
    r_s = (n1 * cos_i - n2 * cos_t) / (n1 * cos_i + n2 * cos_t)
    r_p = (n2 * cos_i - n1 * cos_t) / (n2 * cos_i + n1 * cos_t)
    reflectance_s = r_s**2
    reflectance_p = r_p**2
    reflectance_unpolarized = 0.5 * (reflectance_s + reflectance_p)
    dolp = abs(reflectance_s - reflectance_p) / (reflectance_s + reflectance_p)
    return {
        "transmission_angle_deg": math.degrees(theta_t),
        "reflectance_s": reflectance_s,
        "reflectance_p": reflectance_p,
        "reflectance_unpolarized": reflectance_unpolarized,
        "reflected_dolp": dolp,
    }


def solver_report_metrics(path: Path) -> dict[str, int]:
    content = path.read_text(encoding="utf-8")

    def integer_value(label: str) -> int:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", content, flags=re.IGNORECASE
        )
        if match is None:
            raise RuntimeError(f"Speos HTML report is missing metric: {label}")
        return int(match.group(1).replace(",", ""))

    return {
        "emitted_rays": integer_value("Number of emitted rays"),
        "stopped_by_max_impacts": integer_value("Stopped by max impacts"),
        "total_errors": integer_value("Total number of errors"),
    }


def validate_config(config: dict[str, Any]) -> None:
    if config["interface"]["incidence_angle_deg"] != 45.0:
        raise ValueError("the Fresnel smoke is fixed at 45 degree incidence")
    if config["interface"]["incident_index"] != 1.0:
        raise ValueError("the incident medium must remain ideal air")
    if config["interface"]["transmitted_index"] != 1.5:
        raise ValueError("the reference dielectric index must remain 1.5")
    if config["acceptance"]["required_layer_names"] != ["S0", "S1", "S2", "S3"]:
        raise ValueError("the Fresnel smoke requires S0/S1/S2/S3 layers")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    validate_config(config)
    outputs = config["outputs"]
    audit_path = (REPO_ROOT / outputs["audit"]).resolve()
    artifact_dir = (REPO_ROOT / outputs["artifact_directory"]).resolve()
    ray_artifact_path = artifact_dir / outputs["ray_file_name"]
    xmp_metrics_path = artifact_dir / outputs["xmp_metrics_file_name"]
    viewer_python = Path(config["installed_assets"]["viewer_python"]).resolve()
    viewer_directory = Path(config["installed_assets"]["viewer_directory"]).resolve()

    try:
        config_record = repository_relative(config_path, "config")
        repository_relative(audit_path, "audit")
        repository_relative(artifact_dir, "artifact directory")
    except ValueError as exc:
        parser.error(str(exc))
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"polarization_fresnel_smoke_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated polarization Fresnel child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "polarization_fresnel_smoke_results_"
    ):
        parser.error("audit must be a polarization Fresnel results JSON")
    for path in [viewer_python, viewer_directory, XMP_EXTRACTOR]:
        if not path.exists():
            parser.error(f"required dependency does not exist: {path}")

    report: dict[str, Any] = {
        "audit_id": "polycamera-polarization-fresnel-smoke-v1",
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": config_record,
        "input_sha256": {
            "config": sha256(config_path),
            "script": sha256(Path(__file__).resolve()),
            "xmp_extractor": sha256(XMP_EXTRACTOR),
        },
        "hash_convention": "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions",
        "inputs": {
            "interface": config["interface"],
            "source": config["source"],
            "sensor": config["sensor"],
            "solver": config["solver"],
            "acceptance": config["acceptance"],
        },
        "theory": fresnel_theory(config),
        "execution_status": "not_run",
        "last_completed_stage": "inputs_validated",
        "artifacts": [],
    }

    def complete_stage(stage: str) -> None:
        report["last_completed_stage"] = stage
        print(f"Completed stage: {stage}", flush=True)

    speos = None
    try:
        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.ray_file import RayFile
        from ansys.speos.core.source import SourceRayFile

        report["software"] = {
            "ansys_release": config["ansys_release"],
            "ansys_speos_core_version": core.__version__,
            "solver_python": platform.python_version(),
            "xmp_reader_python": str(viewer_python),
        }
        artifact_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="polycamera_fresnel_smoke_") as temp_name:
            temp_dir = Path(temp_name)
            ray_path = RayFile(
                rays=build_rays(config), radiant_flux=config["source"]["radiant_flux_w"]
            ).save(temp_dir / outputs["ray_file_name"])
            shutil.copyfile(ray_path, ray_artifact_path)
            report["artifacts"].append(artifact_metadata(ray_artifact_path, "source_ray_file"))
            complete_stage("source_ray_file_written")

            speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
            project = Project(speos=speos)
            root = project.create_root_part(
                description="Air-to-n1.5 Fresnel polarization smoke",
                metadata={"evidence_class": "polarization_unit_smoke"},
            )
            slab = add_box(
                root,
                "ABSORBING_DIELECTRIC_SLAB",
                config["interface"]["slab_minimum_mm"],
                config["interface"]["slab_maximum_mm"],
            )
            root.commit()

            slab_property = project.create_optical_property(name="OP_ABSORBING_N1P5_SLAB")
            slab_property.set_surface_opticalpolished()
            slab_volume = slab_property.set_volume_optic()
            slab_volume.index = config["interface"]["transmitted_index"]
            slab_volume.absorption = config["interface"]["slab_absorption_per_mm"]
            slab_property.geometries = [slab]
            slab_property.commit()

            source = project.create_source(name="SOURCE_FRESNEL", feature_type=SourceRayFile)
            source.ray_file_uri = ray_path
            source.flux.set_radiant()
            source.flux.value = config["source"]["radiant_flux_w"]
            source.commit()
            sensor = configure_sensor(project, config)
            simulation = project.create_simulation(name="FRESNEL_45_DEGREE")
            simulation.source_paths = [source]
            simulation.sensor_paths = [sensor]
            simulation.stop_condition_rays_number = config["solver"]["stop_condition_rays"]
            simulation.max_impact = config["solver"]["max_impacts"]
            simulation.commit()
            results = simulation.compute_CPU(threads_number=config["solver"]["threads"])
            if not results:
                raise RuntimeError("Fresnel smoke completed without result artifacts")
            complete_stage("cpu_compute_returned")

            xmp_paths = []
            html_paths = []
            for result in results:
                if not result.HasField("path"):
                    raise RuntimeError("Fresnel smoke returned a non-local result")
                source_result_path = Path(result.path)
                artifact_path = artifact_dir / source_result_path.name
                if source_result_path.resolve() != artifact_path.resolve():
                    shutil.copyfile(source_result_path, artifact_path)
                report["artifacts"].append(
                    artifact_metadata(
                        artifact_path, f"solver_{artifact_path.suffix.lower().lstrip('.')}"
                    )
                )
                if artifact_path.suffix.lower() == ".xmp":
                    xmp_paths.append(artifact_path)
                elif artifact_path.suffix.lower() == ".html":
                    html_paths.append(artifact_path)
            if len(xmp_paths) != 1 or len(html_paths) != 1:
                raise RuntimeError("Fresnel smoke expected exactly one XMP and one HTML result")

            report["solver_report"] = solver_report_metrics(html_paths[0])
            if report["solver_report"]["emitted_rays"] != config["solver"][
                "stop_condition_rays"
            ]:
                raise RuntimeError("Fresnel emitted-ray count changed")
            if report["solver_report"]["total_errors"] > config["acceptance"][
                "maximum_solver_errors"
            ]:
                raise RuntimeError("Fresnel solver report contains propagation errors")

            speos.close()
            speos = None
            raw_metrics_path = temp_dir / "raw_xmp_metrics.json"
            extraction = subprocess.run(
                [
                    str(viewer_python),
                    str(XMP_EXTRACTOR),
                    str(xmp_paths[0]),
                    "--output",
                    str(raw_metrics_path),
                    "--viewer-directory",
                    str(viewer_directory),
                ],
                capture_output=True,
                check=False,
                text=True,
                timeout=120,
            )
            if extraction.returncode != 0:
                raise RuntimeError(
                    "XMP extraction failed: "
                    + (extraction.stderr.strip() or extraction.stdout.strip())
                )
            xmp_metrics = load_json(raw_metrics_path)
            xmp_record = xmp_metrics["files"][0]
            xmp_record["path"] = repository_relative(Path(xmp_record["path"]), "Fresnel XMP")
            xmp_metrics["provenance"] = {
                "extractor": repository_relative(XMP_EXTRACTOR, "XMP extractor"),
                "extractor_sha256": report["input_sha256"]["xmp_extractor"],
            }
            write_json(xmp_metrics_path, xmp_metrics)
            report["artifacts"].append(
                artifact_metadata(xmp_metrics_path, "integrated_stokes_metrics")
            )
            complete_stage("xmp_stokes_layers_extracted")

        layer_names = [layer["name"] for layer in xmp_record["layers"]]
        if not xmp_record["is_polarization_separated"] or layer_names != config[
            "acceptance"
        ]["required_layer_names"]:
            raise RuntimeError("Fresnel XMP did not produce S0/S1/S2/S3 layers")
        for layer in xmp_record["layers"]:
            if abs(layer["integration_native_difference_w"]) > config["acceptance"][
                "maximum_xmp_integration_difference_w"
            ]:
                raise RuntimeError("Fresnel XMP integration disagrees with native flux")

        stokes = {layer["name"]: layer["integrated_flux_w"] for layer in xmp_record["layers"]}
        s0 = stokes["S0"]
        dolp = math.hypot(stokes["S1"], stokes["S2"]) / s0
        reflectance = s0 / config["source"]["radiant_flux_w"]
        normalized_s2 = stokes["S2"] / s0
        normalized_s3 = stokes["S3"] / s0
        report["measured"] = {
            "integrated_stokes_w": stokes,
            "reflectance": reflectance,
            "degree_of_linear_polarization": dolp,
            "normalized_s2": normalized_s2,
            "normalized_s3": normalized_s3,
        }
        reflectance_error = abs(reflectance - report["theory"]["reflectance_unpolarized"])
        dolp_error = abs(dolp - report["theory"]["reflected_dolp"])
        report["acceptance_results"] = {
            "reflectance_absolute_error": reflectance_error,
            "dolp_absolute_error": dolp_error,
            "normalized_abs_s2": abs(normalized_s2),
            "normalized_abs_s3": abs(normalized_s3),
        }
        if reflectance_error > config["acceptance"]["maximum_reflectance_absolute_error"]:
            raise RuntimeError("measured Fresnel reflectance is outside tolerance")
        if dolp_error > config["acceptance"]["maximum_dolp_absolute_error"]:
            raise RuntimeError("measured Fresnel DoLP is outside tolerance")
        if abs(normalized_s2) > config["acceptance"]["maximum_normalized_abs_s2"]:
            raise RuntimeError("Fresnel reflection has unexpected S2")
        if abs(normalized_s3) > config["acceptance"]["maximum_normalized_abs_s3"]:
            raise RuntimeError("Fresnel reflection has unexpected S3")
        report["acceptance_results"]["fresnel_gate"] = "passed"
        report["execution_status"] = "passed"
        report["solver_license_checkout"] = "demonstrated_by_completed_cpu_compute"
        report["xmp_reader_license_checkout"] = "demonstrated_by_stokes_layer_extraction"
        complete_stage("acceptance_passed")
    except Exception as exc:  # pragma: no cover - depends on licensed workstation
        report["execution_status"] = "failed"
        report["failure_type"] = type(exc).__name__
        report["failure"] = str(exc)
    finally:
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
