#!/usr/bin/env python3
"""Validate the v7 Mode A Speos overlay and deterministic scene matrix."""

from __future__ import annotations

import hashlib
from itertools import product
import json
import math
from pathlib import Path
import re
import sys
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = Path(__file__).parent / "speos" / "optical_baseline_v2.json"
MATRIX_PATH = Path(__file__).parent / "speos" / "v7_mode_a_scene_matrix_v1.json"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def require(condition: bool, message: str, failures: list[str]) -> None:
    if not condition:
        failures.append(message)


def close(actual: float, expected: float, tolerance: float = 1e-9) -> bool:
    return abs(actual - expected) <= tolerance


def nested_close(actual: Any, expected: Any, tolerance: float = 1e-9) -> bool:
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(nested_close(a, e, tolerance) for a, e in zip(actual, expected))
        )
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and close(float(actual), float(expected), tolerance)
    return actual == expected


def expected_pose_transform(angle_deg: float, origin_z_mm: float) -> list[list[float]]:
    angle_rad = math.radians(angle_deg)
    cosine = math.cos(angle_rad)
    sine = math.sin(angle_rad)
    return [
        [cosine, -sine, 0.0, 0.0],
        [sine, cosine, 0.0, 0.0],
        [0.0, 0.0, 1.0, origin_z_mm],
        [0.0, 0.0, 0.0, 1.0],
    ]


def validate_dependency_hashes(baseline: dict[str, Any], failures: list[str]) -> None:
    references = {"base_evidence": baseline["base_evidence"]}
    references.update(baseline["dependencies"])
    for dependency_id, dependency in references.items():
        path = REPO_ROOT / dependency["path"]
        if not path.is_file():
            failures.append(f"missing dependency {dependency_id}: {path}")
        elif sha256(path) != dependency["sha256"]:
            failures.append(f"stale dependency hash: {dependency_id}")

    geometry = baseline["geometry_asset"]
    geometry_path = REPO_ROOT / geometry["path"]
    if not geometry_path.is_file():
        failures.append(f"missing v7 STEP: {geometry_path}")
    elif sha256(geometry_path) != geometry["sha256"]:
        failures.append("v7 STEP hash mismatch")

    for relative_path in geometry["pose_partition"]["available_separate_step_assets"]:
        if not (REPO_ROOT / relative_path).is_file():
            failures.append(f"missing rotating-component STEP: {relative_path}")


def validate_geometry_and_datums(
    baseline: dict[str, Any],
    v7_config: dict[str, Any],
    generation: dict[str, Any],
    step_verification: dict[str, Any],
    failures: list[str],
) -> None:
    geometry = baseline["geometry_asset"]
    require(step_verification["passed"] is True, "v7 STEP verification did not pass", failures)
    require(step_verification["load_errors"] == 0, "v7 STEP has load errors", failures)
    require(
        geometry["sha256"] == step_verification["step_sha256"],
        "v7 STEP hash differs from mechanical verification",
        failures,
    )
    for key in ("source_component_count", "source_solid_body_count"):
        require(
            geometry[key] == step_verification[key],
            f"v7 geometry {key} differs from STEP verification",
            failures,
        )
    require(
        geometry["neutral_step_body_count"] == step_verification["solid_body_count"],
        "v7 neutral STEP body count differs from verification",
        failures,
    )
    require(
        nested_close(geometry["neutral_import_bounds_mm"], step_verification["bounds_mm"]),
        "v7 neutral STEP bounds differ from verification",
        failures,
    )
    require(
        geometry["speos_import_status"]
        == "authoritative_step_stl_glb_tt00_import_verified",
        "v7 authoritative-STEP bridge evidence is missing",
        failures,
    )
    require(
        geometry["pose_partition"]["status"]
        == "blocked_until_fixed_and_rotating_body_partition_is_verified",
        "v7 pose partition boundary changed",
        failures,
    )
    require(
        geometry["pose_partition"]["specimen_fixture_asset"] is None,
        "unreleased fixture asset must remain null",
        failures,
    )

    require(v7_config["index_station_count"] == 8, "v7 config must retain eight stations", failures)
    require(close(v7_config["index_increment_deg"], 45.0), "v7 index increment must be 45 deg", failures)
    require(
        close(v7_config["turntable_load_plate_top_z_mm"], -40.0),
        "v7 load-plate datum must remain z=-40 mm",
        failures,
    )
    require(generation["status"] == "complete", "v7 generation report is incomplete", failures)
    require(
        generation["checks"]["eight_equal_index_stations"] is True,
        "v7 generation report does not verify eight equal stations",
        failures,
    )

    datum_mapping = {
        "camera_interface_center_world_mm": "camera_interface_center_mm",
        "camera_c_mount_target_world_mm": "camera_c_mount_target_mm",
        "camera_view_axis_world": "camera_view_axis_world",
        "lens_front_world_mm": "lens_front_mm",
        "ring_front_target_world_mm": "ring_front_target_mm",
        "spot_luminous_centers_world_mm": "light_positions_mm",
        "spot_aim_axes_world": "light_aim_axes_world",
    }
    baseline_datums = baseline["optical_datums"]
    generated_datums = generation["optical_datums"]
    for baseline_key, report_key in datum_mapping.items():
        report_value = generation[report_key] if report_key == "light_positions_mm" else generated_datums[report_key]
        require(
            nested_close(baseline_datums[baseline_key], report_value),
            f"stale v7 optical datum: {baseline_key}",
            failures,
        )
    require(
        baseline_datums["camera_projection_center_world_mm"] is None,
        "uncalibrated camera projection center must remain null",
        failures,
    )


