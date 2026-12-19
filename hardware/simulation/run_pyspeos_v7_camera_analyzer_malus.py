#!/usr/bin/env python3
"""Calibrate four physical analyzer axes in the inverse SensorCamera frame."""

from __future__ import annotations

import argparse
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

from run_pyspeos_v7_camera_imaging_smoke import (
    inverse_solver_report_metrics,
    png_header,
    png_rgb16,
    radiance_hdr_rgb,
    validate_config as validate_camera_config,
)
from run_pyspeos_v7_l0_matrix import (
    artifact_metadata,
    load_json,
    normalized,
    repository_relative,
    sha256,
    solver_report_metrics,
    write_json,
)
from run_pyspeos_v7_tt03_dual_spot_polarization import (
    add_oriented_rectangle,
    configure_polarizer,
    configure_sensor,
    integrated_stokes,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_analyzer_malus_config_v1.json"
CANONICAL_ANGLES = [0, 45, 90, 135]


def validate_config(config: dict[str, Any], camera_contract: dict[str, Any]) -> None:
    validate_camera_config(camera_contract)
    source_states = config["source_states"]
    detector_states = config["detector_states"]
    if [state["state_id"] for state in source_states] != [
        "SP000",
        "SP045",
        "SP090",
        "SP135",
    ]:
        raise ValueError("source states must remain ordered SP000/SP045/SP090/SP135")
    if [state["state_id"] for state in detector_states] != [
        "NONE",
        "DA000",
        "DA045",
        "DA090",
        "DA135",
    ]:
        raise ValueError("detector states must remain ordered NONE/DA000/DA045/DA090/DA135")
    if [state["plugin_label_deg"] for state in source_states] != CANONICAL_ANGLES:
        raise ValueError("source plugin labels must remain ordered 0/45/90/135")
    if [state["plugin_label_deg"] for state in detector_states[1:]] != CANONICAL_ANGLES:
        raise ValueError("detector plugin labels must remain ordered 0/45/90/135")
    geometry = config["source_geometry"]
    distances = [
        float(geometry["source_plane_distance_mm"]),
        float(geometry["source_polarizer_distance_mm"]),
        float(geometry["stokes_monitor_distance_mm"]),
        float(config["detector_analyzer"]["plane_center_offset_scene_side_mm"]),
        0.0,
    ]
    if distances != sorted(distances, reverse=True) or len(set(distances)) != len(distances):
        raise ValueError("source, polarizer, monitor, detector and camera distances must be ordered")
    if any(float(value) <= 0.0 for value in geometry["source_plane_size_mm"]):
        raise ValueError("source dimensions must be positive")
    if any(
        float(geometry["source_polarizer_size_mm"][axis])
        < float(geometry["source_plane_size_mm"][axis])
        for axis in range(2)
    ):
        raise ValueError("source polarizer must cover the source plane")
    if float(geometry["wavelength_nm"]) != 500.0:
        raise ValueError("installed polarizer data are constrained to 500 nm")


def copy_results(results: Any, destination: Path) -> list[Path]:
    paths: list[Path] = []
    for result in results:
        if not result.HasField("path"):
            raise RuntimeError("Speos returned a non-local result")
        source_path = Path(result.path)
        artifact_path = destination / source_path.name
        if source_path.resolve() != artifact_path.resolve():
            shutil.copyfile(source_path, artifact_path)
        paths.append(artifact_path)
    return paths


def artifact_kind(path: Path) -> str:
    if path.name.lower().endswith(".irradiance.xmp"):
        return "irradiance_xmp"
    if path.suffix.lower() == ".xmp":
        return "camera_xmp"
    return path.suffix.lower().lstrip(".")


def axis_error_deg(left: float, right: float) -> float:
    difference = abs(left - right) % 180.0
    return min(difference, 180.0 - difference)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the dedicated configured camera-analyzer-Malus result directory",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    dependencies = {
        name: (REPO_ROOT / value).resolve() for name, value in config["dependencies"].items()
    }
    missing = [name for name, path in dependencies.items() if not path.is_file()]
    if missing:
        parser.error("missing dependencies: " + ", ".join(missing))
    camera_contract = load_json(dependencies["camera_smoke_config"])
    validate_config(config, camera_contract)
    camera_config = camera_contract["camera"]

    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"v7_camera_analyzer_malus_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated camera-analyzer-Malus result child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "v7_camera_analyzer_malus_results_"
    ):
        parser.error("audit must be a versioned camera-analyzer-Malus JSON in speos")
    repository_relative(config_path, "config")
    repository_relative(audit_path, "audit")
    repository_relative(artifact_dir, "artifact directory")

    camera_audit = load_json(dependencies["camera_smoke_audit"])
    if (
        camera_audit.get("execution_status") != "passed"
        or camera_audit["input_sha256"]["config"]
        != sha256(dependencies["camera_smoke_config"])
        or camera_audit["input_sha256"]["runner"]
        != sha256(dependencies["camera_smoke_runner"])
    ):
        parser.error("camera image-formation smoke is not current and passed")
    analyzer_audit = load_json(dependencies["camera_analyzer_audit"])
    if (
        analyzer_audit.get("execution_status") != "passed"
        or analyzer_audit["input_sha256"]["config"]
        != sha256(dependencies["camera_analyzer_config"])
        or analyzer_audit["input_sha256"]["runner"]
        != sha256(dependencies["camera_analyzer_runner"])
    ):
        parser.error("four-angle camera-analyzer smoke is not current and passed")
    analyzer_validation = load_json(dependencies["camera_analyzer_validation"])
    if (
        analyzer_validation.get("status") != "passed"
        or analyzer_validation["validator"]["sha256"]
        != sha256(dependencies["camera_analyzer_validator"])
        or analyzer_validation["inputs"]["audit"]["sha256"]
        != sha256(dependencies["camera_analyzer_audit"])
    ):
        parser.error("independent camera-analyzer validation is not current and passed")
    if load_json(dependencies["direct_malus_result"]).get("execution_status") != "passed":
        parser.error("direct ideal-polarizer Malus smoke must pass first")

    installed = config["installed_assets"]
    plugin_path = Path(installed["plugin_sop"]).resolve()
    parameter_paths = {
        name: Path(value).resolve() for name, value in installed["parameter_files"].items()
    }
    viewer_python = Path(installed["viewer_python"]).resolve()
    viewer_directory = Path(installed["viewer_directory"]).resolve()
    installed_files = {
        "plugin_sop": plugin_path,
        "viewer_python": viewer_python,
        **parameter_paths,
    }
    missing_installed = [name for name, path in installed_files.items() if not path.is_file()]
    if missing_installed or not viewer_directory.is_dir():
        parser.error(
            "missing installed calibration assets: "
            + ", ".join(
                [
                    *missing_installed,
                    *(("viewer_directory",) if not viewer_directory.is_dir() else ()),
                ]
            )
        )

    if artifact_dir.exists():
        if not args.overwrite:
            parser.error(f"artifact directory already exists; use --overwrite: {artifact_dir}")
        shutil.rmtree(artifact_dir)
    artifact_dir.mkdir(parents=True)
    direct_root = artifact_dir / "direct_source_stokes"
    inverse_root = artifact_dir / "inverse_camera"
    direct_root.mkdir()
    inverse_root.mkdir()

    report: dict[str, Any] = {
        "audit_id": "polycamera-v7-camera-analyzer-malus-results-v1",
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": repository_relative(config_path, "config"),
        "input_sha256": {
            "config": sha256(config_path),
            "runner": sha256(Path(__file__).resolve()),
            **{name: sha256(path) for name, path in dependencies.items()},
            **{name: sha256(path) for name, path in installed_files.items()},
        },
        "execution_status": "not_run",
        "last_completed_stage": "inputs_validated",
        "camera": camera_config,
        "source_geometry": config["source_geometry"],
        "source_states": config["source_states"],
        "detector_states": config["detector_states"],
        "direct_solver": config["direct_solver"],
        "inverse_solver": config["inverse_solver"],
        "acceptance": config["acceptance"],
        "direct_results": [],
        "inverse_results": [],
        "artifacts": [],
    }
    started = time.time()
    speos = None
    project = None
    direct_xmp_paths: list[Path] = []
    camera_xmp_paths: list[Path] = []
    camera_case_order: list[tuple[str, str]] = []
    try:
        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.kernel.job import ProtoJob
        from ansys.speos.core.sensor import SensorCamera
        from ansys.speos.core.simulation import SimulationInverse
        from ansys.speos.core.source import SourceSurface
        from google.protobuf.json_format import MessageToDict

        report["software"] = {
            "ansys_release": config["ansys_release"],
            "ansys_speos_core_version": core.__version__,
            "solver_python": platform.python_version(),
            "viewer_python": str(viewer_python),
        }
        camera_origin = np.asarray(camera_config["origin_world_mm"], dtype=float)
        camera_x = normalized(camera_config["axis_x_world"])
        camera_y = normalized(camera_config["axis_y_world"])
        camera_z = normalized(camera_config["axis_z_world"])
        if not np.allclose(np.cross(camera_x, camera_y), camera_z, atol=1e-9):
            raise RuntimeError("camera axes are not right-handed")
        source_normal = -camera_z
        source_x = camera_x
        source_y = -camera_y
        if not np.allclose(np.cross(source_x, source_y), source_normal, atol=1e-9):
            raise RuntimeError("source polarizer axes are not right-handed")
        geometry = config["source_geometry"]
        source_center = camera_origin + float(geometry["source_plane_distance_mm"]) * camera_z
        source_polarizer_center = camera_origin + float(
            geometry["source_polarizer_distance_mm"]
        ) * camera_z
        monitor_center = camera_origin + float(
            geometry["stokes_monitor_distance_mm"]
        ) * camera_z
        detector_center = camera_origin + float(
            config["detector_analyzer"]["plane_center_offset_scene_side_mm"]
        ) * camera_z
        source_exponent = math.log(0.5) / math.log(
            math.cos(math.radians(float(geometry["half_power_half_angle_deg"])))
        )
        report["resolved_geometry"] = {
            "source_center_world_mm": source_center.tolist(),
            "source_polarizer_center_world_mm": source_polarizer_center.tolist(),
            "stokes_monitor_center_world_mm": monitor_center.tolist(),
            "detector_analyzer_center_world_mm": detector_center.tolist(),
            "source_axis_x_world": source_x.tolist(),
            "source_axis_y_world": source_y.tolist(),
            "source_emission_axis_world": source_normal.tolist(),
            "source_cosine_exponent": source_exponent,
        }

        def add_source_geometry(root: Any, prefix: str) -> tuple[Any, Any]:
            source_face = add_oriented_rectangle(
                root,
                f"SOURCE_PLANE_{prefix}",
                source_center,
                source_x,
                source_y,
                source_normal,
                geometry["source_plane_size_mm"],
            )
            source_polarizer_face = add_oriented_rectangle(
                root,
                f"SOURCE_POLARIZER_{prefix}",
                source_polarizer_center,
                source_x,
                source_y,
                source_normal,
                geometry["source_polarizer_size_mm"],
            )
            return source_face, source_polarizer_face

        def configure_source(
            current_project: Any,
            source_face: Any,
            source_polarizer_face: Any,
            source_state: dict[str, Any],
            prefix: str,
        ) -> Any:
            configure_polarizer(
                project=current_project,
                face=source_polarizer_face,
                name=f"OP_SOURCE_POLARIZER_{prefix}",
                center=source_polarizer_center,
                x_axis=source_x,
                y_axis=source_y,
                normal=source_normal,
                size_mm=geometry["source_polarizer_size_mm"],
                plugin_path=plugin_path,
                parameter_path=parameter_paths[source_state["parameter_file_key"]],
                mapping_rotation_deg=float(source_state["mapping_rotation_deg"]),
            )
            source = current_project.create_source(
                name=f"SOURCE_{prefix}", feature_type=SourceSurface
            )
            source.set_exitance_constant().geometries = [(source_face, False)]
            source.flux.set_radiant()
            source.flux.value = float(geometry["radiant_flux_w"])
            source.spectrum.set_library().file_uri = dependencies["source_spectrum"]
            intensity = source.intensity.set_cos()
            intensity.n = source_exponent
            intensity.total_angle = float(geometry["total_emission_angle_deg"])
            source.commit()
            return source

        def configure_camera(current_project: Any, result_name: str) -> Any:
            camera = current_project.create_sensor(name=result_name, feature_type=SensorCamera)
            camera.distortion_file_uri = dependencies["camera_distortion"]
            camera.focal_length = float(camera_config["field_matched_focal_length_mm"])
            camera.imager_distance = float(camera_config["field_matched_focal_length_mm"])
            camera.f_number = float(camera_config["f_number"])
            camera.horz_pixel = int(camera_config["render_resolution_px"][0])
            camera.vert_pixel = int(camera_config["render_resolution_px"][1])
            camera.width = float(camera_config["active_raster_mm"][0])
            camera.height = float(camera_config["active_raster_mm"][1])
            camera.axis_system = [
                *camera_origin.tolist(),
                *camera_x.tolist(),
                *(-camera_y).tolist(),
                *(-camera_z).tolist(),
            ]
            photometric = camera.set_mode_photometric()
            photometric.acquisition_integration = float(
                camera_config["acquisition_integration_s"]
            )
            photometric.gamma_correction = float(camera_config["gamma"])
            photometric.set_png_bits_16()
            photometric.set_layer_type_none()
            photometric.set_mode_monochromatic(dependencies["camera_sensitivity"])
            wavelength_range = photometric.set_wavelengths_range()
            wavelength_range.start = 499.0
            wavelength_range.end = 501.0
            wavelength_range.sampling = 3
            camera.result_file_name = result_name
            camera.commit()
            return camera

        speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
        report["last_completed_stage"] = "rpc_launched"

        for source_state in config["source_states"]:
            state_id = source_state["state_id"]
            case_started = time.time()
            case_dir = direct_root / state_id
            case_dir.mkdir()
            case_result: dict[str, Any] = {
                "state_id": state_id,
                "execution_status": "not_run",
                "artifacts": [],
            }
            try:
                project = Project(speos=speos)
                root = project.create_root_part(
                    description=f"Inverse-camera source Stokes calibration {state_id}",
                    metadata={"evidence_class": "camera_analyzer_axis_calibration"},
                )
                source_face, source_polarizer_face = add_source_geometry(root, state_id)
                root.commit()
                source = configure_source(
                    project, source_face, source_polarizer_face, source_state, state_id
                )
                monitor_name = f"SOURCE_STOKES_{state_id}"
                monitor = configure_sensor(
                    project=project,
                    name=monitor_name,
                    center=monitor_center,
                    x_axis=camera_x,
                    y_axis=camera_y,
                    z_axis=camera_z,
                    integration_direction=camera_z,
                    size_mm=geometry["stokes_monitor_size_mm"],
                    samples=geometry["stokes_monitor_samples"],
                )
                simulation = project.create_simulation(name=f"DIRECT_SOURCE_STOKES_{state_id}")
                simulation.source_paths = [source]
                simulation.sensor_paths = [monitor]
                simulation.stop_condition_rays_number = int(
                    config["direct_solver"]["stop_condition_rays"]
                )
                simulation.max_impact = int(config["direct_solver"]["max_impacts"])
                simulation.commit()
                results = simulation.compute_CPU(
                    threads_number=int(config["direct_solver"]["threads"])
                )
                if simulation.job_link is None:
                    raise RuntimeError(f"direct {state_id} returned without a job link")
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                case_result["solver_job_state"] = state
                if state != "FINISHED":
                    case_result["solver_job_error"] = MessageToDict(
                        simulation.job_link.get_error(), preserving_proto_field_name=True
                    )
                    raise RuntimeError(f"direct {state_id} ended in state {state}")
                result_paths = copy_results(results, case_dir)
                xmp_paths = [path for path in result_paths if path.suffix.lower() == ".xmp"]
                html_paths = [path for path in result_paths if path.suffix.lower() == ".html"]
                if len(xmp_paths) != 1 or len(html_paths) != 1:
                    raise RuntimeError(f"direct {state_id} expected one XMP and one HTML")
                metrics = solver_report_metrics(html_paths[0])
                expected_topology = {
                    "geometry_body_count": config["acceptance"]["expected_direct_body_count"],
                    "geometry_face_count": config["acceptance"]["expected_direct_face_count"],
                    "geometry_triangle_count": config["acceptance"][
                        "expected_direct_triangle_count"
                    ],
                }
                if (
                    metrics["emitted_rays"]
                    != int(config["direct_solver"]["stop_condition_rays"])
                    or metrics["source_count"] != 1
                    or metrics["total_errors"]
                    > int(config["acceptance"]["maximum_solver_errors"])
                    or any(metrics[key] != value for key, value in expected_topology.items())
                ):
                    raise RuntimeError(f"direct {state_id} solver report differs: {metrics}")
                artifacts = [
                    artifact_metadata(path, f"direct_{state_id.lower()}_{artifact_kind(path)}")
                    for path in result_paths
                ]
                case_result.update(
                    {
                        "execution_status": "completed",
                        "xmp_path": repository_relative(xmp_paths[0], f"direct {state_id} XMP"),
                        "solver_report": metrics,
                        "artifacts": artifacts,
                    }
                )
                direct_xmp_paths.append(xmp_paths[0])
                report["artifacts"].extend(artifacts)
            except Exception as case_error:
                case_result["execution_status"] = "failed"
                case_result["error"] = f"{type(case_error).__name__}: {case_error}"
                raise
            finally:
                case_result["duration_seconds"] = round(time.time() - case_started, 3)
                if project is not None:
                    try:
                        project.delete()
                    finally:
                        project = None
                report["direct_results"].append(case_result)
            print(f"[direct {state_id}] {case_result['execution_status']}", flush=True)

        report["last_completed_stage"] = "source_stokes_simulations_completed"
        expected_camera_shape = (
            int(camera_config["render_resolution_px"][1]),
            int(camera_config["render_resolution_px"][0]),
            3,
        )
        for source_state in config["source_states"]:
            source_id = source_state["state_id"]
            for detector_state in config["detector_states"]:
                detector_id = detector_state["state_id"]
                case_id = f"{source_id}_{detector_id}"
                case_started = time.time()
                case_dir = inverse_root / case_id
                case_dir.mkdir()
                case_result = {
                    "case_id": case_id,
                    "source_state_id": source_id,
                    "detector_state_id": detector_id,
                    "execution_status": "not_run",
                    "artifacts": [],
                }
                try:
                    project = Project(speos=speos)
                    root = project.create_root_part(
                        description=f"Inverse-camera Malus calibration {case_id}",
                        metadata={"evidence_class": "camera_analyzer_axis_calibration"},
                    )
                    source_face, source_polarizer_face = add_source_geometry(root, case_id)
                    detector_face = None
                    if detector_id != "NONE":
                        detector_face = add_oriented_rectangle(
                            root,
                            f"DETECTOR_ANALYZER_{detector_id}_{source_id}",
                            detector_center,
                            camera_x,
                            camera_y,
                            camera_z,
                            config["detector_analyzer"]["plane_size_mm"],
                        )
                    root.commit()
                    source = configure_source(
                        project, source_face, source_polarizer_face, source_state, case_id
                    )
                    if detector_face is not None:
                        configure_polarizer(
                            project=project,
                            face=detector_face,
                            name=f"OP_DETECTOR_ANALYZER_{detector_id}_{source_id}",
                            center=detector_center,
                            x_axis=camera_x,
                            y_axis=camera_y,
                            normal=camera_z,
                            size_mm=config["detector_analyzer"]["plane_size_mm"],
                            plugin_path=plugin_path,
                            parameter_path=parameter_paths[
                                detector_state["parameter_file_key"]
                            ],
                            mapping_rotation_deg=float(
                                detector_state["mapping_rotation_deg"]
                            ),
                        )
                    result_name = f"CAMERA_MALUS_{case_id}"
                    camera = configure_camera(project, result_name)
                    simulation = project.create_simulation(
                        name=f"INVERSE_CAMERA_MALUS_{case_id}",
                        feature_type=SimulationInverse,
                    )
                    simulation.source_paths = [source]
                    simulation.sensor_paths = [camera]
                    simulation.stop_condition_passes_number = int(
                        config["inverse_solver"]["stop_condition_passes"]
                    )
                    simulation.number_of_gathering_rays_per_source = int(
                        config["inverse_solver"]["number_of_gathering_rays_per_source"]
                    )
                    simulation.max_impact = int(config["inverse_solver"]["max_impacts"])
                    simulation.commit()
                    results = simulation.compute_CPU(
                        threads_number=int(config["inverse_solver"]["threads"])
                    )
                    if simulation.job_link is None:
                        raise RuntimeError(f"inverse {case_id} returned without a job link")
                    state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                    case_result["solver_job_state"] = state
                    if state != "FINISHED":
                        case_result["solver_job_error"] = MessageToDict(
                            simulation.job_link.get_error(), preserving_proto_field_name=True
                        )
                        raise RuntimeError(f"inverse {case_id} ended in state {state}")
                    result_paths = copy_results(results, case_dir)
                    png_paths = [path for path in result_paths if path.suffix.lower() == ".png"]
                    hdr_paths = [path for path in result_paths if path.suffix.lower() == ".hdr"]
                    html_paths = [path for path in result_paths if path.suffix.lower() == ".html"]
                    irradiance_xmp_paths = [
                        path
                        for path in result_paths
                        if path.name.lower().endswith(".irradiance.xmp")
                    ]
                    if not (
                        len(png_paths)
                        == len(hdr_paths)
                        == len(html_paths)
                        == len(irradiance_xmp_paths)
                        == 1
                    ):
                        raise RuntimeError(
                            f"inverse {case_id} expected one PNG, HDR, irradiance XMP and HTML"
                        )
                    header = png_header(png_paths[0])
                    if (
                        header["width_px"] != expected_camera_shape[1]
                        or header["height_px"] != expected_camera_shape[0]
                        or header["bit_depth"] != 16
                    ):
                        raise RuntimeError(f"inverse {case_id} PNG header differs: {header}")
                    png_pixels = png_rgb16(png_paths[0])
                    hdr_pixels = radiance_hdr_rgb(hdr_paths[0])
                    if (
                        hdr_pixels.shape != expected_camera_shape
                        or not np.all(np.isfinite(hdr_pixels))
                        or float(np.ptp(hdr_pixels.astype(np.float64), axis=2).max()) > 1e-12
                        or (detector_id == "NONE" and not np.any(png_pixels > 0))
                    ):
                        raise RuntimeError(f"inverse {case_id} camera preview differs")
                    metrics = inverse_solver_report_metrics(html_paths[0])
                    has_detector = detector_id != "NONE"
                    expected_topology = {
                        "geometry_body_count": config["acceptance"][
                            "expected_inverse_analyzer_body_count"
                            if has_detector
                            else "expected_inverse_baseline_body_count"
                        ],
                        "geometry_face_count": config["acceptance"][
                            "expected_inverse_analyzer_face_count"
                            if has_detector
                            else "expected_inverse_baseline_face_count"
                        ],
                        "geometry_triangle_count": config["acceptance"][
                            "expected_inverse_analyzer_triangle_count"
                            if has_detector
                            else "expected_inverse_baseline_triangle_count"
                        ],
                    }
                    if (
                        metrics["passes"]
                        != int(config["inverse_solver"]["stop_condition_passes"])
                        or metrics["source_count"] != 1
                        or metrics["total_errors"]
                        > int(config["acceptance"]["maximum_solver_errors"])
                        or any(metrics[key] != value for key, value in expected_topology.items())
                    ):
                        raise RuntimeError(f"inverse {case_id} solver report differs: {metrics}")
                    artifacts = [
                        artifact_metadata(
                            path,
                            f"inverse_{source_id.lower()}_{detector_id.lower()}_{artifact_kind(path)}",
                        )
                        for path in result_paths
                    ]
                    case_result.update(
                        {
                            "execution_status": "completed",
                            "png": {
                                "path": repository_relative(png_paths[0], f"{case_id} PNG"),
                                **header,
                            },
                            "hdr_preview": {
                                "path": repository_relative(hdr_paths[0], f"{case_id} HDR"),
                                "integrated_signal": float(
                                    hdr_pixels[:, :, 0].sum(dtype=np.float64)
                                ),
                            },
                            "irradiance_xmp": {
                                "path": repository_relative(
                                    irradiance_xmp_paths[0], f"{case_id} irradiance XMP"
                                ),
                                "sha256": sha256(irradiance_xmp_paths[0]),
                            },
                            "solver_report": metrics,
                            "artifacts": artifacts,
                        }
                    )
                    camera_xmp_paths.append(irradiance_xmp_paths[0])
                    camera_case_order.append((source_id, detector_id))
                    report["artifacts"].extend(artifacts)
                except Exception as case_error:
                    case_result["execution_status"] = "failed"
                    case_result["error"] = f"{type(case_error).__name__}: {case_error}"
                    raise
                finally:
                    case_result["duration_seconds"] = round(time.time() - case_started, 3)
                    if project is not None:
                        try:
                            project.delete()
                        finally:
                            project = None
                    report["inverse_results"].append(case_result)
                print(f"[inverse {case_id}] {case_result['execution_status']}", flush=True)

        report["last_completed_stage"] = "inverse_camera_simulations_completed"
        if speos is not None:
            speos.close()
            speos = None

        source_metrics_path = artifact_dir / output["source_stokes_metrics"]
        source_extraction = subprocess.run(
            [
                str(viewer_python),
                str(dependencies["xmp_extractor"]),
                *[str(path) for path in direct_xmp_paths],
                "--output",
                str(source_metrics_path),
                "--viewer-directory",
                str(viewer_directory),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        report["source_stokes_extraction"] = {
            "return_code": source_extraction.returncode,
            "stderr": source_extraction.stderr.strip(),
        }
        if source_extraction.returncode != 0 or not source_metrics_path.is_file():
            raise RuntimeError(
                "source Stokes extraction failed: " + source_extraction.stderr.strip()
            )

        irradiance_npz_path = artifact_dir / output["camera_irradiance_extractor_npz"]
        irradiance_summary_path = artifact_dir / output[
            "camera_irradiance_extractor_summary"
        ]
        camera_extraction = subprocess.run(
            [
                str(viewer_python),
                str(dependencies["camera_irradiance_extractor"]),
                *[str(path) for path in camera_xmp_paths],
                "--npz-output",
                str(irradiance_npz_path),
                "--summary-output",
                str(irradiance_summary_path),
                "--viewer-directory",
                str(viewer_directory),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        report["camera_irradiance_extraction"] = {
            "return_code": camera_extraction.returncode,
            "stdout": camera_extraction.stdout.strip(),
            "stderr": camera_extraction.stderr.strip(),
        }
        if (
            camera_extraction.returncode != 0
            or not irradiance_npz_path.is_file()
            or not irradiance_summary_path.is_file()
        ):
            raise RuntimeError(
                "camera irradiance extraction failed: " + camera_extraction.stderr.strip()
            )
        report["artifacts"].extend(
            [
                artifact_metadata(source_metrics_path, "source_stokes_metrics"),
                artifact_metadata(irradiance_npz_path, "camera_irradiance_extractor_npz"),
                artifact_metadata(
                    irradiance_summary_path, "camera_irradiance_extractor_summary"
                ),
            ]
        )
        report["last_completed_stage"] = "xmp_outputs_extracted"

        source_metrics_payload = load_json(source_metrics_path)
        if len(source_metrics_payload.get("files", [])) != len(config["source_states"]):
            raise RuntimeError("source Stokes extractor file count differs")
        source_stokes_rows = []
        source_state_metrics = []
        for state, path, file_record in zip(
            config["source_states"],
            direct_xmp_paths,
            source_metrics_payload["files"],
            strict=True,
        ):
            if (
                Path(file_record["path"]).resolve() != path.resolve()
                or file_record["sha256"] != hashlib_raw(path)
                or not file_record["is_radiometric"]
                or not file_record["is_polarization_separated"]
                or [layer["name"] for layer in file_record["layers"]]
                != ["S0", "S1", "S2", "S3"]
            ):
                raise RuntimeError(f"source Stokes metadata differs for {state['state_id']}")
            if any(
                abs(float(layer["integration_native_difference_w"]))
                > float(config["acceptance"]["maximum_xmp_integration_difference_w"])
                for layer in file_record["layers"]
            ):
                raise RuntimeError(f"source Stokes integration differs for {state['state_id']}")
            metrics = integrated_stokes(file_record)
            if (
                metrics["integrated_stokes_w"]["S0"]
                < float(config["acceptance"]["minimum_source_monitor_s0_flux_w"])
                or metrics["degree_of_linear_polarization"]
                < float(config["acceptance"]["minimum_source_monitor_dolp"])
                or abs(metrics["v"])
                > float(config["acceptance"]["maximum_source_monitor_abs_normalized_s3"])
            ):
                raise RuntimeError(f"source Stokes physical gate failed for {state['state_id']}")
            source_stokes_rows.append([metrics["q"], metrics["u"], metrics["v"]])
            source_state_metrics.append({"state_id": state["state_id"], **metrics})

        source_stokes = np.asarray(source_stokes_rows, dtype=np.float64)
        design = np.column_stack((np.ones(len(source_stokes)), source_stokes[:, :2]))
        condition_number = float(np.linalg.cond(design))
        if (
            np.linalg.matrix_rank(design) != 3
            or condition_number
            > float(config["acceptance"]["maximum_source_design_condition_number"])
        ):
            raise RuntimeError(
                f"source Stokes design is rank deficient or ill-conditioned: {condition_number}"
            )

        with np.load(irradiance_npz_path, allow_pickle=False) as extracted:
            maps = extracted["maps"].copy()
            integrated_flux_w = extracted["integrated_flux_w"].astype(
                np.float64, copy=True
            )
            native_flux_w = extracted["native_radiometric_flux_w"].astype(
                np.float64, copy=True
            )
            extracted_paths = extracted["source_paths"].astype(str).tolist()
            pixel_size_mm = extracted["pixel_size_mm"].astype(np.float64, copy=True)
            bounds_mm = extracted["bounds_mm"].astype(np.float64, copy=True)
        expected_map_shape = (
            len(camera_case_order),
            int(camera_config["render_resolution_px"][1]),
            int(camera_config["render_resolution_px"][0]),
        )
        if (
            maps.shape != expected_map_shape
            or maps.dtype != np.float32
            or extracted_paths != [str(path.resolve()) for path in camera_xmp_paths]
            or not np.all(np.isfinite(maps))
            or float(maps.min()) < 0.0
            or not np.allclose(integrated_flux_w, native_flux_w, rtol=1e-6, atol=1e-15)
        ):
            raise RuntimeError("camera irradiance extractor arrays differ from the contract")
        source_count = len(config["source_states"])
        detector_count = len(config["detector_states"])
        maps = maps.reshape(source_count, detector_count, *maps.shape[1:])
        flux_matrix_w = integrated_flux_w.reshape(source_count, detector_count)
        baseline_flux_w = flux_matrix_w[:, 0]
        if np.any(
            baseline_flux_w
            < float(config["acceptance"]["minimum_camera_baseline_integrated_flux_w"])
        ):
            raise RuntimeError("camera baseline irradiance flux is below its gate")
        baseline_nonzero_counts = np.count_nonzero(maps[:, 0] > 0.0, axis=(1, 2))
        if np.any(
            baseline_nonzero_counts
            < int(config["acceptance"]["minimum_camera_baseline_nonzero_pixel_count"])
        ):
            raise RuntimeError("camera baseline support is below its gate")
        ratios = flux_matrix_w[:, 1:] / baseline_flux_w[:, None]
        if np.any(
            (ratios < float(config["acceptance"]["minimum_analyzer_ratio"]))
            | (ratios > float(config["acceptance"]["maximum_analyzer_ratio"]))
        ):
            raise RuntimeError("camera analyzer ratio lies outside the physical gate")

        analyzer_fits = []
        fit_coefficients = []
        inferred_vectors = []
        inferred_angles = []
        canonical_mapping: dict[str, int] = {}
        for detector_index, detector_state in enumerate(config["detector_states"][1:]):
            detector_id = detector_state["state_id"]
            coefficients, _, _, _ = np.linalg.lstsq(
                design, ratios[:, detector_index], rcond=None
            )
            predicted = design @ coefficients
            residuals = ratios[:, detector_index] - predicted
            intercept = float(coefficients[0])
            analyzer_vector = coefficients[1:] / intercept
            analyzer_dolp = float(np.linalg.norm(analyzer_vector))
            inferred_angle = float(
                (0.5 * math.degrees(math.atan2(analyzer_vector[1], analyzer_vector[0])))
                % 180.0
            )
            canonical_angle = min(
                CANONICAL_ANGLES,
                key=lambda angle: axis_error_deg(inferred_angle, float(angle)),
            )
            canonical_error = axis_error_deg(inferred_angle, float(canonical_angle))
            maximum_residual = float(np.max(np.abs(residuals)))
            fit_passed = (
                float(config["acceptance"]["minimum_fitted_analyzer_intercept"])
                <= intercept
                <= float(config["acceptance"]["maximum_fitted_analyzer_intercept"])
                and float(config["acceptance"]["minimum_fitted_analyzer_linear_dop"])
                <= analyzer_dolp
                <= float(config["acceptance"]["maximum_fitted_analyzer_linear_dop"])
                and maximum_residual
                <= float(config["acceptance"]["maximum_malus_fit_absolute_residual"])
                and canonical_error
                <= float(config["acceptance"]["maximum_canonical_axis_error_deg"])
            )
            analyzer_fits.append(
                {
                    "detector_state_id": detector_id,
                    "intercept": intercept,
                    "q_coefficient": float(coefficients[1]),
                    "u_coefficient": float(coefficients[2]),
                    "inferred_normalized_analyzer_stokes_q_u": [
                        float(value) for value in analyzer_vector
                    ],
                    "inferred_linear_dop": analyzer_dolp,
                    "inferred_camera_axis_angle_deg": inferred_angle,
                    "nearest_canonical_camera_axis_angle_deg": canonical_angle,
                    "canonical_axis_error_deg": canonical_error,
                    "maximum_absolute_fit_residual": maximum_residual,
                    "observed_ratios_by_source_state": {
                        state["state_id"]: float(value)
                        for state, value in zip(
                            config["source_states"], ratios[:, detector_index], strict=True
                        )
                    },
                    "predicted_ratios_by_source_state": {
                        state["state_id"]: float(value)
                        for state, value in zip(
                            config["source_states"], predicted, strict=True
                        )
                    },
                    "acceptance_status": "passed" if fit_passed else "failed",
                }
            )
            fit_coefficients.append(coefficients)
            inferred_vectors.append(analyzer_vector)
            inferred_angles.append(inferred_angle)
            canonical_mapping[detector_id] = canonical_angle
        if (
            any(fit["acceptance_status"] != "passed" for fit in analyzer_fits)
            or sorted(canonical_mapping.values()) != CANONICAL_ANGLES
        ):
            raise RuntimeError(
                "camera analyzer Malus fit failed or canonical mapping is not bijective: "
                f"{canonical_mapping}"
            )

        calibration_npz_path = artifact_dir / output["calibration_npz"]
        np.savez_compressed(
            calibration_npz_path,
            source_state_ids=np.asarray(
                [state["state_id"] for state in config["source_states"]]
            ),
            detector_state_ids=np.asarray(
                [state["state_id"] for state in config["detector_states"]]
            ),
            camera_irradiance_maps=maps,
            integrated_flux_w=flux_matrix_w,
            analyzer_to_baseline_integrated_flux_ratio=ratios,
            source_normalized_stokes_q_u_v=source_stokes,
            source_design_condition_number=np.asarray(condition_number, dtype=np.float64),
            analyzer_fit_coefficients_intercept_q_u=np.asarray(
                fit_coefficients, dtype=np.float64
            ),
            inferred_analyzer_normalized_stokes_q_u=np.asarray(
                inferred_vectors, dtype=np.float64
            ),
            inferred_analyzer_axis_angle_deg=np.asarray(
                inferred_angles, dtype=np.float64
            ),
            canonical_camera_axis_angle_deg=np.asarray(
                [canonical_mapping[state["state_id"]] for state in config["detector_states"][1:]],
                dtype=np.int16,
            ),
            units=np.asarray("W/m^2"),
            pixel_size_mm=pixel_size_mm[0],
            sensor_bounds_mm=bounds_mm[0],
            native_xmp_to_camera_raster_transform=np.asarray("horizontal_flip"),
        )
        report["artifacts"].append(
            artifact_metadata(calibration_npz_path, "camera_analyzer_malus_calibration_npz")
        )
        report["calibration"] = {
            "source_state_metrics": source_state_metrics,
            "source_design_condition_number": condition_number,
            "camera_case_order": [
                {"source_state_id": source_id, "detector_state_id": detector_id}
                for source_id, detector_id in camera_case_order
            ],
            "integrated_flux_matrix_w_source_by_detector": flux_matrix_w.tolist(),
            "analyzer_to_baseline_integrated_flux_ratio_source_by_analyzer": ratios.tolist(),
            "analyzer_fits": analyzer_fits,
            "detector_state_to_canonical_camera_axis_angle_deg": canonical_mapping,
            "canonical_camera_axis_angle_to_detector_state": {
                str(angle): detector_id for detector_id, angle in canonical_mapping.items()
            },
            "calibration_npz": {
                "path": repository_relative(calibration_npz_path, "calibration NPZ"),
                "maps_shape_source_detector_y_x": list(maps.shape),
                "dtype": "float32",
                "units": "W/m^2",
            },
        }
        report["execution_status"] = "passed"
        report["last_completed_stage"] = "camera_analyzer_axes_calibrated"
    except Exception as error:
        report["execution_status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report["duration_seconds"] = round(time.time() - started, 3)
        if project is not None:
            try:
                project.delete()
            except Exception as cleanup_error:
                report["project_cleanup_error"] = (
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
        if speos is not None:
            try:
                speos.close()
            except Exception as cleanup_error:
                report["rpc_cleanup_error"] = f"{type(cleanup_error).__name__}: {cleanup_error}"
        write_json(audit_path, report)

    print(json.dumps({"status": report["execution_status"], "audit": str(audit_path)}))
    return 0


def hashlib_raw(path: Path) -> str:
    """Match the Viewer extractor's raw-byte XMP hash convention."""

    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
