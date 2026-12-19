#!/usr/bin/env python3
"""Run the five-case TT03 polarized N-BK7 inverse-camera bridge."""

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
    png_header,
    png_rgb16,
    radiance_hdr_rgb,
    target_projection_bounds_px,
    validate_config as validate_camera_config,
)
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
    target_geometry,
    target_records,
    write_json,
)
from run_pyspeos_v7_tt03_dual_spot_polarization import (
    add_oriented_rectangle,
    configure_polarizer,
    merged_config as merged_polarization_config,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_glass_bridge_config_v8.json"
CANONICAL_ANGLES = [0, 45, 90, 135]


def inverse_solver_report_metrics(path: Path) -> dict[str, Any]:
    """Parse inverse reports whose duration may include minutes."""

    html = path.read_text(encoding="utf-8")

    def table_integer(label: str) -> int:
        match = re.search(rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", html, re.I)
        if match is None:
            raise RuntimeError(f"Speos inverse HTML is missing integer metric: {label}")
        return int(match.group(1).replace(",", ""))

    def list_integer(label: str) -> int:
        match = re.search(rf"<li>{re.escape(label)}:\s*([\d,]+)</li>", html, re.I)
        if match is None:
            raise RuntimeError(f"Speos inverse HTML is missing list metric: {label}")
        return int(match.group(1).replace(",", ""))

    seed = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", html)
    duration = re.search(
        r"<th>Total duration</th>\s*<td>(?:(\d+) min )?([\d,]+) sec",
        html,
        re.I,
    )
    total_errors = re.search(
        r"<th>Total number of errors</th>\s*<td>([\d,]+)\s*\(([\d.]+)%\)",
        html,
        re.I,
    )
    pixel_block = re.search(
        r"Pixels per body</button>\s*<div class=\"content\">\s*<ul>(.*?)</ul>",
        html,
        re.I | re.S,
    )
    splitting = re.search(r"<th>Splitting</th>\s*<td>(.*?)</td>", html, re.I | re.S)
    simulation_threads = re.search(
        r"<th>Total number of simulation threads</th>\s*<td>([\d,]+)", html, re.I
    )
    equivalent_cpu_passes = re.search(
        r"<th>Equivalent CPU passes</th>\s*<td>([\d,]+)", html, re.I
    )
    emitted_photons = re.search(
        r"<th>Number of emitted photons</th>\s*<td>([\d,]+)", html, re.I
    )
    ray_tracer_precision = re.search(
        r"<th>Ray tracer precision</th>\s*<td>([^<]+)</td>", html, re.I
    )
    is_gpu = "GPU informations" in html
    if duration is None or total_errors is None or ray_tracer_precision is None:
        raise RuntimeError("Speos inverse HTML is missing duration, errors, or precision data")
    if not is_gpu and (seed is None or pixel_block is None or splitting is None):
        raise RuntimeError("Speos inverse HTML is missing seed, duration, or pixels-per-body data")
    pixels_per_body = (
        {
            name.strip(): float(count.replace(",", ""))
            for name, count in re.findall(
                r"<li>([^<:]+):\s*([\d,.]+)</li>", pixel_block.group(1)
            )
        }
        if pixel_block is not None
        else {}
    )
    minutes = int(duration.group(1) or 0)
    seconds = int(duration.group(2).replace(",", ""))
    return {
        "compute_backend": "gpu" if is_gpu else "cpu",
        "passes": None if is_gpu else list_integer("Number of passes"),
        "equivalent_cpu_passes": (
            int(equivalent_cpu_passes.group(1).replace(",", ""))
            if equivalent_cpu_passes is not None
            else None
        ),
        "emitted_photons": (
            int(emitted_photons.group(1).replace(",", ""))
            if emitted_photons is not None
            else None
        ),
        "total_errors": int(total_errors.group(1).replace(",", "")),
        "total_error_fraction": float(total_errors.group(2)) / 100.0,
        "source_count": table_integer("Number of sources"),
        "geometry_body_count": table_integer("Number of bodies"),
        "geometry_face_count": table_integer("Number of faces"),
        "geometry_triangle_count": table_integer("Number of triangles"),
        "gathering_rays_per_source": (
            None if is_gpu else table_integer("Number of gathering rays per source")
        ),
        "simulation_threads": (
            int(simulation_threads.group(1).replace(",", ""))
            if simulation_threads is not None
            else None
        ),
        "total_duration_seconds": 60 * minutes + seconds,
        "pixels_per_body": pixels_per_body,
        "main_seed_hex": seed.group(1).lower() if seed is not None else None,
        "ray_tracer_precision": ray_tracer_precision.group(1).strip(),
        "splitting": "\u2714" in splitting.group(1) if splitting is not None else None,
    }


def merged_config(path: Path) -> dict[str, Any]:
    override = load_json(path)
    base_record = override.pop("base_config", None)
    if base_record is None:
        return override
    base_path = (REPO_ROOT / base_record).resolve()
    repository_relative(base_path, "base glass-bridge config")
    if not base_path.is_file():
        raise ValueError(f"base glass-bridge config does not exist: {base_path}")

    def merge(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        result = dict(base)
        for key, value in update.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = merge(result[key], value)
            else:
                result[key] = value
        return result

    return merge(merged_config(base_path), override)


def validate_config(config: dict[str, Any], camera_contract: dict[str, Any]) -> None:
    validate_camera_config(camera_contract)
    bridge = config["bridge_case"]
    if (
        bridge["turntable_station_id"] != "TT03"
        or float(bridge["commanded_angle_deg"]) != 135.0
        or bridge["target_geometry_id"] != "near_sphere_80"
        or bridge["material_id"] != "MAT_GLASS_NBK7_SMOOTH"
        or bridge["polarization_case_id"] != "TT03_S0_A135_S1_A045"
        or [bridge["spot_0_angle_deg"], bridge["spot_1_angle_deg"]] != [135, 45]
    ):
        raise ValueError("glass bridge must remain anchored to the selected TT03 sphere state")
    detector_ids = [state["state_id"] for state in config["detector_states"]]
    if detector_ids != ["NONE", "DA000", "DA045", "DA090", "DA135"]:
        raise ValueError("detector states must remain ordered NONE/DA000/DA045/DA090/DA135")
    mapping = config["expected_detector_state_to_camera_angle_deg"]
    if sorted(int(value) for value in mapping.values()) != CANONICAL_ANGLES:
        raise ValueError("expected detector calibration mapping must be bijective")
    if config["camera_frame_dofp_tile_deg"] != [[90, 45], [135, 0]]:
        raise ValueError("camera-frame DoFP tile must remain [[90,45],[135,0]]")


def artifact_kind(path: Path) -> str:
    if path.name.lower().endswith(".irradiance.xmp"):
        return "irradiance_xmp"
    if path.suffix.lower() == ".xmp":
        return "camera_xmp"
    return path.suffix.lower().lstrip(".")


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the dedicated configured camera-glass-bridge result directory",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = merged_config(config_path)
    dependencies = {
        name: (REPO_ROOT / value).resolve() for name, value in config["dependencies"].items()
    }
    missing = [name for name, path in dependencies.items() if not path.is_file()]
    if missing:
        parser.error("missing dependencies: " + ", ".join(missing))
    for name, expected in config["frozen_sha256"].items():
        observed = sha256(dependencies[name])
        if observed != expected:
            parser.error(f"frozen dependency hash changed for {name}: {observed} != {expected}")

    camera_contract = load_json(dependencies["camera_smoke_config"])
    validate_config(config, camera_contract)
    camera_config = camera_contract["camera"]
    polarization_config = merged_polarization_config(dependencies["polarization_config_v2"])
    l0_config = load_json(dependencies["l0_config"])

    camera_audit = load_json(dependencies["camera_smoke_audit"])
    if (
        camera_audit.get("execution_status") != "passed"
        or camera_audit["input_sha256"]["config"]
        != sha256(dependencies["camera_smoke_config"])
    ):
        parser.error("camera image-formation smoke is not current and passed")
    polarization_audit = load_json(dependencies["polarization_audit"])
    if (
        polarization_audit.get("execution_status") != "passed"
        or polarization_audit["input_sha256"]["config"]
        != sha256(dependencies["polarization_config_v2"])
        or polarization_audit["input_sha256"]["runner"]
        != sha256(dependencies["polarization_runner"])
    ):
        parser.error("TT03 dual-spot polarization v2 evidence is not current and passed")
    polarization_validation = load_json(dependencies["polarization_validation"])
    if (
        polarization_validation.get("status") != "passed"
        or polarization_validation["checked"]["audit"]["sha256"]
        != sha256(dependencies["polarization_audit"])
        or polarization_validation["checked"]["manifest"]["sha256"]
        != sha256(dependencies["polarization_manifest"])
        or polarization_validation["validator"]["sha256"]
        != sha256(dependencies["polarization_validator"])
    ):
        parser.error("independent TT03 polarization validation is not current and passed")
    calibration_audit = load_json(dependencies["analyzer_calibration_audit"])
    if (
        calibration_audit.get("execution_status") != "passed"
        or calibration_audit["input_sha256"]["config"]
        != sha256(dependencies["analyzer_calibration_config"])
        or calibration_audit["input_sha256"]["runner"]
        != sha256(dependencies["analyzer_calibration_runner"])
    ):
        parser.error("inverse-camera analyzer calibration is not current and passed")
    calibration_validation = load_json(dependencies["analyzer_calibration_validation"])
    if (
        calibration_validation.get("status") != "passed"
        or calibration_validation["inputs"]["audit"]["sha256"]
        != sha256(dependencies["analyzer_calibration_audit"])
        or calibration_validation["validator"]["sha256"]
        != sha256(dependencies["analyzer_calibration_validator"])
    ):
        parser.error("independent analyzer calibration validation is not current and passed")
    calibrated_mapping = calibration_validation["calibration_validation"][
        "detector_state_to_canonical_camera_axis_angle_deg"
    ]
    expected_mapping = {
        key: int(value)
        for key, value in config["expected_detector_state_to_camera_angle_deg"].items()
    }
    if calibrated_mapping != expected_mapping:
        parser.error(
            f"calibrated detector mapping differs: {calibrated_mapping} != {expected_mapping}"
        )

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
        **{f"parameter_{name}": path for name, path in parameter_paths.items()},
    }
    missing_installed = [name for name, path in installed_files.items() if not path.is_file()]
    if missing_installed or not viewer_directory.is_dir():
        parser.error("missing installed glass-bridge assets: " + ", ".join(missing_installed))

    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"v7_camera_glass_bridge_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated camera-glass-bridge result child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "v7_camera_glass_bridge_results_"
    ):
        parser.error("audit must be a versioned camera-glass-bridge JSON in speos")
    repository_relative(config_path, "config")
    repository_relative(audit_path, "audit")
    repository_relative(artifact_dir, "artifact directory")

    partition = load_json(dependencies["partition_manifest"])
    pose = next(
        item
        for item in partition["pose_contexts"]
        if item["turntable_station_id"] == config["bridge_case"]["turntable_station_id"]
    )
    context_glb = dependencies["tt03_context_glb"]
    if context_glb.stat().st_size != pose["file_size"] or sha256(context_glb) != pose["sha256"]:
        parser.error("TT03 context GLB differs from the partition manifest")

    bridge = config["bridge_case"]
    target = target_records(
        bridge["target_geometry_id"],
        l0_config["target_mesh"],
        float(bridge["commanded_angle_deg"]),
    )
    target_speos_geometry = target_geometry(target, bridge["target_geometry_id"])
    expected_bounds = np.asarray(
        target_projection_bounds_px(target_speos_geometry["vertices"], camera_config),
        dtype=float,
    )
    experiment = polarization_config["experiment"]
    spots = l0_config["sources"]["spot_pair"]
    source_angles = [int(bridge["spot_0_angle_deg"]), int(bridge["spot_1_angle_deg"])]
    source_frames = []
    for source_id, center_values, axis_values in zip(
        experiment["source_ids"],
        spots["centers_world_mm"],
        spots["emission_axes_world"],
        strict=True,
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
    source_exponent = math.log(0.5) / math.log(
        math.cos(math.radians(float(spots["half_power_half_angle_deg"])))
    )

    if artifact_dir.exists():
        if not args.overwrite:
            parser.error(f"artifact directory already exists; use --overwrite: {artifact_dir}")
        shutil.rmtree(artifact_dir)
    artifact_dir.mkdir(parents=True)
    cases_dir = artifact_dir / "cases"
    cases_dir.mkdir()
    context_material_path = artifact_dir / output["context_material"]
    context_material_path.parent.mkdir(parents=True)

    report: dict[str, Any] = {
        "audit_id": config.get(
            "audit_id", "polycamera-v7-camera-glass-bridge-results-v1"
        ),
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
        "bridge_case": bridge,
        "camera": camera_config,
        "detector_states": config["detector_states"],
        "detector_state_to_camera_angle_deg": calibrated_mapping,
        "camera_frame_dofp_tile_deg": config["camera_frame_dofp_tile_deg"],
        "solver": config["solver"],
        "acceptance": config["acceptance"],
        "analytic_target_bounds_px": expected_bounds.tolist(),
        "resolved_inputs": {
            "context_glb": pose,
            "target_geometry": {
                "triangle_count": len(target),
                "vertex_count": len(target_speos_geometry["vertices"]),
                "face_count": len(target_speos_geometry["faces"]),
                "closed_mesh_topology": target_speos_geometry["closed_mesh_topology"],
            },
            "material": {
                "refractive_index": float(experiment["nbk7_refractive_index"]),
                "bulk_absorption_per_mm": float(experiment["nbk7_bulk_absorption_per_mm"]),
            },
            "source_frames": [
                {
                    "source_id": frame["source_id"],
                    "center_world_mm": frame["center"].tolist(),
                    "axis_x_world": frame["x_axis"].tolist(),
                    "axis_y_world": frame["y_axis"].tolist(),
                    "emission_axis_world": frame["normal"].tolist(),
                    "polarizer_plugin_label_deg": angle,
                }
                for frame, angle in zip(source_frames, source_angles, strict=True)
            ],
            "source_cosine_exponent": source_exponent,
        },
        "case_results": [],
        "artifacts": [],
    }
    started = time.time()
    speos = None
    project = None
    irradiance_xmp_paths: list[Path] = []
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
            "solver_python": platform.python_version(),
            "viewer_python": str(viewer_python),
        }
        SimpleScatteringSurfaceFile(
            description="PolyCamera camera-glass-bridge context black absorber",
            mode=SimpleScatteringMode.reflection,
            absorption=100.0,
            lambertian=0.0,
            gaussian=0.0,
        ).save(context_material_path)
        report["artifacts"].append(
            artifact_metadata(context_material_path, "context_black_material")
        )
        report["last_completed_stage"] = "context_material_written"

        speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
        camera_x = normalized(camera_config["axis_x_world"])
        camera_y = normalized(camera_config["axis_y_world"])
        camera_z = normalized(camera_config["axis_z_world"])
        camera_origin = np.asarray(camera_config["origin_world_mm"], dtype=float)
        analyzer_center = camera_origin + float(
            config["detector_analyzer"]["plane_center_offset_scene_side_mm"]
        ) * camera_z
        expected_camera_shape = (
            int(camera_config["render_resolution_px"][1]),
            int(camera_config["render_resolution_px"][0]),
            3,
        )
        report["last_completed_stage"] = "rpc_launched"

        for detector_state in config["detector_states"]:
            detector_id = detector_state["state_id"]
            case_started = time.time()
            case_dir = cases_dir / detector_id
            case_dir.mkdir()
            case_result: dict[str, Any] = {
                "detector_state_id": detector_id,
                "camera_angle_deg": calibrated_mapping.get(detector_id),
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
                    raise RuntimeError(f"TT03 context topology differs: {context_summary}")
                context_property = project.create_optical_property(name="OP_CONTEXT_BLACK")
                context_property.set_volume_none()
                context_property.set_surface_library().file_uri = context_material_path
                context_property.geometries = context_bodies
                context_property.commit()

                target_body = add_mesh_body(
                    project.root_part,
                    "TARGET_PROCEDURAL_NBK7",
                    target_speos_geometry,
                )
                source_faces = []
                source_polarizer_faces = []
                source_polarizer_centers = []
                for frame in source_frames:
                    launch_center = frame["center"] + float(
                        spots["numerical_launch_offset_mm"]
                    ) * frame["normal"]
                    source_faces.append(
                        add_rectangle_source_face(
                            project.root_part,
                            f"{frame['source_id']}_POLARIZED",
                            launch_center,
                            frame["normal"],
                            spots["emitting_face_mm"],
                        )
                    )
                    polarizer_center = frame["center"] + float(
                        experiment["polarizer_center_offset_from_source_datum_mm"]
                    ) * frame["normal"]
                    source_polarizer_centers.append(polarizer_center)
                    source_polarizer_faces.append(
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
                detector_face = None
                if detector_id != "NONE":
                    detector_face = add_oriented_rectangle(
                        project.root_part,
                        f"DETECTOR_ANALYZER_{detector_id}",
                        analyzer_center,
                        camera_x,
                        camera_y,
                        camera_z,
                        config["detector_analyzer"]["plane_size_mm"],
                    )
                project.root_part.commit()

                target_property = project.create_optical_property(name="OP_MAT_GLASS_NBK7_500NM")
                target_property.set_surface_opticalpolished()
                target_volume = target_property.set_volume_optic()
                target_volume.index = float(experiment["nbk7_refractive_index"])
                target_volume.absorption = float(experiment["nbk7_bulk_absorption_per_mm"])
                target_property.geometries = [target_body]
                target_property.commit()

                for frame, face, center, angle in zip(
                    source_frames,
                    source_polarizer_faces,
                    source_polarizer_centers,
                    source_angles,
                    strict=True,
                ):
                    definition = polarization_config["polarizer_definitions"][str(angle)]
                    configure_polarizer(
                        project=project,
                        face=face,
                        name=f"OP_POLARIZER_{frame['source_id']}_A{angle:03d}",
                        center=center,
                        x_axis=frame["x_axis"],
                        y_axis=frame["y_axis"],
                        normal=frame["normal"],
                        size_mm=experiment["polarizer_size_mm"],
                        plugin_path=plugin_path,
                        parameter_path=parameter_paths[definition["parameter_file_key"]],
                        mapping_rotation_deg=float(definition["mapping_rotation_deg"]),
                    )
                if detector_face is not None:
                    configure_polarizer(
                        project=project,
                        face=detector_face,
                        name=f"OP_DETECTOR_ANALYZER_{detector_id}",
                        center=analyzer_center,
                        x_axis=camera_x,
                        y_axis=camera_y,
                        normal=camera_z,
                        size_mm=config["detector_analyzer"]["plane_size_mm"],
                        plugin_path=plugin_path,
                        parameter_path=parameter_paths[detector_state["parameter_file_key"]],
                        mapping_rotation_deg=float(detector_state["mapping_rotation_deg"]),
                    )

                sources = []
                for frame, source_face in zip(source_frames, source_faces, strict=True):
                    source = project.create_source(
                        name=f"{frame['source_id']}_POLARIZED", feature_type=SourceSurface
                    )
                    source.set_exitance_constant().geometries = [(source_face, False)]
                    source.flux.set_radiant()
                    source.flux.value = float(experiment["source_radiant_flux_each_w"])
                    source.spectrum.set_library().file_uri = dependencies["source_spectrum"]
                    intensity = source.intensity.set_cos()
                    intensity.n = source_exponent
                    intensity.total_angle = float(spots["total_angle_deg"])
                    source.commit()
                    sources.append(source)

                result_name = f"CAMERA_GLASS_BRIDGE_{detector_id}"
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

                simulation = project.create_simulation(
                    name=f"V7_CAMERA_GLASS_BRIDGE_{detector_id}",
                    feature_type=SimulationInverse,
                )
                simulation.source_paths = sources
                simulation.sensor_paths = [camera]
                simulation.stop_condition_passes_number = int(
                    config["solver"]["stop_condition_passes"]
                )
                simulation.number_of_gathering_rays_per_source = int(
                    config["solver"]["number_of_gathering_rays_per_source"]
                )
                simulation.splitting = bool(config["solver"].get("splitting", False))
                simulation.max_impact = int(config["solver"]["max_impacts"])
                simulation.commit()
                compute_backend = config["solver"].get("compute_backend", "cpu")
                if compute_backend == "gpu":
                    results = simulation.compute_GPU()
                elif compute_backend == "cpu":
                    results = simulation.compute_CPU(
                        threads_number=int(config["solver"]["threads"])
                    )
                else:
                    raise ValueError(f"unsupported compute backend: {compute_backend}")
                if simulation.job_link is None:
                    raise RuntimeError(f"{detector_id} returned without a job link")
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                case_result["solver_job_state"] = state
                if state != "FINISHED":
                    case_result["solver_job_error"] = MessageToDict(
                        simulation.job_link.get_error(), preserving_proto_field_name=True
                    )
                    raise RuntimeError(f"{detector_id} ended in state {state}")
                result_paths = copy_results(results, case_dir)
                png_paths = [path for path in result_paths if path.suffix.lower() == ".png"]
                hdr_paths = [path for path in result_paths if path.suffix.lower() == ".hdr"]
                html_paths = [path for path in result_paths if path.suffix.lower() == ".html"]
                case_xmp_paths = [
                    path
                    for path in result_paths
                    if path.name.lower().endswith(".irradiance.xmp")
                ]
                if not (
                    len(png_paths)
                    == len(hdr_paths)
                    == len(html_paths)
                    == len(case_xmp_paths)
                    == 1
                ):
                    raise RuntimeError(
                        f"{detector_id} expected one PNG, HDR, irradiance XMP and HTML"
                    )
                header = png_header(png_paths[0])
                if (
                    header["width_px"] != expected_camera_shape[1]
                    or header["height_px"] != expected_camera_shape[0]
                    or header["bit_depth"] != 16
                ):
                    raise RuntimeError(f"{detector_id} PNG header differs: {header}")
                png_pixels = png_rgb16(png_paths[0])
                hdr_pixels = radiance_hdr_rgb(hdr_paths[0])
                channel_delta = float(np.ptp(hdr_pixels.astype(np.float64), axis=2).max())
                if (
                    hdr_pixels.shape != expected_camera_shape
                    or not np.all(np.isfinite(hdr_pixels))
                    or channel_delta
                    > float(config["acceptance"]["maximum_monochromatic_hdr_channel_delta"])
                ):
                    raise RuntimeError(f"{detector_id} camera preview differs")
                metrics = inverse_solver_report_metrics(html_paths[0])
                has_analyzer = detector_id != "NONE"
                topology_prefix = "analyzer" if has_analyzer else "baseline"
                expected_scene = {
                    "source_count": 2,
                    "geometry_body_count": config["acceptance"][
                        f"expected_{topology_prefix}_scene_body_count"
                    ],
                    "geometry_face_count": config["acceptance"][
                        f"expected_{topology_prefix}_scene_face_count"
                    ],
                    "geometry_triangle_count": config["acceptance"][
                        f"expected_{topology_prefix}_scene_triangle_count"
                    ],
                }
                configured_backend = config["solver"].get("compute_backend", "cpu")
                cpu_report_differs = configured_backend == "cpu" and (
                    metrics["passes"] != int(config["solver"]["stop_condition_passes"])
                    or metrics["splitting"]
                    != bool(config["solver"].get("splitting", False))
                    or metrics["simulation_threads"] != int(config["solver"]["threads"])
                )
                gpu_report_differs = configured_backend == "gpu" and (
                    metrics["ray_tracer_precision"] != "Double"
                    or metrics["equivalent_cpu_passes"] is None
                    or metrics["emitted_photons"] is None
                )
                if (
                    metrics["compute_backend"] != configured_backend
                    or cpu_report_differs
                    or gpu_report_differs
                    or metrics["total_errors"]
                    > int(config["acceptance"]["maximum_solver_errors"])
                    or metrics["total_error_fraction"]
                    > float(
                        config["acceptance"].get(
                            "maximum_solver_error_fraction", float("inf")
                        )
                    )
                    or any(metrics[key] != value for key, value in expected_scene.items())
                ):
                    raise RuntimeError(f"{detector_id} solver report differs: {metrics}")
                artifacts = [
                    artifact_metadata(
                        path, f"glass_bridge_{detector_id.lower()}_{artifact_kind(path)}"
                    )
                    for path in result_paths
                ]
                case_result.update(
                    {
                        "execution_status": "completed",
                        "context_import": context_summary,
                        "png": {
                            "path": repository_relative(png_paths[0], f"{detector_id} PNG"),
                            "nonzero_pixel_count": int(
                                np.count_nonzero(np.max(png_pixels, axis=2) > 0)
                            ),
                            **header,
                        },
                        "hdr_preview": {
                            "path": repository_relative(hdr_paths[0], f"{detector_id} HDR"),
                            "integrated_signal": float(
                                hdr_pixels[:, :, 0].sum(dtype=np.float64)
                            ),
                            "maximum_channel_delta": channel_delta,
                        },
                        "irradiance_xmp": {
                            "path": repository_relative(
                                case_xmp_paths[0], f"{detector_id} irradiance XMP"
                            ),
                            "sha256": sha256(case_xmp_paths[0]),
                        },
                        "solver_report": metrics,
                        "artifacts": artifacts,
                    }
                )
                irradiance_xmp_paths.append(case_xmp_paths[0])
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
                report["case_results"].append(case_result)
            print(f"[{detector_id}] {case_result['execution_status']}", flush=True)

        report["last_completed_stage"] = "five_camera_simulations_completed"
        if speos is not None:
            speos.close()
            speos = None

        extractor_npz_path = artifact_dir / output["irradiance_extractor_npz"]
        extractor_summary_path = artifact_dir / output["irradiance_extractor_summary"]
        extraction = subprocess.run(
            [
                str(viewer_python),
                str(dependencies["camera_irradiance_extractor"]),
                *[str(path) for path in irradiance_xmp_paths],
                "--npz-output",
                str(extractor_npz_path),
                "--summary-output",
                str(extractor_summary_path),
                "--viewer-directory",
                str(viewer_directory),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        report["irradiance_extraction"] = {
            "return_code": extraction.returncode,
            "stdout": extraction.stdout.strip(),
            "stderr": extraction.stderr.strip(),
        }
        if (
            extraction.returncode != 0
            or not extractor_npz_path.is_file()
            or not extractor_summary_path.is_file()
        ):
            raise RuntimeError("camera irradiance extraction failed: " + extraction.stderr.strip())
        report["artifacts"].extend(
            [
                artifact_metadata(extractor_npz_path, "glass_bridge_irradiance_extractor_npz"),
                artifact_metadata(
                    extractor_summary_path, "glass_bridge_irradiance_extractor_summary"
                ),
            ]
        )

        with np.load(extractor_npz_path, allow_pickle=False) as extracted:
            maps = extracted["maps"].copy()
            integrated_flux_w = extracted["integrated_flux_w"].astype(
                np.float64, copy=True
            )
            native_flux_w = extracted["native_radiometric_flux_w"].astype(
                np.float64, copy=True
            )
            pixel_size_mm = extracted["pixel_size_mm"].astype(np.float64, copy=True)
            bounds_mm = extracted["bounds_mm"].astype(np.float64, copy=True)
            extracted_paths = extracted["source_paths"].astype(str).tolist()
        expected_map_shape = (5, expected_camera_shape[0], expected_camera_shape[1])
        if (
            maps.shape != expected_map_shape
            or maps.dtype != np.float32
            or extracted_paths != [str(path.resolve()) for path in irradiance_xmp_paths]
            or not np.all(np.isfinite(maps))
            or float(maps.min()) < 0.0
            or not np.allclose(integrated_flux_w, native_flux_w, rtol=1e-6, atol=1e-15)
        ):
            raise RuntimeError("glass-bridge irradiance arrays differ from the contract")

        detector_ids = [state["state_id"] for state in config["detector_states"]]
        raw_map_by_state = dict(zip(detector_ids, maps, strict=True))
        raw_flux_by_state = dict(zip(detector_ids, integrated_flux_w, strict=True))
        baseline_map = raw_map_by_state["NONE"]
        baseline_flux = float(raw_flux_by_state["NONE"])
        if (
            baseline_flux < float(config["acceptance"]["minimum_baseline_integrated_flux_w"])
            or int(np.count_nonzero(baseline_map > 0.0))
            < int(config["acceptance"]["minimum_baseline_nonzero_pixel_count"])
        ):
            raise RuntimeError("glass-bridge baseline signal is below its gate")
        if any(
            float(raw_flux_by_state[state_id])
            < float(config["acceptance"]["minimum_analyzer_integrated_flux_w"])
            for state_id in detector_ids[1:]
        ):
            raise RuntimeError("glass-bridge analyzer signal is below its gate")

        margin = int(config["acceptance"]["projected_target_margin_px"])
        x_min = max(0, int(math.floor(expected_bounds[0])) - margin)
        y_min = max(0, int(math.floor(expected_bounds[1])) - margin)
        x_max = min(expected_camera_shape[1] - 1, int(math.ceil(expected_bounds[2])) + margin)
        y_max = min(expected_camera_shape[0] - 1, int(math.ceil(expected_bounds[3])) + margin)
        support_validations = {}
        for state_id, image in raw_map_by_state.items():
            support = image > 0.0
            count = int(np.count_nonzero(support))
            outside = support.copy()
            outside[y_min : y_max + 1, x_min : x_max + 1] = False
            outside_fraction = int(np.count_nonzero(outside)) / count if count else 0.0
            if outside_fraction > float(
                config["acceptance"]["maximum_signal_outside_projected_target_fraction"]
            ):
                raise RuntimeError(
                    f"{state_id} signal lies outside the projected target: {outside_fraction}"
                )
            rows, columns = np.nonzero(support)
            support_validations[state_id] = {
                "nonzero_pixel_count": count,
                "nonzero_bounds_px": [
                    int(columns.min()),
                    int(rows.min()),
                    int(columns.max()),
                    int(rows.max()),
                ],
                "signal_outside_projected_target_fraction": outside_fraction,
            }

        angle_to_state = {
            int(angle): state_id for state_id, angle in calibrated_mapping.items()
        }
        canonical_stack = np.stack(
            [raw_map_by_state[angle_to_state[angle]] for angle in CANONICAL_ANGLES]
        ).astype(np.float32, copy=False)
        canonical_flux = np.asarray(
            [raw_flux_by_state[angle_to_state[angle]] for angle in CANONICAL_ANGLES],
            dtype=np.float64,
        )
        i0, i45, i90, i135 = canonical_stack
        pair_0_90 = i0 + i90
        pair_45_135 = i45 + i135
        pair_fluxes = np.asarray(
            [canonical_flux[0] + canonical_flux[2], canonical_flux[1] + canonical_flux[3]],
            dtype=np.float64,
        )
        pair_to_baseline_errors = np.abs(pair_fluxes - baseline_flux) / baseline_flux
        pair_disagreement = float(abs(pair_fluxes[0] - pair_fluxes[1]) / pair_fluxes.mean())
        if (
            float(pair_to_baseline_errors.max())
            > float(
                config["acceptance"][
                    "maximum_complementary_pair_to_baseline_integrated_relative_error"
                ]
            )
            or pair_disagreement
            > float(
                config["acceptance"]["maximum_complementary_pair_relative_disagreement"]
            )
        ):
            raise RuntimeError(
                "glass-bridge complementary analyzer pairs failed: "
                f"baseline_errors={pair_to_baseline_errors.tolist()}, "
                f"pair_disagreement={pair_disagreement}"
            )

        stokes_s0 = 0.5 * (pair_0_90 + pair_45_135)
        stokes_s1 = i0 - i90
        stokes_s2 = i45 - i135
        pixel_area_m2 = float(np.prod(pixel_size_mm[0], dtype=np.float64) * 1e-6)
        integrated_s0 = float(stokes_s0.sum(dtype=np.float64) * pixel_area_m2)
        integrated_s1 = float(stokes_s1.sum(dtype=np.float64) * pixel_area_m2)
        integrated_s2 = float(stokes_s2.sum(dtype=np.float64) * pixel_area_m2)
        integrated_dolp = math.hypot(integrated_s1, integrated_s2) / integrated_s0
        if integrated_dolp > float(config["acceptance"]["maximum_integrated_linear_dop"]):
            raise RuntimeError(f"glass-bridge integrated DoLP is nonphysical: {integrated_dolp}")
        positive_s0 = stokes_s0 > 0.0
        linear_magnitude = np.hypot(stokes_s1, stokes_s2)
        violations = positive_s0 & (
            linear_magnitude
            > stokes_s0
            * (1.0 + float(config["acceptance"]["pixel_linear_physicality_relative_tolerance"]))
        )
        violation_fraction = int(np.count_nonzero(violations)) / int(
            np.count_nonzero(positive_s0)
        )
        if violation_fraction > float(
            config["acceptance"]["maximum_pixel_linear_physicality_violation_fraction"]
        ):
            raise RuntimeError(
                f"glass-bridge pixel linear physicality violations exceed the gate: "
                f"{violation_fraction}"
            )

        convergence_validation = None
        convergence = config.get("convergence_reference")
        if convergence is not None:
            reference_audit = load_json(dependencies[convergence["audit_dependency"]])
            if (
                reference_audit.get("execution_status") != "passed"
                or reference_audit.get("bridge_case") != bridge
            ):
                raise RuntimeError("glass-bridge convergence reference audit differs")
            reference_solver = reference_audit["solver"]
            for key in (
                "simulation_type",
                "compute_backend",
                "stop_condition_passes",
                "number_of_gathering_rays_per_source",
                "threads",
                "max_impacts",
                "splitting",
            ):
                if reference_solver.get(key) != config["solver"].get(key):
                    raise RuntimeError(f"glass-bridge convergence solver differs: {key}")
            with np.load(
                dependencies[convergence["extractor_npz_dependency"]], allow_pickle=False
            ) as reference_payload:
                reference_maps = reference_payload["maps"].astype(np.float64, copy=True)
                reference_flux = reference_payload["integrated_flux_w"].astype(
                    np.float64, copy=True
                )
            if reference_maps.shape != maps.shape or reference_flux.shape != integrated_flux_w.shape:
                raise RuntimeError("glass-bridge convergence reference arrays differ")
            flux_relative_difference = np.abs(integrated_flux_w - reference_flux) / np.maximum(
                np.abs(reference_flux), np.finfo(np.float64).tiny
            )
            strong_indices = [
                detector_ids.index(state_id) for state_id in convergence["strong_state_ids"]
            ]
            weak_index = detector_ids.index(convergence["weak_state_id"])
            reference_quantitative = reference_audit["quantitative_validation"]
            dolp_difference = abs(
                integrated_dolp - float(reference_quantitative["integrated_linear_dop"])
            )
            violation_fraction_difference = abs(
                violation_fraction
                - float(reference_quantitative["linear_physicality_violation_fraction"])
            )
            normalized_l1 = []
            union_correlation = []
            for image, reference_image in zip(
                maps.astype(np.float64), reference_maps, strict=True
            ):
                denominator = 0.5 * float(
                    np.abs(image).sum(dtype=np.float64)
                    + np.abs(reference_image).sum(dtype=np.float64)
                )
                normalized_l1.append(
                    float(np.abs(image - reference_image).sum(dtype=np.float64) / denominator)
                )
                union = (image > 0.0) | (reference_image > 0.0)
                union_correlation.append(
                    float(np.corrcoef(image[union], reference_image[union])[0, 1])
                )
            if (
                float(flux_relative_difference[strong_indices].max())
                > float(convergence["maximum_strong_flux_relative_difference"])
                or float(flux_relative_difference[weak_index])
                > float(convergence["maximum_weak_flux_relative_difference"])
                or dolp_difference
                > float(convergence["maximum_integrated_dolp_absolute_difference"])
                or violation_fraction_difference
                > float(convergence["maximum_physicality_violation_fraction_difference"])
            ):
                raise RuntimeError("glass-bridge repeat convergence gates failed")
            convergence_validation = {
                "reference_audit": repository_relative(
                    dependencies[convergence["audit_dependency"]],
                    "convergence reference audit",
                ),
                "reference_extractor_npz": repository_relative(
                    dependencies[convergence["extractor_npz_dependency"]],
                    "convergence reference extractor NPZ",
                ),
                "raw_detector_state_order": detector_ids,
                "integrated_flux_relative_difference": flux_relative_difference.tolist(),
                "integrated_dolp_absolute_difference": dolp_difference,
                "physicality_violation_fraction_absolute_difference": (
                    violation_fraction_difference
                ),
                "map_symmetric_normalized_l1_difference": normalized_l1,
                "map_union_pearson_correlation": union_correlation,
            }

        tile = np.asarray(config["camera_frame_dofp_tile_deg"], dtype=np.int16)
        dofp_raw = np.empty(expected_camera_shape[:2], dtype=np.float32)
        canonical_by_angle = {
            angle: canonical_stack[index] for index, angle in enumerate(CANONICAL_ANGLES)
        }
        for row_offset in range(2):
            for column_offset in range(2):
                angle = int(tile[row_offset, column_offset])
                dofp_raw[row_offset::2, column_offset::2] = canonical_by_angle[angle][
                    row_offset::2, column_offset::2
                ]

        bridge_npz_path = artifact_dir / output["bridge_npz"]
        np.savez_compressed(
            bridge_npz_path,
            raw_detector_state_ids=np.asarray(detector_ids),
            raw_detector_maps=maps,
            raw_detector_integrated_flux_w=integrated_flux_w,
            canonical_analyzer_angles_deg=np.asarray(CANONICAL_ANGLES, dtype=np.int16),
            canonical_analyzer_stack=canonical_stack,
            canonical_analyzer_integrated_flux_w=canonical_flux,
            baseline_irradiance=baseline_map,
            stokes_s0=stokes_s0.astype(np.float32),
            stokes_s1=stokes_s1.astype(np.float32),
            stokes_s2=stokes_s2.astype(np.float32),
            integrated_stokes_w=np.asarray(
                [integrated_s0, integrated_s1, integrated_s2], dtype=np.float64
            ),
            dofp_raw=dofp_raw,
            dofp_tile_deg=tile,
            detector_state_for_canonical_angle=np.asarray(
                [angle_to_state[angle] for angle in CANONICAL_ANGLES]
            ),
            units=np.asarray("W/m^2"),
            pixel_size_mm=pixel_size_mm[0],
            sensor_bounds_mm=bounds_mm[0],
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
            artifact_metadata(bridge_npz_path, "camera_glass_bridge_npz")
        )
        report["quantitative_validation"] = {
            "units": "W/m^2",
            "integrated_stokes_units": "W",
            "raw_detector_state_order": detector_ids,
            "raw_integrated_flux_w": [float(value) for value in integrated_flux_w],
            "support_by_detector_state": support_validations,
            "canonical_angle_order_deg": CANONICAL_ANGLES,
            "detector_state_for_canonical_angle": [
                angle_to_state[angle] for angle in CANONICAL_ANGLES
            ],
            "canonical_integrated_flux_w": canonical_flux.tolist(),
            "complementary_pair_integrated_flux_w": pair_fluxes.tolist(),
            "complementary_pair_to_baseline_integrated_relative_errors": (
                pair_to_baseline_errors.tolist()
            ),
            "complementary_pair_relative_disagreement": pair_disagreement,
            "integrated_stokes_w": {
                "S0": integrated_s0,
                "S1": integrated_s1,
                "S2": integrated_s2,
            },
            "integrated_linear_dop": integrated_dolp,
            "positive_s0_pixel_count": int(np.count_nonzero(positive_s0)),
            "linear_physicality_violation_pixel_count": int(np.count_nonzero(violations)),
            "linear_physicality_violation_fraction": violation_fraction,
            "npz": {
                "path": repository_relative(bridge_npz_path, "bridge NPZ"),
                "raw_detector_maps_shape_state_y_x": list(maps.shape),
                "canonical_analyzer_stack_shape_angle_y_x": list(canonical_stack.shape),
                "dofp_raw_shape_y_x": list(dofp_raw.shape),
            },
        }
        if convergence_validation is not None:
            report["convergence_validation"] = convergence_validation
        report["execution_status"] = "passed"
        report["last_completed_stage"] = "polarized_glass_camera_bridge_validated"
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