def validate_optical_bindings(
    baseline: dict[str, Any],
    v1: dict[str, Any],
    contract: dict[str, Any],
    failures: list[str],
) -> None:
    camera_profiles = {item["camera_profile_id"]: item for item in contract["camera_profiles"]}
    for profile_id, binding in baseline["camera_profile_bindings"].items():
        require(profile_id in camera_profiles, f"unknown camera profile binding: {profile_id}", failures)
        if profile_id not in camera_profiles:
            continue
        profile = camera_profiles[profile_id]
        for field in ("pixel_format", "exposure_us", "gain_db"):
            require(binding[field] == profile[field], f"camera profile mismatch: {profile_id}/{field}", failures)
        require(binding["camera_id"] == v1["camera"]["camera_id"], "camera ID differs from v1 evidence", failures)
        require(binding["camera_model"] == v1["camera"]["model"], "camera model differs from v1 evidence", failures)
        require(
            binding["lens_id"] == v1["lenses"]["mode_a_reference"]["lens_id"],
            "Mode A lens differs from v1 evidence",
            failures,
        )
        require(binding["resolution_px"] == v1["camera"]["resolution_px"], "camera raster mismatch", failures)
        require(close(binding["pixel_pitch_um"], v1["camera"]["pixel_pitch_um"]), "pixel pitch mismatch", failures)

    contract_lights = {item["light_state_id"]: item for item in contract["light_state_templates"]}
    ring_source_id = v1["lights"]["ring"]["source_id"]
    spot_source_ids = set(v1["lights"]["spots"]["source_ids"])
    for state_id, binding in baseline["light_state_bindings"].items():
        require(state_id in contract_lights, f"unknown light-state binding: {state_id}", failures)
        if state_id not in contract_lights:
            continue
        template = contract_lights[state_id]
        require(binding["ring_enabled"] == template["ring_enabled"], f"ring state mismatch: {state_id}", failures)
        require(
            binding["spot_channel_ids"] == template["spot_channel_ids"],
            f"spot-channel binding mismatch: {state_id}",
            failures,
        )
        require(binding["absolute_power_scale"] is None, f"L0 power scale must be null: {state_id}", failures)
        if binding["ring_enabled"]:
            require(binding["source_ids"] == [ring_source_id], "ring source ID differs from v1", failures)
        else:
            require(set(binding["source_ids"]).issubset(spot_source_ids), "unknown spot source ID", failures)

    targets = baseline["target_bindings"]
    target_definitions = v1["targets"]["geometry_definitions"]
    for target_id in targets["geometry_ids"]:
        require(target_id in target_definitions, f"unknown v1 target binding: {target_id}", failures)
    for material_id in targets["material_ids"]:
        require(material_id in v1["materials"], f"unknown v1 material binding: {material_id}", failures)
    require(targets["fixture_geometry"] is None, "unreleased fixture geometry must remain null", failures)


def validate_pose_matrix(
    baseline: dict[str, Any],
    matrix: dict[str, Any],
    contract: dict[str, Any],
    failures: list[str],
) -> list[str]:
    contract_poses = {
        item["turntable_station_id"]: float(item["commanded_angle_deg"])
        for item in contract["turntable_poses"]
    }
    matrix_poses = matrix["turntable_poses"]
    pose_ids = [item["turntable_station_id"] for item in matrix_poses]
    require(len(pose_ids) == len(set(pose_ids)), "scene matrix contains duplicate poses", failures)
    require(set(pose_ids) == set(contract_poses), "scene matrix pose set differs from acquisition contract", failures)
    require(len(pose_ids) == baseline["scene_matrix"]["expected_pose_count"], "scene matrix pose count is stale", failures)

    origin_z = float(baseline["coordinate_contract"]["turntable_rotation_origin_world_mm"][2])
    require(
        matrix["pose_transform_definition"]["rotation_origin_world_mm"]
        == baseline["coordinate_contract"]["turntable_rotation_origin_world_mm"],
        "scene matrix rotation origin differs from baseline",
        failures,
    )
    require(
        matrix["pose_transform_definition"]["rotation_axis_world"]
        == baseline["coordinate_contract"]["turntable_rotation_axis_world"],
        "scene matrix rotation axis differs from baseline",
        failures,
    )
    for pose in matrix_poses:
        pose_id = pose["turntable_station_id"]
        expected_angle = contract_poses.get(pose_id)
        if expected_angle is None:
            continue
        require(close(float(pose["commanded_angle_deg"]), expected_angle), f"angle mismatch: {pose_id}", failures)
        require(
            nested_close(pose["T_W_T"], expected_pose_transform(expected_angle, origin_z), 1e-8),
            f"invalid T_W_T transform: {pose_id}",
            failures,
        )
    return pose_ids


