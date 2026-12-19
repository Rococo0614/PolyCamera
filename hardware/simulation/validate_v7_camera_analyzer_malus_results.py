#!/usr/bin/env python3
"""Independently validate the inverse-camera analyzer Malus calibration."""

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
    ValidationError,
    close_float,
    finite_tree,
    load_json,
    repository_path,
    repository_relative,
    require,
    require_within,
    sha256,
    solver_html_metrics,
    validate_artifacts,
    write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = REPO_ROOT / "hardware/simulation"
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_analyzer_malus_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_camera_analyzer_malus_results_v1.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_camera_analyzer_malus_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_camera_analyzer_malus.py"
HELPER_VALIDATOR = SIMULATION_ROOT / "validate_v7_camera_analyzer_smoke_results.py"
SOURCE_IDS = ["SP000", "SP045", "SP090", "SP135"]
DETECTOR_IDS = ["NONE", "DA000", "DA045", "DA090", "DA135"]
CANONICAL_ANGLES = [0, 45, 90, 135]


def direct_solver_metrics(path: Path) -> dict[str, Any]:
    html = path.read_text(encoding="utf-8")

    def integer(label: str, optional: bool = False) -> int:
        match = re.search(rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", html, re.I)
        if match is None:
            require(optional, f"direct solver HTML omits {label}: {path}")
            return 0
        return int(match.group(1).replace(",", ""))

    def watts(label: str) -> float:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d.eE+-]+) Watt",
            html,
            re.I,
        )
        require(match is not None, f"direct solver HTML omits {label}: {path}")
        return float(match.group(1))

    seed = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", html)
    require(seed is not None, f"direct solver HTML omits its seed: {path}")
    return {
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
    }


def axis_error_deg(left: float, right: float) -> float:
    difference = abs(left - right) % 180.0
    return min(difference, 180.0 - difference)


