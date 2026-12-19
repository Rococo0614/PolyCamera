#!/usr/bin/env python3
"""Validate the v7 unfixtured L0 package in its complete generation workspace."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
from typing import Any

import numpy as np

from run_pyspeos_v7_l0_matrix import target_geometry, target_records


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "hardware/simulation/speos/v7_l0_matrix_run_config_v1.json"
RUNNER = REPO_ROOT / "hardware/simulation/run_pyspeos_v7_l0_matrix.py"
PARTITION_SCRIPT = REPO_ROOT / "hardware/simulation/prepare_v7_l0_matrix_partition.py"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
EXPECTED_CSV_FIELDS = [
    "case_index",
    "case_id",
    "case_matrix_id",
    "turntable_station_id",
    "target_geometry_id",
    "material_id",
    "light_state_id",
    "execution_status",
    "numerical_quality_status",
    "screening_gate_status",
    "total_errors",
    "two_d_tangency_errors",
    "volume_body_not_closed_errors",
    "stopped_by_max_impacts",
    "target_reflected_power_w_per_source_w",
    "irradiance_p10",
    "irradiance_p50",
    "irradiance_p90",
    "uniformity_cv",
    "minimum_field_margin_percent",
    "occluded_projected_fraction",
    "relative_material_reference_case_id",
    "relative_material_pairing_status",
    "relative_material_response",
]


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def repository_path(value: str, label: str) -> Path:
    path = (REPO_ROOT / value).resolve()
    try:
        path.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise RuntimeError(f"{label} escapes the repository: {value}") from exc
    return path


def expected_cases(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    key_order = matrix["case_identity"]["key_order"]
    separator = matrix["case_identity"]["separator"]
    for definition in matrix["matrices"]:
        axes = definition["axes"]
        start = len(cases)
        for values in itertools.product(*(axes[key] for key in axes)):
            case = dict(definition["fixed_assignments"])
            case.update(dict(zip(axes, values)))
            case["case_matrix_id"] = definition["case_matrix_id"]
            case["case_id"] = separator.join(str(case[key]) for key in key_order)
            case["case_index"] = len(cases) + 1
            cases.append(case)
        if len(cases) - start != definition["expected_case_count"]:
            raise RuntimeError(f"matrix expansion count failed: {definition['case_matrix_id']}")
    if len(cases) != matrix["planned_case_count"] or len(
        {case["case_id"] for case in cases}
    ) != len(cases):
        raise RuntimeError("matrix does not expand to its unique planned case count")
    return cases


def validate_artifact(record: dict[str, Any], package: Path, seen: set[str]) -> Path:
    required = {"path", "role", "file_size", "sha256"}
    if not required.issubset(record):
        raise RuntimeError(f"artifact metadata is incomplete: {record}")
    path = repository_path(record["path"], record["role"])
    try:
        path.relative_to(package)
    except ValueError as exc:
        raise RuntimeError(f"published artifact is outside the package: {record['path']}") from exc
    identity = str(path).casefold()
    if identity in seen:
        raise RuntimeError(f"duplicate case-insensitive artifact path: {record['path']}")
    seen.add(identity)
    if not path.is_file():
        raise RuntimeError(f"published artifact is missing: {record['path']}")
    if path.stat().st_size != record["file_size"] or sha256(path) != record["sha256"]:
        raise RuntimeError(f"published artifact metadata is stale: {record['path']}")
    return path


def close_float(left: Any, right: Any, label: str, tolerance: float = 1e-10) -> None:
    if not math.isclose(float(left), float(right), rel_tol=tolerance, abs_tol=tolerance):
        raise RuntimeError(f"{label} differs: {left} != {right}")


def compare_optional_float(actual: str, expected: Any, label: str) -> None:
    if expected is None:
        if actual != "":
            raise RuntimeError(f"{label} should be blank: {actual}")
        return
    if actual == "":
        raise RuntimeError(f"{label} is unexpectedly blank")
    close_float(actual, expected, label)


def parse_solver_html(path: Path) -> tuple[dict[str, Any], str]:
    html = path.read_text(encoding="utf-8")

    def integer(label: str, optional: bool = False) -> int:
        match = re.search(rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", html, re.I)
        if match is None:
            if optional:
                return 0
            raise RuntimeError(f"solver HTML is missing integer metric: {label}")
        return int(match.group(1).replace(",", ""))

    def watts(label: str) -> float:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d.eE+-]+) Watt", html, re.I
        )
        if match is None:
            raise RuntimeError(f"solver HTML is missing power metric: {label}")
        return float(match.group(1))

    seed = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", html)
    if seed is None:
        raise RuntimeError("solver HTML is missing its main seed")
    return (
        {
            "emitted_rays": integer("Number of emitted rays"),
            "stopped_by_max_impacts": integer("Stopped by max impacts"),
            "total_errors": integer("Total number of errors"),
            "two_d_tangency_errors": integer("2D tangency", optional=True),
            "volume_body_not_closed_errors": integer("Volume body not closed", optional=True),
            "source_count": integer("Number of sources"),
            "geometry_body_count": integer("Number of bodies"),
            "geometry_face_count": integer("Number of faces"),
            "geometry_triangle_count": integer("Number of triangles"),
            "absorbed_power_w": watts("Absorbed power"),
            "error_power_w": watts("Error power"),
            "generated_power_w": watts("Generated power"),
            "source_emitted_power_w": watts("Power emitted by the sources"),
            "stopped_power_w": watts("Power of stopped rays"),
            "radiated_power_w": watts("Radiated power"),
            "main_seed_hex": seed.group(1).lower(),
        },
        html,
    )


def parse_target_text(
    path: Path, geometry: dict[str, Any], source_power_w: float
) -> dict[str, Any]:
    data = path.read_bytes()
    encodings = (
        ("utf-16", "utf-8-sig", "cp1252")
        if data.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in data[:200]
        else ("utf-8-sig", "cp1252", "utf-16")
    )
    lines = None
    for encoding in encodings:
        try:
            lines = data.decode(encoding).splitlines()
            break
        except UnicodeDecodeError:
            continue
    if lines is None:
        raise RuntimeError("could not decode target text export")
    lines = [line.strip() for line in lines if line.strip()]
    expected_header = [
        "x",
        "y",
        "z",
        "Irradiance",
        "Reflection (Radiometric)",
        "Transmission (Radiometric)",
        "Absorption (Radiometric)",
    ]
    if len(lines) < 2 or lines[0].split("\t") != expected_header:
        raise RuntimeError("target text export schema differs")
    rows = []
    for row_index, line in enumerate(lines[1:], start=2):
        fields = line.split("\t")
        if len(fields) != len(expected_header):
            raise RuntimeError(f"target text row {row_index} has the wrong field count")
        try:
            rows.append([float(value) for value in fields])
        except ValueError as exc:
            raise RuntimeError(f"target text row {row_index} is nonnumeric") from exc
    values = np.asarray(rows, dtype=np.float64)
    if values.shape != (len(geometry["vertices"]), len(expected_header)):
        raise RuntimeError("target text sample count differs from the procedural geometry")
    if not np.all(np.isfinite(values)):
        raise RuntimeError("target text export contains nonfinite values")
    if not np.allclose(values[:, :3], geometry["vertices"], atol=0.001):
        raise RuntimeError("target text coordinates differ from the procedural geometry")

    irradiance_raw = values[:, 3]
    reflection = values[:, 4]
    transmission = values[:, 5]
    absorption = values[:, 6]
    measures = values[:, 3:7]
    if np.any(measures < 0.0) or not np.allclose(
        irradiance_raw,
        reflection + transmission + absorption,
        rtol=5e-5,
        atol=5e-6,
    ):
        raise RuntimeError("target text measures are negative or do not balance")

    facets = geometry["facets"]
    triangles = geometry["vertices"][facets].astype(np.float64)
    areas_m2 = (
        np.linalg.norm(
            np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]),
            axis=1,
        )
        / 2.0e6
    )

    def integrate(samples: np.ndarray) -> float:
        return float(np.sum(samples[facets].mean(axis=1) * areas_m2)) / source_power_w

    irradiance = irradiance_raw / source_power_w
    mean = float(irradiance.mean())
    return {
        "sample_count": len(irradiance),
        "positive_sample_count": int(np.count_nonzero(irradiance > 0.0)),
        "normalized_irradiance_p10_p50_p90_w_m2_per_source_w": [
            float(value) for value in np.percentile(irradiance, [10.0, 50.0, 90.0])
        ],
        "normalized_irradiance_mean_w_m2_per_source_w": mean,
        "normalized_uniformity_cv": float(irradiance.std(ddof=0) / mean) if mean > 0.0 else None,
        "target_reflected_power_w_per_source_w": integrate(reflection),
        "target_transmitted_power_w_per_source_w": integrate(transmission),
        "target_absorbed_power_w_per_source_w": integrate(absorption),
        "text_columns": expected_header,
    }


def compare_metric_dict(actual: dict[str, Any], expected: dict[str, Any], label: str) -> None:
    if set(actual) != set(expected):
        raise RuntimeError(f"{label} field set differs")
    for key, expected_value in expected.items():
        actual_value = actual[key]
        item_label = f"{label} {key}"
        if isinstance(expected_value, list):
            if len(actual_value) != len(expected_value):
                raise RuntimeError(f"{item_label} length differs")
            for index, (left, right) in enumerate(zip(actual_value, expected_value)):
                if isinstance(right, (int, float)):
                    close_float(left, right, f"{item_label}[{index}]")
                elif left != right:
                    raise RuntimeError(f"{item_label}[{index}] differs")
        elif isinstance(expected_value, float):
            close_float(actual_value, expected_value, item_label)
        elif actual_value != expected_value:
            raise RuntimeError(f"{item_label} differs: {actual_value} != {expected_value}")


def validate() -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    dependencies = {
        key: repository_path(value, key) for key, value in config["dependencies"].items()
    }
    matrix = load_json(dependencies["matrix_v2"])
    matrix_v1 = load_json(dependencies["matrix_v1"])
    if matrix["execution_status"] != "not_run" or matrix_v1["execution"][
        "execution_status"
    ] != "not_run":
        raise RuntimeError("pre-registered matrix inputs were modified after execution")

    partition_path = repository_path(
        config["geometry_partition"]["partition_manifest"], "partition manifest"
    )
    partition = load_json(partition_path)
    if partition["status"] != "passed_triangle_complete_provisional_partition":
        raise RuntimeError("partition manifest is not passed")
    expected_partition_hashes = {
        "config": sha256(config_path),
        "partition_script": sha256(PARTITION_SCRIPT),
        **{key: sha256(path) for key, path in dependencies.items()},
    }
    if partition["input_sha256"] != expected_partition_hashes:
        raise RuntimeError("partition manifest is stale")
    triangle_partition = partition["triangle_partition"]
    if not triangle_partition["complete"] or not triangle_partition["disjoint"]:
        raise RuntimeError("partition is not complete and disjoint")
    if triangle_partition["fixed_triangle_count"] + triangle_partition[
        "rotating_triangle_count"
    ] != triangle_partition["authoritative_triangle_count"]:
        raise RuntimeError("partition triangle counts do not balance")
    for prefix in ("fixed", "rotating"):
        path = repository_path(triangle_partition[f"{prefix}_stl"], f"{prefix} STL")
        if not path.is_file() or sha256(path) != triangle_partition[f"{prefix}_stl_sha256"]:
            raise RuntimeError(f"{prefix} partition STL is stale")
    for pose in partition["pose_contexts"]:
        path = repository_path(pose["path"], "pose GLB")
        if (
            not path.is_file()
            or path.stat().st_size != pose["file_size"]
            or sha256(path) != pose["sha256"]
        ):
            raise RuntimeError(f"pose GLB is stale: {pose['turntable_station_id']}")

    package = repository_path(config["outputs"]["artifact_directory"], "result package")
    manifest_path = package / config["outputs"]["aggregate_manifest_name"]
    manifest = load_json(manifest_path)
    expected_input_hashes = {
        "config": sha256(config_path),
        "runner": sha256(RUNNER),
        "partition_script": sha256(PARTITION_SCRIPT),
        "partition_manifest": sha256(partition_path),
        **{key: sha256(path) for key, path in dependencies.items()},
    }
    if manifest["input_sha256"] != expected_input_hashes:
        raise RuntimeError("result manifest inputs are stale")
    if manifest["claim_boundary"] != matrix["claim_boundary"]:
        raise RuntimeError("result claim boundary differs from the matrix")
    if manifest["result_id"] != "polycamera-v7-mode-a-l0-matrix-results-v1":
        raise RuntimeError("unexpected result identity")
    if manifest["evidence_class"] != "unfixtured_procedural_target_L0_screening":
        raise RuntimeError("unexpected evidence class")
    if manifest["L1_status"] != "blocked" or manifest["L2_status"] != "blocked":
        raise RuntimeError("blocked L1/L2 status was weakened")
    status = manifest["aggregate_status"]
    if (
        status["case_coverage"] != "complete"
        or status["execution"] != "completed"
        or status["numerical_quality"] != "passed"
        or status["relative_material_pairing"] != "passed"
        or status["occlusion_screening"] != "not_evaluated_no_released_threshold"
        or status["relative_lighting_screening"]
        != "not_evaluated_no_released_thresholds"
        or status["acceptance"] != "blocked_missing_fixture_cable_and_released_thresholds"
    ):
        raise RuntimeError(f"result process status is not passed and bounded: {status}")

    cases = expected_cases(matrix)
    if manifest["expected_case_count"] != 80 or manifest["attempted_case_count"] != 80:
        raise RuntimeError("result manifest does not cover 80 attempted cases")
    if manifest["completed_case_count"] != 80 or manifest["numerical_pass_case_count"] != 80:
        raise RuntimeError("result manifest does not contain 80 numerical passes")
    index = manifest["case_result_index"]
    if len(index) != 80:
        raise RuntimeError("case result index does not contain 80 records")

    seen_paths: set[str] = set()
    for artifact in manifest["artifacts"]:
        validate_artifact(artifact, package, seen_paths)
    csv_record = next(
        artifact for artifact in manifest["artifacts"] if artifact["role"] == "case_summary_csv"
    )
    csv_path = repository_path(csv_record["path"], "case summary CSV")
    with csv_path.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != EXPECTED_CSV_FIELDS:
            raise RuntimeError("case summary CSV field order differs")
        csv_rows = list(reader)
    if len(csv_rows) != 80:
        raise RuntimeError("case summary CSV does not contain 80 rows")

    audits: dict[str, dict[str, Any]] = {}
    recorded_seeds: set[str] = set()
    pose_angles = {
        pose["turntable_station_id"]: pose["commanded_angle_deg"]
        for pose in matrix["turntable_poses"]
    }
    expected_case_files = {
        "audit.json",
        "TARGET_3D.rawxm3",
        "TARGET_3D.xm3",
        "TARGET_3D.txt",
        "solver_report.html",
    }
    role_names = {
        "target_3d_irradiance_raw_hdf5": "TARGET_3D.rawxm3",
        "target_3d_irradiance_raw": "TARGET_3D.xm3",
        "target_3d_irradiance_text_export": "TARGET_3D.txt",
        "solver_html_report": "solver_report.html",
    }
    solver = config["solver"]
    matrix_gates = matrix["numerical_quality_gates"]
    for expected, case_record, csv_row in zip(cases, index, csv_rows):
        if case_record["case_index"] != expected["case_index"] or case_record[
            "case_id"
        ] != expected["case_id"]:
            raise RuntimeError("case result index differs from matrix order")
        if csv_row["case_index"] != str(expected["case_index"]) or csv_row[
            "case_id"
        ] != expected["case_id"]:
            raise RuntimeError("case summary CSV differs from matrix order")
        audit_path = repository_path(case_record["audit_path"], "case audit")
        try:
            audit_path.relative_to(package / config["outputs"]["cases_directory_name"])
        except ValueError as exc:
            raise RuntimeError("case audit is outside the package cases directory") from exc
        identity = str(audit_path).casefold()
        if identity in seen_paths:
            raise RuntimeError("duplicate case audit path")
        seen_paths.add(identity)
        if not audit_path.is_file() or sha256(audit_path) != case_record["audit_sha256"]:
            raise RuntimeError(f"case audit is missing or stale: {expected['case_id']}")
        if {path.name for path in audit_path.parent.iterdir()} != expected_case_files:
            raise RuntimeError(f"case directory file set differs: {expected['case_id']}")
        audit = load_json(audit_path)
        audits[audit["case_id"]] = audit
        if audit["case_id"] != expected["case_id"] or audit["case_index"] != expected[
            "case_index"
        ]:
            raise RuntimeError("case audit identity differs from the matrix")
        expected_axes = {
            key: value for key, value in expected.items() if key not in {"case_id", "case_index"}
        }
        if audit["axes"] != expected_axes or audit["input_sha256"] != expected_input_hashes:
            raise RuntimeError(f"case audit inputs differ: {expected['case_id']}")
        if audit["claim_boundary"] != matrix["claim_boundary"]:
            raise RuntimeError("case claim boundary differs from the matrix")
        if (
            audit["execution_status"] != "completed"
            or audit["numerical_quality_status"] != "passed"
            or audit["solver_job_state"] != "FINISHED"
        ):
            raise RuntimeError(f"case did not pass numerical execution: {expected['case_id']}")
        if (
            case_record["execution_status"] != audit["execution_status"]
            or case_record["numerical_quality_status"] != audit["numerical_quality_status"]
            or case_record["screening_gate_status"] != audit["screening_gate_status"]
        ):
            raise RuntimeError("case index status differs from its audit")
        if audit["pose"] != {
            "turntable_station_id": expected["turntable_station_id"],
            "commanded_angle_deg": pose_angles[expected["turntable_station_id"]],
        }:
            raise RuntimeError("case pose differs from the pre-registered matrix")

        camera = audit["camera_proxy_metrics"]
        screening_gates = {gate["gate"]: gate for gate in audit["screening_gates"]}
        if len(screening_gates) != len(audit["screening_gates"]):
            raise RuntimeError("case contains duplicate screening gates")
        if expected["case_matrix_id"] == "V7_L0_FOV_OCCLUSION":
            field_threshold = matrix["screening_gates"][
                "minimum_linear_field_margin_each_side_percent"
            ]
            expected_screening_status = (
                "passed"
                if camera["minimum_field_margin_percent"] >= field_threshold
                else "failed"
            )
            if audit["screening_gate_status"] != expected_screening_status:
                raise RuntimeError("FOV screening status differs from the released threshold")
            if set(screening_gates) != {
                "minimum_linear_field_margin_each_side_percent",
                "maximum_occluded_projected_fraction",
            }:
                raise RuntimeError("FOV screening gate set differs")
            field_gate = screening_gates["minimum_linear_field_margin_each_side_percent"]
            if (
                field_gate.get("comparator") != "gte"
                or field_gate.get("threshold") != field_threshold
                or field_gate.get("status") != expected_screening_status
            ):
                raise RuntimeError("FOV field-margin gate metadata differs")
            close_float(
                field_gate["observed"],
                camera["minimum_field_margin_percent"],
                "FOV field-margin gate observation",
            )
            occlusion_gate = screening_gates["maximum_occluded_projected_fraction"]
            if (
                occlusion_gate.get("threshold") is not None
                or occlusion_gate.get("status") != "not_evaluated"
            ):
                raise RuntimeError("unreleased FOV occlusion gate was promoted")
            close_float(
                occlusion_gate["observed"],
                camera["occluded_projected_fraction"],
                "FOV occlusion gate observation",
            )
        else:
            expected_null_gates = {
                "maximum_occluded_projected_fraction",
                "minimum_normalized_coverage",
                "uniformity_cv_maximum",
                "relative_material_response_range",
            }
            if audit["screening_gate_status"] != "not_evaluated" or set(
                screening_gates
            ) != expected_null_gates:
                raise RuntimeError("relative-lighting screening status or gate set differs")
            if any(
                gate.get("threshold") is not None or gate.get("status") != "not_evaluated"
                for gate in screening_gates.values()
            ):
                raise RuntimeError("an unreleased relative-lighting gate was promoted")
        if any(gate["status"] != "passed" for gate in audit["numerical_gates"]):
            raise RuntimeError(f"case contains a failed numerical gate: {expected['case_id']}")

        report = audit["solver_report"]
        if report["emitted_rays"] != solver["stop_condition_rays"]:
            raise RuntimeError("emitted ray count differs from the run config")
        if report["total_errors"] > solver["maximum_total_errors"]:
            raise RuntimeError("total propagation errors exceed the gate")
        if report["total_errors"] != report["two_d_tangency_errors"] + report[
            "volume_body_not_closed_errors"
        ]:
            raise RuntimeError("propagation errors include an undeclared class")
        if report["volume_body_not_closed_errors"] > solver[
            "maximum_volume_body_not_closed_errors"
        ]:
            raise RuntimeError("volume-body closure errors exceed their separate cap")
        if report["error_power_w"] > solver["maximum_error_power_w"]:
            raise RuntimeError("propagation error power exceeds the gate")
        if report["stopped_by_max_impacts"] > solver["maximum_stopped_by_max_impacts"]:
            raise RuntimeError("stopped ray count exceeds the gate")
        if report["stopped_power_w"] > solver["maximum_stopped_power_w"]:
            raise RuntimeError("stopped power exceeds the gate")
        close_float(report["generated_power_w"], solver["generated_power_w"], "generated power", 1e-4)
        close_float(
            report["source_emitted_power_w"], solver["generated_power_w"], "source power", 1e-4
        )
        power_balance = abs(
            report["generated_power_w"]
            - report["absorbed_power_w"]
            - report["radiated_power_w"]
            - report["error_power_w"]
            - report["stopped_power_w"]
        )
        if power_balance > solver["power_balance_absolute_tolerance_w"]:
            raise RuntimeError("solver power balance exceeds the gate")

        context = audit["context_import"]
        if (
            context["body_count"] != 1
            or context["face_count"] != 1
            or context["triangle_count"]
            != config["geometry_partition"]["authoritative_triangle_count"]
        ):
            raise RuntimeError("case context import summary differs from the partition")
        for observed, configured in zip(
            context["bounds_mm"], config["geometry_partition"]["authoritative_bounds_mm"]
        ):
            close_float(observed, configured, "case context bound", 1e-6)

        records = target_records(
            expected["target_geometry_id"],
            config["target_mesh"],
            pose_angles[expected["turntable_station_id"]],
        )
        geometry = target_geometry(records, expected["target_geometry_id"])
        target_mesh = audit["target_mesh"]
        expected_bounds = np.concatenate(
            (
                records["vertices"].reshape((-1, 3)).min(axis=0),
                records["vertices"].reshape((-1, 3)).max(axis=0),
            )
        )
        for observed, calculated in zip(target_mesh["bounds_mm"], expected_bounds):
            close_float(observed, calculated, "target mesh bound", 1e-6)
        if (
            target_mesh["triangle_count"] != len(records)
            or target_mesh["face_count"] != len(geometry["faces"])
            or target_mesh["vertex_count"] != len(geometry["vertices"])
            or target_mesh["closed_mesh_topology"] != geometry["closed_mesh_topology"]
        ):
            raise RuntimeError("target mesh audit differs from the reconstructed geometry")

        if expected["light_state_id"] == "RING_BASELINE":
            expected_source_count = 1
            expected_source_fluxes = [config["sources"]["ring"]["radiant_flux_w"]]
            source_triangle_count = 2 * config["sources"]["ring"]["angular_segments"]
        else:
            expected_source_count = len(config["sources"]["spot_pair"]["centers_world_mm"])
            expected_source_fluxes = [
                config["sources"]["spot_pair"]["radiant_flux_each_w"]
            ] * expected_source_count
            source_triangle_count = 2 * expected_source_count
        expected_scene_counts = {
            "source_count": expected_source_count,
            "geometry_body_count": 2 + expected_source_count,
            "geometry_face_count": 1 + target_mesh["face_count"] + expected_source_count,
            "geometry_triangle_count": context["triangle_count"]
            + target_mesh["triangle_count"]
            + source_triangle_count,
        }
        if any(report[key] != value for key, value in expected_scene_counts.items()):
            raise RuntimeError("solver scene counts differ from the run configuration")

        topology = target_mesh["closed_mesh_topology"]
        if any(
            topology[key] != 0
            for key in ("boundary_edge_count", "nonmanifold_edge_count", "orientation_error_count")
        ):
            raise RuntimeError("target mesh is not a closed oriented 2-manifold")
        if topology["vertex_count"] - topology["edge_count"] + target_mesh[
            "triangle_count"
        ] != 2:
            raise RuntimeError("target mesh Euler characteristic differs from a sphere-like solid")
        target = audit["target_irradiance"]
        if target["sample_count"] < matrix_gates["minimum_target_irradiance_sample_count"]:
            raise RuntimeError("target sample count is below the gate")
        if target["positive_sample_count"] < matrix_gates[
            "minimum_positive_target_irradiance_sample_count"
        ]:
            raise RuntimeError("positive target sample count is below the gate")

        if len(audit["artifacts"]) != 4 or {
            artifact["role"] for artifact in audit["artifacts"]
        } != set(role_names):
            raise RuntimeError("case artifact role set differs")
        case_artifacts = {}
        for artifact in audit["artifacts"]:
            artifact_path = validate_artifact(artifact, package, seen_paths)
            if artifact_path.parent != audit_path.parent or artifact_path.name != role_names[
                artifact["role"]
            ]:
                raise RuntimeError("case artifact path or name differs")
            case_artifacts[artifact["role"]] = artifact_path
        if case_artifacts["target_3d_irradiance_raw_hdf5"].read_bytes()[:8] != b"\x89HDF\r\n\x1a\n":
            raise RuntimeError("RAWXM3 artifact lacks the HDF5 signature")
        parsed_target = parse_target_text(
            case_artifacts["target_3d_irradiance_text_export"],
            geometry,
            report["source_emitted_power_w"],
        )
        compare_metric_dict(parsed_target, target, "target text metrics")

        parsed_report, html = parse_solver_html(case_artifacts["solver_html_report"])
        compare_metric_dict(parsed_report, report, "solver HTML metrics")
        recorded_seeds.add(report["main_seed_hex"])

        required_tokens = [
            "Direct Simulation Report",
            "TARGET_PROCEDURAL",
            "SENSOR_TARGET_3D",
            "context_black_absorber",
        ]
        required_tokens.extend(
            ["SOURCE_RING_NORMALIZED"]
            if expected["light_state_id"] == "RING_BASELINE"
            else ["SOURCE_SPOT_0_NORMALIZED", "SOURCE_SPOT_1_NORMALIZED"]
        )
        required_tokens.append(
            "matte_plastic_20"
            if expected["material_id"] == "MAT_PLASTIC_MATTE_20"
            else "SOP: Optical Polished"
        )
        if any(token not in html for token in required_tokens):
            raise RuntimeError("solver HTML lacks a required scene-binding token")
        wavelengths = [
            float(value)
            for value in re.findall(
                r"Wavelength</td>\s*<td[^>]*>([\d.]+)\s*nm", html, flags=re.I
            )
        ]
        if len(wavelengths) != report["source_count"] or any(
            not math.isclose(value, config["sources"]["wavelength_nm"], abs_tol=1e-9)
            for value in wavelengths
        ):
            raise RuntimeError("solver HTML source wavelength set differs from the run config")
        source_fluxes = [
            float(value)
            for value in re.findall(
                r"Flux value</td>\s*<td[^>]*>([\d.eE+-]+)\s*W;", html, flags=re.I
            )
        ]
        if len(source_fluxes) != len(expected_source_fluxes) or any(
            not math.isclose(observed, configured, rel_tol=1e-12, abs_tol=1e-12)
            for observed, configured in zip(source_fluxes, expected_source_fluxes)
        ):
            raise RuntimeError("solver HTML per-source fluxes differ from the run config")
        thread_match = re.search(
            r"<th>Total number of simulation threads</th>\s*<td>([\d,]+)", html, flags=re.I
        )
        if thread_match is None or int(thread_match.group(1).replace(",", "")) != solver[
            "threads"
        ]:
            raise RuntimeError("solver HTML thread count differs from the run config")

        csv_strings = {
            "case_id": audit["case_id"],
            "case_matrix_id": audit["axes"]["case_matrix_id"],
            "turntable_station_id": audit["axes"]["turntable_station_id"],
            "target_geometry_id": audit["axes"]["target_geometry_id"],
            "material_id": audit["axes"]["material_id"],
            "light_state_id": audit["axes"]["light_state_id"],
            "execution_status": audit["execution_status"],
            "numerical_quality_status": audit["numerical_quality_status"],
            "screening_gate_status": audit["screening_gate_status"],
            "relative_material_reference_case_id": audit[
                "relative_material_reference_case_id"
            ]
            or "",
            "relative_material_pairing_status": audit["relative_material_pairing_status"],
        }
        for field, expected_value in csv_strings.items():
            if csv_row[field] != expected_value:
                raise RuntimeError(f"case summary CSV {field} differs from the audit")
        csv_integers = {
            "case_index": audit["case_index"],
            "total_errors": report["total_errors"],
            "two_d_tangency_errors": report["two_d_tangency_errors"],
            "volume_body_not_closed_errors": report["volume_body_not_closed_errors"],
            "stopped_by_max_impacts": report["stopped_by_max_impacts"],
        }
        for field, expected_value in csv_integers.items():
            if int(csv_row[field]) != expected_value:
                raise RuntimeError(f"case summary CSV {field} differs from the audit")
        percentiles = target["normalized_irradiance_p10_p50_p90_w_m2_per_source_w"]
        csv_floats = {
            "target_reflected_power_w_per_source_w": target[
                "target_reflected_power_w_per_source_w"
            ],
            "irradiance_p10": percentiles[0],
            "irradiance_p50": percentiles[1],
            "irradiance_p90": percentiles[2],
            "uniformity_cv": target["normalized_uniformity_cv"],
            "minimum_field_margin_percent": camera["minimum_field_margin_percent"],
            "occluded_projected_fraction": camera["occluded_projected_fraction"],
            "relative_material_response": audit["relative_material_response"],
        }
        for field, expected_value in csv_floats.items():
            compare_optional_float(csv_row[field], expected_value, f"case summary CSV {field}")

    if len(audits) != 80:
        raise RuntimeError("case audit identities are not unique")
    relative = [
        audit
        for audit in audits.values()
        if audit["axes"]["case_matrix_id"] == "V7_L0_RELATIVE_LIGHTING"
    ]
    if len(relative) != 64:
        raise RuntimeError("relative-lighting audit count differs from 64")
    reference_ids = set()
    for audit in relative:
        reference_id = audit["relative_material_reference_case_id"]
        if audit["relative_material_pairing_status"] != "passed" or reference_id not in audits:
            raise RuntimeError("relative material pairing is incomplete")
        reference = audits[reference_id]
        if reference["axes"]["material_id"] != "MAT_PLASTIC_MATTE_20":
            raise RuntimeError("relative material reference is not plastic")
        pair_axes = (
            "case_matrix_id",
            "turntable_station_id",
            "target_geometry_id",
            "light_state_id",
            "camera_profile_id",
        )
        if any(audit["axes"][key] != reference["axes"][key] for key in pair_axes):
            raise RuntimeError("relative material reference axes differ")
        reference_ids.add(reference_id)
        expected_ratio = audit["target_irradiance"][
            "target_reflected_power_w_per_source_w"
        ] / reference["target_irradiance"]["target_reflected_power_w_per_source_w"]
        close_float(audit["relative_material_response"], expected_ratio, "relative material ratio")
    if len(reference_ids) != 32:
        raise RuntimeError("relative material pairing does not contain 32 unique references")

    fov = [
        audit
        for audit in audits.values()
        if audit["axes"]["case_matrix_id"] == "V7_L0_FOV_OCCLUSION"
    ]
    if len(fov) != 16:
        raise RuntimeError("FOV audit count differs from 16")
    field_threshold = matrix["screening_gates"][
        "minimum_linear_field_margin_each_side_percent"
    ]
    expected_field_status = (
        "passed"
        if all(
            audit["camera_proxy_metrics"]["minimum_field_margin_percent"] >= field_threshold
            for audit in fov
        )
        else "failed"
    )
    if status["field_margin_screening"] != expected_field_status:
        raise RuntimeError("aggregate field-margin status differs from the released threshold")

    expected_root_entries = {
        config["outputs"]["aggregate_manifest_name"],
        config["outputs"]["summary_csv_name"],
        config["outputs"]["cases_directory_name"],
        "materials",
    }
    if {path.name for path in package.iterdir()} != expected_root_entries:
        raise RuntimeError("result package root file set differs")
    transaction_dirs = [
        package.with_name(f".{package.name}.publish"),
        package.with_name(f".{package.name}.backup"),
    ]
    if any(path.exists() for path in transaction_dirs):
        raise RuntimeError("result transaction directory remains")

    return {
        "status": "passed",
        "result_id": manifest["result_id"],
        "case_count": len(audits),
        "solver_html_recomputed_case_count": len(audits),
        "target_text_recomputed_case_count": len(audits),
        "unique_recorded_seed_count": len(recorded_seeds),
        "relative_pair_count": len(reference_ids),
        "field_margin_screening": status["field_margin_screening"],
        "maximum_volume_body_not_closed_errors_observed": max(
            audit["solver_report"]["volume_body_not_closed_errors"]
            for audit in audits.values()
        ),
        "manifest_sha256": sha256(manifest_path),
    }


if __name__ == "__main__":
    print(json.dumps(validate(), indent=2, sort_keys=True))