def expand_case_matrices(
    baseline: dict[str, Any],
    matrix: dict[str, Any],
    pose_ids: list[str],
    contract: dict[str, Any],
    failures: list[str],
) -> tuple[int, list[tuple[str, ...]]]:
    catalogs = matrix["axis_catalogs"]
    expected_catalogs = {
        "turntable_station_id": set(pose_ids),
        "target_geometry_id": set(catalogs["target_geometry_ids"]),
        "material_id": set(catalogs["material_ids"]),
        "light_state_id": set(catalogs["light_state_ids"]),
        "camera_profile_id": set(catalogs["camera_profile_ids"]),
    }
    require(
        expected_catalogs["target_geometry_id"] == set(baseline["target_bindings"]["geometry_ids"]),
        "scene target catalog differs from v2 baseline",
        failures,
    )
    require(
        expected_catalogs["material_id"] == set(baseline["target_bindings"]["material_ids"]),
        "scene material catalog differs from v2 baseline",
        failures,
    )
    require(
        expected_catalogs["light_state_id"] == set(baseline["light_state_bindings"]),
        "scene light catalog differs from v2 baseline",
        failures,
    )
    require(
        expected_catalogs["camera_profile_id"] == set(baseline["camera_profile_bindings"]),
        "scene camera catalog differs from v2 baseline",
        failures,
    )

    key_order = matrix["case_identity"]["key_order"]
    expected_key_order = [
        "case_matrix_id",
        "turntable_station_id",
        "target_geometry_id",
        "material_id",
        "light_state_id",
        "camera_profile_id",
    ]
    require(key_order == expected_key_order, "unexpected scene case key order", failures)

    all_case_keys: list[tuple[str, ...]] = []
    matrix_ids: set[str] = set()
    for case_matrix in matrix["matrices"]:
        matrix_id = case_matrix["case_matrix_id"]
        require(matrix_id not in matrix_ids, f"duplicate case matrix ID: {matrix_id}", failures)
        matrix_ids.add(matrix_id)
        require(
            case_matrix["simulation_level"] == "L0_GEOMETRY_RELATIVE",
            f"non-L0 case included in v1 scene matrix: {matrix_id}",
            failures,
        )
        require(case_matrix["execution_status"] == "not_run", f"case matrix must remain not_run: {matrix_id}", failures)

        axes = case_matrix["axes"]
        fixed = case_matrix["fixed_assignments"]
        require(not set(axes).intersection(fixed), f"axis also fixed in {matrix_id}", failures)
        for axis_name, values in axes.items():
            require(axis_name in expected_catalogs, f"unknown matrix axis: {axis_name}", failures)
            if axis_name in expected_catalogs:
                require(set(values).issubset(expected_catalogs[axis_name]), f"unknown value on {axis_name}", failures)
        for axis_name, value in fixed.items():
            require(axis_name in expected_catalogs, f"unknown fixed axis: {axis_name}", failures)
            if axis_name in expected_catalogs:
                require(value in expected_catalogs[axis_name], f"unknown fixed value on {axis_name}", failures)

        axis_names = list(axes)
        expanded_count = 0
        for values in product(*(axes[axis_name] for axis_name in axis_names)):
            assignments = dict(fixed)
            assignments.update(dict(zip(axis_names, values)))
            assignments["case_matrix_id"] = matrix_id
            missing = set(expected_key_order) - set(assignments)
            require(not missing, f"case in {matrix_id} lacks axes: {sorted(missing)}", failures)
            if missing:
                continue
            all_case_keys.append(tuple(str(assignments[key]) for key in expected_key_order))
            expanded_count += 1
        require(
            expanded_count == case_matrix["expected_case_count"],
            f"case count mismatch in {matrix_id}: expected {case_matrix['expected_case_count']}, got {expanded_count}",
            failures,
        )

    require(
        len(matrix_ids) == baseline["scene_matrix"]["expected_matrix_count"],
        "scene matrix count differs from v2 baseline",
        failures,
    )
    require(len(all_case_keys) == len(set(all_case_keys)), "expanded scene case keys are not unique", failures)
    require(
        len(all_case_keys) == baseline["scene_matrix"]["expected_total_case_count"],
        "total expanded case count differs from v2 baseline",
        failures,
    )

    contract_light_ids = {item["light_state_id"] for item in contract["light_state_templates"]}
    excluded_light_ids = {item["light_state_id"] for item in matrix["excluded_contract_light_states"]}
    require(
        expected_catalogs["light_state_id"] | excluded_light_ids == contract_light_ids,
        "used and excluded scene light states do not partition the acquisition contract",
        failures,
    )
    require(
        not expected_catalogs["light_state_id"].intersection(excluded_light_ids),
        "a scene light state is both used and excluded",
        failures,
    )
    return len(all_case_keys), all_case_keys


