#!/usr/bin/env python3
"""Run a four-angle physical detector-analyzer SensorCamera control at TT03."""

from __future__ import annotations

import argparse
import json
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
    target_projection_bounds_px,
    validate_config as validate_camera_config,
)
from run_pyspeos_v7_l0_matrix import (
    add_mesh_body,
    artifact_metadata,
    imported_context,
    load_json,
    normalized,
    repository_relative,
    sha256,
    target_geometry,
    target_records,
    write_json,
)
from run_pyspeos_v7_tt03_dual_spot_polarization import (
    add_oriented_rectangle,
    configure_polarizer,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_analyzer_smoke_config_v1.json"


def merged_config(path: Path) -> dict[str, Any]:
    """Load a camera analyzer config with an optional recursive base config."""

    override = load_json(path)
    base_record = override.pop("base_config", None)
    if base_record is None:
        return override
    base_path = (REPO_ROOT / base_record).resolve()
    repository_relative(base_path, "base camera config")
    if not base_path.is_file():
        raise ValueError(f"base camera config does not exist: {base_path}")

    def merge(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        result = dict(base)
        for key, value in update.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = merge(result[key], value)
            else:
                result[key] = value
        return result

    return merge(load_json(base_path), override)


def validate_config(config: dict[str, Any]) -> None:
    validate_camera_config(config)
    analyzer = config["detector_analyzer"]
    angles = [int(value) for value in analyzer["angles_deg"]]
    if angles != [0, 45, 90, 135]:
        raise ValueError("detector analyzer angles must be ordered 0/45/90/135")
    if sorted(int(value) for value in analyzer["definitions"]) != angles:
        raise ValueError("detector analyzer definitions must cover exactly 0/45/90/135 degrees")
    tile = np.asarray(analyzer["nominal_plugin_label_tile_deg"], dtype=int)
    if tile.tolist() != [[90, 45], [135, 0]]:
        raise ValueError("nominal plugin-label tile must remain [[90,45],[135,0]]")
    if float(analyzer["plane_center_offset_scene_side_mm"]) <= 0.0:
        raise ValueError("detector analyzer must be placed on the scene side of the camera")
    if any(float(value) <= 0.0 for value in analyzer["plane_size_mm"]):
        raise ValueError("detector analyzer dimensions must be positive")
    acceptance = config["acceptance"]
    minimum = float(
        acceptance["minimum_analyzer_to_baseline_integrated_irradiance_ratio"]
    )
    maximum = float(
        acceptance["maximum_analyzer_to_baseline_integrated_irradiance_ratio"]
    )
    if not 0.0 < minimum < maximum < 1.0:
        raise ValueError(
            "analyzer-to-baseline irradiance ratio bounds must lie strictly within (0, 1)"
        )


def projected_integer_bounds(points: np.ndarray, camera: dict[str, Any]) -> np.ndarray:
    bounds = np.asarray(target_projection_bounds_px(points, camera), dtype=float)
    return np.asarray(
        [np.floor(bounds[0]), np.floor(bounds[1]), np.ceil(bounds[2]), np.ceil(bounds[3])],
        dtype=float,
    )


def relative_span(values: list[float]) -> float:
    mean = float(np.mean(values))
    if mean <= 0.0:
        raise ValueError("cannot calculate relative span around a non-positive mean")
    return float((max(values) - min(values)) / mean)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the dedicated configured analyzer-smoke result directory",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = merged_config(config_path)
    validate_config(config)
    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"v7_camera_analyzer_smoke_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated camera-analyzer-smoke result child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "v7_camera_analyzer_smoke_results_"
    ):
        parser.error("audit must be a versioned camera-analyzer-smoke JSON in speos")
    repository_relative(config_path, "config")
    repository_relative(audit_path, "audit")
    repository_relative(artifact_dir, "artifact directory")

    dependencies = {
        name: (REPO_ROOT / relative_path).resolve()
        for name, relative_path in config["dependencies"].items()
    }
    missing = [name for name, path in dependencies.items() if not path.is_file()]
    if missing:
        parser.error("missing dependencies: " + ", ".join(missing))
    for name, expected in config["frozen_sha256"].items():
        observed = sha256(dependencies[name])
        if observed != expected:
            parser.error(f"frozen dependency hash changed for {name}: {observed} != {expected}")

    installed = config["installed_assets"]
    plugin_path = Path(installed["plugin_sop"]).resolve()
    parameter_paths = {
        name: Path(path).resolve() for name, path in installed["parameter_files"].items()
    }
    viewer_python = Path(installed["viewer_python"]).resolve()
    viewer_directory = Path(installed["viewer_directory"]).resolve()
    missing_installed = [
        name
        for name, path in {
            "plugin_sop": plugin_path,
            "viewer_python": viewer_python,
            "viewer_directory": viewer_directory,
            **parameter_paths,
        }.items()
        if not path.exists()
    ]
    if missing_installed:
        parser.error("missing installed analyzer assets: " + ", ".join(missing_installed))

    baseline_audit = load_json(dependencies["camera_smoke_audit"])
    if baseline_audit["execution_status"] != "passed":
        parser.error("camera image-formation smoke must pass before analyzer integration")
    if baseline_audit["input_sha256"]["config"] != sha256(dependencies["camera_smoke_config"]):
        parser.error("camera smoke audit does not match the current camera smoke config")
    if baseline_audit["input_sha256"]["runner"] != sha256(dependencies["camera_smoke_runner"]):
        parser.error("camera smoke audit does not match the current camera smoke runner")
    baseline_hdr_relative = repository_relative(dependencies["camera_smoke_hdr"], "baseline HDR")
    if baseline_audit["camera_hdr"]["path"] != baseline_hdr_relative:
        parser.error("camera smoke audit does not identify the configured baseline HDR")
    baseline_artifact = next(
        (
            record
            for record in baseline_audit["artifacts"]
            if record["path"] == baseline_hdr_relative
        ),
        None,
    )
    if baseline_artifact is None or baseline_artifact["sha256"] != sha256(
        dependencies["camera_smoke_hdr"]
    ):
        parser.error("camera smoke HDR hash differs from its passed audit")
    baseline_xmp_relative = repository_relative(
        dependencies["camera_smoke_irradiance_xmp"], "baseline irradiance XMP"
    )
    baseline_xmp_artifact = next(
        (
            record
            for record in baseline_audit["artifacts"]
            if record["path"] == baseline_xmp_relative
        ),
        None,
    )
    if baseline_xmp_artifact is None or baseline_xmp_artifact["sha256"] != sha256(
        dependencies["camera_smoke_irradiance_xmp"]
    ):
        parser.error("camera smoke irradiance XMP hash differs from its passed audit")
    malus_result = load_json(dependencies["malus_result"])
    if malus_result["execution_status"] != "passed":
        parser.error("ideal-polarizer Malus smoke must pass before camera analyzer integration")

    baseline_hdr = radiance_hdr_rgb(dependencies["camera_smoke_hdr"])
    baseline_signal = baseline_hdr[:, :, 0]
    baseline_integrated_signal = float(baseline_signal.sum(dtype=np.float64))
    if baseline_integrated_signal <= 0.0:
        parser.error("passed camera baseline HDR contains no positive signal")
    expected_shape = (
        int(config["camera"]["render_resolution_px"][1]),
        int(config["camera"]["render_resolution_px"][0]),
        3,
    )
    if baseline_hdr.shape != expected_shape:
        parser.error(f"baseline HDR shape differs from camera contract: {baseline_hdr.shape}")

    partition = load_json(dependencies["partition_manifest"])
    pose = next(
        item
        for item in partition["pose_contexts"]
        if item["turntable_station_id"] == config["scene"]["turntable_station_id"]
    )
    context_glb = dependencies["tt03_context_glb"]
    if context_glb.stat().st_size != pose["file_size"] or sha256(context_glb) != pose["sha256"]:
        parser.error("TT03 context GLB differs from the partition manifest")
    l0_config = load_json(dependencies["l0_config"])
    target = target_records(
        config["scene"]["target_geometry_id"],
        l0_config["target_mesh"],
        float(config["scene"]["commanded_angle_deg"]),
    )
    geometry = target_geometry(target, config["scene"]["target_geometry_id"])
    expected_bounds = projected_integer_bounds(geometry["vertices"], config["camera"])

    if artifact_dir.exists():
        if not args.overwrite:
            parser.error(f"artifact directory already exists; use --overwrite: {artifact_dir}")
        shutil.rmtree(artifact_dir)
    artifact_dir.mkdir(parents=True)
    material_path = artifact_dir / output["context_material"]
    material_path.parent.mkdir(parents=True)

    report: dict[str, Any] = {
        "audit_id": "polycamera-v7-camera-analyzer-smoke-results-v1",
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": repository_relative(config_path, "config"),
        "input_sha256": {
            "config": sha256(config_path),
            "runner": sha256(Path(__file__).resolve()),
            **{name: sha256(path) for name, path in dependencies.items()},
            "plugin_sop": sha256(plugin_path),
            "viewer_python": sha256(viewer_python),
            **{f"parameter_{name}": sha256(path) for name, path in parameter_paths.items()},
        },
        "execution_status": "not_run",
        "last_completed_stage": "inputs_validated",
        "camera": config["camera"],
        "scene": config["scene"],
        "detector_analyzer": config["detector_analyzer"],
        "solver": config["solver"],
        "acceptance": config["acceptance"],
        "baseline": {
            "audit": repository_relative(dependencies["camera_smoke_audit"], "baseline audit"),
            "hdr": baseline_hdr_relative,
            "irradiance_xmp": baseline_xmp_relative,
            "integrated_hdr_preview_signal": baseline_integrated_signal,
            "hdr_preview_nonzero_pixel_count": int(np.count_nonzero(baseline_signal > 0.0)),
        },
        "analytic_target_bounds_px": [float(value) for value in expected_bounds],
        "case_results": [],
        "artifacts": [],
    }
    started = time.time()
    speos = None
    project = None
    analyzer_hdr_images: dict[int, np.ndarray] = {}
    analyzer_irradiance_xmp_paths: dict[int, Path] = {}
    try:
        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.simple_scattering_surface import (
            SimpleScatteringMode,
            SimpleScatteringSurfaceFile,
        )
        from ansys.speos.core.kernel.job import ProtoJob
        from ansys.speos.core.sensor import SensorCamera
        from ansys.speos.core.simulation import SimulationInverse
        from ansys.speos.core.source import SourceSurface
        from google.protobuf.json_format import MessageToDict

        report["software"] = {
            "ansys_release": config["ansys_release"],
            "ansys_speos_core_version": core.__version__,
            "python": platform.python_version(),
        }
        SimpleScatteringSurfaceFile(
            description="PolyCamera camera-analyzer-smoke context black absorber",
            mode=SimpleScatteringMode.reflection,
            absorption=100.0,
            lambertian=0.0,
            gaussian=0.0,
        ).save(material_path)
        report["artifacts"].append(artifact_metadata(material_path, "context_black_material"))
        report["last_completed_stage"] = "context_material_written"

        speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
        report["last_completed_stage"] = "rpc_launched"
        camera_config = config["camera"]
        analyzer_config = config["detector_analyzer"]
        camera_x = normalized(camera_config["axis_x_world"])
        camera_y = normalized(camera_config["axis_y_world"])
        camera_z = normalized(camera_config["axis_z_world"])
        analyzer_center = np.asarray(camera_config["origin_world_mm"], dtype=float) + float(
            analyzer_config["plane_center_offset_scene_side_mm"]
        ) * camera_z

        for angle in analyzer_config["angles_deg"]:
            angle = int(angle)
            case_started = time.time()
            case_id = f"A{angle:03d}"
            case_dir = artifact_dir / case_id
            case_dir.mkdir()
            case_result: dict[str, Any] = {
                "case_id": case_id,
                "analyzer_angle_deg": angle,
                "execution_status": "not_run",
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
                    raise RuntimeError(
                        f"TT03 context topology differs from the frozen contract: {context_summary}"
                    )

                context_property = project.create_optical_property(name="OP_CONTEXT_BLACK")
                context_property.set_volume_none()
                context_property.set_surface_library().file_uri = material_path
                context_property.geometries = context_bodies
                context_property.commit()

                target_body = add_mesh_body(
                    project.root_part,
                    "TARGET_STAIR_CAMERA_ANALYZER_SMOKE",
                    geometry,
                )
                analyzer_face = add_oriented_rectangle(
                    project.root_part,
                    f"DETECTOR_ANALYZER_{case_id}",
                    analyzer_center,
                    camera_x,
                    camera_y,
                    camera_z,
                    analyzer_config["plane_size_mm"],
                )
                project.root_part.commit()

                definition = analyzer_config["definitions"][str(angle)]
                parameter_path = parameter_paths[definition["parameter_file_key"]]
                configure_polarizer(
                    project=project,
                    face=analyzer_face,
                    name=f"OP_DETECTOR_ANALYZER_{case_id}",
                    center=analyzer_center,
                    x_axis=camera_x,
                    y_axis=camera_y,
                    normal=camera_z,
                    size_mm=analyzer_config["plane_size_mm"],
                    plugin_path=plugin_path,
                    parameter_path=parameter_path,
                    mapping_rotation_deg=float(definition["mapping_rotation_deg"]),
                )

                source = project.create_source(
                    name="SOURCE_TARGET_SELF_EMISSIVE",
                    feature_type=SourceSurface,
                )
                source.set_exitance_constant().geometries = [
                    (face, False) for face in target_body.faces
                ]
                source.flux.set_radiant()
                source.flux.value = float(config["scene"]["source_radiant_flux_w"])
                source.spectrum.set_library().file_uri = dependencies["source_spectrum"]
                source.commit()

                result_name = output["camera_result_name_pattern"].format(angle=angle)
                camera = project.create_sensor(name=result_name, feature_type=SensorCamera)
                camera.distortion_file_uri = dependencies["camera_distortion"]
                camera.focal_length = float(camera_config["field_matched_focal_length_mm"])
                camera.imager_distance = float(camera_config["field_matched_focal_length_mm"])
                camera.f_number = float(camera_config["f_number"])
                camera.horz_pixel = int(camera_config["render_resolution_px"][0])
                camera.vert_pixel = int(camera_config["render_resolution_px"][1])
                camera.width = float(camera_config["active_raster_mm"][0])
                camera.height = float(camera_config["active_raster_mm"][1])
                camera.axis_system = [
                    *[float(value) for value in camera_config["origin_world_mm"]],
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

                simulation = project.create_simulation(
                    name=f"V7_TT03_CAMERA_ANALYZER_{case_id}",
                    feature_type=SimulationInverse,
                )
                simulation.source_paths = [source]
                simulation.sensor_paths = [camera]
                simulation.stop_condition_passes_number = int(
                    config["solver"]["stop_condition_passes"]
                )
                simulation.number_of_gathering_rays_per_source = int(
                    config["solver"]["number_of_gathering_rays_per_source"]
                )
                simulation.max_impact = int(config["solver"]["max_impacts"])
                simulation.commit()
                results = simulation.compute_CPU(threads_number=int(config["solver"]["threads"]))
                if simulation.job_link is None:
                    raise RuntimeError("Speos compute returned without a job link")
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                case_result["solver_job_state"] = state
                if state != "FINISHED":
                    native_error = simulation.job_link.get_error()
                    case_result["solver_job_error"] = MessageToDict(
                        native_error,
                        preserving_proto_field_name=True,
                    )
                    raise RuntimeError(f"Speos job ended in state {state}")

                result_paths: list[Path] = []
                for result in results:
                    if not result.HasField("path"):
                        raise RuntimeError("Speos returned a non-local result")
                    source_path = Path(result.path)
                    destination = case_dir / source_path.name
                    if source_path.resolve() != destination.resolve():
                        shutil.copyfile(source_path, destination)
                    result_paths.append(destination)
                png_paths = [path for path in result_paths if path.suffix.lower() == ".png"]
                hdr_paths = [path for path in result_paths if path.suffix.lower() == ".hdr"]
                html_paths = [path for path in result_paths if path.suffix.lower() == ".html"]
                irradiance_xmp_paths = [
                    path
                    for path in result_paths
                    if path.name.lower().endswith(".irradiance.xmp")
                ]
                if (
                    len(png_paths) != 1
                    or len(hdr_paths) != 1
                    or len(html_paths) != 1
                    or len(irradiance_xmp_paths) != 1
                ):
                    raise RuntimeError(
                        f"case {case_id} expected one PNG, HDR, irradiance XMP and HTML, got "
                        f"{[path.name for path in result_paths]}"
                    )
                case_artifacts = []
                for path in result_paths:
                    artifact_kind = path.suffix[1:].lower()
                    if path.name.lower().endswith(".irradiance.xmp"):
                        artifact_kind = "irradiance_xmp"
                    elif path.suffix.lower() == ".xmp":
                        artifact_kind = "camera_xmp"
                    case_artifacts.append(
                        artifact_metadata(path, f"analyzer_{case_id.lower()}_{artifact_kind}")
                    )
                case_result["artifacts"] = case_artifacts
                report["artifacts"].extend(case_artifacts)

                header = png_header(png_paths[0])
                if (
                    header["width_px"] != expected_shape[1]
                    or header["height_px"] != expected_shape[0]
                    or header["bit_depth"] != int(config["acceptance"]["expected_png_bit_depth"])
                ):
                    raise RuntimeError(f"case {case_id} PNG header differs: {header}")
                png_pixels = png_rgb16(png_paths[0])
                hdr_pixels = radiance_hdr_rgb(hdr_paths[0])
                if hdr_pixels.shape != expected_shape or not np.all(np.isfinite(hdr_pixels)):
                    raise RuntimeError(f"case {case_id} HDR shape or finiteness differs")
                channel_delta = float(np.ptp(hdr_pixels.astype(np.float64), axis=2).max())
                if channel_delta > float(
                    config["acceptance"]["maximum_monochromatic_hdr_channel_delta"]
                ):
                    raise RuntimeError(f"case {case_id} monochromatic HDR channels differ")
                hdr_nonzero = np.max(hdr_pixels, axis=2) > 0.0
                png_nonzero = np.max(png_pixels, axis=2) > 0
                png_outside_hdr_count = int(np.count_nonzero(png_nonzero & ~hdr_nonzero))
                png_quantized_away_count = int(np.count_nonzero(hdr_nonzero & ~png_nonzero))
                if png_outside_hdr_count:
                    raise RuntimeError(f"case {case_id} PNG has signal outside HDR support")
                nonzero_count = int(np.count_nonzero(hdr_nonzero))
                if nonzero_count < int(
                    config["acceptance"]["minimum_analyzer_nonzero_pixel_count"]
                ):
                    raise RuntimeError(f"case {case_id} has insufficient image signal")
                png_quantized_away_fraction = png_quantized_away_count / nonzero_count
                if png_quantized_away_fraction > float(
                    config["acceptance"]["maximum_png_quantized_away_hdr_fraction"]
                ):
                    raise RuntimeError(
                        f"case {case_id} PNG quantizes too much HDR support to zero: "
                        f"{png_quantized_away_fraction}"
                    )
                rows, columns = np.nonzero(hdr_nonzero)
                observed_bounds = np.asarray(
                    [columns.min(), rows.min(), columns.max(), rows.max()], dtype=float
                )
                projection_errors = np.abs(observed_bounds - expected_bounds)
                if float(projection_errors.max()) > float(
                    config["acceptance"]["maximum_analyzer_projection_edge_error_px"]
                ):
                    raise RuntimeError(
                        f"case {case_id} bounds differ from projection: {projection_errors.tolist()}"
                    )

                hdr_preview_image = hdr_pixels[:, :, 0].copy()
                integrated_hdr_preview_signal = float(
                    hdr_preview_image.sum(dtype=np.float64)
                )

                solver_metrics = inverse_solver_report_metrics(html_paths[0])
                expected_scene = {
                    "source_count": 1,
                    "geometry_body_count": config["acceptance"]["expected_scene_body_count"],
                    "geometry_face_count": config["acceptance"]["expected_scene_face_count"],
                    "geometry_triangle_count": config["acceptance"][
                        "expected_scene_triangle_count"
                    ],
                }
                if any(solver_metrics[key] != value for key, value in expected_scene.items()):
                    raise RuntimeError(
                        f"case {case_id} inverse report scene differs: {solver_metrics}"
                    )
                if solver_metrics["passes"] != int(config["solver"]["stop_condition_passes"]):
                    raise RuntimeError(f"case {case_id} inverse pass count differs")
                if solver_metrics["total_errors"] != 0:
                    raise RuntimeError(f"case {case_id} inverse report contains errors")
                html_text = html_paths[0].read_text(encoding="utf-8")
                required_tokens = [
                    f"DETECTOR_ANALYZER_{case_id}",
                    plugin_path.stem,
                    parameter_path.name,
                    result_name,
                ]
                if any(token not in html_text for token in required_tokens):
                    raise RuntimeError(f"case {case_id} HTML omits an active analyzer token")

                analyzer_hdr_images[angle] = hdr_preview_image
                analyzer_irradiance_xmp_paths[angle] = irradiance_xmp_paths[0]
                case_result.update(
                    {
                        "execution_status": "completed",
                        "acceptance_status": "pending_irradiance_extraction",
                        "parameter_file": str(parameter_path),
                        "mapping_rotation_deg": float(definition["mapping_rotation_deg"]),
                        "png": {
                            "path": repository_relative(png_paths[0], f"case {case_id} PNG"),
                            **header,
                        },
                        "hdr": {
                            "path": repository_relative(hdr_paths[0], f"case {case_id} HDR"),
                            "integrated_preview_signal": integrated_hdr_preview_signal,
                            "channel_min": [
                                float(value) for value in hdr_pixels.min(axis=(0, 1))
                            ],
                            "channel_max": [
                                float(value) for value in hdr_pixels.max(axis=(0, 1))
                            ],
                            "maximum_channel_delta": channel_delta,
                            "nonzero_pixel_count": nonzero_count,
                            "png_nonzero_pixel_count": int(np.count_nonzero(png_nonzero)),
                            "png_signal_outside_hdr_pixel_count": png_outside_hdr_count,
                            "png_quantized_away_hdr_pixel_count": png_quantized_away_count,
                            "png_quantized_away_hdr_fraction": png_quantized_away_fraction,
                            "nonzero_bounds_px": [int(value) for value in observed_bounds],
                            "projection_edge_errors_px": [
                                float(value) for value in projection_errors
                            ],
                        },
                        "irradiance_xmp": {
                            "path": repository_relative(
                                irradiance_xmp_paths[0], f"case {case_id} irradiance XMP"
                            ),
                            "sha256": sha256(irradiance_xmp_paths[0]),
                        },
                        "solver_report": solver_metrics,
                        "context_import": context_summary,
                    }
                )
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
                report["case_results"].append(case_result)
            print(f"[{case_id}] {case_result['execution_status']}", flush=True)

        angles = [int(value) for value in analyzer_config["angles_deg"]]
        report["last_completed_stage"] = "four_analyzer_simulations_completed"
        if speos is not None:
            speos.close()
            speos = None

        ordered_xmp_paths = [
            dependencies["camera_smoke_irradiance_xmp"],
            *[analyzer_irradiance_xmp_paths[angle] for angle in angles],
        ]
        extractor_npz_path = artifact_dir / output["irradiance_extractor_npz"]
        extractor_summary_path = artifact_dir / output["irradiance_extractor_summary"]
        extractor_command = [
            str(viewer_python),
            str(dependencies["camera_irradiance_extractor"]),
            *[str(path) for path in ordered_xmp_paths],
            "--npz-output",
            str(extractor_npz_path),
            "--summary-output",
            str(extractor_summary_path),
            "--viewer-directory",
            str(viewer_directory),
        ]
        extraction_started = time.time()
        extraction = subprocess.run(
            extractor_command,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        report["irradiance_extraction"] = {
            "extractor": repository_relative(
                dependencies["camera_irradiance_extractor"], "irradiance extractor"
            ),
            "viewer_python": str(viewer_python),
            "viewer_directory": str(viewer_directory),
            "return_code": extraction.returncode,
            "stdout": extraction.stdout.strip(),
            "stderr": extraction.stderr.strip(),
            "duration_seconds": round(time.time() - extraction_started, 3),
        }
        if extraction.returncode != 0:
            raise RuntimeError(
                "camera irradiance extraction failed: "
                f"return_code={extraction.returncode}, stderr={extraction.stderr.strip()}"
            )
        if not extractor_npz_path.is_file() or not extractor_summary_path.is_file():
            raise RuntimeError("camera irradiance extractor omitted a configured output")

        extractor_summary = load_json(extractor_summary_path)
        expected_map_shape = (len(ordered_xmp_paths), *expected_shape[:2])
        if (
            extractor_summary.get("quantity") != "camera sensor-plane irradiance"
            or extractor_summary.get("units") != "W/m^2"
            or extractor_summary.get("npz", {}).get(
                "native_xmp_to_camera_raster_transform"
            )
            != "horizontal_flip"
            or tuple(extractor_summary.get("npz", {}).get("maps_shape_case_y_x", []))
            != expected_map_shape
            or extractor_summary.get("npz", {}).get("maps_dtype") != "float32"
        ):
            raise RuntimeError("camera irradiance extractor summary differs from the contract")
        if extractor_summary["npz"]["sha256"] != sha256(extractor_npz_path):
            raise RuntimeError("camera irradiance extractor NPZ hash differs from its summary")
        summary_files = extractor_summary.get("files", [])
        if len(summary_files) != len(ordered_xmp_paths):
            raise RuntimeError("camera irradiance extractor summary file count differs")
        for source_path, source_record in zip(ordered_xmp_paths, summary_files, strict=True):
            if (
                Path(source_record["path"]).resolve() != source_path.resolve()
                or source_record["sha256"] != sha256(source_path)
            ):
                raise RuntimeError(
                    f"camera irradiance extractor source provenance differs: {source_path}"
                )

        with np.load(extractor_npz_path, allow_pickle=False) as extracted:
            required_arrays = {
                "maps",
                "source_paths",
                "layer_names",
                "bounds_mm",
                "pixel_size_mm",
                "integrated_flux_w",
                "native_radiometric_flux_w",
            }
            missing_arrays = sorted(required_arrays.difference(extracted.files))
            if missing_arrays:
                raise RuntimeError(
                    "camera irradiance extractor NPZ omits arrays: "
                    + ", ".join(missing_arrays)
                )
            irradiance_maps = extracted["maps"].copy()
            extracted_source_paths = extracted["source_paths"].astype(str).tolist()
            layer_names = extracted["layer_names"].astype(str).tolist()
            bounds_mm = extracted["bounds_mm"].astype(np.float64, copy=True)
            pixel_size_mm = extracted["pixel_size_mm"].astype(np.float64, copy=True)
            integrated_flux_w = extracted["integrated_flux_w"].astype(
                np.float64, copy=True
            )
            native_flux_w = extracted["native_radiometric_flux_w"].astype(
                np.float64, copy=True
            )
        if irradiance_maps.shape != expected_map_shape or irradiance_maps.dtype != np.float32:
            raise RuntimeError(
                f"camera irradiance map shape or dtype differs: "
                f"{irradiance_maps.shape}, {irradiance_maps.dtype}"
            )
        expected_source_paths = [str(path.resolve()) for path in ordered_xmp_paths]
        if extracted_source_paths != expected_source_paths:
            raise RuntimeError("camera irradiance NPZ source order differs")
        if layer_names != ["All Sources"] * len(ordered_xmp_paths):
            raise RuntimeError("camera irradiance NPZ layer names differ")
        if (
            bounds_mm.shape != (len(ordered_xmp_paths), 4)
            or pixel_size_mm.shape != (len(ordered_xmp_paths), 2)
            or integrated_flux_w.shape != (len(ordered_xmp_paths),)
            or native_flux_w.shape != (len(ordered_xmp_paths),)
            or not np.all(np.isfinite(irradiance_maps))
            or not np.all(np.isfinite(integrated_flux_w))
            or float(irradiance_maps.min()) < 0.0
            or np.any(pixel_size_mm <= 0.0)
            or np.any(integrated_flux_w <= 0.0)
        ):
            raise RuntimeError("camera irradiance arrays fail physical or shape checks")
        pixel_area_m2 = np.prod(pixel_size_mm, axis=1) * 1e-6
        reintegrated_flux_w = irradiance_maps.sum(axis=(1, 2), dtype=np.float64) * pixel_area_m2
        if not np.allclose(reintegrated_flux_w, integrated_flux_w, rtol=1e-6, atol=1e-15):
            raise RuntimeError("camera irradiance NPZ maps do not reproduce integrated flux")
        if not np.allclose(integrated_flux_w, native_flux_w, rtol=1e-6, atol=1e-15):
            raise RuntimeError("camera irradiance integration differs from native XMP flux")

        report["artifacts"].extend(
            [
                artifact_metadata(extractor_npz_path, "camera_irradiance_extractor_npz"),
                artifact_metadata(
                    extractor_summary_path, "camera_irradiance_extractor_summary"
                ),
            ]
        )
        report["last_completed_stage"] = "irradiance_maps_extracted"

        baseline_irradiance = irradiance_maps[0]
        baseline_integrated_flux_w = float(integrated_flux_w[0])
        baseline_nonzero = baseline_irradiance > 0.0
        baseline_rows, baseline_columns = np.nonzero(baseline_nonzero)
        baseline_bounds_px = np.asarray(
            [
                baseline_columns.min(),
                baseline_rows.min(),
                baseline_columns.max(),
                baseline_rows.max(),
            ],
            dtype=float,
        )
        report["baseline"]["irradiance"] = {
            "integrated_flux_w": baseline_integrated_flux_w,
            "native_radiometric_flux_w": float(native_flux_w[0]),
            "nonzero_pixel_count": int(np.count_nonzero(baseline_nonzero)),
            "nonzero_bounds_px": [int(value) for value in baseline_bounds_px],
            "bounds_mm": [float(value) for value in bounds_mm[0]],
            "pixel_size_mm": [float(value) for value in pixel_size_mm[0]],
            "units": "W/m^2",
        }

        analyzer_images = {
            angle: irradiance_maps[index + 1] for index, angle in enumerate(angles)
        }
        analyzer_integrated_fluxes_w = [
            float(value) for value in integrated_flux_w[1:]
        ]
        analyzer_to_baseline_ratios = [
            value / baseline_integrated_flux_w for value in analyzer_integrated_fluxes_w
        ]
        irradiance_span = relative_span(analyzer_integrated_fluxes_w)
        ratio_minimum = float(
            config["acceptance"][
                "minimum_analyzer_to_baseline_integrated_irradiance_ratio"
            ]
        )
        ratio_maximum = float(
            config["acceptance"][
                "maximum_analyzer_to_baseline_integrated_irradiance_ratio"
            ]
        )
        case_result_by_angle = {
            int(result["analyzer_angle_deg"]): result for result in report["case_results"]
        }
        ratio_failures: list[str] = []
        for index, (angle, ratio) in enumerate(
            zip(angles, analyzer_to_baseline_ratios, strict=True), start=1
        ):
            image = irradiance_maps[index]
            nonzero = image > 0.0
            nonzero_count = int(np.count_nonzero(nonzero))
            if nonzero_count < int(
                config["acceptance"]["minimum_analyzer_nonzero_pixel_count"]
            ):
                raise RuntimeError(f"case A{angle:03d} has insufficient irradiance signal")
            rows, columns = np.nonzero(nonzero)
            observed_bounds = np.asarray(
                [columns.min(), rows.min(), columns.max(), rows.max()], dtype=float
            )
            projection_errors = np.abs(observed_bounds - expected_bounds)
            if float(projection_errors.max()) > float(
                config["acceptance"]["maximum_analyzer_projection_edge_error_px"]
            ):
                raise RuntimeError(
                    f"case A{angle:03d} irradiance bounds differ from projection: "
                    f"{projection_errors.tolist()}"
                )
            ratio_passed = ratio_minimum <= ratio <= ratio_maximum
            case_result = case_result_by_angle[angle]
            case_result["acceptance_status"] = "passed" if ratio_passed else "failed"
            case_result["irradiance"] = {
                "integrated_flux_w": analyzer_integrated_fluxes_w[index - 1],
                "native_radiometric_flux_w": float(native_flux_w[index]),
                "analyzer_to_baseline_integrated_flux_ratio": ratio,
                "nonzero_pixel_count": nonzero_count,
                "nonzero_bounds_px": [int(value) for value in observed_bounds],
                "projection_edge_errors_px": [float(value) for value in projection_errors],
                "bounds_mm": [float(value) for value in bounds_mm[index]],
                "pixel_size_mm": [float(value) for value in pixel_size_mm[index]],
                "units": "W/m^2",
            }
            if not ratio_passed:
                ratio_failures.append(case_result["case_id"])

        analyzer_stack = np.stack([analyzer_images[angle] for angle in angles]).astype(
            np.float32, copy=False
        )
        tile = np.asarray(analyzer_config["nominal_plugin_label_tile_deg"], dtype=np.int16)
        nominal_plugin_mosaic = np.empty(expected_shape[:2], dtype=np.float32)
        for row_offset in range(2):
            for column_offset in range(2):
                angle = int(tile[row_offset, column_offset])
                nominal_plugin_mosaic[row_offset::2, column_offset::2] = analyzer_images[angle][
                    row_offset::2, column_offset::2
                ]
        npz_path = artifact_dir / output["analyzer_npz"]
        np.savez_compressed(
            npz_path,
            analyzer_angles_deg=np.asarray(angles, dtype=np.int16),
            analyzer_stack=analyzer_stack,
            baseline_irradiance=baseline_irradiance,
            nominal_plugin_label_mosaic=nominal_plugin_mosaic,
            nominal_plugin_label_tile_deg=tile,
            units=np.asarray("W/m^2"),
            pixel_size_mm=pixel_size_mm[0],
            sensor_bounds_mm=bounds_mm[0],
            baseline_integrated_flux_w=np.asarray(
                baseline_integrated_flux_w, dtype=np.float64
            ),
            analyzer_integrated_flux_w=np.asarray(
                analyzer_integrated_fluxes_w, dtype=np.float64
            ),
            analyzer_to_baseline_integrated_flux_ratio=np.asarray(
                analyzer_to_baseline_ratios, dtype=np.float64
            ),
            source_xmp_paths=np.asarray(expected_source_paths),
            source_xmp_sha256=np.asarray([sha256(path) for path in ordered_xmp_paths]),
            native_xmp_to_camera_raster_transform=np.asarray("horizontal_flip"),
            intrinsics_render_px=np.asarray(
                camera_config["intrinsics_render_px"], dtype=np.float64
            ),
            camera_origin_world_mm=np.asarray(camera_config["origin_world_mm"], dtype=np.float64),
            camera_axes_world=np.asarray(
                [
                    camera_config["axis_x_world"],
                    camera_config["axis_y_world"],
                    camera_config["axis_z_world"],
                ],
                dtype=np.float64,
            ),
        )
        report["artifacts"].append(
            artifact_metadata(npz_path, "irradiance_analyzer_and_dofp_npz")
        )
        span_passed = irradiance_span <= float(
            config["acceptance"]["maximum_analyzer_integrated_irradiance_relative_span"]
        )
        integrated_hdr_preview_signals = [
            float(analyzer_hdr_images[angle].sum(dtype=np.float64)) for angle in angles
        ]
        report["aggregate_validation"] = {
            "angle_order_deg": angles,
            "integrated_irradiance_fluxes_w": analyzer_integrated_fluxes_w,
            "integrated_irradiance_relative_span": irradiance_span,
            "integrated_irradiance_relative_span_status": (
                "passed" if span_passed else "failed"
            ),
            "analyzer_to_baseline_integrated_irradiance_ratios": (
                analyzer_to_baseline_ratios
            ),
            "analyzer_to_baseline_ratio_failed_cases": ratio_failures,
            "hdr_preview": {
                "integrated_signals": integrated_hdr_preview_signals,
                "relative_span": relative_span(integrated_hdr_preview_signals),
                "quantitative_use": "none; camera-processed preview only",
            },
            "npz": {
                "path": repository_relative(npz_path, "analyzer NPZ"),
                "dtype": "float32",
                "analyzer_stack_shape_angle_y_x": list(analyzer_stack.shape),
                "nominal_plugin_label_mosaic_shape_y_x": list(
                    nominal_plugin_mosaic.shape
                ),
                "units": "W/m^2",
                "native_xmp_to_camera_raster_transform": "horizontal_flip",
                "camera_frame_angle_use": "none until inverse-camera Malus calibration",
            },
        }
        if ratio_failures or not span_passed:
            report["last_completed_stage"] = "four_analyzers_packaged_acceptance_failed"
            raise RuntimeError(
                "analyzer control acceptance failed: "
                f"ratio_cases={ratio_failures}, relative_span={irradiance_span}"
            )
        report["execution_status"] = "passed"
        report["last_completed_stage"] = "four_analyzers_and_dofp_validated"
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


if __name__ == "__main__":
    raise SystemExit(main())
