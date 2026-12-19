#!/usr/bin/env python3
"""Run a four-case ideal-polarizer Malus-law smoke test in Speos."""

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
DEFAULT_CONFIG = SPEOS_ROOT / "polarization_malus_smoke_config_v1.json"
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


def add_plane(root: Any, name: str, z_mm: float, size_mm: list[float]) -> Any:
    half_x = size_mm[0] / 2.0
    half_y = size_mm[1] / 2.0
    body = root.create_body(name=name)
    face = body.create_face(name=f"{name}_FACE")
    face.vertices = [
        -half_x,
        -half_y,
        z_mm,
        half_x,
        -half_y,
        z_mm,
        half_x,
        half_y,
        z_mm,
        -half_x,
        half_y,
        z_mm,
    ]
    face.facets = [0, 1, 2, 0, 2, 3]
    face.normals = [0.0, 0.0, 1.0] * 4
    return face


def build_rays(source_config: dict[str, Any]) -> list[Any]:
    from ansys.speos.core.input_files.ray_file import Ray

    count_x, count_y = source_config["ray_grid"]
    width_mm, height_mm = source_config["emitting_size_mm"]
    z_mm = source_config["origin_z_mm"]
    direction = tuple(source_config["direction"])
    wavelength_nm = source_config["wavelength_nm"]
    rays = []
    for y_index in range(count_y):
        y_mm = ((y_index + 0.5) / count_y - 0.5) * height_mm
        for x_index in range(count_x):
            x_mm = ((x_index + 0.5) / count_x - 0.5) * width_mm
            rays.append(
                Ray(
                    position=(x_mm, y_mm, z_mm),
                    direction=direction,
                    wavelength=wavelength_nm,
                    energy=1.0,
                )
            )
    return rays


def configure_polarizer(
    project: Any,
    face: Any,
    name: str,
    z_mm: float,
    size_mm: list[float],
    plugin_path: Path,
    parameter_path: Path,
    horizontal_axis_sign: float,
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
        0.0,
        0.0,
        z_mm,
        0.0,
        0.0,
        1.0,
        0.0,
        1.0,
        0.0,
        horizontal_axis_sign,
        0.0,
        0.0,
    ]
    mapping.u_length = size_mm[0]
    mapping.v_length = size_mm[1]
    mapping.rotation = mapping_rotation_deg
    optical_property.commit()
    return optical_property