def validate_tt00_import_smoke(baseline: dict[str, Any], failures: list[str]) -> None:
    solver = baseline["solver"]
    smoke = solver["tt00_import_smoke"]
    config_path = REPO_ROOT / smoke["config_path"]
    audit_path = REPO_ROOT / smoke["audit_path"]
    runner_path = REPO_ROOT / solver["v7_scene_builder"]
    for label, path in (
        ("TT00 config", config_path),
        ("TT00 audit", audit_path),
        ("TT00 runner", runner_path),
    ):
        require(path.is_file(), f"missing {label}: {path}", failures)
    if not all(path.is_file() for path in (config_path, audit_path, runner_path)):
        return

    config = load_json(config_path)
    audit = load_json(audit_path)
    managed_artifact_names = [
        audit_path.name,
        config["outputs"]["context_material_file_name"],
        config["outputs"]["sensor_result_file_name"],
        config["outputs"]["solver_report_file_name"],
    ]
    require(
        len({name.casefold() for name in managed_artifact_names}) == len(managed_artifact_names),
        "TT00 evidence-package file names are not unique",
        failures,
    )
    require(
        config["manifest_id"] == "polycamera-v7-tt00-l0-import-config-v1",
        "unexpected TT00 config manifest_id",
        failures,
    )
    require(
        audit["audit_id"] == "polycamera-v7-tt00-l0-import-v1",
        "unexpected TT00 audit_id",
        failures,
    )
    require(audit["execution_status"] == "passed", "TT00 import smoke did not pass", failures)
    require(
        audit["construction_proof_status"]
        == "tt00_full_context_import_cpu_compute_passed",
        "TT00 construction proof status is stale",
        failures,
    )
    require(
        smoke["execution_status"] == "passed",
        "v2 TT00 execution status is not passed",
        failures,
    )
    require(
        smoke["scene_id"] == config["scene_id"] == audit["scene_id"],
        "TT00 scene ID differs across baseline, config and audit",
        failures,
    )
    require(
        audit["claim_boundary"] == config["claim_boundary"],
        "TT00 audit claim boundary differs from its config",
        failures,
    )
    require(
        audit["full_matrix_status"] == "all_80_cases_not_run",
        "TT00 smoke improperly releases matrix cases",
        failures,
    )
    require(
        smoke["matrix_membership"] == "construction_smoke_outside_the_80_case_target_matrix",
        "TT00 matrix-membership boundary changed",
        failures,
    )
    require(
        smoke["remaining_matrix_case_count"] == baseline["scene_matrix"]["expected_total_case_count"],
        "TT00 smoke must leave all target-matrix cases unexecuted",
        failures,
    )
    require(audit["L1_status"] == "blocked", "TT00 audit improperly releases L1", failures)
    require(audit["L2_status"] == "blocked", "TT00 audit improperly releases L2", failures)
    coordinates = config["coordinates"]
    require(
        coordinates["turntable_station_id"] == "TT00"
        and close(coordinates["commanded_angle_deg"], 0.0),
        "TT00 smoke uses the wrong turntable station",
        failures,
    )
    require(
        nested_close(
            coordinates["measurement_center_world_mm"],
            baseline["coordinate_contract"]["measurement_center_world_mm"],
        ),
        "TT00 measurement center differs from v2",
        failures,
    )
    require(
        nested_close(
            coordinates["camera_view_axis_world"],
            baseline["optical_datums"]["camera_view_axis_world"],
        ),
        "TT00 camera view axis differs from v2",
        failures,
    )
    polar_angle = math.radians(baseline["coordinate_contract"]["camera_polar_angle_deg"])
    azimuth = math.radians(baseline["coordinate_contract"]["camera_azimuth_deg"])
    expected_image_x = [math.sin(azimuth), -math.cos(azimuth), 0.0]
    expected_view = [
        -math.sin(polar_angle) * math.cos(azimuth),
        -math.sin(polar_angle) * math.sin(azimuth),
        -math.cos(polar_angle),
    ]
    expected_image_y = [
        expected_view[1] * expected_image_x[2] - expected_view[2] * expected_image_x[1],
        expected_view[2] * expected_image_x[0] - expected_view[0] * expected_image_x[2],
        expected_view[0] * expected_image_x[1] - expected_view[1] * expected_image_x[0],
    ]
    require(
        nested_close(coordinates["image_x_axis_world"], expected_image_x, 1e-8)
        and nested_close(coordinates["image_y_axis_world"], expected_image_y, 1e-8),
        "TT00 image basis differs from the v2 camera station",
        failures,
    )
    require(
        nested_close(config["sensor"]["center_world_mm"], coordinates["measurement_center_world_mm"])
        and nested_close(config["sensor"]["x_axis_world"], coordinates["image_x_axis_world"])
        and nested_close(config["sensor"]["y_axis_world"], coordinates["image_y_axis_world"])
        and nested_close(config["sensor"]["z_axis_world"], coordinates["camera_view_axis_world"])
        and nested_close(
            config["sensor"]["integration_direction_world"],
            [-value for value in config["sensor"]["z_axis_world"]],
        ),
        "TT00 virtual sensor frame differs from the declared coordinate frame",
        failures,
    )

    expected_inputs = {
        "config": config_path,
        "script": runner_path,
        "base_evidence_v1": REPO_ROOT / baseline["base_evidence"]["path"],
    }
    expected_inputs.update(
        {
            dependency_id: REPO_ROOT / relative_path
            for dependency_id, relative_path in config["dependencies"].items()
        }
    )
    for input_id, path in expected_inputs.items():
        require(path.is_file(), f"missing TT00 input {input_id}: {path}", failures)
        if path.is_file():
            require(
                audit["input_sha256"].get(input_id) == sha256(path),
                f"stale TT00 input hash: {input_id}",
                failures,
            )

    export = audit["solidworks_export"]
    export_config = config["geometry_export"]
    require(
        export["source"] == export_config["source_step"],
        "TT00 SolidWorks bridge source differs from the authoritative STEP",
        failures,
    )
    require(
        export["load_errors"] == 0 and export["document_type"] == 1,
        "TT00 SolidWorks STEP import was not a clean multibody part",
        failures,
    )
    require(
        export["solid_bodies"] == export_config["expected_step_solid_body_count"]
        and export["visible_solid_bodies"] == export_config["expected_step_solid_body_count"],
        "TT00 SolidWorks STEP solid-body inventory differs from config",
        failures,
    )
    require(
        all(
            export[field] == 0
            for field in ("native_save_warnings", "native_open_warnings", "save_warnings")
        ),
        "TT00 SolidWorks bridge contains save or reopen warnings",
        failures,
    )
    stl_geometry = audit["stl_geometry"]
    require(
        stl_geometry["file_size"] == export["bytes"],
        "TT00 SolidWorks STL size differs from exporter output",
        failures,
    )
    require(
        stl_geometry["triangle_count"] == export_config["expected_stl_triangle_count"],
        "TT00 STL triangle count differs from config",
        failures,
    )
    require(
        stl_geometry["degenerate_triangle_count"] == 0,
        "TT00 STL contains degenerate triangles",
        failures,
    )
    require(
        nested_close(
            stl_geometry["bounds_mm"],
            [1000.0 * value for value in export_config["expected_bounds_m"]],
            0.05,
        ),
        "TT00 STL bounds differ from the STEP-derived gate",
        failures,
    )
    geometry = audit["glb_geometry"]
    expected_geometry_fields = {
        "node_count": "expected_glb_node_count",
        "mesh_count": "expected_glb_mesh_count",
        "nonempty_mesh_count": "expected_nonempty_mesh_count",
        "primitive_count": "expected_primitive_count",
        "triangle_count": "expected_triangle_count",
    }
    for actual_field, expected_field in expected_geometry_fields.items():
        require(
            geometry[actual_field] == export_config[expected_field],
            f"TT00 GLB {actual_field} differs from config",
            failures,
        )
    require(
        geometry["embedded_buffer_byte_length"] > 0
        and geometry["file_size"] > geometry["embedded_buffer_byte_length"],
        "TT00 GLB lacks an embedded binary buffer",
        failures,
    )
    require(
        nested_close(
            geometry["bounds_m"],
            export_config["expected_bounds_m"],
            export_config["bounds_tolerance_m"],
        ),
        "TT00 GLB bounds differ from the STEP-derived gate",
        failures,
    )
    imported = audit["pyspeos_import"]
    require(
        imported["body_count"] == export_config["expected_pyspeos_context_body_count"],
        "TT00 PySpeos body count differs from the converted context mesh",
        failures,
    )
    require(
        imported["triangle_count"] == export_config["expected_triangle_count"],
        "TT00 PySpeos triangle count differs from GLB",
        failures,
    )
    require(
        nested_close(
            imported["bounds_mm"],
            [1000.0 * value for value in export_config["expected_bounds_m"]],
            0.05,
        ),
        "TT00 PySpeos bounds differ from GLB",
        failures,
    )

    metrics = audit["solver_report"]
    solver_config = config["solver"]
    require(audit["solver_job_state"] == "FINISHED", "TT00 Speos job did not finish", failures)
    nonnegative_fields = (
        "emitted_rays",
        "stopped_by_max_impacts",
        "total_errors",
        "two_d_tangency_errors",
        "absorbed_power_w",
        "error_power_w",
        "generated_power_w",
        "source_emitted_power_w",
        "stopped_power_w",
        "radiated_power_w",
    )
    require(
        all(isinstance(metrics[field], (int, float)) and metrics[field] >= 0 for field in nonnegative_fields),
        "TT00 report contains a negative or non-numeric count/power",
        failures,
    )
    require(
        metrics["emitted_rays"] == solver_config["stop_condition_rays"],
        "TT00 emitted-ray count differs from config",
        failures,
    )
    require(
        metrics["total_errors"] == metrics["two_d_tangency_errors"],
        "TT00 contains an unexpected propagation-error class",
        failures,
    )
    require(
        metrics["total_errors"] <= solver_config["maximum_total_errors"],
        "TT00 propagation-error count exceeds its gate",
        failures,
    )
    require(
        close(
            metrics["error_fraction"],
            metrics["total_errors"] / metrics["emitted_rays"],
            1e-12,
        )
        and metrics["error_fraction"] <= solver_config["maximum_error_fraction"],
        "TT00 propagation-error fraction exceeds its gate",
        failures,
    )
    require(
        metrics["error_power_w"] <= solver_config["maximum_error_power_w"],
        "TT00 error power exceeds its gate",
        failures,
    )
    require(
        metrics["stopped_by_max_impacts"] <= solver_config["maximum_stopped_by_max_impacts"],
        "TT00 max-impact stop count exceeds its gate",
        failures,
    )
    require(
        metrics["stopped_power_w"] <= solver_config["maximum_stopped_power_w"],
        "TT00 stopped power exceeds its gate",
        failures,
    )
    require(
        metrics["absorbed_power_w"] >= solver_config["minimum_absorbed_power_w"],
        "TT00 absorbed power does not prove context interaction",
        failures,
    )
    require(metrics["source_count"] == 1, "TT00 must contain one source", failures)
    require(metrics["sensor_count"] == 1, "TT00 must contain one sensor result", failures)
    require(
        len(metrics["sensor_fluxes_w"]) == 1
        and solver_config["minimum_sensor_flux_w"] < metrics["sensor_fluxes_w"][0] <= 1.0,
        "TT00 normalized sensor flux is outside its gate",
        failures,
    )
    require(
        metrics["geometry_body_count"] == imported["body_count"] + 1
        and metrics["geometry_face_count"] == imported["face_count"] + 1,
        "TT00 HTML geometry inventory differs from the constructed scene",
        failures,
    )
    require(
        metrics["geometry_triangle_count"]
        == imported["triangle_count"] + 2 * config["source"]["angular_segments"],
        "TT00 HTML triangle count differs from the constructed scene",
        failures,
    )
    require(
        metrics["sensor_resolution"] == config["sensor"]["samples"],
        "TT00 HTML sensor resolution differs from config",
        failures,
    )
    require(
        nested_close(metrics["sensor_size_mm"], config["sensor"]["size_mm"], 0.001),
        "TT00 HTML sensor size differs from config",
        failures,
    )
    require(
        close(metrics["source_wavelength_nm"], config["source"]["wavelength_nm"], 1e-9),
        "TT00 HTML source wavelength differs from config",
        failures,
    )
    require(
        re.fullmatch(r"0x[0-9a-f]+", metrics["main_seed_hex"]) is not None,
        "TT00 HTML main seed is missing",
        failures,
    )
    require(
        solver_config["random_seed_policy"]
        == "speos_generated_recorded_from_html_gate_based_acceptance",
        "TT00 random-seed policy must remain explicit and gate-based",
        failures,
    )
    require(
        metrics["context_absorber_fop_assignment_count"] == imported["body_count"],
        "TT00 absorber FOP is not assigned to every imported body",
        failures,
    )
    require(
        close(metrics["generated_power_w"], config["source"]["radiant_flux_w"], 1e-9),
        "TT00 generated power differs from normalized source power",
        failures,
    )
    require(
        close(metrics["source_emitted_power_w"], config["source"]["radiant_flux_w"], 1e-9),
        "TT00 emitted power differs from normalized source power",
        failures,
    )
    power_accounted = sum(
        metrics[field]
        for field in (
            "absorbed_power_w",
            "error_power_w",
            "radiated_power_w",
            "stopped_power_w",
        )
    )
    require(
        close(power_accounted, metrics["generated_power_w"], 1e-4),
        "TT00 radiometric power balance does not close",
        failures,
    )

    expected_artifact_paths = set(solver["result_artifacts"])
    actual_artifact_paths = {artifact["path"] for artifact in audit["artifacts"]}
    require(
        actual_artifact_paths == expected_artifact_paths,
        "TT00 versioned artifact set differs from v2 baseline",
        failures,
    )
    for artifact in audit["artifacts"]:
        path = REPO_ROOT / artifact["path"]
        require(path.is_file(), f"missing TT00 artifact: {artifact['path']}", failures)
        if not path.is_file():
            continue
        require(path.stat().st_size == artifact["file_size"], f"TT00 artifact size mismatch: {path.name}", failures)
        require(sha256(path) == artifact["sha256"], f"TT00 artifact hash mismatch: {path.name}", failures)

    require(
        {artifact["role"] for artifact in audit["local_cache_artifacts"]}
        == {"solidworks_stl_cache", "converted_glb_cache", "speos_model_cache"},
        "TT00 local-cache artifact index is incomplete",
        failures,
    )
    for artifact in audit["local_cache_artifacts"]:
        require(
            artifact["transport"] == "ignored_local_cache",
            f"TT00 local cache has an unexpected transport: {artifact['role']}",
            failures,
        )
        path = REPO_ROOT / artifact["path"]
        if path.is_file():
            require(
                path.stat().st_size == artifact["file_size"],
                f"TT00 local-cache size mismatch: {path.name}",
                failures,
            )
            require(
                sha256(path) == artifact["sha256"],
                f"TT00 local-cache hash mismatch: {path.name}",
                failures,
            )

    material_path = REPO_ROOT / config["outputs"]["artifact_directory"] / config["outputs"][
        "context_material_file_name"
    ]
    if material_path.is_file():
        require(
            "\nReflection\n100 0 0 25\n" in material_path.read_text(encoding="utf-8"),
            "TT00 context material is not a 100% absorber",
            failures,
        )
    html_path = REPO_ROOT / config["outputs"]["artifact_directory"] / config["outputs"][
        "solver_report_file_name"
    ]
    if html_path.is_file():
        html_report = html_path.read_text(encoding="utf-8")

        def html_integer(label: str, optional: bool = False) -> int | None:
            match = re.search(
                rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)",
                html_report,
                flags=re.IGNORECASE,
            )
            if match is None:
                return None if optional else -1
            return int(match.group(1).replace(",", ""))

        def html_watt(label: str) -> float | None:
            match = re.search(
                rf"<th>{re.escape(label)}</th>\s*<td>([\d.eE+-]+) Watt",
                html_report,
                flags=re.IGNORECASE,
            )
            return float(match.group(1)) if match is not None else None

        require(config["source"]["source_id"] in html_report, "TT00 HTML lacks the source", failures)
        require(config["sensor"]["sensor_id"] in html_report, "TT00 HTML lacks the sensor", failures)
        require(
            len(re.findall(r"<td>FOP:\s*[^<]*v7_context_black_absorber[^<]*</td>", html_report))
            == imported["body_count"],
            "TT00 HTML does not bind the absorber FOP to every body",
            failures,
        )
        html_integer_fields = {
            "emitted_rays": "Number of emitted rays",
            "stopped_by_max_impacts": "Stopped by max impacts",
            "total_errors": "Total number of errors",
            "source_count": "Number of sources",
            "geometry_body_count": "Number of bodies",
            "geometry_face_count": "Number of faces",
            "geometry_triangle_count": "Number of triangles",
        }
        for metric_field, html_label in html_integer_fields.items():
            require(
                html_integer(html_label) == metrics[metric_field],
                f"TT00 audit differs from HTML metric: {html_label}",
                failures,
            )
        html_tangencies = html_integer("2D tangency", optional=True)
        require(
            (0 if html_tangencies is None else html_tangencies)
            == metrics["two_d_tangency_errors"],
            "TT00 audit differs from HTML 2D-tangency count",
            failures,
        )
        html_watt_fields = {
            "absorbed_power_w": "Absorbed power",
            "error_power_w": "Error power",
            "generated_power_w": "Generated power",
            "source_emitted_power_w": "Power emitted by the sources",
            "stopped_power_w": "Power of stopped rays",
            "radiated_power_w": "Radiated power",
        }
        for metric_field, html_label in html_watt_fields.items():
            html_value = html_watt(html_label)
            require(
                html_value is not None and close(html_value, metrics[metric_field], 1e-12),
                f"TT00 audit differs from HTML metric: {html_label}",
                failures,
            )
        flux_values = [
            float(value)
            for value in re.findall(
                r"<li>Flux:\s*([\d.eE+-]+)\s*W</li>", html_report, flags=re.IGNORECASE
            )
        ]
        require(
            nested_close(flux_values, metrics["sensor_fluxes_w"], 1e-12),
            "TT00 audit sensor flux differs from HTML",
            failures,
        )
        resolution_match = re.search(r"<li>Resolution:\s*(\d+)\s*x\s*(\d+)</li>", html_report)
        size_match = re.search(
            r"<li>Size:\s*([\d.eE+-]+)\s*mm\s*x\s*([\d.eE+-]+)\s*mm</li>",
            html_report,
        )
        wavelength_match = re.search(
            r"Wavelength</td><td class=\"col3\">([\d.eE+-]+)\s*nm", html_report
        )
        seed_match = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", html_report)
        require(
            resolution_match is not None
            and [int(resolution_match.group(1)), int(resolution_match.group(2))]
            == metrics["sensor_resolution"],
            "TT00 audit sensor resolution differs from HTML",
            failures,
        )
        require(
            size_match is not None
            and nested_close(
                [float(size_match.group(1)), float(size_match.group(2))],
                metrics["sensor_size_mm"],
                1e-12,
            ),
            "TT00 audit sensor size differs from HTML",
            failures,
        )
        require(
            wavelength_match is not None
            and close(float(wavelength_match.group(1)), metrics["source_wavelength_nm"], 1e-12),
            "TT00 audit source wavelength differs from HTML",
            failures,
        )
        require(
            seed_match is not None and seed_match.group(1).lower() == metrics["main_seed_hex"],
            "TT00 audit main seed differs from HTML",
            failures,
        )