def integrated_stokes(record: dict[str, Any]) -> tuple[np.ndarray, float, float]:
    layers = {layer["name"]: float(layer["integrated_flux_w"]) for layer in record["layers"]}
    require(list(layers) == ["S0", "S1", "S2", "S3"], "source Stokes layer order differs")
    s0 = layers["S0"]
    require(math.isfinite(s0) and s0 > 0.0, "source S0 is not positive and finite")
    normalized = np.asarray(
        [layers["S1"] / s0, layers["S2"] / s0, layers["S3"] / s0],
        dtype=np.float64,
    )
    return normalized, s0, float(np.linalg.norm(normalized[:2]))


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    config = load_json(config_path)
    audit = load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    require(audit.get("execution_status") == "passed", "calibration audit did not pass")
    require(
        audit.get("last_completed_stage") == "camera_analyzer_axes_calibrated",
        "calibration audit did not reach its terminal stage",
    )
    require(audit.get("config_path") == repository_relative(config_path), "audit config path differs")
    require(audit["input_sha256"]["config"] == sha256(config_path), "config hash is stale")
    require(audit["input_sha256"]["runner"] == sha256(RUNNER), "runner hash is stale")

    dependencies = {
        name: repository_path(value, f"dependency {name}")
        for name, value in config["dependencies"].items()
    }
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}")
        require(audit["input_sha256"][name] == sha256(path), f"dependency hash is stale: {name}")
    installed = config["installed_assets"]
    installed_files = {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            name: Path(value).resolve()
            for name, value in installed["parameter_files"].items()
        },
    }
    for name, path in installed_files.items():
        require(path.is_file(), f"installed asset is missing: {name}")
        require(audit["input_sha256"][name] == sha256(path), f"installed hash is stale: {name}")

    require([item["state_id"] for item in config["source_states"]] == SOURCE_IDS, "source IDs differ")
    require([item["state_id"] for item in config["detector_states"]] == DETECTOR_IDS, "detector IDs differ")
    camera_contract = load_json(dependencies["camera_smoke_config"])
    width, height = [int(value) for value in camera_contract["camera"]["render_resolution_px"]]
    package = repository_path(config["outputs"]["artifact_directory"], "artifact directory")
    require(package.is_dir(), "artifact directory is missing")
    artifacts = validate_artifacts(audit["artifacts"], package)

    expected_roles = {
        "source_stokes_metrics",
        "camera_irradiance_extractor_npz",
        "camera_irradiance_extractor_summary",
        "camera_analyzer_malus_calibration_npz",
    }
    for source_id in SOURCE_IDS:
        expected_roles.update(
            {f"direct_{source_id.lower()}_camera_xmp", f"direct_{source_id.lower()}_html"}
        )
        for detector_id in DETECTOR_IDS:
            prefix = f"inverse_{source_id.lower()}_{detector_id.lower()}"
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

    direct_results = audit["direct_results"]
    require([item["state_id"] for item in direct_results] == SOURCE_IDS, "direct result order differs")
    direct_xmp_paths: list[Path] = []
    for source_id, result in zip(SOURCE_IDS, direct_results, strict=True):
        require(result["execution_status"] == "completed", f"direct {source_id} did not complete")
        require(result["solver_job_state"] == "FINISHED", f"direct {source_id} state differs")
        role_prefix = f"direct_{source_id.lower()}"
        html_metrics = direct_solver_metrics(artifacts[f"{role_prefix}_html"][1])
        require(html_metrics == result["solver_report"], f"direct {source_id} metrics differ")
        require(
            html_metrics["emitted_rays"] == config["direct_solver"]["stop_condition_rays"],
            f"direct {source_id} ray count differs",
        )
        require(html_metrics["total_errors"] == 0, f"direct {source_id} has errors")
        require(html_metrics["source_count"] == 1, f"direct {source_id} source count differs")
        for metric in ("body", "face", "triangle"):
            require(
                html_metrics[f"geometry_{metric}_count"]
                == config["acceptance"][f"expected_direct_{metric}_count"],
                f"direct {source_id} {metric} count differs",
            )
        direct_xmp_paths.append(artifacts[f"{role_prefix}_camera_xmp"][1])

    expected_case_order = [
        (source_id, detector_id)
        for source_id in SOURCE_IDS
        for detector_id in DETECTOR_IDS
    ]
    inverse_results = audit["inverse_results"]
    require(
        [(item["source_state_id"], item["detector_state_id"]) for item in inverse_results]
        == expected_case_order,
        "inverse case order differs",
    )
    camera_xmp_paths: list[Path] = []
    for (source_id, detector_id), result in zip(
        expected_case_order, inverse_results, strict=True
    ):
        case_id = f"{source_id}_{detector_id}"
        prefix = f"inverse_{source_id.lower()}_{detector_id.lower()}"
        require(result["case_id"] == case_id, f"inverse {case_id} ID differs")
        require(result["execution_status"] == "completed", f"inverse {case_id} did not complete")
        require(result["solver_job_state"] == "FINISHED", f"inverse {case_id} state differs")
        html_metrics = solver_html_metrics(artifacts[f"{prefix}_html"][1])
        require(html_metrics == result["solver_report"], f"inverse {case_id} metrics differ")
        require(
            html_metrics["passes"] == config["inverse_solver"]["stop_condition_passes"],
            f"inverse {case_id} pass count differs",
        )
        require(html_metrics["total_errors"] == 0, f"inverse {case_id} has errors")
        require(html_metrics["source_count"] == 1, f"inverse {case_id} source count differs")
        topology_kind = "baseline" if detector_id == "NONE" else "analyzer"
        for metric in ("body", "face", "triangle"):
            require(
                html_metrics[f"geometry_{metric}_count"]
                == config["acceptance"][f"expected_inverse_{topology_kind}_{metric}_count"],
                f"inverse {case_id} {metric} count differs",
            )
        xmp_path = artifacts[f"{prefix}_irradiance_xmp"][1]
        require(result["irradiance_xmp"]["path"] == repository_relative(xmp_path), f"inverse {case_id} XMP path differs")
        require(result["irradiance_xmp"]["sha256"] == sha256(xmp_path), f"inverse {case_id} XMP hash differs")
        camera_xmp_paths.append(xmp_path)

    source_metrics_path = artifacts["source_stokes_metrics"][1]
    source_metrics = load_json(source_metrics_path)
    require(len(source_metrics.get("files", [])) == 4, "source metrics file count differs")
    source_stokes_rows = []
    source_s0_values = []
    source_dolp_values = []
    for source_id, xmp_path, record in zip(
        SOURCE_IDS, direct_xmp_paths, source_metrics["files"], strict=True
    ):
        require(Path(record["path"]).resolve() == xmp_path.resolve(), f"{source_id} source path differs")
        require(record["sha256"] == sha256(xmp_path), f"{source_id} source hash differs")
        require(record["is_radiometric"] and record["is_polarization_separated"], f"{source_id} source metadata differs")
        require(
            all(
                abs(float(layer["integration_native_difference_w"]))
                <= config["acceptance"]["maximum_xmp_integration_difference_w"]
                for layer in record["layers"]
            ),
            f"{source_id} source integration differs",
        )
        normalized, s0, dolp = integrated_stokes(record)
        require(s0 >= config["acceptance"]["minimum_source_monitor_s0_flux_w"], f"{source_id} S0 gate failed")
        require(dolp >= config["acceptance"]["minimum_source_monitor_dolp"], f"{source_id} DoLP gate failed")
        require(
            abs(float(normalized[2]))
            <= config["acceptance"]["maximum_source_monitor_abs_normalized_s3"],
            f"{source_id} S3 gate failed",
        )
        source_stokes_rows.append(normalized)
        source_s0_values.append(s0)
        source_dolp_values.append(dolp)
    source_stokes = np.asarray(source_stokes_rows, dtype=np.float64)
    design = np.column_stack((np.ones(4), source_stokes[:, :2]))
    condition_number = float(np.linalg.cond(design))
    require(np.linalg.matrix_rank(design) == 3, "source Stokes design is rank deficient")
    require(
        condition_number <= config["acceptance"]["maximum_source_design_condition_number"],
        "source Stokes design is ill-conditioned",
    )

    extractor_npz_path = artifacts["camera_irradiance_extractor_npz"][1]
    extractor_summary = load_json(artifacts["camera_irradiance_extractor_summary"][1])
    require(extractor_summary["npz"]["sha256"] == sha256(extractor_npz_path), "extractor NPZ hash differs")
    require(extractor_summary["npz"]["maps_shape_case_y_x"] == [20, height, width], "extractor shape differs")
    require(
        extractor_summary["npz"]["native_xmp_to_camera_raster_transform"]
        == "horizontal_flip",
        "extractor raster transform differs",
    )
    require(len(extractor_summary["files"]) == 20, "extractor source count differs")
    for path, record in zip(camera_xmp_paths, extractor_summary["files"], strict=True):
        require(Path(record["path"]).resolve() == path.resolve(), "extractor source path differs")
        require(record["sha256"] == sha256(path), "extractor source hash differs")

    with np.load(extractor_npz_path, allow_pickle=False) as payload:
        extracted_maps = payload["maps"].copy()
        extracted_flux = payload["integrated_flux_w"].astype(np.float64, copy=True)
        native_flux = payload["native_radiometric_flux_w"].astype(np.float64, copy=True)
        pixel_size_mm = payload["pixel_size_mm"].astype(np.float64, copy=True)
        bounds_mm = payload["bounds_mm"].astype(np.float64, copy=True)
        source_paths = payload["source_paths"].astype(str).tolist()
    require(
        extracted_maps.shape == (20, height, width)
        and extracted_maps.dtype == np.float32,
        "extractor map schema differs",
    )
    require(np.all(np.isfinite(extracted_maps)) and np.all(extracted_maps >= 0.0), "extractor maps are non-physical")
    require(source_paths == [str(path.resolve()) for path in camera_xmp_paths], "extractor source order differs")
    reintegrated = (
        extracted_maps.sum(axis=(1, 2), dtype=np.float64)
        * np.prod(pixel_size_mm, axis=1)
        * 1e-6
    )
    require(np.allclose(reintegrated, extracted_flux, rtol=1e-6, atol=1e-15), "extractor map integration differs")
    require(np.allclose(extracted_flux, native_flux, rtol=1e-6, atol=1e-15), "extractor native flux differs")

    maps = extracted_maps.reshape(4, 5, height, width)
    flux = extracted_flux.reshape(4, 5)
    require(
        np.all(flux[:, 0] >= config["acceptance"]["minimum_camera_baseline_integrated_flux_w"]),
        "camera baseline flux gate failed",
    )
    require(
        np.all(
            np.count_nonzero(maps[:, 0] > 0.0, axis=(1, 2))
            >= config["acceptance"]["minimum_camera_baseline_nonzero_pixel_count"]
        ),
        "camera baseline support gate failed",
    )
    ratios = flux[:, 1:] / flux[:, :1]
    require(
        np.all(
            (ratios >= config["acceptance"]["minimum_analyzer_ratio"])
            & (ratios <= config["acceptance"]["maximum_analyzer_ratio"])
        ),
        "analyzer ratio gate failed",
    )

    coefficients = []
    vectors = []
    inferred_angles = []
    canonical_angles = []
    residual_maxima = []
    for detector_index, detector_id in enumerate(DETECTOR_IDS[1:]):
        fit, _, _, _ = np.linalg.lstsq(design, ratios[:, detector_index], rcond=None)
        predicted = design @ fit
        residual_maximum = float(np.max(np.abs(ratios[:, detector_index] - predicted)))
        intercept = float(fit[0])
        vector = fit[1:] / intercept
        analyzer_dolp = float(np.linalg.norm(vector))
        angle = float((0.5 * math.degrees(math.atan2(vector[1], vector[0]))) % 180.0)
        canonical = min(
            CANONICAL_ANGLES,
            key=lambda candidate: axis_error_deg(angle, float(candidate)),
        )
        require(
            config["acceptance"]["minimum_fitted_analyzer_intercept"]
            <= intercept
            <= config["acceptance"]["maximum_fitted_analyzer_intercept"],
            f"{detector_id} intercept gate failed",
        )
        require(
            config["acceptance"]["minimum_fitted_analyzer_linear_dop"]
            <= analyzer_dolp
            <= config["acceptance"]["maximum_fitted_analyzer_linear_dop"],
            f"{detector_id} analyzer DoLP gate failed",
        )
        require(
            residual_maximum
            <= config["acceptance"]["maximum_malus_fit_absolute_residual"],
            f"{detector_id} fit residual gate failed",
        )
        require(
            axis_error_deg(angle, float(canonical))
            <= config["acceptance"]["maximum_canonical_axis_error_deg"],
            f"{detector_id} canonical angle gate failed",
        )
        coefficients.append(fit)
        vectors.append(vector)
        inferred_angles.append(angle)
        canonical_angles.append(canonical)
        residual_maxima.append(residual_maximum)
    require(sorted(canonical_angles) == CANONICAL_ANGLES, "canonical analyzer mapping is not bijective")
    mapping = dict(zip(DETECTOR_IDS[1:], canonical_angles, strict=True))

    calibration_npz_path = artifacts["camera_analyzer_malus_calibration_npz"][1]
    with np.load(calibration_npz_path, allow_pickle=False) as payload:
        require(payload["source_state_ids"].astype(str).tolist() == SOURCE_IDS, "calibration source IDs differ")
        require(payload["detector_state_ids"].astype(str).tolist() == DETECTOR_IDS, "calibration detector IDs differ")
        require(np.array_equal(payload["camera_irradiance_maps"], maps), "calibration maps differ")
        require(np.array_equal(payload["integrated_flux_w"], flux), "calibration flux differs")
        require(
            np.allclose(
                payload["analyzer_to_baseline_integrated_flux_ratio"],
                ratios,
                rtol=1e-14,
                atol=1e-15,
            ),
            "calibration ratios differ",
        )
        require(np.allclose(payload["source_normalized_stokes_q_u_v"], source_stokes, rtol=1e-14, atol=1e-15), "calibration source Stokes differs")
        close_float(payload["source_design_condition_number"], condition_number, "calibration condition number")
        require(np.allclose(payload["analyzer_fit_coefficients_intercept_q_u"], coefficients, rtol=1e-14, atol=1e-15), "calibration fit coefficients differ")
        require(np.allclose(payload["inferred_analyzer_normalized_stokes_q_u"], vectors, rtol=1e-14, atol=1e-15), "calibration analyzer vectors differ")
        require(np.allclose(payload["inferred_analyzer_axis_angle_deg"], inferred_angles, rtol=1e-14, atol=1e-12), "calibration analyzer angles differ")
        require(payload["canonical_camera_axis_angle_deg"].astype(int).tolist() == canonical_angles, "calibration canonical angles differ")
        require(str(payload["units"].item()) == "W/m^2", "calibration units differ")
        require(str(payload["native_xmp_to_camera_raster_transform"].item()) == "horizontal_flip", "calibration transform differs")
        require(np.array_equal(payload["pixel_size_mm"], pixel_size_mm[0]), "calibration pixel size differs")
        require(np.array_equal(payload["sensor_bounds_mm"], bounds_mm[0]), "calibration bounds differ")

    calibration = audit["calibration"]
    require(calibration["detector_state_to_canonical_camera_axis_angle_deg"] == mapping, "audit detector mapping differs")
    require(
        calibration["canonical_camera_axis_angle_to_detector_state"]
        == {str(angle): detector_id for detector_id, angle in mapping.items()},
        "audit inverse mapping differs",
    )
    require(np.allclose(calibration["integrated_flux_matrix_w_source_by_detector"], flux, rtol=1e-14, atol=1e-15), "audit flux matrix differs")
    require(np.allclose(calibration["analyzer_to_baseline_integrated_flux_ratio_source_by_analyzer"], ratios, rtol=1e-14, atol=1e-15), "audit ratio matrix differs")
    close_float(calibration["source_design_condition_number"], condition_number, "audit condition number")
    for index, fit_record in enumerate(calibration["analyzer_fits"]):
        require(fit_record["detector_state_id"] == DETECTOR_IDS[index + 1], "audit fit order differs")
        require(fit_record["acceptance_status"] == "passed", "audit fit did not pass")
        close_float(fit_record["maximum_absolute_fit_residual"], residual_maxima[index], "audit fit residual")
        close_float(fit_record["inferred_camera_axis_angle_deg"], inferred_angles[index], "audit fit angle", abs_tol=1e-12)
        require(fit_record["nearest_canonical_camera_axis_angle_deg"] == canonical_angles[index], "audit canonical angle differs")

    return {
        "inputs": {
            "config": {"path": repository_relative(config_path), "sha256": sha256(config_path)},
            "audit": {"path": repository_relative(audit_path), "sha256": sha256(audit_path)},
            "runner": {"path": repository_relative(RUNNER), "sha256": sha256(RUNNER)},
        },
        "package": {
            "path": repository_relative(package),
            "artifact_count": len(artifacts),
            "direct_case_count": len(direct_results),
            "inverse_case_count": len(inverse_results),
        },
        "calibration_validation": {
            "source_normalized_stokes_q_u_v": source_stokes.tolist(),
            "source_s0_flux_w": source_s0_values,
            "source_dolp": source_dolp_values,
            "source_design_condition_number": condition_number,
            "analyzer_to_baseline_integrated_flux_ratio_source_by_analyzer": ratios.tolist(),
            "inferred_analyzer_normalized_stokes_q_u": np.asarray(vectors).tolist(),
            "inferred_analyzer_axis_angle_deg": inferred_angles,
            "maximum_absolute_fit_residual": max(residual_maxima),
            "detector_state_to_canonical_camera_axis_angle_deg": mapping,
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
        "validation_id": "polycamera-v7-camera-analyzer-malus-validation-v1",
        "schema_version": 1,
        "hash_convention": HASH_CONVENTION,
        "validator": {
            "path": repository_relative(validator_path),
            "sha256": sha256(validator_path),
        },
        "independent_helper": {
            "path": repository_relative(HELPER_VALIDATOR),
            "sha256": sha256(HELPER_VALIDATOR),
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
