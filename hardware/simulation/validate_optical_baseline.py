#!/usr/bin/env python3
"""Validate the traceable first-pass PolyCamera Speos input manifest."""

from __future__ import annotations

import csv
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import unquote, urlparse

if __package__:
    from .run_tspot4_sensitivity import build_rows, build_summary
else:
    from run_tspot4_sensitivity import build_rows, build_summary


REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = Path(__file__).parent / "speos" / "optical_baseline_v1.json"
ENVIRONMENT_PATH = Path(__file__).parent / "speos" / "pyspeos_environment_v1.json"
SENSITIVITY_CONFIG_PATH = (
    Path(__file__).parent / "speos" / "tspot4_sensitivity_config_v1.json"
)
SENSITIVITY_RESULT_PATH = (
    Path(__file__).parent / "speos" / "tspot4_sensitivity_results_v1.json"
)
SENSITIVITY_SCRIPT_PATH = Path(__file__).parent / "run_tspot4_sensitivity.py"
PYSPEOS_SMOKE_PATH = Path(__file__).parent / "speos" / "pyspeos_tspot4_smoke_v1.json"
PYSPEOS_SMOKE_SCRIPT_PATH = Path(__file__).parent / "run_pyspeos_tspot4_smoke.py"
MODE_B_CONSTRUCTION_CONFIG_PATH = (
    Path(__file__).parent / "speos" / "mode_b_descattering_construction_config_v1.json"
)
MODE_B_CONSTRUCTION_AUDIT_PATH = (
    Path(__file__).parent / "speos" / "mode_b_descattering_construction_v1.json"
)
MODE_B_CONSTRUCTION_SCRIPT_PATH = (
    Path(__file__).parent / "run_pyspeos_mode_b_construction.py"
)
BOM_PATH = REPO_ROOT / "hardware" / "bom" / "polycamera_v6_draft_bom.csv"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".py", ".svg", ".txt"}
ANALYTIC_REL_TOLERANCE = 1e-12
ANALYTIC_ABS_TOLERANCE = 1e-15


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def analytic_equivalent(actual: Any, expected: Any) -> bool:
    """Allow float64 portability drift while preserving structure and decisions."""
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            analytic_equivalent(actual[key], expected[key]) for key in actual
        )
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(
            analytic_equivalent(left, right) for left, right in zip(actual, expected)
        )
    if type(actual) is float or type(expected) is float:
        return (
            type(actual) is float and type(expected) is float
            and math.isfinite(actual) and math.isfinite(expected)
            and math.isclose(actual, expected, rel_tol=ANALYTIC_REL_TOLERANCE,
                             abs_tol=ANALYTIC_ABS_TOLERANCE)
        )
    return type(actual) is type(expected) and actual == expected


def close(actual: float, expected: float, tolerance: float, label: str, failures: list[str]) -> None:
    if abs(actual - expected) > tolerance:
        failures.append(f"{label}: expected {expected}, got {actual}")


def projected_field_through_flat_port(
    sensor_size_mm: float,
    focal_length_mm: float,
    air_gap_mm: float,
    glass_thickness_mm: float,
    water_path_mm: float,
    glass_index: float,
    water_index: float,
) -> float:
    air_angle = math.atan(sensor_size_mm / (2.0 * focal_length_mm))
    glass_angle = math.asin(math.sin(air_angle) / glass_index)
    water_angle = math.asin(math.sin(air_angle) / water_index)
    half_field = (
        air_gap_mm * math.tan(air_angle)
        + glass_thickness_mm * math.tan(glass_angle)
        + water_path_mm * math.tan(water_angle)
    )
    return 2.0 * half_field


def validate_target_fit(
    manifest: dict[str, Any], scene_id: str, failures: list[str]
) -> None:
    scene = manifest["scenes"][scene_id]
    field_width, field_height = scene["field_mm"]
    scale = 1.0 + 2.0 * scene["minimum_linear_field_margin_each_side_percent"] / 100.0
    definitions = manifest["targets"]["geometry_definitions"]
    for target_id in scene["target_geometry_ids"]:
        width, height = definitions[target_id]["screening_projection_mm"]
        if width * scale > field_width + 1e-6:
            failures.append(f"{scene_id}/{target_id}: horizontal field margin fails")
        if height * scale > field_height + 1e-6:
            failures.append(f"{scene_id}/{target_id}: vertical field margin fails")


def validate_local_markdown_links(paths: list[Path], failures: list[str]) -> None:
    link_pattern = re.compile(r"(?<!!)\[[^]]+\]\(([^)]+)\)")
    for path in paths:
        if not path.is_file():
            failures.append(f"missing validation document: {path.relative_to(REPO_ROOT)}")
            continue
        text = path.read_text(encoding="utf-8")
        for raw_target in link_pattern.findall(text):
            target = raw_target.strip().strip("<>")
            parsed = urlparse(target)
            if parsed.scheme or target.startswith("#"):
                continue
            relative_path = unquote(target.split("#", 1)[0])
            if not relative_path:
                continue
            resolved = (path.parent / relative_path).resolve()
            if not resolved.exists():
                failures.append(f"broken local link in {path.relative_to(REPO_ROOT)}: {target}")


def expected_sensitivity_row_count(config: dict[str, Any]) -> int:
    source = config["source_model"]
    common_count = (
        len(source["beam_half_power_half_angles_deg"])
        * len(config["light_states"])
        * len(source["flux_scale_levels"])
        * len(source["polarizer_transmission_levels"])
        * len(source["degree_of_linear_polarization_levels"])
    )
    total = 0
    for scene in config["scenes"].values():
        surface_count = (
            len(scene["surface_proxies"])
            if scene["scene_type"] == "camera_visible_surface"
            else 1
        )
        total += (
            common_count
            * surface_count
            * len(scene["medium_state_ids"])
            * len(scene["wavelengths_nm"])
        )
    return total