def configure_sensor(project: Any, name: str, geometry: dict[str, Any]) -> Any:
    from ansys.speos.core.sensor import SensorIrradiance

    z_mm = geometry["sensor_center_z_mm"]
    size_mm = geometry["sensor_size_mm"]
    samples = geometry["sensor_samples"]
    sensor = project.create_sensor(name=name, feature_type=SensorIrradiance)
    sensor.set_type_radiometric()
    sensor.set_illuminance_type_planar()
    sensor.axis_system = [
        0.0,
        0.0,
        z_mm,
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
    sensor.integration_direction = geometry["sensor_integration_direction"]
    sensor.dimensions.x_start = -size_mm[0] / 2.0
    sensor.dimensions.x_end = size_mm[0] / 2.0
    sensor.dimensions.x_sampling = samples[0]
    sensor.dimensions.y_start = -size_mm[1] / 2.0
    sensor.dimensions.y_end = size_mm[1] / 2.0
    sensor.dimensions.y_sampling = samples[1]
    sensor.set_layer_type_polarization()
    sensor.commit()
    return sensor


def solver_report_metrics(path: Path) -> dict[str, int]:
    content = path.read_text(encoding="utf-8")

    def integer_value(label: str) -> int:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)",
            content,
            flags=re.IGNORECASE,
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
    source = config["source"]
    geometry = config["geometry"]
    if source["wavelength_nm"] != 500.0:
        raise ValueError("the installed example polarizers are validated here only at 500 nm")
    if source["direction"] != [0.0, 0.0, 1.0]:
        raise ValueError("the smoke source must use normal-incidence +Z rays")
    if geometry["polarizer_face_normal"] != [0.0, 0.0, 1.0]:
        raise ValueError("the smoke polarizer faces must use +Z normals")
    if geometry["sensor_integration_direction"] != [0.0, 0.0, -1.0]:
        raise ValueError("the smoke sensor must integrate the incoming -Z direction")
    planes = geometry["polarizer_plane_z_mm"]
    if len(planes) != 2 or not (
        source["origin_z_mm"] < planes[0] < planes[1] < geometry["sensor_center_z_mm"]
    ):
        raise ValueError("source, two polarizer planes and sensor must be ordered along +Z")
    if any(
        source["emitting_size_mm"][axis] > geometry["polarizer_size_mm"][axis]
        or source["emitting_size_mm"][axis] > geometry["sensor_size_mm"][axis]
        for axis in range(2)
    ):
        raise ValueError("the collimated ray bundle must fit within every plane")

    expected_cases = {
        "single_x": (["linear_x_polarizer"], 1.0),
        "x_x": (["linear_x_polarizer", "linear_x_polarizer"], 1.0),
        "x_45": (["linear_x_polarizer", "linear_45_degree_polarizer"], 0.5),
        "x_135": (["linear_x_polarizer", "linear_135_degree_polarizer"], 0.5),
        "x_y": (["linear_x_polarizer", "linear_y_polarizer"], 0.0),
    }
    actual_cases = {
        case["case_id"]: (case["polarizers"], case["expected_normalized_s0"])
        for case in config["cases"]
    }
    if actual_cases != expected_cases:
        raise ValueError(
            "the Malus smoke matrix must remain single_x/x_x/x_45/x_135/x_y"
        )
    definitions = config["polarizer_definitions"]
    expected_definitions = {
        "linear_x_polarizer": ("linear_x_polarizer", 1.0, 0.0, 0.0),
        "linear_45_degree_polarizer": (
            "linear_45_degree_polarizer",
            1.0,
            0.0,
            45.0,
        ),
        "linear_y_polarizer": ("linear_y_polarizer", 1.0, 0.0, 90.0),
        "linear_135_degree_polarizer": (
            "linear_45_degree_polarizer",
            1.0,
            90.0,
            135.0,
        ),
    }
    actual_definitions = {
        name: (
            definition["parameter_file_key"],
            definition["horizontal_axis_sign"],
            definition["mapping_rotation_deg"],
            definition["axis_angle_deg"],
        )
        for name, definition in definitions.items()
    }
    if actual_definitions != expected_definitions:
        raise ValueError("the calibrated 0/45/90/135 polarizer definitions changed")
    if config["acceptance"]["required_layer_names"] != ["S0", "S1", "S2", "S3"]:
        raise ValueError("the polarization smoke requires the S0/S1/S2/S3 XMP layers")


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
    xmp_metrics_path = artifact_dir / outputs["xmp_metrics_file_name"]
    ray_artifact_path = artifact_dir / outputs["ray_file_name"]

    try:
        config_record = repository_relative(config_path, "config")
        repository_relative(audit_path, "audit")
        repository_relative(artifact_dir, "artifact directory")
        repository_relative(XMP_EXTRACTOR, "XMP extractor")
    except ValueError as exc:
        parser.error(str(exc))
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"polarization_malus_smoke_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated polarization Malus child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "polarization_malus_smoke_results_"
    ):
        parser.error("audit must be a polarization Malus results JSON in speos")
    if audit_path.suffix.lower() != ".json":
        parser.error("audit output must use the .json suffix")
    if xmp_metrics_path.suffix.lower() != ".json" or ray_artifact_path.suffix.lower() != ".ray":
        parser.error("configured artifact suffixes are invalid")

    installed = config["installed_assets"]
    plugin_path = Path(installed["plugin_sop"]).resolve()
    parameter_paths = {
        name: Path(path).resolve() for name, path in installed["parameter_files"].items()
    }
    polarizer_definitions = config["polarizer_definitions"]
    viewer_python = Path(installed["viewer_python"]).resolve()
    viewer_directory = Path(installed["viewer_directory"]).resolve()
    required_installed_paths = {
        "plugin_sop": plugin_path,
        "viewer_python": viewer_python,
        "viewer_directory": viewer_directory,
        **{f"parameters_{name}": path for name, path in parameter_paths.items()},
    }
    missing_paths = [
        f"{name}: {path}" for name, path in required_installed_paths.items() if not path.exists()
    ]
    if missing_paths:
        parser.error("missing installed Speos assets: " + ", ".join(missing_paths))

    input_hashes = {
        "config": sha256(config_path),
        "script": sha256(Path(__file__).resolve()),
        "xmp_extractor": sha256(XMP_EXTRACTOR),
        "plugin_sop": sha256(plugin_path),
        **{f"parameters_{name}": sha256(path) for name, path in parameter_paths.items()},
    }
    report: dict[str, Any] = {
        "audit_id": "polycamera-polarization-malus-smoke-v1",
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": config_record,
        "input_sha256": input_hashes,
        "hash_convention": "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions",
        "execution_status": "not_run",
        "last_completed_stage": "inputs_validated",
        "inputs": {
            "source": config["source"],
            "geometry": config["geometry"],
            "polarizer_definitions": config["polarizer_definitions"],
            "cases": config["cases"],
            "solver": config["solver"],
            "acceptance": config["acceptance"],
        },
        "case_results": [],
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

        with tempfile.TemporaryDirectory(prefix="polycamera_malus_smoke_") as temp_name:
            temp_dir = Path(temp_name)
            ray_path = RayFile(
                rays=build_rays(config["source"]),
                radiant_flux=config["source"]["radiant_flux_w"],
            ).save(temp_dir / outputs["ray_file_name"])
            shutil.copyfile(ray_path, ray_artifact_path)
            report["artifacts"].append(artifact_metadata(ray_artifact_path, "source_ray_file"))
            complete_stage("source_ray_file_written")

            speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
            complete_stage("rpc_launched")
            xmp_artifacts: dict[str, Path] = {}

            for case in config["cases"]:
                case_id = case["case_id"]
                project = Project(speos=speos)
                root = project.create_root_part(
                    description=f"Ideal-polarizer Malus smoke case {case_id}",
                    metadata={"evidence_class": "polarization_unit_smoke"},
                )
                polarizer_faces = [
                    add_plane(
                        root,
                        f"POLARIZER_{index + 1}_{case_id.upper()}",
                        config["geometry"]["polarizer_plane_z_mm"][index],
                        config["geometry"]["polarizer_size_mm"],
                    )
                    for index in range(len(case["polarizers"]))
                ]
                root.commit()

                polarizer_properties = []
                for index, polarizer_name in enumerate(case["polarizers"]):
                    polarizer_definition = polarizer_definitions[polarizer_name]
                    polarizer_properties.append(
                        configure_polarizer(
                            project=project,
                            face=polarizer_faces[index],
                            name=f"OP_{case_id.upper()}_{index + 1}_{polarizer_name.upper()}",
                            z_mm=config["geometry"]["polarizer_plane_z_mm"][index],
                            size_mm=config["geometry"]["polarizer_size_mm"],
                            plugin_path=plugin_path,
                            parameter_path=parameter_paths[
                                polarizer_definition["parameter_file_key"]
                            ],
                            horizontal_axis_sign=polarizer_definition[
                                "horizontal_axis_sign"
                            ],
                            mapping_rotation_deg=polarizer_definition[
                                "mapping_rotation_deg"
                            ],
                        )
                    )

                source = project.create_source(
                    name=f"SOURCE_{case_id.upper()}", feature_type=SourceRayFile
                )
                source.ray_file_uri = ray_path
                source.flux.set_radiant()
                source.flux.value = config["source"]["radiant_flux_w"]
                source.commit()

                sensor = configure_sensor(project, f"SENSOR_{case_id.upper()}", config["geometry"])
                simulation = project.create_simulation(name=f"MALUS_{case_id.upper()}")
                simulation.source_paths = [source]
                simulation.sensor_paths = [sensor]
                simulation.stop_condition_rays_number = config["solver"]["stop_condition_rays"]
                simulation.max_impact = config["solver"]["max_impacts"]
                simulation.commit()
                results = simulation.compute_CPU(threads_number=config["solver"]["threads"])
                if not results:
                    raise RuntimeError(f"case {case_id} completed without result artifacts")

                case_artifacts = []
                case_xmp_paths = []
                case_html_paths = []
                for result in results:
                    if not result.HasField("path"):
                        raise RuntimeError(f"case {case_id} returned a non-local result")
                    source_result_path = Path(result.path)
                    artifact_path = artifact_dir / source_result_path.name
                    if source_result_path.resolve() != artifact_path.resolve():
                        shutil.copyfile(source_result_path, artifact_path)
                    role = f"{case_id}_{artifact_path.suffix.lower().lstrip('.')}"
                    metadata = artifact_metadata(artifact_path, role)
                    case_artifacts.append(metadata)
                    report["artifacts"].append(metadata)
                    if artifact_path.suffix.lower() == ".xmp":
                        case_xmp_paths.append(artifact_path)
                    elif artifact_path.suffix.lower() == ".html":
                        case_html_paths.append(artifact_path)

                if len(case_xmp_paths) != 1 or len(case_html_paths) != 1:
                    raise RuntimeError(
                        f"case {case_id} expected one XMP and one HTML result, got "
                        f"{len(case_xmp_paths)} XMP and {len(case_html_paths)} HTML"
                    )
                html_metrics = solver_report_metrics(case_html_paths[0])
                if html_metrics["emitted_rays"] != config["solver"]["stop_condition_rays"]:
                    raise RuntimeError(f"case {case_id} emitted-ray count changed")
                if html_metrics["total_errors"] > config["acceptance"]["maximum_solver_errors"]:
                    raise RuntimeError(f"case {case_id} contains propagation errors")

                xmp_artifacts[case_id] = case_xmp_paths[0]
                report["case_results"].append(
                    {
                        "case_id": case_id,
                        "role": case["role"],
                        "polarizers": case["polarizers"],
                        "expected_normalized_s0": case["expected_normalized_s0"],
                        "expected_normalized_output_stokes": case[
                            "expected_normalized_output_stokes"
                        ],
                        "xmp_path": repository_relative(case_xmp_paths[0], f"{case_id} XMP"),
                        "solver_report": html_metrics,
                        "artifacts": case_artifacts,
                        "status": "solver_passed_pending_xmp_acceptance",
                    }
                )
                complete_stage(f"case_{case_id}_cpu_compute_returned")

            speos.close()
            speos = None
            complete_stage("all_cpu_cases_completed")

            raw_metrics_path = temp_dir / "raw_xmp_metrics.json"
            command = [
                str(viewer_python),
                str(XMP_EXTRACTOR),
                *[str(xmp_artifacts[case["case_id"]]) for case in config["cases"]],
                "--output",
                str(raw_metrics_path),
                "--viewer-directory",
                str(viewer_directory),
            ]
            extraction = subprocess.run(
                command,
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
            metrics_by_name = {
                Path(file_record["path"]).name: file_record
                for file_record in xmp_metrics["files"]
            }
            for file_record in xmp_metrics["files"]:
                file_record["path"] = repository_relative(
                    Path(file_record["path"]), "extracted XMP"
                )
            xmp_metrics["provenance"] = {
                "extractor": repository_relative(XMP_EXTRACTOR, "XMP extractor"),
                "extractor_sha256": input_hashes["xmp_extractor"],
            }
            write_json(xmp_metrics_path, xmp_metrics)
            report["artifacts"].append(
                artifact_metadata(xmp_metrics_path, "integrated_stokes_metrics")
            )
            complete_stage("xmp_stokes_layers_extracted")

        required_layers = config["acceptance"]["required_layer_names"]
        for case_result in report["case_results"]:
            metrics = metrics_by_name[Path(case_result["xmp_path"]).name]
            layer_names = [layer["name"] for layer in metrics["layers"]]
            if not metrics["is_polarization_separated"] or layer_names != required_layers:
                raise RuntimeError(
                    f"case {case_result['case_id']} did not produce S0/S1/S2/S3 polarization layers"
                )
            for layer in metrics["layers"]:
                if (
                    abs(layer["integration_native_difference_w"])
                    > config["acceptance"]["maximum_xmp_integration_difference_w"]
                ):
                    raise RuntimeError(
                        f"case {case_result['case_id']} XMP integration disagrees with native flux"
                    )
            fluxes = {layer["name"]: layer["integrated_flux_w"] for layer in metrics["layers"]}
            s0_flux = fluxes["S0"]
            case_result["integrated_stokes_w"] = fluxes
            case_result["degree_of_linear_polarization"] = (
                math.hypot(fluxes["S1"], fluxes["S2"]) / s0_flux
                if abs(s0_flux) > 1e-15
                else None
            )
            case_result["degree_of_polarization"] = (
                math.sqrt(fluxes["S1"] ** 2 + fluxes["S2"] ** 2 + fluxes["S3"] ** 2)
                / s0_flux
                if abs(s0_flux) > 1e-15
                else None
            )
            case_result["normalized_output_stokes"] = (
                {
                    component: fluxes[component] / s0_flux
                    for component in ["S1", "S2", "S3"]
                }
                if abs(s0_flux) > 1e-15
                else None
            )

        result_by_case = {item["case_id"]: item for item in report["case_results"]}
        baseline_flux = result_by_case["single_x"]["integrated_stokes_w"]["S0"]
        expected_baseline = config["acceptance"]["expected_baseline_s0_flux_w"]
        baseline_error = abs(baseline_flux - expected_baseline)
        if baseline_error > config["acceptance"]["baseline_s0_absolute_tolerance_w"]:
            raise RuntimeError(
                f"single_x baseline S0 expected {expected_baseline} W, got {baseline_flux} W"
            )

        maximum_ratio_error = 0.0
        for case_result in report["case_results"]:
            normalized_s0 = case_result["integrated_stokes_w"]["S0"] / baseline_flux
            ratio_error = abs(normalized_s0 - case_result["expected_normalized_s0"])
            maximum_ratio_error = max(maximum_ratio_error, ratio_error)
            case_result["normalized_s0"] = normalized_s0
            case_result["normalized_s0_absolute_error"] = ratio_error
            if ratio_error > config["acceptance"]["normalized_s0_absolute_tolerance"]:
                raise RuntimeError(
                    f"case {case_result['case_id']} normalized S0 expected "
                    f"{case_result['expected_normalized_s0']}, got {normalized_s0}"
                )
            if (
                case_result["expected_normalized_s0"] > 0.0
                and case_result["degree_of_linear_polarization"]
                < config["acceptance"]["minimum_nonzero_case_dolp"]
            ):
                raise RuntimeError(f"case {case_result['case_id']} output DoLP is too low")
            expected_stokes = case_result["expected_normalized_output_stokes"]
            if expected_stokes is not None:
                stokes_errors = {
                    component: abs(
                        case_result["normalized_output_stokes"][component] - expected_value
                    )
                    for component, expected_value in expected_stokes.items()
                }
                case_result["normalized_output_stokes_absolute_error"] = stokes_errors
                if max(stokes_errors.values()) > config["acceptance"][
                    "normalized_output_stokes_absolute_tolerance"
                ]:
                    raise RuntimeError(
                        f"case {case_result['case_id']} output Stokes axis convention changed"
                    )
            case_result["status"] = "passed"

        report["acceptance_results"] = {
            "baseline_s0_flux_w": baseline_flux,
            "baseline_s0_absolute_error_w": baseline_error,
            "maximum_normalized_s0_absolute_error": maximum_ratio_error,
            "expected_normalized_sequence": [
                case["expected_normalized_s0"] for case in config["cases"]
            ],
            "actual_normalized_sequence": [
                result_by_case[case["case_id"]]["normalized_s0"]
                for case in config["cases"]
            ],
            "malus_gate": "passed",
        }
        report["execution_status"] = "passed"
        report["solver_license_checkout"] = "demonstrated_by_five_completed_cpu_computes"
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
