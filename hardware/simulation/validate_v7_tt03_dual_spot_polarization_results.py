#!/usr/bin/env python3
"""Independently validate the completed v2 TT03 dual-spot polarization package."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
from typing import Any, Iterable


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = REPO_ROOT / "hardware/simulation"
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt03_dual_spot_polarization_config_v2.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_tt03_dual_spot_polarization_results_v2.json"
DEFAULT_MANIFEST = (
    SPEOS_ROOT / "results/v7_tt03_dual_spot_polarization_v2/manifest.json"
)
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_tt03_dual_spot_polarization_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_tt03_dual_spot_polarization.py"

TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
ANGLES = [0, 45, 90, 135]
LAYERS = ["S0", "S1", "S2", "S3"]
ANALYZER_FORMULAS = {
    "I0": "(S0 + S1) / 2",
    "I45": "(S0 + S2) / 2",
    "I90": "(S0 - S1) / 2",
    "I135": "(S0 - S2) / 2",
}
CSV_FIELDS = [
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


class ValidationError(RuntimeError):
    """A package invariant did not hold."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    require(isinstance(payload, dict), f"JSON root is not an object: {path}")
    return payload


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def repository_relative(path: Path) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT)
    except ValueError as exc:
        raise ValidationError(f"path is outside the repository: {path}") from exc
    return relative.as_posix()


def repository_path(value: str, label: str) -> Path:
    require(isinstance(value, str) and value, f"{label} is not a repository path")
    path = (REPO_ROOT / value).resolve()
    repository_relative(path)
    return path


def require_within(path: Path, parent: Path, label: str) -> None:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError as exc:
        raise ValidationError(f"{label} is outside {parent}: {path}") from exc


def close_float(
    actual: Any,
    expected: Any,
    label: str,
    *,
    rel_tol: float = 1e-12,
    abs_tol: float = 1e-12,
) -> None:
    try:
        left = float(actual)
        right = float(expected)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{label} is not numeric: {actual!r}, {expected!r}") from exc
    require(math.isfinite(left) and math.isfinite(right), f"{label} is not finite")
    require(
        math.isclose(left, right, rel_tol=rel_tol, abs_tol=abs_tol),
        f"{label} differs: {left!r} != {right!r}",
    )