def expected_sensitivity_keys(config: dict[str, Any]) -> set[tuple[Any, ...]]:
    source = config["source_model"]
    keys: set[tuple[Any, ...]] = set()
    for scene_id, scene in config["scenes"].items():
        surface_ids = (
            scene["surface_proxies"].keys()
            if scene["scene_type"] == "camera_visible_surface"
            else ["field_plane"]
        )
        dimensions = product(
            surface_ids,
            scene["medium_state_ids"],
            scene["wavelengths_nm"],
            config["light_states"],
            source["beam_half_power_half_angles_deg"],
            source["flux_scale_levels"],
            source["polarizer_transmission_levels"],
            source["degree_of_linear_polarization_levels"],
        )
        for surface_id, medium_id, wavelength, state, beam, flux, transmission, dolp in dimensions:
            keys.add(
                (
                    scene_id,
                    surface_id,
                    medium_id,
                    float(wavelength),
                    state["state_id"],
                    float(beam),
                    float(flux),
                    float(transmission),
                    float(dolp),
                )
            )
    return keys


def sensitivity_row_key(row: dict[str, str]) -> tuple[Any, ...]:
    return (
        row["scene_id"],
        row["surface_id"],
        row["medium_state_id"],
        float(row["wavelength_nm"]),
        row["light_state_id"],
        float(row["beam_half_power_half_angle_deg"]),
        float(row["flux_scale"]),
        float(row["polarizer_transmission"]),
        float(row["source_dolp"]),
    )


def recompute_two_head_screen(
    config: dict[str, Any], rows: list[dict[str, str]]
) -> dict[str, bool]:
    nominal_rows = [
        row
        for row in rows
        if row["light_state_id"] == "TWO_ADJACENT_SAME_AXIS"
        and float(row["flux_scale"]) == 1.0
        and float(row["polarizer_transmission"]) == 0.5
        and float(row["source_dolp"]) == 0.99
        and float(row["wavelength_nm"]) == 555.0
        and row["medium_state_id"] in {"AIR_CLEAR", "WATER_CLEAR", "FOG_CLEAR"}
    ]
    groups: dict[tuple[str, float], list[dict[str, str]]] = {}
    for row in nominal_rows:
        key = (row["scene_id"], float(row["beam_half_power_half_angle_deg"]))
        groups.setdefault(key, []).append(row)

    passes: dict[tuple[str, float], bool] = {}
    for (scene_id, beam), group in groups.items():
        gate = config["screening_gates"][
            "near_field" if scene_id == "NEARFIELD_POLAR_3D" else "remote_field"
        ]
        passed = (
            min(float(row["positive_coverage"]) for row in group)
            >= gate["minimum_positive_coverage"]
            and min(float(row["coverage_above_10pct_peak"]) for row in group)
            >= gate["minimum_coverage_above_10pct_peak"]
            and min(float(row["normalized_p10"]) for row in group)
            >= gate["minimum_normalized_p10"]
        )
        if scene_id == "NEARFIELD_POLAR_3D":
            passed = passed and (
                max(float(row["uniformity_cv_positive"]) for row in group)
                <= gate["maximum_uniformity_cv_positive"]
            )
        passes[(scene_id, beam)] = passed

    angles = config["source_model"]["beam_half_power_half_angles_deg"]
    narrow = min(angles)
    broad = max(angles)
    return {
        "candidate_9deg_near_field_pass": passes[("NEARFIELD_POLAR_3D", narrow)],
        "separate_ds_21deg_proxy_near_field_pass": passes[
            ("NEARFIELD_POLAR_3D", broad)
        ],
        "all_remote_geometry_bounds_pass": all(
            passed
            for (scene_id, _), passed in passes.items()
            if scene_id != "NEARFIELD_POLAR_3D"
        ),
    }


