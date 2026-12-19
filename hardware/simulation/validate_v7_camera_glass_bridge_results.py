#!/usr/bin/env python3
"""Independently validate the repeated TT03 polarized-glass camera bridge."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
from typing import Any

import numpy as np

from validate_v7_camera_analyzer_smoke_results import (
    HASH_CONVENTION,
    close_float,
    finite_tree,
    load_json,
    merge_dicts,
    png_rgb16,
    repository_path,
    repository_relative,
    require,
    require_within,
    sha256,
    validate_artifacts,
    write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = REPO_ROOT / "hardware/simulation"
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_glass_bridge_config_v8.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_camera_glass_bridge_results_v8.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_camera_glass_bridge_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_camera_glass_bridge.py"
HELPER_VALIDATOR = SIMULATION_ROOT / "validate_v7_camera_analyzer_smoke_results.py"
DETECTOR_IDS = ["NONE", "DA000", "DA045", "DA090", "DA135"]
CANONICAL_ANGLES = [0, 45, 90, 135]


def merged_config(path: Path, ancestors: frozenset[Path] = frozenset()) -> dict[str, Any]:
    resolved = path.resolve()
    require(resolved not in ancestors, f"glass-bridge config inheritance cycle: {resolved}")
    override = load_json(resolved)
    base_record = override.pop("base_config", None)
    if base_record is None:
        return override
    base_path = repository_path(base_record, "base glass-bridge config")
    require(base_path.is_file(), f"base glass-bridge config is missing: {base_path}")
    return merge_dicts(merged_config(base_path, ancestors | {resolved}), override)


def solver_html_metrics(path: Path) -> dict[str, Any]:
    html = path.read_text(encoding="utf-8")

    def table_integer(label: str) -> int:
        match = re.search(rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", html, re.I)
        require(match is not None, f"solver HTML omits {label}: {path}")
        return int(match.group(1).replace(",", ""))

    def list_integer(label: str) -> int:
        match = re.search(rf"<li>{re.escape(label)}:\s*([\d,]+)</li>", html, re.I)
        require(match is not None, f"solver HTML omits {label}: {path}")
        return int(match.group(1).replace(",", ""))

    seed = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", html)
    duration = re.search(
        r"<th>Total duration</th>\s*<td>(?:(\d+) h )?(?:(\d+) min )?([\d,]+) sec",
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
    precision = re.search(
        r"<th>Ray tracer precision</th>\s*<td>([^<]+)</td>", html, re.I
    )
    require(
        all(item is not None for item in (seed, duration, total_errors, pixel_block, splitting, precision)),
        f"CPU solver HTML structure differs: {path}",
    )
    pixels_per_body = {
        name.strip(): float(count.replace(",", ""))
        for name, count in re.findall(
            r"<li>([^<:]+):\s*([\d,.]+)</li>", pixel_block.group(1)
        )
    }
    hours = int(duration.group(1) or 0)
    minutes = int(duration.group(2) or 0)
    seconds = int(duration.group(3).replace(",", ""))
    return {
        "compute_backend": "cpu",
        "passes": list_integer("Number of passes"),
        "equivalent_cpu_passes": None,
        "emitted_photons": None,
        "total_errors": int(total_errors.group(1).replace(",", "")),
        "total_error_fraction": float(total_errors.group(2)) / 100.0,
        "source_count": table_integer("Number of sources"),
        "geometry_body_count": table_integer("Number of bodies"),
        "geometry_face_count": table_integer("Number of faces"),
        "geometry_triangle_count": table_integer("Number of triangles"),
        "gathering_rays_per_source": table_integer("Number of gathering rays per source"),
        "simulation_threads": table_integer("Total number of simulation threads"),
        "total_duration_seconds": 3600 * hours + 60 * minutes + seconds,
        "pixels_per_body": pixels_per_body,
        "main_seed_hex": seed.group(1).lower(),
        "ray_tracer_precision": precision.group(1).strip(),
        "splitting": "\u2714" in splitting.group(1),
    }


def nonzero_bounds(image: np.ndarray) -> list[int]:
    rows, columns = np.nonzero(image > 0.0)
    require(rows.size > 0, "irradiance map has no positive pixels")
    return [int(columns.min()), int(rows.min()), int(columns.max()), int(rows.max())]


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    config = merged_config(config_path)
    audit = load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    require(audit.get("execution_status") == "passed", "glass-bridge audit did not pass")
    require(
        audit.get("last_completed_stage") == "polarized_glass_camera_bridge_validated",
        "glass-bridge audit did not reach its terminal stage",
    )
    require(audit.get("config_path") == repository_relative(config_path), "audit config path differs")
    require(audit["input_sha256"]["config"] == sha256(config_path), "config hash is stale")
    require(audit["input_sha256"]["runner"] == sha256(RUNNER), "runner hash is stale")
    require(audit["solver"] == config["solver"], "audit solver differs from merged config")
    require(audit["acceptance"] == config["acceptance"], "audit acceptance differs")
    require(audit["bridge_case"] == config["bridge_case"], "audit bridge case differs")

    dependencies = {
        name: repository_path(value, f"dependency {name}")
        for name, value in config["dependencies"].items()
    }
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}")
        require(audit["input_sha256"][name] == sha256(path), f"dependency hash is stale: {name}")
    for name, expected in config["frozen_sha256"].items():
        require(sha256(dependencies[name]) == expected, f"frozen dependency hash differs: {name}")

    installed = config["installed_assets"]
    installed_files = {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            f"parameter_{name}": Path(value).resolve()
            for name, value in installed["parameter_files"].items()
        },
    }
    for name, path in installed_files.items():
        require(path.is_file(), f"installed asset is missing: {name}")
        require(audit["input_sha256"][name] == sha256(path), f"installed hash is stale: {name}")

    calibration = load_json(dependencies["analyzer_calibration_validation"])
    require(calibration.get("status") == "passed", "analyzer calibration validation did not pass")
    calibrated_mapping = calibration["calibration_validation"][
        "detector_state_to_canonical_camera_axis_angle_deg"
    ]
    require(
        calibrated_mapping == config["expected_detector_state_to_camera_angle_deg"],
        "calibrated detector mapping differs from config",
    )
    require(audit["detector_state_to_camera_angle_deg"] == calibrated_mapping, "audit mapping differs")

    camera_contract = load_json(dependencies["camera_smoke_config"])
    camera = camera_contract["camera"]
    width, height = [int(value) for value in camera["render_resolution_px"]]
    require(audit["camera"] == camera, "audit camera contract differs")
    package = repository_path(config["outputs"]["artifact_directory"], "artifact directory")
    require(package.is_dir(), "glass-bridge artifact directory is missing")
    artifacts = validate_artifacts(audit["artifacts"], package)
    expected_roles = {
        "context_black_material",
        "glass_bridge_irradiance_extractor_npz",
        "glass_bridge_irradiance_extractor_summary",
        "camera_glass_bridge_npz",
    }
    for state_id in DETECTOR_IDS:
        prefix = f"glass_bridge_{state_id.lower()}"
        expected_roles.update(
            {
                f"{prefix}_irradiance_xmp",
                f"{prefix}_hdr",
                f"{prefix}_camera_xmp",
                f"{prefix}_png",
                f"{prefix}_html",
            }
        )
    require(set(artifacts) == expected_roles, "published artifact role set differs")

    detector_states = config["detector_states"]
    require([item["state_id"] for item in detector_states] == DETECTOR_IDS, "detector order differs")
    cases = audit["case_results"]
    require([item["detector_state_id"] for item in cases] == DETECTOR_IDS, "case order differs")
    xmp_paths: list[Path] = []
    for state, case in zip(detector_states, cases, strict=True):
        state_id = state["state_id"]
        prefix = f"glass_bridge_{state_id.lower()}"
        require(case["execution_status"] == "completed", f"{state_id} did not complete")
        require(case["solver_job_state"] == "FINISHED", f"{state_id} solver state differs")
        expected_case_roles = {
            f"{prefix}_irradiance_xmp",
            f"{prefix}_hdr",
            f"{prefix}_camera_xmp",
            f"{prefix}_png",
            f"{prefix}_html",
        }
        require(
            {item["role"] for item in case["artifacts"]} == expected_case_roles,
            f"{state_id} artifact roles differ",
        )
        for record in case["artifacts"]:
            require(record == artifacts[record["role"]][0], f"{state_id} artifact metadata differs")
        metrics = solver_html_metrics(artifacts[f"{prefix}_html"][1])
        require(metrics == case["solver_report"], f"{state_id} solver metrics differ")
        require(metrics["passes"] == config["solver"]["stop_condition_passes"], f"{state_id} passes differ")
        require(metrics["simulation_threads"] == config["solver"]["threads"], f"{state_id} threads differ")
        require(metrics["gathering_rays_per_source"] == config["solver"]["number_of_gathering_rays_per_source"], f"{state_id} gathering differs")
        require(metrics["splitting"] == config["solver"]["splitting"], f"{state_id} splitting differs")
        require(metrics["ray_tracer_precision"] == "Double", f"{state_id} precision differs")
        require(metrics["total_errors"] <= config["acceptance"]["maximum_solver_errors"], f"{state_id} errors exceed gate")
        require(metrics["total_error_fraction"] <= config["acceptance"]["maximum_solver_error_fraction"], f"{state_id} error fraction exceeds gate")
        topology = "baseline" if state_id == "NONE" else "analyzer"
        require(metrics["source_count"] == 2, f"{state_id} source count differs")
        for metric in ("body", "face", "triangle"):
            require(
                metrics[f"geometry_{metric}_count"]
                == config["acceptance"][f"expected_{topology}_scene_{metric}_count"],
                f"{state_id} scene {metric} count differs",
            )
        png = png_rgb16(artifacts[f"{prefix}_png"][1])
        require(png.shape == (height, width, 3), f"{state_id} PNG shape differs")
        require(
            int(np.count_nonzero(np.max(png, axis=2) > 0.0))
            == case["png"]["nonzero_pixel_count"],
            f"{state_id} PNG support differs",
        )
        xmp_path = artifacts[f"{prefix}_irradiance_xmp"][1]
        require(case["irradiance_xmp"]["path"] == repository_relative(xmp_path), f"{state_id} XMP path differs")
        require(case["irradiance_xmp"]["sha256"] == sha256(xmp_path), f"{state_id} XMP hash differs")
        expected_angle = None if state_id == "NONE" else calibrated_mapping[state_id]
        require(case["camera_angle_deg"] == expected_angle, f"{state_id} camera angle differs")
        xmp_paths.append(xmp_path)

    extractor_npz_path = artifacts["glass_bridge_irradiance_extractor_npz"][1]
    summary = load_json(artifacts["glass_bridge_irradiance_extractor_summary"][1])
    finite_tree(summary, "extractor summary")
    require(summary["quantity"] == "camera sensor-plane irradiance", "summary quantity differs")
    require(summary["units"] == "W/m^2", "summary units differ")
    require(summary["npz"]["sha256"] == sha256(extractor_npz_path), "extractor NPZ hash differs")
    require(summary["npz"]["maps_shape_case_y_x"] == [5, height, width], "summary shape differs")
    require(summary["npz"]["maps_dtype"] == "float32", "summary dtype differs")
    require(summary["npz"]["native_xmp_to_camera_raster_transform"] == "horizontal_flip", "summary transform differs")
    require(len(summary["files"]) == 5, "summary file count differs")
    for path, record in zip(xmp_paths, summary["files"], strict=True):
        require(Path(record["path"]).resolve() == path.resolve(), "summary source path differs")
        require(record["file_size"] == path.stat().st_size, "summary source size differs")
        require(record["sha256"] == sha256(path), "summary source hash differs")

    with np.load(extractor_npz_path, allow_pickle=False) as payload:
        maps = payload["maps"].copy()
        integrated_flux = payload["integrated_flux_w"].astype(np.float64, copy=True)
        native_flux = payload["native_radiometric_flux_w"].astype(np.float64, copy=True)
        pixel_size_mm = payload["pixel_size_mm"].astype(np.float64, copy=True)
        bounds_mm = payload["bounds_mm"].astype(np.float64, copy=True)
        source_paths = payload["source_paths"].astype(str).tolist()
        layer_names = payload["layer_names"].astype(str).tolist()
    require(maps.shape == (5, height, width) and maps.dtype == np.float32, "extractor map schema differs")
    require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "extractor maps are non-physical")
    require(source_paths == [str(path.resolve()) for path in xmp_paths], "extractor source order differs")
    require(layer_names == ["All Sources"] * 5, "extractor layers differ")
    require(pixel_size_mm.shape == (5, 2) and bounds_mm.shape == (5, 4), "extractor geometry differs")
    reintegrated = maps.sum(axis=(1, 2), dtype=np.float64) * np.prod(pixel_size_mm, axis=1) * 1e-6
    require(np.allclose(reintegrated, integrated_flux, rtol=1e-6, atol=1e-15), "map integration differs")
    require(np.allclose(integrated_flux, native_flux, rtol=1e-6, atol=1e-15), "native flux differs")

    support_validation: dict[str, Any] = {}
    projected = audit["analytic_target_bounds_px"]
    margin = int(config["acceptance"]["projected_target_margin_px"])
    x_min = max(0, int(math.floor(projected[0])) - margin)
    y_min = max(0, int(math.floor(projected[1])) - margin)
    x_max = min(width - 1, int(math.ceil(projected[2])) + margin)
    y_max = min(height - 1, int(math.ceil(projected[3])) + margin)
    for state_id, image in zip(DETECTOR_IDS, maps, strict=True):
        support = image > 0.0
        count = int(np.count_nonzero(support))
        outside = support.copy()
        outside[y_min : y_max + 1, x_min : x_max + 1] = False
        outside_fraction = int(np.count_nonzero(outside)) / count
        require(outside_fraction <= config["acceptance"]["maximum_signal_outside_projected_target_fraction"], f"{state_id} support gate failed")
        support_validation[state_id] = {
            "nonzero_pixel_count": count,
            "nonzero_bounds_px": nonzero_bounds(image),
            "signal_outside_projected_target_fraction": outside_fraction,
        }

    raw_map_by_state = dict(zip(DETECTOR_IDS, maps, strict=True))
    raw_flux_by_state = dict(zip(DETECTOR_IDS, integrated_flux, strict=True))
    require(integrated_flux[0] >= config["acceptance"]["minimum_baseline_integrated_flux_w"], "baseline flux gate failed")
    require(np.count_nonzero(maps[0] > 0.0) >= config["acceptance"]["minimum_baseline_nonzero_pixel_count"], "baseline support gate failed")
    require(np.all(integrated_flux[1:] >= config["acceptance"]["minimum_analyzer_integrated_flux_w"]), "analyzer flux gate failed")
    angle_to_state = {int(angle): state_id for state_id, angle in calibrated_mapping.items()}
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
    pair_flux = np.asarray(
        [canonical_flux[0] + canonical_flux[2], canonical_flux[1] + canonical_flux[3]]
    )
    pair_errors = np.abs(pair_flux - integrated_flux[0]) / integrated_flux[0]
    pair_disagreement = float(abs(pair_flux[0] - pair_flux[1]) / pair_flux.mean())
    require(pair_errors.max() <= config["acceptance"]["maximum_complementary_pair_to_baseline_integrated_relative_error"], "pair-to-baseline gate failed")
    require(pair_disagreement <= config["acceptance"]["maximum_complementary_pair_relative_disagreement"], "pair disagreement gate failed")
    stokes_s0 = 0.5 * (pair_0_90 + pair_45_135)
    stokes_s1 = i0 - i90
    stokes_s2 = i45 - i135
    pixel_area_m2 = float(np.prod(pixel_size_mm[0], dtype=np.float64) * 1e-6)
    integrated_stokes = np.asarray(
        [
            stokes_s0.sum(dtype=np.float64),
            stokes_s1.sum(dtype=np.float64),
            stokes_s2.sum(dtype=np.float64),
        ]
    ) * pixel_area_m2
    integrated_dolp = float(np.hypot(integrated_stokes[1], integrated_stokes[2]) / integrated_stokes[0])
    require(integrated_dolp <= config["acceptance"]["maximum_integrated_linear_dop"], "integrated DoLP gate failed")
    positive_s0 = stokes_s0 > 0.0
    violations = positive_s0 & (
        np.hypot(stokes_s1, stokes_s2)
        > stokes_s0 * (1.0 + config["acceptance"]["pixel_linear_physicality_relative_tolerance"])
    )
    violation_count = int(np.count_nonzero(violations))
    positive_count = int(np.count_nonzero(positive_s0))
    violation_fraction = violation_count / positive_count
    require(violation_fraction <= config["acceptance"]["maximum_pixel_linear_physicality_violation_fraction"], "pixel physicality gate failed")

    tile = np.asarray(config["camera_frame_dofp_tile_deg"], dtype=np.int16)
    dofp = np.empty((height, width), dtype=np.float32)
    canonical_by_angle = dict(zip(CANONICAL_ANGLES, canonical_stack, strict=True))
    for row_offset in range(2):
        for column_offset in range(2):
            angle = int(tile[row_offset, column_offset])
            dofp[row_offset::2, column_offset::2] = canonical_by_angle[angle][
                row_offset::2, column_offset::2
            ]

    final_npz_path = artifacts["camera_glass_bridge_npz"][1]
    with np.load(final_npz_path, allow_pickle=False) as payload:
        require(
            set(payload.files)
            == {
                "raw_detector_state_ids", "raw_detector_maps", "raw_detector_integrated_flux_w",
                "canonical_analyzer_angles_deg", "canonical_analyzer_stack",
                "canonical_analyzer_integrated_flux_w", "baseline_irradiance", "stokes_s0",
                "stokes_s1", "stokes_s2", "integrated_stokes_w", "dofp_raw", "dofp_tile_deg",
                "detector_state_for_canonical_angle", "units", "pixel_size_mm", "sensor_bounds_mm",
                "native_xmp_to_camera_raster_transform", "intrinsics_render_px",
                "camera_origin_world_mm", "camera_axes_world",
            },
            "final NPZ field set differs",
        )
        require(payload["raw_detector_state_ids"].astype(str).tolist() == DETECTOR_IDS, "final raw state IDs differ")
        require(np.array_equal(payload["raw_detector_maps"], maps), "final raw maps differ")
        require(np.array_equal(payload["raw_detector_integrated_flux_w"], integrated_flux), "final raw flux differs")
        require(payload["canonical_analyzer_angles_deg"].astype(int).tolist() == CANONICAL_ANGLES, "final angles differ")
        require(np.array_equal(payload["canonical_analyzer_stack"], canonical_stack), "final canonical stack differs")
        require(np.array_equal(payload["canonical_analyzer_integrated_flux_w"], canonical_flux), "final canonical flux differs")
        require(np.array_equal(payload["baseline_irradiance"], maps[0]), "final baseline differs")
        require(np.array_equal(payload["stokes_s0"], stokes_s0), "final S0 map differs")
        require(np.array_equal(payload["stokes_s1"], stokes_s1), "final S1 map differs")
        require(np.array_equal(payload["stokes_s2"], stokes_s2), "final S2 map differs")
        require(np.allclose(payload["integrated_stokes_w"], integrated_stokes, rtol=1e-14, atol=1e-15), "final integrated Stokes differs")
        require(np.array_equal(payload["dofp_raw"], dofp), "final DoFP raw differs")
        require(np.array_equal(payload["dofp_tile_deg"], tile), "final DoFP tile differs")
        require(payload["detector_state_for_canonical_angle"].astype(str).tolist() == [angle_to_state[angle] for angle in CANONICAL_ANGLES], "final canonical mapping differs")
        require(str(payload["units"].item()) == "W/m^2", "final units differ")
        require(str(payload["native_xmp_to_camera_raster_transform"].item()) == "horizontal_flip", "final transform differs")
        require(np.array_equal(payload["pixel_size_mm"], pixel_size_mm[0]), "final pixel size differs")
        require(np.array_equal(payload["sensor_bounds_mm"], bounds_mm[0]), "final bounds differ")
        require(np.array_equal(payload["intrinsics_render_px"], np.asarray(camera["intrinsics_render_px"])), "final intrinsics differ")
        require(np.array_equal(payload["camera_origin_world_mm"], np.asarray(camera["origin_world_mm"])), "final origin differs")
        require(np.array_equal(payload["camera_axes_world"], np.asarray([camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]])), "final axes differ")

    quantitative = audit["quantitative_validation"]
    require(quantitative["units"] == "W/m^2" and quantitative["integrated_stokes_units"] == "W", "audit units differ")
    require(quantitative["raw_detector_state_order"] == DETECTOR_IDS, "audit raw state order differs")
    require(np.allclose(quantitative["raw_integrated_flux_w"], integrated_flux, rtol=1e-14, atol=1e-15), "audit raw flux differs")
    require(quantitative["support_by_detector_state"] == support_validation, "audit support differs")
    require(quantitative["canonical_angle_order_deg"] == CANONICAL_ANGLES, "audit canonical order differs")
    require(quantitative["detector_state_for_canonical_angle"] == [angle_to_state[angle] for angle in CANONICAL_ANGLES], "audit canonical mapping differs")
    require(np.allclose(quantitative["canonical_integrated_flux_w"], canonical_flux, rtol=1e-14, atol=1e-15), "audit canonical flux differs")
    require(np.allclose(quantitative["complementary_pair_integrated_flux_w"], pair_flux, rtol=1e-14, atol=1e-15), "audit pair flux differs")
    require(np.allclose(quantitative["complementary_pair_to_baseline_integrated_relative_errors"], pair_errors, rtol=1e-14, atol=1e-15), "audit pair errors differ")
    close_float(quantitative["complementary_pair_relative_disagreement"], pair_disagreement, "audit pair disagreement")
    close_float(quantitative["integrated_linear_dop"], integrated_dolp, "audit integrated DoLP")
    for label, value in zip(("S0", "S1", "S2"), integrated_stokes, strict=True):
        close_float(quantitative["integrated_stokes_w"][label], value, f"audit integrated {label}")
    require(quantitative["positive_s0_pixel_count"] == positive_count, "audit positive S0 count differs")
    require(quantitative["linear_physicality_violation_pixel_count"] == violation_count, "audit violation count differs")
    close_float(quantitative["linear_physicality_violation_fraction"], violation_fraction, "audit violation fraction")

    convergence = config["convergence_reference"]
    reference_audit = load_json(dependencies[convergence["audit_dependency"]])
    require(reference_audit.get("execution_status") == "passed", "reference audit did not pass")
    with np.load(dependencies[convergence["extractor_npz_dependency"]], allow_pickle=False) as payload:
        reference_maps = payload["maps"].astype(np.float64, copy=True)
        reference_flux = payload["integrated_flux_w"].astype(np.float64, copy=True)
    flux_difference = np.abs(integrated_flux - reference_flux) / np.maximum(
        np.abs(reference_flux), np.finfo(np.float64).tiny
    )
    reference_quantitative = reference_audit["quantitative_validation"]
    dolp_difference = abs(integrated_dolp - reference_quantitative["integrated_linear_dop"])
    physicality_difference = abs(
        violation_fraction - reference_quantitative["linear_physicality_violation_fraction"]
    )
    normalized_l1 = []
    union_correlation = []
    for image, reference_image in zip(maps.astype(np.float64), reference_maps, strict=True):
        denominator = 0.5 * (np.abs(image).sum() + np.abs(reference_image).sum())
        normalized_l1.append(float(np.abs(image - reference_image).sum() / denominator))
        union = (image > 0.0) | (reference_image > 0.0)
        union_correlation.append(float(np.corrcoef(image[union], reference_image[union])[0, 1]))
    convergence_audit = audit["convergence_validation"]
    require(np.allclose(convergence_audit["integrated_flux_relative_difference"], flux_difference, rtol=1e-14, atol=1e-15), "convergence flux differences differ")
    require(np.allclose(convergence_audit["map_symmetric_normalized_l1_difference"], normalized_l1, rtol=1e-14, atol=1e-15), "convergence map L1 differs")
    require(np.allclose(convergence_audit["map_union_pearson_correlation"], union_correlation, rtol=1e-14, atol=1e-15), "convergence correlations differ")
    close_float(convergence_audit["integrated_dolp_absolute_difference"], dolp_difference, "convergence DoLP difference")
    close_float(convergence_audit["physicality_violation_fraction_absolute_difference"], physicality_difference, "convergence physicality difference")
    strong_indices = [DETECTOR_IDS.index(value) for value in convergence["strong_state_ids"]]
    weak_index = DETECTOR_IDS.index(convergence["weak_state_id"])
    require(flux_difference[strong_indices].max() <= convergence["maximum_strong_flux_relative_difference"], "strong repeat flux gate failed")
    require(flux_difference[weak_index] <= convergence["maximum_weak_flux_relative_difference"], "weak repeat flux gate failed")
    require(dolp_difference <= convergence["maximum_integrated_dolp_absolute_difference"], "repeat DoLP gate failed")
    require(physicality_difference <= convergence["maximum_physicality_violation_fraction_difference"], "repeat physicality gate failed")

    return {
        "inputs": {
            "config": {"path": repository_relative(config_path), "sha256": sha256(config_path)},
            "audit": {"path": repository_relative(audit_path), "sha256": sha256(audit_path)},
            "runner": {"path": repository_relative(RUNNER), "sha256": sha256(RUNNER)},
        },
        "independent_helper": {
            "path": repository_relative(HELPER_VALIDATOR),
            "sha256": sha256(HELPER_VALIDATOR),
        },
        "package": {
            "path": repository_relative(package),
            "artifact_count": len(artifacts),
            "case_count": len(cases),
        },
        "quantitative_validation": {
            "raw_integrated_flux_w": integrated_flux.tolist(),
            "canonical_integrated_flux_w": canonical_flux.tolist(),
            "integrated_stokes_w": integrated_stokes.tolist(),
            "integrated_linear_dop": integrated_dolp,
            "linear_physicality_violation_fraction": violation_fraction,
            "repeat_integrated_flux_relative_difference": flux_difference.tolist(),
            "repeat_map_symmetric_normalized_l1_difference": normalized_l1,
            "repeat_map_union_pearson_correlation": union_correlation,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    validator_path = Path(__file__).resolve()
    report: dict[str, Any] = {
        "validation_id": "polycamera-v7-camera-glass-bridge-validation-v1",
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
        report.update(validate(args.config.resolve(), args.audit.resolve()))
        report["status"] = "passed"
    except Exception as error:
        report["failures"].append(f"{type(error).__name__}: {error}")

    output_path = args.output.resolve()
    require_within(output_path, SPEOS_ROOT, "validation output")
    write_json(output_path, report)
    print(
        f"Validation {report['status']}: {len(report['failures'])} failure(s); "
        f"report={output_path}"
    )
    for failure in report["failures"]:
        print(f"FAIL: {failure}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