def finite_tree(value: Any, label: str) -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        require(math.isfinite(float(value)), f"{label} contains a non-finite number")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            finite_tree(item, f"{label}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            finite_tree(item, f"{label}.{key}")
        return
    raise ValidationError(f"{label} contains an unsupported value: {type(value).__name__}")


def merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def merged_config(path: Path) -> tuple[dict[str, Any], Path, dict[str, Any]]:
    override = load_json(path)
    base_record = override.get("base_config")
    require(base_record is not None, "v2 config does not declare base_config")
    base_path = repository_path(base_record, "base_config")
    require(base_path.is_file(), f"base config is missing: {base_path}")
    base = load_json(base_path)
    override_without_base = {key: value for key, value in override.items() if key != "base_config"}
    return merge_dicts(base, override_without_base), base_path, override


def expected_cases() -> list[dict[str, Any]]:
    return [
        {
            "case_id": f"TT03_S0_A{spot_0:03d}_S1_A{spot_1:03d}",
            "spot_0_angle_deg": spot_0,
            "spot_1_angle_deg": spot_1,
        }
        for spot_0, spot_1 in itertools.product(ANGLES, repeat=2)
    ]


def validate_artifact(
    record: dict[str, Any],
    package: Path,
    seen: set[str],
    label: str,
) -> Path:
    require(
        {"path", "role", "file_size", "sha256"}.issubset(record),
        f"{label} artifact metadata is incomplete",
    )
    path = repository_path(record["path"], f"{label} path")
    require_within(path, package, label)
    identity = str(path).casefold()
    require(identity not in seen, f"duplicate artifact path in {label}: {record['path']}")
    seen.add(identity)
    require(path.is_file(), f"{label} artifact is missing: {record['path']}")
    require(path.stat().st_size == record["file_size"], f"{label} size differs: {record['path']}")
    require(sha256(path) == record["sha256"], f"{label} hash differs: {record['path']}")
    return path


def artifact_by_role(records: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
    require(isinstance(records, list), f"{label} artifacts is not a list")
    indexed = {record.get("role"): record for record in records}
    require(len(indexed) == len(records), f"{label} contains duplicate artifact roles")
    return indexed


def compare_float_dict(actual: dict[str, Any], expected: dict[str, Any], label: str) -> None:
    require(set(actual) == set(expected), f"{label} keys differ")
    for key, expected_value in expected.items():
        close_float(actual[key], expected_value, f"{label}.{key}")


def parse_html_integer(html: str, heading: str, label: str) -> int:
    match = re.search(
        rf"<th>\s*{re.escape(heading)}\s*</th>\s*<td>\s*([\d,]+)",
        html,
        re.IGNORECASE,
    )
    require(match is not None, f"{label} HTML is missing {heading}")
    return int(match.group(1).replace(",", ""))


def relative_span(values: list[float], label: str) -> float:
    require(values, f"{label} has no values")
    mean = math.fsum(values) / len(values)
    require(math.isfinite(mean) and mean > 0.0, f"{label} mean is not positive and finite")
    return (max(values) - min(values)) / mean


def derived_stokes(flux: dict[str, Any], label: str) -> dict[str, float]:
    require(set(flux) == set(LAYERS), f"{label} Stokes keys differ")
    values = {name: float(flux[name]) for name in LAYERS}
    require(all(math.isfinite(value) for value in values.values()), f"{label} Stokes is non-finite")
    require(values["S0"] > 0.0, f"{label} S0 is not positive")
    q = values["S1"] / values["S0"]
    u = values["S2"] / values["S0"]
    v = values["S3"] / values["S0"]
    return {
        **values,
        "q": q,
        "u": u,
        "v": v,
        "dolp": math.hypot(q, u),
        "dop": math.hypot(q, u, v),
    }


def validate_case_gates(case: dict[str, Any], solver: dict[str, Any], label: str) -> None:
    metrics = case["solver_report"]
    power_balance = abs(
        metrics["generated_power_w"]
        - metrics["absorbed_power_w"]
        - metrics["radiated_power_w"]
        - metrics["error_power_w"]
        - metrics["stopped_power_w"]
    )
    error_counts = {
        "2D tangency": metrics["two_d_tangency_errors"],
        "Volume body not closed": metrics["volume_body_not_closed_errors"],
    }
    known_errors = metrics["total_errors"] == sum(
        error_counts[name] for name in solver["allowed_propagation_error_classes"]
    )
    expected = {
        "emitted_rays": ("eq", metrics["emitted_rays"], solver["stop_condition_rays"]),
        "total_errors": ("lte", metrics["total_errors"], solver["maximum_total_errors"]),
        "error_fraction": (
            "lte",
            metrics["total_errors"] / metrics["emitted_rays"],
            solver["maximum_error_fraction"],
        ),
        "error_power_w": ("lte", metrics["error_power_w"], solver["maximum_error_power_w"]),
        "volume_body_not_closed_errors": (
            "lte",
            metrics["volume_body_not_closed_errors"],
            solver["maximum_volume_body_not_closed_errors"],
        ),
        "stopped_by_max_impacts": (
            "lte",
            metrics["stopped_by_max_impacts"],
            solver["maximum_stopped_by_max_impacts"],
        ),
        "stopped_power_w": ("lte", metrics["stopped_power_w"], solver["maximum_stopped_power_w"]),
        "generated_power_w": ("close", metrics["generated_power_w"], solver["generated_power_w"]),
        "source_emitted_power_w": (
            "close",
            metrics["source_emitted_power_w"],
            solver["generated_power_w"],
        ),
        "power_balance_absolute_error_w": (
            "lte",
            power_balance,
            solver["power_balance_absolute_tolerance_w"],
        ),
        "all_errors_are_predeclared_classes": ("eq", known_errors, True),
    }
    gates = case["numerical_gates"]
    indexed = {gate["gate"]: gate for gate in gates}
    require(len(indexed) == len(gates) and set(indexed) == set(expected), f"{label} gate set differs")
    for name, (comparator, observed, threshold) in expected.items():
        gate = indexed[name]
        require(gate["comparator"] == comparator, f"{label} {name} comparator differs")
        if isinstance(observed, bool):
            require(gate["observed"] is observed, f"{label} {name} observation differs")
            require(gate["threshold"] is threshold, f"{label} {name} threshold differs")
            passed = observed is threshold
        else:
            close_float(gate["observed"], observed, f"{label} {name} observation")
            close_float(gate["threshold"], threshold, f"{label} {name} threshold")
            if comparator == "eq":
                passed = observed == threshold
            elif comparator == "lte":
                passed = observed <= threshold
            else:
                passed = abs(observed - threshold) <= solver["power_balance_absolute_tolerance_w"]
        require(gate["status"] == ("passed" if passed else "failed"), f"{label} {name} status differs")
    require(all(gate["status"] == "passed" for gate in gates), f"{label} has a failed numerical gate")


def package_tree_hash(package: Path) -> tuple[str, int]:
    files = sorted(
        (path for path in package.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(package).as_posix(),
    )
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(package).as_posix()
        record = f"{relative}\0{path.stat().st_size}\0{sha256(path)}\n"
        digest.update(record.encode("utf-8"))
    return digest.hexdigest(), len(files)


def validate(config_path: Path, audit_path: Path, manifest_path: Path) -> dict[str, Any]:
    config, base_path, override = merged_config(config_path)
    audit = load_json(audit_path)
    manifest = load_json(manifest_path)

    require(config["schema_version"] == 2, "merged config is not schema version 2")
    require(override["manifest_id"] == "polycamera-v7-tt03-dual-spot-polarization-config-v2", "unexpected v2 config identity")
    require(config["audit_id"] == "polycamera-v7-tt03-dual-spot-polarization-results-v2", "unexpected audit identity in config")
    require(config["result_id"] == "polycamera-v7-tt03-dual-spot-polarization-v2", "unexpected result identity in config")
    require(config["experiment"]["source_ids"] == ["SOURCE_SPOT_0", "SOURCE_SPOT_90"], "source IDs differ")
    require(config["acceptance"]["required_layer_names"] == LAYERS, "required Stokes layers differ")
    cases_expected = expected_cases()
    require(config["cases"] == cases_expected, "config is not the exact source-0-major Cartesian matrix")
    require(config["solver"]["stop_condition_rays"] == 4_000_000, "configured ray count is not 4,000,000")

    configured_audit = repository_path(config["outputs"]["audit"], "configured audit")
    package = repository_path(config["outputs"]["artifact_directory"], "configured package")
    configured_manifest = package / config["outputs"]["manifest"]
    require(configured_audit == audit_path, "audit argument differs from merged config output")
    require(configured_manifest == manifest_path, "manifest argument differs from merged config output")
    require(package.is_dir(), f"result package is missing: {package}")

    dependencies = {
        name: repository_path(value, f"dependency {name}")
        for name, value in config["dependencies"].items()
    }
    for name, path in dependencies.items():
        require(path.is_file(), f"merged dependency is missing: {name}: {path}")
    require(dependencies["preflight_v1_config"] == base_path, "v1 preflight config is not the merged base")

    installed = config["installed_assets"]
    plugin_path = Path(installed["plugin_sop"]).resolve()
    parameter_paths = {
        name: Path(value).resolve() for name, value in installed["parameter_files"].items()
    }
    require(plugin_path.is_file(), f"installed plugin is missing: {plugin_path}")
    for name, path in parameter_paths.items():
        require(path.is_file(), f"installed parameter file is missing: {name}: {path}")

    expected_inputs = {
        "config": sha256(config_path),
        "runner": sha256(RUNNER),
        **{name: sha256(path) for name, path in dependencies.items()},
        "plugin_sop": sha256(plugin_path),
        **{f"parameter_{name}": sha256(path) for name, path in parameter_paths.items()},
    }
    require(set(audit["input_sha256"]) == set(expected_inputs), "top audit input hash key set differs")
    for name, expected_hash in expected_inputs.items():
        require(audit["input_sha256"][name] == expected_hash, f"top audit input hash differs: {name}")
    require(audit["hash_convention"] == HASH_CONVENTION, "top audit hash convention differs")
    require(manifest["input_sha256"] == audit["input_sha256"], "manifest and top audit input hashes differ")
    for name, frozen_hash in config["frozen_sha256"].items():
        require(name in dependencies, f"frozen hash has no merged dependency: {name}")
        observed_hash = sha256(dependencies[name])
        require(observed_hash == frozen_hash, f"frozen dependency hash differs: {name}")
        require(audit["input_sha256"][name] == frozen_hash, f"top audit frozen hash differs: {name}")

    require(audit["execution_status"] == "passed", "top audit is not passed")
    require(manifest["execution_status"] == "passed", "manifest is not passed")
    require(audit["last_completed_stage"] == "acceptance_passed", "top audit did not finish acceptance")
    require(audit["audit_id"] == config["audit_id"], "top audit identity differs")
    require(manifest["result_id"] == config["result_id"], "manifest result identity differs")
    require(manifest["schema_version"] == 1, "manifest schema version differs")
    expected_config_record = repository_relative(config_path)
    require(audit["config_path"] == expected_config_record, "top audit config path differs")
    require(manifest["config_path"] == expected_config_record, "manifest config path differs")
    require(audit["date"] == manifest["date"] == config["date"], "audit/manifest date differs")
    require(audit["claim_boundary"] == manifest["claim_boundary"] == config["claim_boundary"], "claim boundaries differ")
    require(audit["acceptance"] == config["acceptance"], "top audit acceptance differs from merged config")
    require(audit["solver"] == config["solver"], "top audit solver differs from merged config")
    require(audit["acceptance_results"] == manifest["acceptance_results"], "audit and manifest acceptance results differ")
    require(audit["manifest_path"] == repository_relative(manifest_path), "top audit manifest path differs")

    expected_aggregate_paths = {
        "context_black_material": package / config["outputs"]["context_material"],
        "case_results_csv": package / config["outputs"]["case_results_csv"],
        "integrated_stokes_metrics": package / config["outputs"]["integrated_xmp_metrics"],
        "camera_pixel_metrics": package / config["outputs"]["camera_pixel_summary"],
        "camera_dofp_maps": package / config["outputs"]["camera_dofp_maps"],
        "aggregate_manifest": manifest_path,
    }
    top_artifacts = artifact_by_role(audit["artifacts"], "top audit")
    manifest_artifacts = artifact_by_role(manifest["artifacts"], "manifest")
    require(set(top_artifacts) == set(expected_aggregate_paths), "top aggregate artifact roles differ")
    require(
        set(manifest_artifacts) == set(expected_aggregate_paths) - {"aggregate_manifest"},
        "manifest aggregate artifact roles differ",
    )
    top_seen: set[str] = set()
    manifest_seen: set[str] = set()
    for role, expected_path in expected_aggregate_paths.items():
        observed_path = validate_artifact(top_artifacts[role], package, top_seen, f"top {role}")
        require(observed_path == expected_path.resolve(), f"top aggregate path differs: {role}")
        if role != "aggregate_manifest":
            manifest_observed = validate_artifact(
                manifest_artifacts[role], package, manifest_seen, f"manifest {role}"
            )
            require(manifest_observed == expected_path.resolve(), f"manifest aggregate path differs: {role}")
            require(manifest_artifacts[role] == top_artifacts[role], f"aggregate metadata disagrees: {role}")

    require(manifest["case_count"] == 16, "manifest case count is not 16")
    require(len(manifest["case_index"]) == 16, "manifest case index does not contain 16 records")
    require(len(audit["case_results"]) == 16, "top audit does not contain 16 cases")
    case_audits: list[dict[str, Any]] = []
    case_artifacts_by_path: dict[str, dict[str, Any]] = {}
    expected_package_files = {path.resolve() for path in expected_aggregate_paths.values()}
    case_artifact_seen: set[str] = set()
    expected_case_files = {
        "MONITOR_SOURCE_SPOT_0.xmp",
        "MONITOR_SOURCE_SPOT_90.xmp",
        "CAMERA_PROXY_STOKES.xmp",
        "solver_report.html",
    }

    for expected, index_record, top_case in zip(
        cases_expected, manifest["case_index"], audit["case_results"]
    ):
        case_id = expected["case_id"]
        label = f"case {case_id}"
        require(index_record["case_id"] == top_case["case_id"] == case_id, f"{label} identity differs")
        for angle_key in ("spot_0_angle_deg", "spot_1_angle_deg"):
            require(
                index_record[angle_key] == top_case[angle_key] == expected[angle_key],
                f"{label} {angle_key} differs",
            )
        require(index_record["execution_status"] == "passed", f"{label} manifest execution is not passed")
        require(index_record["numerical_quality_status"] == "passed", f"{label} manifest numerical status is not passed")

        expected_audit_path = package / "cases" / case_id / "audit.json"
        case_audit_path = repository_path(index_record["audit_path"], f"{label} audit")
        require(case_audit_path == expected_audit_path.resolve(), f"{label} audit path differs")
        require(case_audit_path.is_file(), f"{label} audit is missing")
        require(sha256(case_audit_path) == index_record["audit_sha256"], f"{label} audit hash differs")
        expected_package_files.add(case_audit_path)
        case = load_json(case_audit_path)
        require(case == top_case, f"{label} case audit and top audit record differ")
        case_audits.append(case)
        require(case["execution_status"] == "passed", f"{label} execution is not passed")
        require(case["numerical_quality_status"] == "passed", f"{label} numerical quality is not passed")
        require(case["solver_job_state"] == "FINISHED", f"{label} solver did not finish")
        validate_case_gates(case, config["solver"], label)

        artifacts = case["artifacts"]
        require(len(artifacts) == 4, f"{label} does not publish four artifacts")
        names = set()
        for record in artifacts:
            artifact_path = validate_artifact(record, package, case_artifact_seen, label)
            require(artifact_path.parent == case_audit_path.parent, f"{label} artifact is outside its case directory")
            names.add(artifact_path.name)
            expected_package_files.add(artifact_path)
            require(record["path"] not in case_artifacts_by_path, f"duplicate case artifact record: {record['path']}")
            case_artifacts_by_path[record["path"]] = record
        require(names == expected_case_files, f"{label} artifact filenames differ")

        expected_xmp_paths = {
            "SOURCE_SPOT_0": repository_relative(case_audit_path.parent / "MONITOR_SOURCE_SPOT_0.xmp"),
            "SOURCE_SPOT_90": repository_relative(case_audit_path.parent / "MONITOR_SOURCE_SPOT_90.xmp"),
            "camera_proxy": repository_relative(case_audit_path.parent / "CAMERA_PROXY_STOKES.xmp"),
        }
        require(case["xmp_paths"] == expected_xmp_paths, f"{label} XMP paths differ")

        solver_report = case["solver_report"]
        require(solver_report["emitted_rays"] == 4_000_000, f"{label} did not emit 4,000,000 rays")
        require(solver_report["source_count"] == 2, f"{label} does not have two sources")
        require(solver_report["geometry_body_count"] == 6, f"{label} body count is not 6")
        require(solver_report["geometry_face_count"] == 6, f"{label} face count is not 6")
        require(solver_report["geometry_triangle_count"] == 414_938, f"{label} triangle count is not 414938")
        require(
            case["context_import"]["body_count"] == config["acceptance"]["expected_context_body_count"]
            and case["context_import"]["face_count"] == config["acceptance"]["expected_context_face_count"]
            and case["context_import"]["triangle_count"]
            == config["acceptance"]["expected_context_triangle_count"],
            f"{label} context geometry counts differ",
        )
        solver_html_path = case_audit_path.parent / "solver_report.html"
        html = solver_html_path.read_text(encoding="utf-8")
        html_counts = {
            "emitted_rays": parse_html_integer(html, "Number of emitted rays", label),
            "source_count": parse_html_integer(html, "Number of sources", label),
            "geometry_body_count": parse_html_integer(html, "Number of bodies", label),
            "geometry_face_count": parse_html_integer(html, "Number of faces", label),
            "geometry_triangle_count": parse_html_integer(html, "Number of triangles", label),
        }
        for key, value in html_counts.items():
            require(value == solver_report[key], f"{label} HTML {key} differs from its audit")

    actual_package_files = {path.resolve() for path in package.rglob("*") if path.is_file()}
    require(actual_package_files == expected_package_files, "result package file set differs from published files")

    integrated_path = expected_aggregate_paths["integrated_stokes_metrics"]
    integrated = load_json(integrated_path)
    require(integrated["schema_version"] == 1, "integrated metrics schema differs")
    require(
        integrated["provenance"]
        == {
            "extractor": repository_relative(dependencies["xmp_extractor"]),
            "extractor_sha256": expected_inputs["xmp_extractor"],
        },
        "integrated metrics provenance differs",
    )
    integrated_files = integrated["files"]
    require(len(integrated_files) == 48, "integrated metrics does not contain 48 records")
    expected_xmp_order = [
        case["xmp_paths"][key]
        for case in case_audits
        for key in ("SOURCE_SPOT_0", "SOURCE_SPOT_90", "camera_proxy")
    ]
    integrated_paths = [record["path"] for record in integrated_files]
    require(len(set(integrated_paths)) == 48, "integrated metrics contains duplicate XMP paths")
    require(integrated_paths == expected_xmp_order, "integrated XMP record order or coverage differs")
    integrated_by_path = {record["path"]: record for record in integrated_files}
    derived_by_path: dict[str, dict[str, float]] = {}
    integration_tolerance = config["acceptance"]["maximum_xmp_integration_difference_w"]
    monitor_dimensions = config["experiment"]["post_polarizer_monitor_samples"]
    camera_dimensions = config["experiment"]["camera_proxy"]["samples"]

    for case in case_audits:
        for source_index, source_key in enumerate(["SOURCE_SPOT_0", "SOURCE_SPOT_90", "camera_proxy"]):
            path_record = case["xmp_paths"][source_key]
            label = f"integrated {case['case_id']} {source_key}"
            record = integrated_by_path[path_record]
            finite_tree(record, label)
            artifact = case_artifacts_by_path[path_record]
            actual_path = repository_path(path_record, label)
            require(record["file_size"] == artifact["file_size"] == actual_path.stat().st_size, f"{label} size differs")
            require(record["sha256"] == artifact["sha256"] == sha256(actual_path), f"{label} hash differs")
            require(record["is_radiometric"] is True, f"{label} is not radiometric")
            require(record["is_spectral"] is False, f"{label} is unexpectedly spectral")
            require(record["is_polarization_separated"] is True, f"{label} is not polarization separated")
            require(record["layer_separation"] == 4, f"{label} polarization layer enum differs")
            require(record["measure_type"] == 0 and record["sensor_type"] == 0, f"{label} radiometric metadata differs")

            if source_key == "camera_proxy":
                dimensions = camera_dimensions
                size_mm = config["experiment"]["camera_proxy"]["size_mm"]
            else:
                dimensions = monitor_dimensions
                size_mm = config["experiment"]["post_polarizer_monitor_size_mm"]
            require(record["pixel_dimensions"] == dimensions, f"{label} pixel dimensions differ")
            expected_bounds = [-size_mm[0] / 2.0, size_mm[0] / 2.0, -size_mm[1] / 2.0, size_mm[1] / 2.0]
            for index, expected_value in enumerate(expected_bounds):
                close_float(record["bounds_mm"][index], expected_value, f"{label} bounds[{index}]")
            expected_pixel_size = [size_mm[index] / dimensions[index] for index in range(2)]
            for index, expected_value in enumerate(expected_pixel_size):
                close_float(record["pixel_size_mm"][index], expected_value, f"{label} pixel size[{index}]")
            expected_area = expected_pixel_size[0] * expected_pixel_size[1] * 1e-6
            close_float(record["pixel_area_m2"], expected_area, f"{label} pixel area", abs_tol=1e-18)

            layers = record["layers"]
            require(len(layers) == 4, f"{label} does not contain four layers")
            require([layer["name"] for layer in layers] == LAYERS, f"{label} layer names differ")
            require([layer["index"] for layer in layers] == list(range(4)), f"{label} layer indices differ")
            flux: dict[str, float] = {}
            for layer in layers:
                layer_label = f"{label} {layer['name']}"
                for field in (
                    "sample_sum",
                    "minimum",
                    "maximum",
                    "integrated_flux_w",
                    "native_radiometric_flux_w",
                    "integration_native_difference_w",
                ):
                    require(math.isfinite(float(layer[field])), f"{layer_label} {field} is non-finite")
                require(layer["minimum"] <= layer["maximum"], f"{layer_label} extrema are inverted")
                difference = layer["integrated_flux_w"] - layer["native_radiometric_flux_w"]
                close_float(
                    layer["integration_native_difference_w"],
                    difference,
                    f"{layer_label} native difference",
                    abs_tol=1e-15,
                )
                require(
                    abs(layer["integration_native_difference_w"]) <= integration_tolerance,
                    f"{layer_label} native integration difference exceeds tolerance",
                )
                close_float(
                    layer["integrated_flux_w"],
                    layer["sample_sum"] * record["pixel_area_m2"],
                    f"{layer_label} independent integration",
                    abs_tol=1e-12,
                )
                flux[layer["name"]] = layer["integrated_flux_w"]
            metrics = derived_stokes(flux, label)
            derived_by_path[path_record] = metrics
            published_metrics = (
                case["camera_metrics"] if source_key == "camera_proxy" else case["monitor_metrics"][source_key]
            )
            compare_float_dict(published_metrics["integrated_stokes_w"], flux, f"{label} published Stokes")
            for field, derived_key in (
                ("q", "q"),
                ("u", "u"),
                ("v", "v"),
                ("degree_of_linear_polarization", "dolp"),
                ("degree_of_polarization", "dop"),
            ):
                close_float(published_metrics[field], metrics[derived_key], f"{label} {field}")

            if source_key == "camera_proxy":
                require(metrics["S0"] >= config["acceptance"]["minimum_camera_s0_flux_w"], f"{label} S0 is below threshold")
                require(metrics["dop"] <= config["acceptance"]["maximum_camera_integrated_dop"], f"{label} DoP exceeds threshold")
            else:
                angle = case[f"spot_{source_index}_angle_deg"]
                expected_normalized = config["polarizer_definitions"][str(angle)][
                    "expected_monitor_normalized_stokes"
                ]
                require(published_metrics["expected_normalized_stokes"] == expected_normalized, f"{label} expected Stokes differs")
                errors = {
                    component: abs(metrics[{"S1": "q", "S2": "u", "S3": "v"}[component]] - expected_value)
                    for component, expected_value in expected_normalized.items()
                }
                compare_float_dict(
                    published_metrics["normalized_stokes_absolute_error"], errors, f"{label} Stokes errors"
                )
                require(metrics["S0"] >= config["acceptance"]["minimum_monitor_s0_flux_w"], f"{label} S0 is below threshold")
                require(metrics["dolp"] >= config["acceptance"]["minimum_monitor_dolp"], f"{label} DoLP is below threshold")
                require(abs(metrics["v"]) <= config["acceptance"]["maximum_monitor_normalized_abs_s3"], f"{label} normalized S3 exceeds threshold")
                require(
                    max(errors.values())
                    <= config["acceptance"]["maximum_monitor_normalized_stokes_absolute_error"],
                    f"{label} normalized Stokes error exceeds threshold",
                )

    pixel_path = expected_aggregate_paths["camera_pixel_metrics"]
    pixel_summary = load_json(pixel_path)
    require(pixel_summary["schema_version"] == 1, "pixel summary schema differs")
    require(
        pixel_summary["provenance"]
        == {
            "extractor": repository_relative(dependencies["stokes_pixel_extractor"]),
            "extractor_sha256": expected_inputs["stokes_pixel_extractor"],
        },
        "pixel summary provenance differs",
    )
    pixel_files = pixel_summary["files"]
    expected_camera_paths = [case["xmp_paths"]["camera_proxy"] for case in case_audits]
    require(len(pixel_files) == 16, "pixel summary does not contain 16 camera records")
    require([record["path"] for record in pixel_files] == expected_camera_paths, "pixel summary coverage differs")
    require(len(set(expected_camera_paths)) == 16, "camera XMP paths are not unique")
    pixel_by_path = {record["path"]: record for record in pixel_files}
    pixel_count = math.prod(camera_dimensions)

    for case in case_audits:
        path_record = case["xmp_paths"]["camera_proxy"]
        label = f"pixel summary {case['case_id']}"
        record = pixel_by_path[path_record]
        finite_tree(record, label)
        actual_path = repository_path(path_record, label)
        artifact = case_artifacts_by_path[path_record]
        require(record["file_size"] == artifact["file_size"] == actual_path.stat().st_size, f"{label} size differs")
        require(record["sha256"] == artifact["sha256"] == sha256(actual_path), f"{label} hash differs")
        require(record["layer_names"] == LAYERS, f"{label} layer names differ")
        require(record["pixel_dimensions"] == camera_dimensions, f"{label} dimensions differ")
        require(
            record["positive_s0_sample_count"] >= config["acceptance"]["minimum_camera_positive_s0_sample_count"],
            f"{label} has too few positive S0 samples",
        )
        require(record["negative_s0_sample_count"] == 0, f"{label} has negative S0 samples")
        require(
            record["positive_s0_sample_count"]
            + record["negative_s0_sample_count"]
            + record["near_zero_s0_sample_count"]
            == pixel_count,
            f"{label} S0 sample counts do not sum to the pixel count",
        )
        physicality_fraction = record["physicality_violation_sample_count"] / pixel_count
        require(
            physicality_fraction
            <= config["acceptance"]["maximum_camera_pixel_physicality_violation_fraction"],
            f"{label} physicality fraction exceeds threshold",
        )
        metrics = derived_stokes(record["integrated_stokes_w"], label)
        integrated_metrics = derived_by_path[path_record]
        for layer in LAYERS:
            close_float(metrics[layer], integrated_metrics[layer], f"{label} integrated {layer}")
        for field, key in (
            ("q", "q"),
            ("u", "u"),
            ("v", "v"),
            ("degree_of_linear_polarization", "dolp"),
            ("degree_of_polarization", "dop"),
        ):
            close_float(record[field], metrics[key], f"{label} {field}")
        require(metrics["dop"] <= config["acceptance"]["maximum_camera_integrated_dop"], f"{label} DoP exceeds threshold")
        analyzer_expected = {
            "I0": (metrics["S0"] + metrics["S1"]) / 2.0,
            "I45": (metrics["S0"] + metrics["S2"]) / 2.0,
            "I90": (metrics["S0"] - metrics["S1"]) / 2.0,
            "I135": (metrics["S0"] - metrics["S2"]) / 2.0,
        }
        compare_float_dict(
            record["ideal_analyzer_integrated_flux_w"], analyzer_expected, f"{label} analyzer flux"
        )
        published = case["camera_metrics"]
        require(published["positive_s0_sample_count"] == record["positive_s0_sample_count"], f"{label} published positive count differs")
        require(published["negative_s0_sample_count"] == 0, f"{label} published negative count differs")
        close_float(published["physicality_violation_fraction"], physicality_fraction, f"{label} published physicality fraction")
        compare_float_dict(
            published["ideal_analyzer_integrated_flux_w"], analyzer_expected, f"{label} published analyzer flux"
        )

    maps_path = expected_aggregate_paths["camera_dofp_maps"]
    with gzip.open(maps_path, "rt", encoding="utf-8") as stream:
        maps = json.load(stream)
    require(isinstance(maps, dict), "DoFP maps root is not an object")
    require(maps["schema_version"] == 1, "DoFP maps schema differs")
    require(maps["quantity"] == "ideal linear-analyzer irradiance", "DoFP quantity differs")
    require(maps["units"] == "W/m^2", "DoFP units differ")
    require(maps["array_layout"] == "row-major nested arrays indexed as [y][x]", "DoFP array layout differs")
    require(maps["formulas"] == ANALYZER_FORMULAS, "DoFP analyzer formulas differ")
    tile = config["experiment"]["camera_proxy"]["receiver_frame_polarization_tile_deg"]
    require(maps["receiver_frame_polarization_tile_deg"] == tile, "DoFP receiver tile differs")
    require(
        maps["mosaic_selection"]
        == "receiver_frame_polarization_tile_deg[y % 2][x % 2] selects I<angle>",
        "DoFP mosaic selection differs",
    )
    require(maps["provenance"] == pixel_summary["provenance"], "DoFP provenance differs")
    map_files = maps["files"]
    require(len(map_files) == 16, "DoFP maps does not contain 16 records")
    require([record["path"] for record in map_files] == expected_camera_paths, "DoFP map coverage differs")
    for record in map_files:
        path_record = record["path"]
        case_id = Path(path_record).parent.name
        label = f"DoFP map {case_id}"
        require(record["pixel_dimensions"] == camera_dimensions, f"{label} dimensions differ")
        actual_xmp = repository_path(path_record, label)
        require(record["sha256"] == sha256(actual_xmp), f"{label} source XMP hash differs")
        require(record["sha256"] == pixel_by_path[path_record]["sha256"], f"{label} pixel-summary XMP hash differs")
        analyzer_maps = record["ideal_analyzer_irradiance_w_per_m2"]
        require(set(analyzer_maps) == set(ANALYZER_FORMULAS), f"{label} analyzer map keys differ")
        mosaic = record["mosaiced_irradiance_w_per_m2"]
        matrices = {**analyzer_maps, "mosaic": mosaic}
        for name, matrix in matrices.items():
            require(len(matrix) == camera_dimensions[1], f"{label} {name} height differs")
            for row_index, row in enumerate(matrix):
                require(len(row) == camera_dimensions[0], f"{label} {name} row {row_index} width differs")
                require(
                    all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in row),
                    f"{label} {name} row {row_index} contains a non-finite value",
                )
        for y in range(camera_dimensions[1]):
            for x in range(camera_dimensions[0]):
                analyzer_name = f"I{tile[y % 2][x % 2]}"
                close_float(mosaic[y][x], analyzer_maps[analyzer_name][y][x], f"{label} mosaic[{y}][{x}]", abs_tol=0.0, rel_tol=0.0)
                close_float(
                    analyzer_maps["I0"][y][x] + analyzer_maps["I90"][y][x],
                    analyzer_maps["I45"][y][x] + analyzer_maps["I135"][y][x],
                    f"{label} analyzer S0 identity[{y}][{x}]",
                )
        pixel_area = pixel_by_path[path_record]["pixel_area_m2"]
        integrated_analyzers = {
            name: math.fsum(value for row in matrix for value in row) * pixel_area
            for name, matrix in analyzer_maps.items()
        }
        compare_float_dict(
            integrated_analyzers,
            pixel_by_path[path_record]["ideal_analyzer_integrated_flux_w"],
            f"{label} independently integrated analyzer flux",
        )

    csv_path = expected_aggregate_paths["case_results_csv"]
    with csv_path.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        require(reader.fieldnames == CSV_FIELDS, "case CSV field order differs")
        csv_rows = list(reader)
    require(len(csv_rows) == 16, "case CSV does not contain 16 rows")
    for row, case in zip(csv_rows, case_audits):
        label = f"CSV {case['case_id']}"
        require(row["case_id"] == case["case_id"], f"{label} case ID differs")
        require(int(row["spot_0_angle_deg"]) == case["spot_0_angle_deg"], f"{label} spot-0 angle differs")
        require(int(row["spot_1_angle_deg"]) == case["spot_1_angle_deg"], f"{label} spot-1 angle differs")
        monitor_0 = case["monitor_metrics"]["SOURCE_SPOT_0"]["integrated_stokes_w"]["S0"]
        monitor_1 = case["monitor_metrics"]["SOURCE_SPOT_90"]["integrated_stokes_w"]["S0"]
        camera = case["camera_metrics"]
        expected_float_fields = {
            "monitor_0_s0_w": monitor_0,
            "monitor_1_s0_w": monitor_1,
            "total_monitor_s0_w": case["total_post_polarizer_monitor_s0_w"],
            "camera_s0_w": camera["integrated_stokes_w"]["S0"],
            "camera_q": camera["q"],
            "camera_u": camera["u"],
            "camera_v": camera["v"],
            "camera_dolp": camera["degree_of_linear_polarization"],
            "camera_dop": camera["degree_of_polarization"],
            "camera_s0_per_monitor_w": case["camera_s0_per_post_polarizer_monitor_w"],
        }
        for field, expected_value in expected_float_fields.items():
            close_float(row[field], expected_value, f"{label} {field}")
        require(int(row["camera_positive_s0_samples"]) == camera["positive_s0_sample_count"], f"{label} positive count differs")
        require(int(row["solver_total_errors"]) == case["solver_report"]["total_errors"], f"{label} solver error count differs")
        require(row["solver_seed"] == case["solver_report"]["main_seed_hex"], f"{label} solver seed differs")

    total_monitor_values = [case["total_post_polarizer_monitor_s0_w"] for case in case_audits]
    total_monitor_span = relative_span(total_monitor_values, "total monitor power")
    source_angle_results: dict[str, dict[str, Any]] = {}
    cross_talk_spans: dict[str, float] = {}
    for source_index, source_id in enumerate(config["experiment"]["source_ids"]):
        means: dict[str, float] = {}
        for angle in ANGLES:
            values = [
                case["monitor_metrics"][source_id]["integrated_stokes_w"]["S0"]
                for case in case_audits
                if case[f"spot_{source_index}_angle_deg"] == angle
            ]
            require(len(values) == 4, f"{source_id} angle {angle} does not have four cases")
            means[str(angle)] = math.fsum(values) / len(values)
            cross_talk_spans[f"{source_id}_A{angle:03d}"] = relative_span(
                values, f"{source_id} angle {angle} cross-talk"
            )
        source_angle_results[source_id] = {
            "mean_s0_w_by_angle": means,
            "relative_span": relative_span(list(means.values()), f"{source_id} angle means"),
        }
    maximum_angle_span = max(record["relative_span"] for record in source_angle_results.values())
    maximum_cross_talk_span = max(cross_talk_spans.values())
    pairwise = []
    for first, second in itertools.combinations(case_audits, 2):
        distance = math.hypot(
            first["camera_metrics"]["q"] - second["camera_metrics"]["q"],
            first["camera_metrics"]["u"] - second["camera_metrics"]["u"],
        )
        pairwise.append(
            {
                "first_case_id": first["case_id"],
                "second_case_id": second["case_id"],
                "linear_stokes_distance": distance,
            }
        )
    maximum_pairwise = max(record["linear_stokes_distance"] for record in pairwise)
    camera_s0 = [case["camera_metrics"]["integrated_stokes_w"]["S0"] for case in case_audits]
    require(min(camera_s0) > 0.0, "camera S0 modulation denominator is not positive")
    camera_modulation = (max(camera_s0) - min(camera_s0)) / (max(camera_s0) + min(camera_s0))

    reported = audit["acceptance_results"]
    require(reported["case_matrix_completeness"] == "passed_16_of_16", "reported case completeness differs")
    require(reported["polarization_sensitivity_gate"] == "passed", "reported polarization gate is not passed")
    close_float(reported["total_post_polarizer_power_relative_span"], total_monitor_span, "reported total monitor span")
    require(set(reported["single_source_angle_power"]) == set(source_angle_results), "reported source angle keys differ")
    for source_id, result in source_angle_results.items():
        compare_float_dict(
            reported["single_source_angle_power"][source_id]["mean_s0_w_by_angle"],
            result["mean_s0_w_by_angle"],
            f"reported {source_id} angle means",
        )
        close_float(
            reported["single_source_angle_power"][source_id]["relative_span"],
            result["relative_span"],
            f"reported {source_id} angle span",
        )
    close_float(reported["maximum_single_source_angle_power_relative_span"], maximum_angle_span, "reported maximum angle span")
    compare_float_dict(
        reported["single_source_cross_talk_power_relative_spans"],
        cross_talk_spans,
        "reported cross-talk spans",
    )
    close_float(
        reported["maximum_single_source_cross_talk_power_relative_span"],
        maximum_cross_talk_span,
        "reported maximum cross-talk span",
    )
    close_float(
        reported["maximum_camera_pairwise_linear_stokes_distance"],
        maximum_pairwise,
        "reported maximum camera q/u distance",
    )
    close_float(reported["camera_s0_modulation_depth"], camera_modulation, "reported camera S0 modulation")
    published_pairwise = audit["camera_pairwise_linear_stokes_distances"]
    require(len(published_pairwise) == len(pairwise) == 120, "published pairwise distance count differs")
    for observed, expected in zip(published_pairwise, pairwise):
        require(observed["first_case_id"] == expected["first_case_id"], "pairwise first case differs")
        require(observed["second_case_id"] == expected["second_case_id"], "pairwise second case differs")
        close_float(observed["linear_stokes_distance"], expected["linear_stokes_distance"], "published pairwise distance")

    acceptance = config["acceptance"]
    require(total_monitor_span <= acceptance["maximum_total_post_polarizer_power_relative_span"], "total monitor span exceeds threshold")
    require(maximum_angle_span <= acceptance["maximum_single_source_angle_power_relative_span"], "source angle span exceeds threshold")
    require(maximum_cross_talk_span <= acceptance["maximum_single_source_cross_talk_power_relative_span"], "cross-talk span exceeds threshold")
    require(maximum_pairwise >= acceptance["minimum_camera_pairwise_linear_stokes_distance"], "maximum camera q/u distance is below threshold")

    preflight_config = load_json(dependencies["preflight_v1_config"])
    preflight = load_json(dependencies["preflight_v1_result"])
    require(preflight["execution_status"] == "failed", "v1 preflight result is not failed")
    require(preflight["failure_type"] == "RuntimeError", "v1 preflight failure type differs")
    documented_failure = "TT03_S0_A045_S1_A135 camera proxy power is too low"
    require(preflight["failure"] == documented_failure, "v1 preflight failure reason differs")
    require(
        preflight["last_completed_stage"] == "integrated_and_pixel_stokes_extracted",
        "v1 preflight did not reach extracted camera evidence",
    )
    require(len(preflight["case_results"]) == 16, "v1 preflight does not contain 16 attempted cases")
    require(
        all(case["solver_report"]["emitted_rays"] == 500_000 for case in preflight["case_results"]),
        "v1 preflight cases did not each emit 500,000 rays",
    )
    preflight_pixel_path = repository_path(
        f"{preflight_config['outputs']['artifact_directory']}/{preflight_config['outputs']['camera_pixel_summary']}",
        "v1 preflight pixel summary",
    )
    preflight_pixels = load_json(preflight_pixel_path)
    require(len(preflight_pixels["files"]) == 16, "v1 preflight pixel summary does not contain 16 records")
    preflight_positive_counts = [
        record["positive_s0_sample_count"] for record in preflight_pixels["files"]
    ]
    require(min(preflight_positive_counts) == 0, "v1 preflight has no zero-signal camera case")
    require(max(preflight_positive_counts) == 5, "v1 preflight does not document the five-ray upper bound")
    require(all(0 <= value <= 5 for value in preflight_positive_counts), "v1 preflight signal count is outside zero to five")
    failed_case_record = next(
        record
        for record in preflight_pixels["files"]
        if Path(record["path"]).parent.name == "TT03_S0_A045_S1_A135"
    )
    require(failed_case_record["positive_s0_sample_count"] == 0, "v1 failed case is not a zero-signal case")
    require(failed_case_record["integrated_stokes_w"]["S0"] == 0.0, "v1 failed case S0 is not zero")
    require(
        any(
            "zero to five rays per case at 500000 emitted rays" in statement
            for statement in config["claim_boundary"]
        ),
        "v2 claim boundary does not document the v1 zero/low-signal preflight",
    )

    tree_sha256, package_file_count = package_tree_hash(package)
    return {
        "checked": {
            "config": {
                "path": repository_relative(config_path),
                "sha256": sha256(config_path),
            },
            "base_config": {
                "path": repository_relative(base_path),
                "sha256": sha256(base_path),
            },
            "audit": {
                "path": repository_relative(audit_path),
                "sha256": sha256(audit_path),
            },
            "manifest": {
                "path": repository_relative(manifest_path),
                "sha256": sha256(manifest_path),
            },
            "package": {
                "path": repository_relative(package),
                "file_count": package_file_count,
                "tree_sha256": tree_sha256,
                "tree_hash_convention": (
                    "SHA-256 over sorted UTF-8 records relative_path NUL file_size NUL "
                    "repository-normalized-file-sha256 LF"
                ),
            },
        },
        "validated_counts": {
            "merged_dependencies": len(dependencies),
            "cases": len(case_audits),
            "case_artifacts": len(case_artifacts_by_path),
            "integrated_xmp_records": len(integrated_files),
            "camera_pixel_records": len(pixel_files),
            "camera_dofp_records": len(map_files),
            "csv_records": len(csv_rows),
        },
        "recomputed_metrics": {
            "total_post_polarizer_power_relative_span": total_monitor_span,
            "single_source_angle_power_relative_spans": {
                source_id: result["relative_span"]
                for source_id, result in source_angle_results.items()
            },
            "maximum_single_source_angle_power_relative_span": maximum_angle_span,
            "maximum_single_source_cross_talk_power_relative_span": maximum_cross_talk_span,
            "maximum_camera_pairwise_linear_stokes_distance": maximum_pairwise,
            "camera_s0_modulation_depth": camera_modulation,
        },
        "preflight_v1": {
            "result_sha256": sha256(dependencies["preflight_v1_result"]),
            "execution_status": preflight["execution_status"],
            "failure": preflight["failure"],
            "minimum_positive_s0_sample_count": min(preflight_positive_counts),
            "maximum_positive_s0_sample_count": max(preflight_positive_counts),
        },
    }


def write_report(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    validator_path = Path(__file__).resolve()
    report: dict[str, Any] = {
        "validation_id": "polycamera-v7-tt03-dual-spot-polarization-validation-v1",
        "schema_version": 1,
        "hash_convention": HASH_CONVENTION,
        "validator": {
            "path": repository_relative(validator_path),
            "sha256": sha256(validator_path),
        },
        "status": "failed",
        "failures": [],
    }
    try:
        details = validate(args.config.resolve(), args.audit.resolve(), args.manifest.resolve())
        report.update(details)
        report["status"] = "passed"
    except Exception as exc:
        if isinstance(exc, ValidationError):
            report["failures"].append(str(exc))
        else:
            report["failures"].append(f"{type(exc).__name__}: {exc}")

    output_path = args.output.resolve()
    write_report(output_path, report)
    print(
        f"Validation {report['status']}: {len(report['failures'])} failure(s); "
        f"report={output_path}"
    )
    for failure in report["failures"]:
        print(f"FAIL: {failure}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