def validate_claim_boundaries(
    baseline: dict[str, Any],
    matrix: dict[str, Any],
    v1: dict[str, Any],
    environment: dict[str, Any],
    failures: list[str],
) -> None:
    levels = baseline["simulation_levels"]
    require(levels["L0_GEOMETRY_RELATIVE"]["execution_status"] == "not_run", "v7 L0 must remain not_run", failures)
    for level_id in ("L1_ABSOLUTE_RADIOMETRY", "L2_QUANTITATIVE_POLARIMETRY"):
        require(levels[level_id]["status"] == "blocked", f"{level_id} must remain blocked", failures)
        require(levels[level_id]["execution_status"] == "not_run", f"{level_id} must remain not_run", failures)
    require(
        baseline["solver"]["v7_scene_builder"] == "hardware/simulation/run_pyspeos_v7_tt00_l0.py",
        "v7 TT00 scene-builder path is stale",
        failures,
    )
    require(
        baseline["solver"]["v7_execution_status"]
        == "tt00_import_smoke_passed_full_matrix_not_run",
        "v7 solver status must preserve the TT00-only boundary",
        failures,
    )
    require(
        len(baseline["solver"]["result_artifacts"]) == 3,
        "v7 TT00 artifact index is incomplete",
        failures,
    )
    require(matrix["execution"]["scene_builder"] is None, "matrix scene builder must remain null", failures)
    require(matrix["execution"]["execution_status"] == "not_run", "matrix execution must remain not_run", failures)
    require(not matrix["execution"]["result_index"], "scene matrix unexpectedly contains results", failures)
    require(v1["solver_baseline"]["execution_status"] == "not_run", "v1 full baseline status changed", failures)
    require(
        environment["tests"]["solver_license_checkout"] == "demonstrated_by_completed_cpu_compute",
        "PySpeos solver checkout evidence is missing",
        failures,
    )
    require(
        environment["tests"]["ab_sensitivity_scene_execution"] == "not_run",
        "environment must not claim a full A/B scene",
        failures,
    )

    conflict = baseline["requirement_conflicts"]["mode_a_full_120x80_volume"]
    v1_conflict = v1["requirement_conflicts"]["mode_a_full_120x80_volume"]
    require(conflict["status"] == "blocked", "v7 FOV conflict must remain blocked", failures)
    for field in (
        "minimum_horizontal_field_implied_by_vertical_requirement_mm",
        "maximum_raw_horizontal_photosites_across_120_mm",
    ):
        require(close(conflict[field], v1_conflict[field], 1e-6), f"stale v7 FOV conflict field: {field}", failures)


