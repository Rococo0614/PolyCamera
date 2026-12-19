#!/usr/bin/env python3
"""Run the two-case TT03 SensorCamera source-layer contract probe."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from typing import Any

import numpy as np

from run_pyspeos_v7_camera_glass_bridge import (
    inverse_solver_report_metrics,
    merged_config as merged_glass_config,
)
from run_pyspeos_v7_camera_imaging_smoke import png_header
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
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_source_layer_probe_config_v1.json"
MODE_IDS = ("ALL_SOURCES", "BY_SOURCE")
SOURCE_IDS = ("SOURCE_SPOT_0", "SOURCE_SPOT_90")
FLAT_NPZ_FIELDS = {
    "file_indices",
    "layer_indices",
    "file_mode_ids",
    "source_paths",
    "raw_layer_names",
    "separation_mode_codes",
    "separation_modes",
    "maps_w_m2",
    "bounds_mm",
    "pixel_size_mm",
    "integrated_flux_w",
    "native_radiometric_flux_w",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def installed_files(config: dict[str, Any]) -> dict[str, Path]:
    installed = config["installed_assets"]
    return {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            f"parameter_{name}": Path(path).resolve()
            for name, path in installed["parameter_files"].items()
        },
    }


def validate_config(config: dict[str, Any]) -> None:
    scene = config["scene"]
    require(
        scene
        == {
            "polarization_case_id": "TT03_S0_A135_S1_A045",
            "turntable_station_id": "TT03",
            "commanded_angle_deg": 135.0,
            "target_geometry_id": "near_sphere_80",
            "material_id": "MAT_GLASS_NBK7_SMOOTH",
            "detector_state_id": "NONE",
            "wavelength_nm": 500.0,
            "source_feature_names": list(SOURCE_IDS),
            "source_polarizer_angles_deg": [135, 45],
        },
        "probe scene must remain at the selected TT03 N-BK7 detector-NONE anchor",
    )
    require(
        config["layer_modes"]
        == [
            {
                "mode_id": "ALL_SOURCES",
                "sensor_api_method": "set_layer_type_none",
                "expected_xmp_separation_mode": "_None",
                "expected_layer_names": ["All Sources"],
            },
            {
                "mode_id": "BY_SOURCE",
                "sensor_api_method": "set_layer_type_source",
                "expected_xmp_separation_mode": "Source",
                "expected_layer_name_set": list(SOURCE_IDS),
            },
        ],
        "probe layer modes differ from the two-case contract",
    )
    solver = config["solver"]
    require(
        solver
        == {
            "simulation_type": "inverse",
            "compute_backend": "cpu",
            "stop_condition_passes": 3,
            "number_of_gathering_rays_per_source": 16,
            "threads": 16,
            "splitting": False,
            "max_impacts": 20,
            "expected_ray_tracer_precision": "Double",
        },
        "probe solver must remain the preregistered low-cost CPU contract",
    )
    inventory = config["outputs"]["package_inventory"]
    paths = [record["path"] for record in inventory]
    roles = [record["role"] for record in inventory]
    require(len(paths) == len(set(paths)) == 14, "package inventory must contain 14 paths")
    require(len(roles) == len(set(roles)), "package inventory roles must be unique")
    for relative in paths:
        candidate = Path(relative)
        require(
            not candidate.is_absolute()
            and ".." not in candidate.parts
            and "\\" not in relative,
            f"unsafe package inventory path: {relative}",
        )


def validate_bound_evidence(
    config: dict[str, Any], dependencies: dict[str, Path]
) -> dict[str, Any]:
    camera_config = load_json(dependencies["camera_smoke_config"])
    camera_audit = load_json(dependencies["camera_smoke_audit"])
    require(camera_audit.get("execution_status") == "passed", "camera smoke did not pass")
    require(
        camera_audit["input_sha256"]["config"]
        == sha256(dependencies["camera_smoke_config"]),
        "camera smoke config binding is stale",
    )
    require(
        camera_audit["input_sha256"]["runner"]
        == sha256(dependencies["camera_smoke_runner"]),
        "camera smoke runner binding is stale",
    )

    glass_config = merged_glass_config(dependencies["glass_bridge_config_v8"])
    glass_audit = load_json(dependencies["glass_bridge_audit_v8"])
    glass_validation = load_json(dependencies["glass_bridge_validation_v1"])
    require(glass_audit.get("execution_status") == "passed", "v8 glass bridge did not pass")
    require(glass_validation.get("status") == "passed", "v8 glass validation did not pass")
    require(
        glass_validation["inputs"]["config"]["sha256"]
        == sha256(dependencies["glass_bridge_config_v8"]),
        "v8 glass validation config binding is stale",
    )
    require(
        glass_validation["inputs"]["audit"]["sha256"]
        == sha256(dependencies["glass_bridge_audit_v8"]),
        "v8 glass validation audit binding is stale",
    )
    require(
        glass_validation["inputs"]["runner"]["sha256"]
        == sha256(dependencies["glass_bridge_runner"]),
        "v8 glass validation runner binding is stale",
    )
    require(
        glass_validation["validator"]["sha256"]
        == sha256(dependencies["glass_bridge_validator"]),
        "v8 glass validator binding is stale",
    )
    require(
        glass_config["claim_boundary"] == glass_audit["claim_boundary"],
        "v8 glass claim boundary differs between config and audit",
    )

    polarization_config = merged_polarization_config(dependencies["polarization_config_v2"])
    polarization_audit = load_json(dependencies["polarization_audit_v2"])
    polarization_validation = load_json(dependencies["polarization_validation_v1"])
    require(
        polarization_audit.get("execution_status") == "passed",
        "TT03 polarization evidence did not pass",
    )
    require(
        polarization_validation.get("status") == "passed",
        "TT03 polarization validation did not pass",
    )
    for validation_key, dependency_key in (
        ("base_config", "polarization_config_v1"),
        ("config", "polarization_config_v2"),
        ("audit", "polarization_audit_v2"),
        ("manifest", "polarization_manifest_v2"),
    ):
        require(
            polarization_validation["checked"][validation_key]["sha256"]
            == sha256(dependencies[dependency_key]),
            f"polarization validation binding is stale: {validation_key}",
        )
    require(
        polarization_validation["validator"]["sha256"]
        == sha256(dependencies["polarization_validator"]),
        "polarization validator binding is stale",
    )
    require(
        polarization_audit["input_sha256"]["runner"]
        == sha256(dependencies["polarization_runner"]),
        "polarization runner binding is stale",
    )
    require(
        polarization_config["claim_boundary"] == polarization_audit["claim_boundary"],
        "polarization claim boundary differs between config and audit",
    )

    analyzer_config = load_json(dependencies["analyzer_config_v1"])
    analyzer_audit = load_json(dependencies["analyzer_audit_v1"])
    analyzer_validation = load_json(dependencies["analyzer_validation_v1"])
    require(analyzer_audit.get("execution_status") == "passed", "analyzer evidence did not pass")
    require(analyzer_validation.get("status") == "passed", "analyzer validation did not pass")
    for validation_key, dependency_key in (
        ("config", "analyzer_config_v1"),
        ("audit", "analyzer_audit_v1"),
        ("runner", "analyzer_runner"),
    ):
        require(
            analyzer_validation["inputs"][validation_key]["sha256"]
            == sha256(dependencies[dependency_key]),
            f"analyzer validation binding is stale: {validation_key}",
        )
    require(
        analyzer_validation["validator"]["sha256"]
        == sha256(dependencies["analyzer_validator"]),
        "analyzer validator binding is stale",
    )
    require(
        analyzer_config["claim_boundary"] == analyzer_audit["claim_boundary"],
        "analyzer claim boundary differs between config and audit",
    )

    scene = config["scene"]
    require(glass_audit["bridge_case"]["polarization_case_id"] == scene["polarization_case_id"], "glass anchor differs")
    require(glass_audit["bridge_case"]["target_geometry_id"] == scene["target_geometry_id"], "glass target differs")
    require(glass_audit["bridge_case"]["material_id"] == scene["material_id"], "glass material differs")
    require(glass_audit["camera"] == camera_config["camera"], "glass and camera contracts differ")
    require(
        polarization_config["experiment"]["source_ids"] == list(SOURCE_IDS),
        "polarization source IDs differ",
    )
    require(
        analyzer_validation["calibration_validation"]
        ["detector_state_to_canonical_camera_axis_angle_deg"]
        == glass_audit["detector_state_to_camera_angle_deg"],
        "analyzer mapping and v8 glass evidence differ",
    )
    return {
        "camera_imaging_smoke": {
            "engineering_status": camera_audit["engineering_status"],
            "claim_boundary": camera_audit["claim_boundary"],
            "execution_status": camera_audit["execution_status"],
        },
        "camera_glass_bridge_v8": {
            "engineering_status": glass_audit["engineering_status"],
            "claim_boundary": glass_audit["claim_boundary"],
            "execution_status": glass_audit["execution_status"],
            "validation_status": glass_validation["status"],
        },
        "tt03_dual_spot_polarization_v2": {
            "engineering_status": polarization_audit["engineering_status"],
            "claim_boundary": polarization_audit["claim_boundary"],
            "execution_status": polarization_audit["execution_status"],
            "validation_status": polarization_validation["status"],
        },
        "camera_analyzer_malus_v1": {
            "engineering_status": analyzer_audit["engineering_status"],
            "claim_boundary": analyzer_audit["claim_boundary"],
            "execution_status": analyzer_audit["execution_status"],
            "validation_status": analyzer_validation["status"],
        },
    }


def copy_case_results(results: Any, case_dir: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for result in results:
        if not result.HasField("path"):
            raise RuntimeError("Speos returned a non-local result")
        source = Path(result.path)
        lower_name = source.name.lower()
        if lower_name.endswith(".irradiance.xmp"):
            kind, destination_name = "irradiance_xmp", "camera.Irradiance.xmp"
        elif source.suffix.lower() == ".xmp":
            kind, destination_name = "camera_xmp", "camera.xmp"
        elif source.suffix.lower() == ".hdr":
            kind, destination_name = "hdr", "camera.hdr"
        elif source.suffix.lower() == ".png":
            kind, destination_name = "png", "camera.png"
        elif source.suffix.lower() == ".html":
            kind, destination_name = "html", "solver_report.html"
        else:
            raise RuntimeError(f"unexpected SensorCamera result: {source.name}")
        if kind in found:
            raise RuntimeError(f"duplicate SensorCamera result kind {kind}: {source.name}")
        destination = case_dir / destination_name
        if source.resolve() != destination.resolve():
            shutil.copyfile(source, destination)
        found[kind] = destination
    expected = {"irradiance_xmp", "camera_xmp", "hdr", "png", "html"}
    require(set(found) == expected, f"SensorCamera result kinds differ: {sorted(found)}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the dedicated configured source-layer probe package",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    validate_config(config)
    dependencies = {
        name: (REPO_ROOT / relative).resolve()
        for name, relative in config["dependencies"].items()
    }
    for name, path in dependencies.items():
        repository_relative(path, f"dependency {name}")
        require(path.is_file(), f"missing dependency {name}: {path}")
        require(
            sha256(path) == config["frozen_sha256"][name],
            f"frozen dependency hash changed for {name}",
        )
    require(
        set(config["frozen_sha256"]) == set(dependencies),
        "frozen dependency hash key set differs",
    )
    implementations = {
        name: (REPO_ROOT / relative).resolve()
        for name, relative in config["implementation_files"].items()
    }
    for name, path in implementations.items():
        repository_relative(path, f"implementation {name}")
        require(path.is_file(), f"missing implementation file {name}: {path}")
    installed = installed_files(config)
    for name, path in installed.items():
        require(path.is_file(), f"missing installed asset {name}: {path}")
        require(
            sha256(path) == config["installed_sha256"][name],
            f"installed asset hash changed for {name}",
        )
    viewer_directory = Path(config["installed_assets"]["viewer_directory"]).resolve()
    require(viewer_directory.is_dir(), f"Viewer directory is missing: {viewer_directory}")

    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    require(
        artifact_dir.parent == RESULTS_ROOT.resolve()
        and artifact_dir.name == "v7_camera_source_layer_probe_v1",
        "artifact directory is not the dedicated v1 source-layer probe package",
    )
    require(
        audit_path.parent == SPEOS_ROOT.resolve()
        and audit_path.name == "v7_camera_source_layer_probe_results_v1.json",
        "audit path is not the dedicated v1 source-layer probe audit",
    )
    repository_relative(config_path, "config")
    repository_relative(audit_path, "audit")
    repository_relative(artifact_dir, "artifact directory")

    evidence = validate_bound_evidence(config, dependencies)
    camera_contract = load_json(dependencies["camera_smoke_config"])
    camera_config = camera_contract["camera"]
    glass_config = merged_glass_config(dependencies["glass_bridge_config_v8"])
    polarization_config = merged_polarization_config(dependencies["polarization_config_v2"])
    l0_config = load_json(dependencies["l0_config"])
    experiment = polarization_config["experiment"]
    spots = l0_config["sources"]["spot_pair"]

    if artifact_dir.exists():
        if not args.overwrite:
            parser.error(f"artifact directory already exists; use --overwrite: {artifact_dir}")
        shutil.rmtree(artifact_dir)
    artifact_dir.mkdir()
    (artifact_dir / "materials").mkdir()
    cases_dir = artifact_dir / "cases"
    cases_dir.mkdir()
    for mode_id in MODE_IDS:
        (cases_dir / mode_id).mkdir()
    context_material_path = artifact_dir / output["context_material"]

    report: dict[str, Any] = {
        "audit_id": "polycamera-v7-camera-source-layer-probe-results-v1",
        "schema_version": 1,
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": repository_relative(config_path, "config"),
        "hash_convention": (
            "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
        ),
        "input_sha256": {
            "config": sha256(config_path),
            "runner": sha256(Path(__file__).resolve()),
            **{name: sha256(path) for name, path in implementations.items()},
            **{name: sha256(path) for name, path in dependencies.items()},
            **{name: sha256(path) for name, path in installed.items()},
        },
        "execution_status": "not_run",
        "last_completed_stage": "inputs_and_evidence_validated",
        "bound_evidence": evidence,
        "scene": config["scene"],
        "camera": camera_config,
        "layer_modes": config["layer_modes"],
        "solver": config["solver"],
        "acceptance": config["acceptance"],
        "case_results": [],
        "artifacts": [],
    }
    started = time.time()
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
        from ansys.speos.core.sensor import SensorCamera
        from ansys.speos.core.simulation import SimulationInverse
        from ansys.speos.core.source import SourceSurface
        from google.protobuf.json_format import MessageToDict

        report["software"] = {
            "ansys_release": config["ansys_release"],
            "ansys_speos_core_version": core.__version__,
            "solver_python": platform.python_version(),
            "solver_python_executable": sys.executable,
            "viewer_python": str(installed["viewer_python"]),
        }
        SimpleScatteringSurfaceFile(
            description="PolyCamera source-layer probe context black absorber",
            mode=SimpleScatteringMode.reflection,
            absorption=100.0,
            lambertian=0.0,
            gaussian=0.0,
        ).save(context_material_path)

        partition = load_json(dependencies["partition_manifest"])
        pose = next(
            item
            for item in partition["pose_contexts"]
            if item["turntable_station_id"] == config["scene"]["turntable_station_id"]
        )
        context_glb = dependencies["tt03_context_glb"]
        require(
            context_glb.stat().st_size == pose["file_size"]
            and sha256(context_glb) == pose["sha256"],
            "TT03 context GLB differs from the partition manifest",
        )
        target = target_records(
            config["scene"]["target_geometry_id"],
            l0_config["target_mesh"],
            float(config["scene"]["commanded_angle_deg"]),
        )
        target_speos_geometry = target_geometry(
            target, config["scene"]["target_geometry_id"]
        )
        source_frames = []
        for source_id, center_values, axis_values in zip(
            SOURCE_IDS,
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
        source_angles = config["scene"]["source_polarizer_angles_deg"]
        report["resolved_inputs"] = {
            "context_glb": pose,
            "target_geometry": {
                "triangle_count": len(target),
                "vertex_count": len(target_speos_geometry["vertices"]),
                "face_count": len(target_speos_geometry["faces"]),
                "closed_mesh_topology": target_speos_geometry["closed_mesh_topology"],
            },
            "material": {
                "refractive_index": float(experiment["nbk7_refractive_index"]),
                "bulk_absorption_per_mm": float(
                    experiment["nbk7_bulk_absorption_per_mm"]
                ),
            },
            "source_feature_names": list(SOURCE_IDS),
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
        }
        report["last_completed_stage"] = "scene_inputs_resolved"

        camera_origin = np.asarray(camera_config["origin_world_mm"], dtype=float)
        camera_x = normalized(camera_config["axis_x_world"])
        camera_y = normalized(camera_config["axis_y_world"])
        camera_z = normalized(camera_config["axis_z_world"])
        plugin_path = installed["plugin_sop"]
        parameter_paths = {
            name.removeprefix("parameter_"): path
            for name, path in installed.items()
            if name.startswith("parameter_")
        }
        speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
        report["last_completed_stage"] = "rpc_launched"
        irradiance_paths: dict[str, Path] = {}

        for mode_definition in config["layer_modes"]:
            mode_id = mode_definition["mode_id"]
            case_started = time.time()
            case_dir = cases_dir / mode_id
            case_result: dict[str, Any] = {
                "mode_id": mode_id,
                "sensor_api_method": mode_definition["sensor_api_method"],
                "execution_status": "not_run",
            }
            try:
                project = Project(speos=speos, path=context_glb)
                require(project.root_part is not None, "TT03 context import produced no root part")
                context_bodies, context_summary = imported_context(project.root_part)
                expected_context = {
                    "body_count": config["acceptance"]["expected_context_body_count"],
                    "face_count": config["acceptance"]["expected_context_face_count"],
                    "triangle_count": config["acceptance"][
                        "expected_context_triangle_count"
                    ],
                }
                require(
                    all(context_summary[key] == value for key, value in expected_context.items()),
                    f"{mode_id} TT03 context topology differs: {context_summary}",
                )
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
                polarizer_faces = []
                polarizer_centers = []
                for frame in source_frames:
                    launch_center = frame["center"] + float(
                        spots["numerical_launch_offset_mm"]
                    ) * frame["normal"]
                    source_faces.append(
                        add_rectangle_source_face(
                            project.root_part,
                            f"{frame['source_id']}_EMITTER",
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

                target_property = project.create_optical_property(
                    name="OP_MAT_GLASS_NBK7_500NM"
                )
                target_property.set_surface_opticalpolished()
                target_volume = target_property.set_volume_optic()
                target_volume.index = float(experiment["nbk7_refractive_index"])
                target_volume.absorption = float(experiment["nbk7_bulk_absorption_per_mm"])
                target_property.geometries = [target_body]
                target_property.commit()

                for frame, face, center, angle in zip(
                    source_frames,
                    polarizer_faces,
                    polarizer_centers,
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

                sources = []
                for frame, source_face in zip(source_frames, source_faces, strict=True):
                    source = project.create_source(
                        name=frame["source_id"], feature_type=SourceSurface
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

                camera = project.create_sensor(
                    name="CAMERA_SOURCE_LAYER_PROBE", feature_type=SensorCamera
                )
                camera.distortion_file_uri = dependencies["camera_distortion"]
                camera.focal_length = float(camera_config["field_matched_focal_length_mm"])
                camera.imager_distance = float(
                    camera_config["field_matched_focal_length_mm"]
                )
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
                getattr(photometric, mode_definition["sensor_api_method"])()
                photometric.set_mode_monochromatic(dependencies["camera_sensitivity"])
                wavelength_range = photometric.set_wavelengths_range()
                wavelength_range.start = 499.0
                wavelength_range.end = 501.0
                wavelength_range.sampling = 3
                camera.result_file_name = "CAMERA_SOURCE_LAYER_PROBE"
                camera.commit()

                simulation = project.create_simulation(
                    name="V7_CAMERA_SOURCE_LAYER_PROBE",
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
                simulation.splitting = bool(config["solver"]["splitting"])
                simulation.max_impact = int(config["solver"]["max_impacts"])
                simulation.commit()
                results = simulation.compute_CPU(
                    threads_number=int(config["solver"]["threads"])
                )
                require(simulation.job_link is not None, f"{mode_id} returned no job link")
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                case_result["solver_job_state"] = state
                if state != "FINISHED":
                    case_result["solver_job_error"] = MessageToDict(
                        simulation.job_link.get_error(), preserving_proto_field_name=True
                    )
                    raise RuntimeError(f"{mode_id} ended in state {state}")
                paths = copy_case_results(results, case_dir)
                metrics = inverse_solver_report_metrics(paths["html"])
                expected_scene = {
                    "source_count": 2,
                    "geometry_body_count": config["acceptance"]["expected_scene_body_count"],
                    "geometry_face_count": config["acceptance"]["expected_scene_face_count"],
                    "geometry_triangle_count": config["acceptance"][
                        "expected_scene_triangle_count"
                    ],
                }
                report_differs = (
                    metrics["compute_backend"] != "cpu"
                    or metrics["passes"] != config["solver"]["stop_condition_passes"]
                    or metrics["gathering_rays_per_source"]
                    != config["solver"]["number_of_gathering_rays_per_source"]
                    or metrics["simulation_threads"] != config["solver"]["threads"]
                    or metrics["splitting"] != config["solver"]["splitting"]
                    or metrics["ray_tracer_precision"]
                    != config["solver"]["expected_ray_tracer_precision"]
                    or metrics["total_errors"]
                    > config["acceptance"]["maximum_solver_errors"]
                    or metrics["total_error_fraction"]
                    > config["acceptance"]["maximum_solver_error_fraction"]
                    or any(metrics[key] != value for key, value in expected_scene.items())
                )
                require(not report_differs, f"{mode_id} solver report differs: {metrics}")
                header = png_header(paths["png"])
                require(
                    header["width_px"] == config["acceptance"]["expected_width_px"]
                    and header["height_px"] == config["acceptance"]["expected_height_px"]
                    and header["bit_depth"] == 16,
                    f"{mode_id} PNG header differs: {header}",
                )
                html = paths["html"].read_text(encoding="utf-8")
                required_tokens = [
                    "TARGET_PROCEDURAL_NBK7",
                    "SOURCE_SPOT_0",
                    "SOURCE_SPOT_90",
                    "SOP: Optical Polished",
                    "VOP: Optic",
                    plugin_path.stem,
                ]
                require(
                    all(token in html for token in required_tokens),
                    f"{mode_id} solver report omits a required scene token",
                )
                case_result.update(
                    {
                        "execution_status": "completed",
                        "context_import": context_summary,
                        "source_feature_names": list(SOURCE_IDS),
                        "camera_layer_configuration": {
                            "mode_id": mode_id,
                            "sensor_api_method": mode_definition["sensor_api_method"],
                        },
                        "png_header": header,
                        "irradiance_xmp": {
                            "path": repository_relative(
                                paths["irradiance_xmp"], f"{mode_id} irradiance XMP"
                            ),
                            "sha256": sha256(paths["irradiance_xmp"]),
                        },
                        "solver_report": metrics,
                    }
                )
                irradiance_paths[mode_id] = paths["irradiance_xmp"]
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
            print(f"[{mode_id}] {case_result['execution_status']}", flush=True)

        require(
            len({case["solver_report"]["main_seed_hex"] for case in report["case_results"]})
            == 2,
            "ALL_SOURCES and BY_SOURCE did not receive independent solver seeds",
        )
        report["last_completed_stage"] = "two_independently_seeded_simulations_completed"
        speos.close()
        speos = None

        extractor_npz_path = artifact_dir / output["extractor_npz"]
        extractor_summary_path = artifact_dir / output["extractor_summary"]
        extraction = subprocess.run(
            [
                str(installed["viewer_python"]),
                str(implementations["extractor"]),
                "--all-sources-xmp",
                str(irradiance_paths["ALL_SOURCES"]),
                "--by-source-xmp",
                str(irradiance_paths["BY_SOURCE"]),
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
            timeout=600,
            check=False,
        )
        report["source_layer_extraction"] = {
            "return_code": extraction.returncode,
            "stdout": extraction.stdout.strip(),
            "stderr": extraction.stderr.strip(),
        }
        if extractor_summary_path.is_file():
            extraction_summary = load_json(extractor_summary_path)
            report["observed_layer_semantics"] = {
                record["mode_id"]: {
                    "separation_mode": record["separation_mode"],
                    "layer_count": record["layer_count"],
                    "raw_names_in_native_order": record[
                        "observed_layer_names_in_native_order"
                    ],
                }
                for record in extraction_summary["files"]
            }
        require(
            extraction.returncode == 0
            and extractor_npz_path.is_file()
            and extractor_summary_path.is_file(),
            "source-layer extraction failed: "
            + (extraction.stderr.strip() or extraction.stdout.strip()),
        )
        require(
            extraction_summary["status"] == "passed"
            and extraction_summary["contract_errors"] == [],
            "extractor source-layer contract did not pass",
        )

        with np.load(extractor_npz_path, allow_pickle=False) as payload:
            require(set(payload.files) == FLAT_NPZ_FIELDS, "extractor NPZ field set differs")
            file_mode_ids = payload["file_mode_ids"].astype(str).tolist()
            raw_layer_names = payload["raw_layer_names"].astype(str).tolist()
            maps = payload["maps_w_m2"].copy()
            bounds_mm = payload["bounds_mm"].astype(np.float64, copy=True)
            pixel_size_mm = payload["pixel_size_mm"].astype(np.float64, copy=True)
            integrated_flux_w = payload["integrated_flux_w"].astype(
                np.float64, copy=True
            )
            native_flux_w = payload["native_radiometric_flux_w"].astype(
                np.float64, copy=True
            )
        expected_shape = (
            3,
            int(config["acceptance"]["expected_height_px"]),
            int(config["acceptance"]["expected_width_px"]),
        )
        require(maps.shape == expected_shape and maps.dtype == np.float32, "extractor maps differ")
        require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "extractor maps are non-physical")
        require(bounds_mm.shape == (3, 4) and pixel_size_mm.shape == (3, 2), "extractor geometry differs")
        require(np.all(bounds_mm == bounds_mm[0]) and np.all(pixel_size_mm == pixel_size_mm[0]), "layer raster geometry differs")
        pixel_area_m2 = float(np.prod(pixel_size_mm[0], dtype=np.float64) * 1e-6)
        reintegrated = maps.sum(axis=(1, 2), dtype=np.float64) * pixel_area_m2
        require(
            np.allclose(
                reintegrated,
                integrated_flux_w,
                rtol=config["acceptance"]["map_native_flux_relative_tolerance"],
                atol=config["acceptance"]["map_native_flux_absolute_tolerance_w"],
            )
            and np.allclose(
                integrated_flux_w,
                native_flux_w,
                rtol=config["acceptance"]["map_native_flux_relative_tolerance"],
                atol=config["acceptance"]["map_native_flux_absolute_tolerance_w"],
            ),
            "layer map/native integration differs",
        )
        require(np.all(integrated_flux_w > 0.0), "a selected source layer has no positive signal")

        def named_record(mode_id: str, layer_name: str) -> int:
            indices = [
                index
                for index, (mode, name) in enumerate(
                    zip(file_mode_ids, raw_layer_names, strict=True)
                )
                if mode == mode_id and name == layer_name
            ]
            require(
                len(indices) == 1,
                f"expected one name-mapped record for {mode_id}/{layer_name}, got {indices}",
            )
            return indices[0]

        all_index = named_record("ALL_SOURCES", "All Sources")
        source_indices = [named_record("BY_SOURCE", source_id) for source_id in SOURCE_IDS]
        all_sources_map = maps[all_index].copy()
        source_maps = np.stack([maps[index] for index in source_indices]).astype(
            np.float32, copy=False
        )
        source_sum_map = (source_maps[0] + source_maps[1]).astype(np.float32, copy=False)
        difference_map = (all_sources_map - source_sum_map).astype(np.float32, copy=False)
        all_integrated_flux = float(integrated_flux_w[all_index])
        all_native_flux = float(native_flux_w[all_index])
        source_integrated_flux = integrated_flux_w[source_indices]
        source_native_flux = native_flux_w[source_indices]
        source_sum_integrated_flux = float(source_integrated_flux.sum(dtype=np.float64))
        integrated_relative_difference = float(
            abs(all_integrated_flux - source_sum_integrated_flux) / all_integrated_flux
        )
        all64 = all_sources_map.astype(np.float64)
        source_sum64 = source_sum_map.astype(np.float64)
        l1_denominator = 0.5 * float(
            np.abs(all64).sum(dtype=np.float64)
            + np.abs(source_sum64).sum(dtype=np.float64)
        )
        symmetric_normalized_l1 = float(
            np.abs(all64 - source_sum64).sum(dtype=np.float64) / l1_denominator
        )
        union = (all64 > 0.0) | (source_sum64 > 0.0)
        require(int(np.count_nonzero(union)) >= 2, "aggregate/source union has too few samples")
        union_correlation = float(np.corrcoef(all64[union], source_sum64[union])[0, 1])
        require(math.isfinite(union_correlation), "aggregate/source union correlation is non-finite")
        gate_limit = float(
            config["acceptance"]
            ["maximum_all_sources_to_source_sum_integrated_relative_difference"]
        )
        require(
            integrated_relative_difference <= gate_limit,
            "ALL_SOURCES/source-sum integrated relative difference failed: "
            f"{integrated_relative_difference} > {gate_limit}",
        )

        final_npz_path = artifact_dir / output["final_npz"]
        np.savez_compressed(
            final_npz_path,
            all_sources_map_w_m2=all_sources_map,
            source_maps_w_m2=source_maps,
            source_sum_map_w_m2=source_sum_map,
            difference_map_w_m2=difference_map,
            all_sources_integrated_flux_w=np.asarray(
                all_integrated_flux, dtype=np.float64
            ),
            all_sources_native_flux_w=np.asarray(all_native_flux, dtype=np.float64),
            source_integrated_flux_w=source_integrated_flux.astype(np.float64),
            source_native_flux_w=source_native_flux.astype(np.float64),
            source_sum_integrated_flux_w=np.asarray(
                source_sum_integrated_flux, dtype=np.float64
            ),
            difference_integrated_flux_w=np.asarray(
                all_integrated_flux - source_sum_integrated_flux, dtype=np.float64
            ),
            source_ids=np.asarray(SOURCE_IDS),
            source_polarizer_angles_deg=np.asarray(source_angles, dtype=np.int16),
            units=np.asarray("W/m^2"),
            pixel_size_mm=pixel_size_mm[0],
            sensor_bounds_mm=bounds_mm[0],
            intrinsics_render_px=np.asarray(
                camera_config["intrinsics_render_px"], dtype=np.float64
            ),
            camera_origin_world_mm=np.asarray(
                camera_config["origin_world_mm"], dtype=np.float64
            ),
            camera_axes_world=np.asarray(
                [
                    camera_config["axis_x_world"],
                    camera_config["axis_y_world"],
                    camera_config["axis_z_world"],
                ],
                dtype=np.float64,
            ),
            native_xmp_to_camera_raster_transform=np.asarray("horizontal_flip"),
        )
        expected_inventory = [record["path"] for record in output["package_inventory"]]
        observed_inventory = sorted(
            str(path.relative_to(artifact_dir)).replace("\\", "/")
            for path in artifact_dir.rglob("*")
            if path.is_file()
        )
        require(
            observed_inventory == sorted(expected_inventory),
            f"package inventory differs: {observed_inventory}",
        )
        report["artifacts"] = [
            artifact_metadata(artifact_dir / record["path"], record["role"])
            for record in output["package_inventory"]
        ]
        report["quantitative_validation"] = {
            "units": "W/m^2",
            "integrated_flux_units": "W",
            "native_xmp_to_camera_raster_transform": "horizontal_flip",
            "all_sources_layer_name": "All Sources",
            "observed_by_source_layer_order": report["observed_layer_semantics"][
                "BY_SOURCE"
            ]["raw_names_in_native_order"],
            "canonical_source_order": list(SOURCE_IDS),
            "canonical_source_record_indices": source_indices,
            "all_sources_integrated_flux_w": all_integrated_flux,
            "all_sources_native_flux_w": all_native_flux,
            "source_integrated_flux_w": source_integrated_flux.tolist(),
            "source_native_flux_w": source_native_flux.tolist(),
            "source_sum_integrated_flux_w": source_sum_integrated_flux,
            "difference_integrated_flux_w": all_integrated_flux
            - source_sum_integrated_flux,
            "all_sources_to_source_sum_integrated_relative_difference": (
                integrated_relative_difference
            ),
            "map_symmetric_normalized_l1_difference_diagnostic": (
                symmetric_normalized_l1
            ),
            "map_union_pearson_correlation_diagnostic": union_correlation,
            "map_union_pixel_count": int(np.count_nonzero(union)),
            "positive_pixel_count_by_canonical_source": [
                int(np.count_nonzero(image > 0.0)) for image in source_maps
            ],
            "solver_seeds_by_mode": {
                case["mode_id"]: case["solver_report"]["main_seed_hex"]
                for case in report["case_results"]
            },
            "acceptance_gates": [
                {
                    "gate": "all_native_layers_have_positive_integrated_signal",
                    "observed": bool(np.all(integrated_flux_w > 0.0)),
                    "comparator": "eq",
                    "threshold": True,
                    "status": "passed",
                },
                {
                    "gate": "map_to_native_flux_integration",
                    "observed_maximum_relative_difference": float(
                        np.max(
                            np.abs(integrated_flux_w - native_flux_w)
                            / native_flux_w
                        )
                    ),
                    "comparator": "lte",
                    "threshold": config["acceptance"]
                    ["map_native_flux_relative_tolerance"],
                    "status": "passed",
                },
                {
                    "gate": "all_sources_to_source_sum_integrated_relative_difference",
                    "observed": integrated_relative_difference,
                    "comparator": "lte",
                    "threshold": gate_limit,
                    "status": "passed",
                },
            ],
            "final_npz": {
                "path": repository_relative(final_npz_path, "final probe NPZ"),
                "all_sources_shape_y_x": list(all_sources_map.shape),
                "source_maps_shape_source_y_x": list(source_maps.shape),
            },
        }
        report["execution_status"] = "passed"
        report["last_completed_stage"] = "source_layer_contract_and_linear_sum_validated"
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