def validate_sensitivity_evidence(
    manifest: dict[str, Any], failures: list[str]
) -> tuple[int, dict[str, Any]]:
    config = load_json(SENSITIVITY_CONFIG_PATH)
    result = load_json(SENSITIVITY_RESULT_PATH)
    smoke = load_json(PYSPEOS_SMOKE_PATH)
    mode_a_geometry = load_json(REPO_ROOT / config["dependencies"]["mode_a_geometry"])
    mode_b_geometry = load_json(REPO_ROOT / config["dependencies"]["mode_b_geometry"])
    regenerated_rows = build_rows(config, manifest, mode_a_geometry, mode_b_geometry)
    regenerated_summary = build_summary(config, manifest, regenerated_rows)

    if config["manifest_id"] != "polycamera-tspot4-sensitivity-config-v1":
        failures.append("unexpected TSPOT4 sensitivity config manifest_id")
    if result["experiment_id"] != "polycamera-tspot4-sensitivity-results-v1":
        failures.append("unexpected TSPOT4 sensitivity result experiment_id")
    if result["execution_status"] != "analytic_proxy_completed":
        failures.append("TSPOT4 analytic sensitivity result is not complete")
    if result["speos_execution_status"] != "not_run":
        failures.append("analytic sensitivity evidence must not claim an A/B Speos solve")
    if result.get("hash_convention") != (
        "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
    ):
        failures.append("unexpected sensitivity hash convention")
    if not result.get("runtime", {}).get("python") or not result.get("runtime", {}).get("numpy"):
        failures.append("sensitivity result must record Python and NumPy versions")

    for state in config["light_states"]:
        if len(state["light_indices"]) != len(state["polarization_axes_deg"]):
            failures.append(f"light-state axis count mismatch: {state['state_id']}")

    input_paths = {
        "config": SENSITIVITY_CONFIG_PATH,
        "script": SENSITIVITY_SCRIPT_PATH,
    }
    input_paths.update(
        {
            key: REPO_ROOT / relative_path
            for key, relative_path in config["dependencies"].items()
        }
    )
    for key, path in input_paths.items():
        if not path.is_file():
            failures.append(f"missing sensitivity input: {path}")
        elif result["input_sha256"].get(key) != sha256(path):
            failures.append(f"stale sensitivity input hash: {key}")

    row_table = result["row_table"]
    csv_path = REPO_ROOT / row_table["path"]
    expected_rows = expected_sensitivity_row_count(config)
    expected_keys = expected_sensitivity_keys(config)
    actual_rows = 0
    csv_rows: list[dict[str, str]] = []
    actual_keys: set[tuple[Any, ...]] = set()
    duplicate_keys = 0
    scene_ids: set[str] = set()
    beam_angles: set[float] = set()
    light_counts: set[int] = set()
    if not csv_path.is_file():
        failures.append(f"missing sensitivity row table: {csv_path}")
    else:
        if row_table["sha256"] != sha256(csv_path):
            failures.append("sensitivity CSV hash mismatch")
        with csv_path.open("r", newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != row_table["columns"]:
                failures.append("sensitivity CSV columns do not match result manifest")
            forbidden_columns = {
                "aggregate_dolp_p10",
                "aggregate_dolp_p50",
                "aggregate_dolp_p90",
                "analyzer_modulation_p50",
                "analyzer_0deg_lux_p50",
                "analyzer_45deg_lux_p50",
                "analyzer_90deg_lux_p50",
                "analyzer_135deg_lux_p50",
            }
            if forbidden_columns.intersection(reader.fieldnames or []):
                failures.append("scalar sensitivity CSV must not contain Stokes/analyzer outputs")
            state_by_id = {state["state_id"]: state for state in config["light_states"]}
            text_columns = {
                "scene_id",
                "surface_id",
                "medium_state_id",
                "light_state_id",
                "axis_strategy",
            }
            evidence_mismatches = 0
            for row_index, row in enumerate(reader):
                actual_rows += 1
                csv_rows.append(row)
                scene_ids.add(row["scene_id"])
                beam_angles.add(float(row["beam_half_power_half_angle_deg"]))
                light_counts.add(int(row["light_count"]))
                key = sensitivity_row_key(row)
                if key in actual_keys:
                    duplicate_keys += 1
                actual_keys.add(key)
                for metric in (reader.fieldnames or []):
                    if metric not in text_columns and not math.isfinite(float(row[metric])):
                        failures.append(f"non-finite sensitivity value: {metric}")
                        break
                state = state_by_id.get(row["light_state_id"])
                if state is None:
                    failures.append(f"unknown sensitivity light state: {row['light_state_id']}")
                    continue
                if int(row["light_count"]) != len(state["light_indices"]):
                    failures.append(f"light count mismatch: {row['light_state_id']}")
                if row["axis_strategy"] != state["axis_strategy"]:
                    failures.append(f"axis strategy mismatch: {row['light_state_id']}")
                expected_flux = (
                    config["source_model"]["reference_luminous_flux_before_polarizer_lm"]
                    * float(row["flux_scale"])
                    * float(row["polarizer_transmission"])
                )
                if abs(float(row["post_polarizer_flux_lm_per_head"]) - expected_flux) > 1e-9:
                    failures.append("post-polarizer flux invariant failed")
                expected_exponent = math.log(0.5) / math.log(
                    math.cos(math.radians(float(row["beam_half_power_half_angle_deg"])))
                )
                if abs(float(row["cosine_power_exponent"]) - expected_exponent) > 1e-12:
                    failures.append("cosine-power exponent invariant failed")
                if row_index < len(regenerated_rows):
                    regenerated = regenerated_rows[row_index]
                    if any(
                        not (analytic_equivalent(float(row[column]), regenerated[column])
                             if type(regenerated[column]) is float
                             else row[column] == str(regenerated[column]))
                        for column in (reader.fieldnames or [])
                    ):
                        evidence_mismatches += 1
            if evidence_mismatches:
                failures.append(
                    "sensitivity CSV differs from regenerated evidence in "
                    f"{evidence_mismatches} rows"
                )
    if actual_rows != expected_rows or row_table["row_count"] != expected_rows:
        failures.append(
            f"sensitivity row count: expected {expected_rows}, got {actual_rows}"
        )
    if duplicate_keys:
        failures.append(f"sensitivity CSV contains {duplicate_keys} duplicate parameter rows")
    if actual_keys != expected_keys:
        failures.append(
            "sensitivity CSV Cartesian product mismatch: "
            f"missing={len(expected_keys - actual_keys)}, extra={len(actual_keys - expected_keys)}"
        )
    if scene_ids != set(config["scenes"]):
        failures.append("sensitivity CSV scene set mismatch")
    if beam_angles != set(config["source_model"]["beam_half_power_half_angles_deg"]):
        failures.append("sensitivity CSV beam-angle set mismatch")
    if light_counts != {1, 2, 3, 4}:
        failures.append("sensitivity CSV must contain 1/2/3/4-head states")

    summary = result["summary"]
    if not analytic_equivalent(summary, regenerated_summary):
        failures.append("sensitivity JSON summary differs from regenerated evidence")
    screen = summary["two_head_screen"]
    if csv_rows:
        recomputed_screen = recompute_two_head_screen(config, csv_rows)
        for key, expected in recomputed_screen.items():
            if screen.get(key) != expected:
                failures.append(f"two-head screen does not match CSV: {key}")
    if screen["candidate_9deg_near_field_pass"]:
        failures.append("selected 9 degree candidate near-field screen unexpectedly passes")
    if not screen["separate_ds_21deg_proxy_near_field_pass"]:
        failures.append("separate DS-derived 21 degree near-field proxy unexpectedly fails")
    if not screen["all_remote_geometry_bounds_pass"]:
        failures.append("two-head remote geometry bounds unexpectedly fail")
    if summary["polarization_scope"]["propagation_status"] != "not_modeled":
        failures.append("analytic screen must not claim Stokes propagation")
    close(
        summary["post_polarizer_flux_lm_per_head_range"][0],
        63.875,
        1e-9,
        "minimum post-polarizer flux proxy",
        failures,
    )
    close(
        summary["post_polarizer_flux_lm_per_head_range"][1],
        355.875,
        1e-9,
        "maximum post-polarizer flux proxy",
        failures,
    )
    fog_high = next(
        item
        for item in summary["medium_transmittance"]
        if item["medium_state_id"] == "FOG_HIGH"
    )
    close(
        fog_high["round_trip_transmittance"],
        math.exp(-2.0 * 0.7824 * 3.0),
        1e-12,
        "FOG_HIGH round-trip transmittance",
        failures,
    )

    sensitivity_manifest = manifest.get("sensitivity_screening", {})
    if sensitivity_manifest.get("analytic_row_count") != expected_rows:
        failures.append("optical baseline sensitivity row count is stale")
    if sensitivity_manifest.get("ab_speos_scene_status") != "not_run":
        failures.append("optical baseline must keep A/B Speos scene status not_run")

    if smoke["audit_id"] != "polycamera-pyspeos-tspot4-smoke-v1":
        failures.append("unexpected PySpeos smoke audit_id")
    if smoke["execution_status"] != "passed":
        failures.append("standalone PySpeos CPU smoke test did not pass")
    if smoke.get("hash_convention") != result.get("hash_convention"):
        failures.append("PySpeos smoke hash convention mismatch")
    if smoke["solver_license_checkout"] != "demonstrated_by_completed_cpu_compute":
        failures.append("solver license checkout is not demonstrated")
    if smoke["input_sha256"]["config"] != sha256(SENSITIVITY_CONFIG_PATH):
        failures.append("PySpeos smoke config hash is stale")
    if smoke["input_sha256"]["script"] != sha256(PYSPEOS_SMOKE_SCRIPT_PATH):
        failures.append("PySpeos smoke script hash is stale")
    probe = smoke["polarized_text_ray_probe"]
    if probe["offline_round_trip"] != "passed":
        failures.append("polarized text ray offline round trip did not pass")
    if probe["solver_ingestion_status"] != "blocked":
        failures.append("polarized text ray interface boundary changed; re-audit it")
    if probe.get("error_name") != "OPTInvalidFileInput":
        failures.append("unexpected polarized text ray ingestion failure")
    smoke_results = smoke.get("results", [])
    result_suffixes = {
        Path(artifact.get("path", "")).suffix.lower() for artifact in smoke_results
    }
    if not {".xmp", ".html"}.issubset(result_suffixes):
        failures.append("PySpeos smoke evidence must contain local XMP and HTML results")
    for artifact in [smoke["ray_file"], *smoke_results]:
        if artifact.get("transport", "local_path") != "local_path":
            failures.append("PySpeos smoke evidence must use local artifact paths")
            continue
        artifact_path = REPO_ROOT / artifact["path"]
        if not artifact_path.is_file():
            failures.append(f"missing PySpeos smoke artifact: {artifact_path}")
        elif artifact["sha256"] != sha256(artifact_path):
            failures.append(f"PySpeos smoke artifact hash mismatch: {artifact_path}")
        elif artifact.get("file_size") != artifact_path.stat().st_size:
            failures.append(f"PySpeos smoke artifact size mismatch: {artifact_path}")

    return expected_rows, screen


def validate_pilot_bom(failures: list[str]) -> None:
    with BOM_PATH.open("r", newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    by_id = {row["item_id"]: row for row in rows}
    if len(by_id) != len(rows):
        failures.append("v6 BOM contains duplicate item IDs")
    required = by_id.get("V6-017", {})
    optional = by_id.get("V6-026", {})
    mounts = by_id.get("V6-012", {})
    if required.get("part_number") != "TSPOT4-WHI-9-POL":
        failures.append("v6 BOM pilot spot-light order code mismatch")
    if required.get("quantity") != "2":
        failures.append("v6 BOM must contain two required pilot spot heads")
    if "not a validated deployment count" not in required.get("notes", ""):
        failures.append("v6 BOM must limit the two-head pilot to characterization")
    if optional.get("part_number") != "TSPOT4-WHI-9-POL":
        failures.append("v6 BOM optional spot-light order code mismatch")
    if optional.get("quantity") != "2":
        failures.append("v6 BOM must contain two optional expansion spot heads")
    if "four mechanical mounts and channels" not in optional.get("notes", ""):
        failures.append("v6 BOM must retain four expansion mounts and channels")
    if mounts.get("quantity") != "4":
        failures.append("v6 BOM must retain four mechanical light mounts")


def validate_mode_b_construction_evidence(
    manifest: dict[str, Any], failures: list[str]
) -> dict[str, Any]:
    config = load_json(MODE_B_CONSTRUCTION_CONFIG_PATH)
    audit = load_json(MODE_B_CONSTRUCTION_AUDIT_PATH)
    baseline_record = manifest.get("mode_b_construction_proof", {})

    if config.get("manifest_id") != "polycamera-mode-b-descattering-construction-config-v1":
        failures.append("unexpected Mode B construction config manifest_id")
    if audit.get("audit_id") != "polycamera-mode-b-descattering-construction-v1":
        failures.append("unexpected Mode B construction audit_id")
    if audit.get("execution_status") != "passed":
        failures.append("Mode B construction proof did not pass")
    if audit.get("construction_proof_status") != "construction_proof_cpu_compute_passed":
        failures.append("Mode B construction proof status is not complete")
    if audit.get("last_completed_stage") != "export_reload_verified":
        failures.append("Mode B construction proof export was not reloaded and verified")
    if audit.get("model_reload_status") != "passed_topology_and_bindings":
        failures.append("Mode B construction proof model reload did not pass")
    if type(audit.get("model_reload_generated_files_removed")) is not int:
        failures.append("Mode B construction proof did not audit reload-generated files")
    if audit.get("solver_license_checkout") != "demonstrated_by_completed_cpu_compute":
        failures.append("Mode B construction proof does not demonstrate solver checkout")
    if audit.get("validated_descattering_result") is not False:
        failures.append("Mode B construction proof must not claim a validated descattering result")
    if audit.get("full_ab_scene_status") != "not_run":
        failures.append("Mode B construction proof must keep full A/B scenes not_run")
    if audit.get("claim_boundary") != config.get("claim_boundary"):
        failures.append("Mode B construction claim boundary differs from its config")
    if audit.get("inputs") != {
        "source": config["source"],
        "window": config["window"],
        "medium": config["medium"],
        "target": config["target"],
        "solver": config["solver"],
    }:
        failures.append("Mode B construction audit inputs differ from its config")

    capability = audit.get("capability_boundary", {})
    if capability.get("runtime_medium") != "homogeneous_volume_optic_total_extinction_proxy":
        failures.append("Mode B construction runtime medium boundary changed")
    if capability.get("intended_hg_material") != "offline_file_generated_not_active_in_scene":
        failures.append("Mode B intended HG material boundary changed")
    if capability.get("volumetric_backscatter_result") != "not_available":
        failures.append("Mode B construction proof must not claim volumetric backscatter")
    if capability.get("backward_sensor_scope") != "all_backward_paths_no_target_sequence_filter":
        failures.append("Mode B backward-sensor path boundary changed")

    expected_inventory = {
        "geometry_bodies": [
            "SOURCE_ACTIVE_PLANE",
            "WINDOW_NBK7",
            "WATER_MEDIUM_EXTINCTION_PROXY",
            "TARGET_WHITE_LAMBERTIAN",
        ],
        "sources": ["SOURCE_MODE_B_NORMALIZED"],
        "sensors": ["SENSOR_FORWARD_PATH", "SENSOR_BACKWARD_IRRADIANCE"],
        "optical_properties": [
            "OP_WINDOW_NBK7",
            "OP_WATER_MEDIUM_EXTINCTION_PROXY",
            "OP_TARGET_WHITE_LAMBERTIAN",
        ],
        "simulation": "ModeB_Descattering_Construction_Proof",
    }
    if audit.get("model_inventory") != expected_inventory:
        failures.append("Mode B construction model inventory changed")
    expected_reload_verification = {
        "body_names": sorted(expected_inventory["geometry_bodies"]),
        "optical_property_geometry_bodies": {
            "OP_TARGET_WHITE_LAMBERTIAN": ["TARGET_WHITE_LAMBERTIAN"],
            "OP_WATER_MEDIUM_EXTINCTION_PROXY": ["WATER_MEDIUM_EXTINCTION_PROXY"],
            "OP_WINDOW_NBK7": ["WINDOW_NBK7"],
        },
        "source_geometry_bodies": ["SOURCE_ACTIVE_PLANE"],
        "source_reverse_normals": [False],
        "simulation_sources": expected_inventory["sources"],
        "simulation_sensors": sorted(expected_inventory["sensors"]),
    }
    if audit.get("model_reload_verification") != expected_reload_verification:
        failures.append("Mode B reloaded model topology or feature bindings changed")

    input_paths = {
        "config": MODE_B_CONSTRUCTION_CONFIG_PATH,
        "script": MODE_B_CONSTRUCTION_SCRIPT_PATH,
    }
    input_paths.update(
        {
            key: REPO_ROOT / relative_path
            for key, relative_path in config["dependencies"].items()
        }
    )
    for key, path in input_paths.items():
        if not path.is_file():
            failures.append(f"missing Mode B construction input: {path}")
        elif audit.get("input_sha256", {}).get(key) != sha256(path):
            failures.append(f"stale Mode B construction input hash: {key}")

    role_suffixes: dict[str, list[str]] = {}
    seen_paths: set[str] = set()
    for artifact in audit.get("artifacts", []):
        relative_path = artifact.get("path", "")
        if not relative_path or relative_path in seen_paths:
            failures.append(f"invalid or duplicate Mode B artifact path: {relative_path}")
            continue
        seen_paths.add(relative_path)
        artifact_path = REPO_ROOT / relative_path
        role = artifact.get("role", "")
        role_suffixes.setdefault(role, []).append(artifact_path.suffix.lower())
        if role == "solver_result" and artifact.get("transport") != "local_path":
            failures.append(f"Mode B solver artifact must use a local path: {artifact_path}")
        if not artifact_path.is_file():
            failures.append(f"missing Mode B construction artifact: {artifact_path}")
        elif artifact.get("sha256") != sha256(artifact_path):
            failures.append(f"Mode B construction artifact hash mismatch: {artifact_path}")
        elif artifact.get("file_size") != artifact_path.stat().st_size:
            failures.append(f"Mode B construction artifact size mismatch: {artifact_path}")

    artifact_directory = REPO_ROOT / config["outputs"]["artifact_directory"]
    expected_artifact_paths = {
        config["outputs"]["diagram"],
        *(
            str(
                (artifact_directory / config["outputs"][file_key]).relative_to(REPO_ROOT)
            ).replace("\\", "/")
            for file_key in (
                "model_file_name",
                "medium_file_name",
                "target_file_name",
                "forward_result_file_name",
                "backward_result_file_name",
                "solver_report_file_name",
            )
        ),
    }
    if seen_paths != expected_artifact_paths:
        failures.append("Mode B construction artifact paths differ from the config")
    if artifact_directory.is_dir():
        actual_directory_entries = {
            str(path.relative_to(REPO_ROOT)).replace("\\", "/")
            for path in artifact_directory.iterdir()
        }
        expected_directory_files = expected_artifact_paths - {config["outputs"]["diagram"]}
        if actual_directory_entries != expected_directory_files or any(
            not path.is_file() for path in artifact_directory.iterdir()
        ):
            failures.append("Mode B construction artifact directory contains missing or stale files")

    if role_suffixes.get("speos_model") != [".speos"]:
        failures.append("Mode B construction evidence must contain one Speos model")
    if role_suffixes.get("offline_intended_hg_medium_material") != [".material"]:
        failures.append("Mode B construction evidence must contain the offline HG material")
    if role_suffixes.get("target_surface_material") != [".simplescattering"]:
        failures.append("Mode B construction evidence must contain the target material")
    if role_suffixes.get("optical_path_diagram") != [".svg"]:
        failures.append("Mode B construction evidence must contain one optical-path diagram")
    solver_suffixes = role_suffixes.get("solver_result", [])
    if solver_suffixes.count(".xmp") != 2 or solver_suffixes.count(".html") != 1:
        failures.append("Mode B construction evidence must contain exactly two XMP maps and HTML")

    solver_report = audit.get("solver_report", {})
    if solver_report.get("emitted_rays") != config["solver"]["stop_condition_rays"]:
        failures.append("Mode B construction emitted-ray count is stale")
    if solver_report.get("sensor_count") != 2:
        failures.append("Mode B construction solver report must contain two sensors")
    if solver_report.get("total_errors") != 0:
        failures.append("Mode B construction solver report contains propagation errors")
    if solver_report.get("active_model_tokens_verified") is not True:
        failures.append("Mode B construction active model tokens were not verified")
    if (
        not isinstance(solver_report.get("stopped_by_max_impacts"), int)
        or solver_report["stopped_by_max_impacts"]
        > config["solver"]["maximum_stopped_by_max_impacts"]
    ):
        failures.append("Mode B construction max-impact stop count exceeds its threshold")
    if (
        not isinstance(solver_report.get("stopped_power_w"), (int, float))
        or solver_report["stopped_power_w"] > config["solver"]["maximum_stopped_power_w"]
    ):
        failures.append("Mode B construction stopped power exceeds its threshold")

    html_path = artifact_directory / config["outputs"]["solver_report_file_name"]
    if html_path.is_file():
        html = html_path.read_text(encoding="utf-8")
        error_match = re.search(
            r"<th>Total number of errors</th>\s*<td>([\d,]+)", html, flags=re.IGNORECASE
        )
        if error_match is None or int(error_match.group(1).replace(",", "")) != 0:
            failures.append("Mode B Speos HTML report does not record zero errors")
        stopped_match = re.search(
            r"<th>Stopped by max impacts</th>\s*<td>([\d,]+)",
            html,
            flags=re.IGNORECASE,
        )
        if stopped_match is None or int(stopped_match.group(1).replace(",", "")) != solver_report.get(
            "stopped_by_max_impacts"
        ):
            failures.append("Mode B stopped-ray count differs from the Speos HTML report")
        stopped_power_match = re.search(
            r"<th>Power of stopped rays</th>\s*<td>([\d.eE+-]+) Watt",
            html,
            flags=re.IGNORECASE,
        )
        if stopped_power_match is None or float(stopped_power_match.group(1)) != solver_report.get(
            "stopped_power_w"
        ):
            failures.append("Mode B stopped power differs from the Speos HTML report")
        for token in (
            "SOURCE_MODE_B_NORMALIZED",
            "WINDOW_NBK7",
            "WATER_MEDIUM_EXTINCTION_PROXY",
            "TARGET_WHITE_LAMBERTIAN",
            "SENSOR_FORWARD_PATH",
            "SENSOR_BACKWARD_IRRADIANCE",
            "VOP: Optic (Index 1.333, Absorption 0.0010637)",
        ):
            if token not in html:
                failures.append(f"Mode B Speos HTML report is missing model token: {token}")

    diagram_path = REPO_ROOT / config["outputs"]["diagram"]
    if diagram_path.is_file():
        diagram = diagram_path.read_text(encoding="utf-8")
        for marker in (
            "CPU TRACE COMPLETED",
            "not a calibrated polarization-descattering result",
            "NOT VALIDATED:",
            "intended scattering topology, not solved by the runtime proxy",
            "backward irradiance (all paths)",
        ):
            if marker not in diagram:
                failures.append(f"Mode B optical-path diagram is missing marker: {marker}")

    expected_baseline_record = {
        "config_path": str(MODE_B_CONSTRUCTION_CONFIG_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "audit_path": str(MODE_B_CONSTRUCTION_AUDIT_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "diagram_path": config["outputs"]["diagram"],
        "artifact_directory": config["outputs"]["artifact_directory"],
        "scene_id": config["scene_id"],
        "execution_status": "construction_proof_cpu_compute_passed",
        "runtime_medium": "homogeneous_volume_optic_total_extinction_proxy",
        "intended_hg_material_status": "offline_file_generated_not_active_in_scene",
        "validated_descattering_result": False,
        "full_ab_scene_status": "not_run",
        "status": "reduced_model_construction_and_cpu_trace_only",
    }
    if baseline_record != expected_baseline_record:
        failures.append("optical baseline Mode B construction-proof record is stale")

    return audit


def main() -> int:
    failures: list[str] = []
    optional_local_sources_missing = 0
    legacy_step_crlf_matches = 0
    manifest = load_json(MANIFEST_PATH)
    environment = load_json(ENVIRONMENT_PATH)

    if manifest["manifest_id"] != "polycamera-speos-optical-baseline-v1":
        failures.append("unexpected manifest_id")
    if manifest["camera"]["model"] != "PHX050S-QC":
        failures.append("camera must be the selected PHX050S-QC color polarization SKU")
    if manifest["camera"]["sensor"] != "Sony IMX250MYR":
        failures.append("camera sensor must be Sony IMX250MYR")
    if manifest["solver_baseline"]["execution_status"] != "not_run":
        failures.append("full A/B solver baseline must remain not_run")
    if manifest["solver_baseline"]["result_artifacts"]:
        failures.append("input baseline unexpectedly contains result artifacts")

    sensor_width = manifest["camera"]["resolution_px"][0] * manifest["camera"]["pixel_pitch_um"] / 1000.0
    sensor_height = manifest["camera"]["resolution_px"][1] * manifest["camera"]["pixel_pitch_um"] / 1000.0
    close(sensor_width, manifest["camera"]["active_raster_mm"][0], 1e-9, "sensor width", failures)
    close(sensor_height, manifest["camera"]["active_raster_mm"][1], 1e-9, "sensor height", failures)

    for asset in manifest["geometry_assets"].values():
        if not isinstance(asset, dict) or "path" not in asset:
            continue
        path = REPO_ROOT / asset["path"]
        if not path.is_file():
            failures.append(f"missing geometry asset: {path}")
        elif sha256(path) != asset["sha256"]:
            # These two v6 exports were hashed on Windows before Git stored LF.
            # Reconstruct only that byte convention; keep the archived hashes.
            legacy_steps = {
                "polycamera_concept_v6_mode_a_assembly.step",
                "polycamera_concept_v6_mode_b_assembly.step",
            }
            data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            crlf_hash = hashlib.sha256(data.replace(b"\n", b"\r\n")).hexdigest()
            if path.name in legacy_steps and crlf_hash == asset["sha256"]:
                legacy_step_crlf_matches += 1
            else:
                failures.append(f"geometry hash mismatch: {path}")

    for source in manifest["sources"].values():
        if "path" in source and not (REPO_ROOT / source["path"]).is_file():
            failures.append(f"missing versioned source file: {source['path']}")
        if "local_mechanical_drawing" in source and not (
            REPO_ROOT / source["local_mechanical_drawing"]
        ).is_file():
            # FactoryData is intentionally ignored because redistribution may be restricted.
            optional_local_sources_missing += 1

    mode_a = manifest["scenes"]["NEARFIELD_POLAR_3D"]
    a_width, a_height = mode_a["field_mm"]
    raw_span_120 = 120.0 / a_width * manifest["camera"]["resolution_px"][0]
    if not 132.0 <= a_width <= 146.88:
        failures.append("Mode A planar 120 mm field does not meet margin and sampling bounds")
    if raw_span_120 < 2000.0:
        failures.append("Mode A planar 120 mm target spans fewer than 2000 raw photosites")
    close(a_height, a_width * sensor_height / sensor_width, 1e-5, "Mode A field aspect", failures)

    lens_b = manifest["lenses"]["mode_b_reference"]
    focal_b = lens_b["nominal_focal_length_mm"]
    fog = manifest["scenes"]["REMOTE_POLAR_DESCATTERING_FOG"]
    fog_width = sensor_width * fog["target_distance_mm"] / focal_b
    fog_height = sensor_height * fog["target_distance_mm"] / focal_b
    close(fog_width, fog["field_mm"][0], 1e-6, "Mode B fog field width", failures)
    close(fog_height, fog["field_mm"][1], 1e-6, "Mode B fog field height", failures)

    water = manifest["scenes"]["REMOTE_POLAR_DESCATTERING_WATER"]
    water_window = manifest["windows"][water["window_id"]]
    glass_index = manifest["materials"][water_window["material"]]["reference_index_550nm"]
    water_index = manifest["media"]["water"]["refractive_index"]
    expected_water_width = projected_field_through_flat_port(
        sensor_width,
        focal_b,
        water["air_gap_mm"],
        water_window["thickness_mm"],
        water["water_path_mm"],
        glass_index,
        water_index,
    )
    expected_water_height = projected_field_through_flat_port(
        sensor_height,
        focal_b,
        water["air_gap_mm"],
        water_window["thickness_mm"],
        water["water_path_mm"],
        glass_index,
        water_index,
    )
    close(expected_water_width, water["field_mm"][0], 1e-5, "Mode B water field width", failures)
    close(expected_water_height, water["field_mm"][1], 1e-5, "Mode B water field height", failures)

    for scene_id in manifest["scenes"]:
        validate_target_fit(manifest, scene_id, failures)
        if manifest["scenes"][scene_id]["execution_status"] != "not_run":
            failures.append(f"{scene_id}: execution status must remain not_run")

    if len(manifest["media"]["water"]["states"]) != 4:
        failures.append("water must contain clear plus three concentration states")
    if len(manifest["media"]["fog"]["states"]) != 4:
        failures.append("fog must contain clear plus three concentration states")
    if manifest["source_polarizer_carriers"]["inserted_optical_elements"] != 0:
        failures.append("first-pass source polarizer carriers must be empty")
    conflict = manifest["requirement_conflicts"]["mode_a_full_120x80_volume"]
    projected_vertical = (120.0 + 80.0) / math.sqrt(2.0)
    required_vertical = 1.1 * projected_vertical
    implied_horizontal = required_vertical * sensor_width / sensor_height
    maximum_raw_span = 120.0 / implied_horizontal * manifest["camera"]["resolution_px"][0]
    close(
        conflict["orthographic_lower_bound_projection_mm"][1],
        projected_vertical,
        1e-5,
        "Mode A full-volume lower-bound projection",
        failures,
    )
    close(
        conflict["minimum_horizontal_field_implied_by_vertical_requirement_mm"],
        implied_horizontal,
        1e-5,
        "Mode A full-volume aspect-limited horizontal field",
        failures,
    )
    close(
        conflict["maximum_raw_horizontal_photosites_across_120_mm"],
        maximum_raw_span,
        0.1,
        "Mode A full-volume maximum raw span",
        failures,
    )
    if not conflict["status"] == "blocked":
        failures.append("Mode A full-volume requirement conflict must remain explicit")
    if (
        environment["tests"]["scene_execution"]
        != "standalone_binary_ray_source_unit_smoke_passed"
    ):
        failures.append("environment audit must record the standalone CPU smoke result")
    if environment["tests"]["ab_sensitivity_scene_execution"] != "not_run":
        failures.append("environment audit must not claim an A/B Speos scene execution")
    if (
        environment["tests"].get("mode_b_construction_proof")
        != "reduced_model_cpu_compute_passed"
    ):
        failures.append("environment audit must record the Mode B construction proof")
    if (
        environment["tests"]["solver_license_checkout"]
        != "demonstrated_by_completed_cpu_compute"
    ):
        failures.append("environment audit must record the demonstrated solver checkout")

    mode_b_construction = validate_mode_b_construction_evidence(manifest, failures)
    sensitivity_rows, two_head_screen = validate_sensitivity_evidence(manifest, failures)
    validate_pilot_bom(failures)

    validate_local_markdown_links(
        [
            REPO_ROOT / "README.md",
            REPO_ROOT / "hardware" / "README.md",
            REPO_ROOT / "hardware" / "cad" / "README.md",
            REPO_ROOT / "hardware" / "coordinate_convention.md",
            REPO_ROOT / "hardware" / "dual_mode_v6_design_plan.md",
            REPO_ROOT / "hardware" / "simulation" / "README.md",
            REPO_ROOT / "demo" / "pre_unit" / "可调光源_跨任务迁移与Speos仿真计划.md",
            REPO_ROOT / "demo" / "pre_unit" / "开题报告_v3_完整版.md",
            REPO_ROOT / "demo" / "pre_unit" / "OPENING_REPORT_BUILD.md",
            REPO_ROOT / "demo" / "pre_unit" / "references" / "相关工作证据审计.md",
        ],
        failures,
    )

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    print("PASS: optical_baseline_v1.json is internally consistent")
    if legacy_step_crlf_matches:
        print(f"Legacy v6 STEP exports: {legacy_step_crlf_matches} archived Windows CRLF hashes verified from LF checkouts")
    print(f"Analytic replay tolerance: relative={ANALYTIC_REL_TOLERANCE:g}, absolute={ANALYTIC_ABS_TOLERANCE:g}; discrete values and gates remain exact")
    print(f"Mode A field: {a_width:.3f} x {a_height:.3f} mm; 120 mm spans {raw_span_120:.1f} raw photosites")
    print(f"Mode B water field: {expected_water_width:.3f} x {expected_water_height:.3f} mm")
    print(f"Mode B fog field: {fog_width:.3f} x {fog_height:.3f} mm")
    print(
        f"TSPOT4 sensitivity: {sensitivity_rows} rows; "
        "two-head separate-DS 21 degree near-field pass="
        f"{two_head_screen['separate_ds_21deg_proxy_near_field_pass']}; "
        "selected-candidate 9 degree pass="
        f"{two_head_screen['candidate_9deg_near_field_pass']}"
    )
    print("PySpeos standalone CPU solve: passed; polarized text-ray ingestion: blocked")
    print(
        "Mode B reduced construction proof: "
        f"{mode_b_construction['construction_proof_status']}; full A/B scenes: not_run"
    )
    if optional_local_sources_missing:
        print(
            "Optional ignored manufacturer source files absent: "
            f"{optional_local_sources_missing}"
        )
    print(f"Known blocked inputs: {len(manifest['blocked_inputs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