def main() -> int:
    failures: list[str] = []
    baseline = load_json(BASELINE_PATH)
    matrix = load_json(MATRIX_PATH)

    require(
        baseline["manifest_id"] == "polycamera-speos-optical-baseline-v2",
        "unexpected v2 baseline manifest_id",
        failures,
    )
    require(
        matrix["matrix_id"] == "polycamera-v7-mode-a-speos-scene-matrix-v1",
        "unexpected v7 scene matrix_id",
        failures,
    )
    require(
        baseline["scene_matrix"]["path"] == str(MATRIX_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "v2 scene-matrix path is stale",
        failures,
    )
    require(
        baseline["scene_matrix"]["matrix_id"] == matrix["matrix_id"],
        "v2 scene-matrix ID differs from matrix file",
        failures,
    )
    require(
        matrix["baseline"]["manifest_id"] == baseline["manifest_id"],
        "scene matrix baseline ID differs from v2 manifest",
        failures,
    )

    validate_dependency_hashes(baseline, failures)
    v1 = load_json(REPO_ROOT / baseline["base_evidence"]["path"])
    dependency_paths = {
        key: REPO_ROOT / value["path"] for key, value in baseline["dependencies"].items()
    }
    v7_config = load_json(dependency_paths["v7_design_config"])
    v7_manifest = load_json(dependency_paths["v7_design_manifest"])
    generation = load_json(dependency_paths["v7_generation_report"])
    step_verification = load_json(dependency_paths["v7_step_verification"])
    contract = load_json(dependency_paths["acquisition_contract"])
    environment = load_json(dependency_paths["pyspeos_environment"])

    require(v1["manifest_id"] == baseline["base_evidence"]["manifest_id"], "v1 base manifest ID mismatch", failures)
    require(v7_manifest["authoritative_state"] == v7_config["design_id"], "v7 authority mismatch", failures)
    require(
        matrix["acquisition_contract"]["contract_id"] == contract["contract_id"],
        "scene matrix acquisition contract mismatch",
        failures,
    )

    validate_geometry_and_datums(baseline, v7_config, generation, step_verification, failures)
    validate_optical_bindings(baseline, v1, contract, failures)
    pose_ids = validate_pose_matrix(baseline, matrix, contract, failures)
    total_cases, _ = expand_case_matrices(baseline, matrix, pose_ids, contract, failures)
    validate_tt00_import_smoke(baseline, failures)
    validate_claim_boundaries(baseline, matrix, v1, environment, failures)

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    matrix_counts = {
        item["case_matrix_id"]: item["expected_case_count"] for item in matrix["matrices"]
    }
    print("PASS: optical_baseline_v2.json and v7_mode_a_scene_matrix_v1.json are consistent")
    print(
        "V7 STEP: "
        f"{baseline['geometry_asset']['neutral_step_body_count']} bodies; "
        "mechanical verification passed; STEP-STL-GLB TT00 import passed"
    )
    print(
        f"Scene matrix: {len(pose_ids)} poses; "
        f"geometry cases={matrix_counts['V7_L0_FOV_OCCLUSION']}; "
        f"relative-lighting cases={matrix_counts['V7_L0_RELATIVE_LIGHTING']}; "
        f"total={total_cases}"
    )
    smoke_audit = load_json(REPO_ROOT / baseline["solver"]["tt00_import_smoke"]["audit_path"])
    smoke_metrics = smoke_audit["solver_report"]
    print(
        f"L0 TT00 smoke: {smoke_audit['pyspeos_import']['body_count']} merged context body; "
        f"rays={smoke_metrics['emitted_rays']}; "
        f"sensor_flux={smoke_metrics['sensor_fluxes_w'][0]:.5f} W; "
        f"2D_tangency_errors={smoke_metrics['two_d_tangency_errors']}"
    )
    print("L0 matrix: all 80 target/material cases not_run; geometry partition pending")
    print("L1 absolute radiometry: blocked; L2 quantitative polarimetry: blocked")
    print(f"Known v2 blocked inputs: {len(baseline['blocked_inputs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
