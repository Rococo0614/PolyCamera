#!/usr/bin/env python3
"""Independently validate the v1 4096-pass camera source-layer anchor."""

from __future__ import annotations

import argparse
import hashlib
import html as html_module
import json
import math
from pathlib import Path
import re
import struct
from typing import Any
import zlib

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_source_layer_anchor_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_camera_source_layer_anchor_results_v1.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_camera_source_layer_anchor_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_camera_source_layer_anchor.py"
EXTRACTOR = SIMULATION_ROOT / "extract_speos_camera_source_layer_stack.py"

TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
TREE_HASH_CONVENTION = (
    "SHA-256 over sorted UTF-8 records relative_path NUL file_size NUL "
    "repository-normalized-file-sha256 LF"
)

# These bind the validator to the exact preregistered implementation reviewed with it.
EXPECTED_CONFIG_SHA256 = "33c60b5c4a399ff0dd14c0792cffc2d1e97957700fbccf87994cad560f2de4a8"
EXPECTED_RUNNER_SHA256 = "0a5e66347f7822ca15f09e08fc69b0cf16d131abb86d1bae5396905ba34f44f1"
EXPECTED_EXTRACTOR_SHA256 = "bec421c3cb0f88ff797ca0852bec2709372b5a72ce3edaf348ad0137f6f78304"

DETECTOR_IDS = ("NONE", "DA000", "DA045", "DA090", "DA135")
SOURCE_FEATURE_NAMES = (
    "SOURCE_SPOT_0_POLARIZED",
    "SOURCE_SPOT_90_POLARIZED",
)
CANONICAL_ANGLES = (0, 45, 90, 135)
CANONICAL_STATE_IDS = ("DA090", "DA045", "DA000", "DA135")
TERMINAL_STAGE = "source_layer_anchor_comparison_validated_and_packaged"

EXPECTED_DEPENDENCY_KEYS = {
    "glass_bridge_config_v8",
    "glass_bridge_runner",
    "glass_bridge_audit_v8",
    "glass_bridge_validator",
    "glass_bridge_validation_v1",
    "glass_bridge_reference_npz_v8",
    "source_layer_probe_config_v1",
    "source_layer_probe_runner",
    "source_layer_probe_audit_v1",
    "source_layer_probe_extractor",
    "source_layer_probe_validator",
    "source_layer_probe_validation_v1",
    "source_layer_probe_reference_npz_v1",
}

EXTRACTOR_FIELDS = (
    "detector_state_ids",
    "source_feature_names",
    "native_layer_names",
    "maps_w_m2",
    "bounds_mm",
    "pixel_size_mm",
    "integrated_flux_w",
    "native_radiometric_flux_w",
    "separation_modes",
    "source_paths",
)

REFERENCE_FIELDS = {
    "maps",
    "source_paths",
    "layer_names",
    "bounds_mm",
    "pixel_size_mm",
    "integrated_flux_w",
    "native_radiometric_flux_w",
}

FINAL_FIELDS = {
    "detector_state_ids",
    "source_feature_names",
    "source_polarizer_angles_deg",
    "source_maps_w_m2",
    "source_sum_maps_w_m2",
    "reference_aggregate_maps_w_m2",
    "difference_maps_w_m2",
    "source_integrated_flux_w",
    "source_native_flux_w",
    "source_sum_integrated_flux_w",
    "source_sum_native_flux_w",
    "reference_integrated_flux_w",
    "reference_native_flux_w",
    "difference_integrated_flux_w",
    "integrated_flux_relative_difference",
    "map_symmetric_normalized_l1_difference",
    "map_union_pearson_correlation",
    "map_union_pearson_correlation_defined",
    "canonical_analyzer_angles_deg",
    "detector_state_for_canonical_angle",
    "canonical_source_sum_maps_w_m2",
    "canonical_source_sum_integrated_flux_w",
    "stokes_s0_w_m2",
    "stokes_s1_w_m2",
    "stokes_s2_w_m2",
    "integrated_stokes_w",
    "integrated_linear_dolp",
    "linear_physicality_violation_mask",
    "positive_s0_pixel_count",
    "linear_physicality_violation_pixel_count",
    "linear_physicality_violation_fraction",
    "reference_integrated_linear_dolp",
    "integrated_dolp_absolute_difference",
    "reference_linear_physicality_violation_fraction",
    "physicality_violation_fraction_absolute_difference",
    "units",
    "integrated_flux_units",
    "pixel_size_mm",
    "sensor_bounds_mm",
    "native_xmp_to_camera_raster_transform",
    "intrinsics_render_px",
    "camera_origin_world_mm",
    "camera_axes_world",
    "camera_active_raster_mm",
    "camera_render_resolution_px",
    "camera_native_resolution_px",
    "camera_field_matched_focal_length_mm",
    "camera_id",
    "camera_model",
    "analytic_target_bounds_px",
    "target_geometry_id",
    "material_id",
    "turntable_station_id",
    "camera_frame_dofp_tile_deg",
}
CONTEXT_MATERIAL_BYTES = (
    b"OPTIS - Simple scattering surface file v2.0\r\n"
    b"PolyCamera source-layer anchor context black absorber\r\n"
    b"Reflection\r\n"
    b"100 0 0 25\r\n"
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"non-finite JSON constant: {value}")


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(
            stream,
            object_pairs_hook=_strict_object,
            parse_constant=_reject_json_constant,
        )
    require(isinstance(payload, dict), f"JSON root is not an object: {path}")
    return payload


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
    temporary.replace(path)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def repository_path(relative: str, label: str) -> Path:
    require(isinstance(relative, str), f"{label} path is not a string")
    candidate = Path(relative)
    require(not candidate.is_absolute(), f"{label} must be repository-relative: {relative}")
    path = (REPO_ROOT / candidate).resolve()
    try:
        path.relative_to(REPO_ROOT.resolve())
    except ValueError as error:
        raise RuntimeError(f"{label} is outside the repository: {path}") from error
    return path


def repository_relative(path: Path) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT.resolve())
    except ValueError as error:
        raise RuntimeError(f"path is outside the repository: {path}") from error
    return str(relative).replace("\\", "/")


def require_within(path: Path, root: Path, label: str) -> None:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as error:
        raise RuntimeError(f"{label} must be inside {root.resolve()}: {path}") from error


def finite_tree(value: Any, label: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            finite_tree(child, f"{label}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            finite_tree(child, f"{label}[{index}]")
    elif isinstance(value, float):
        require(math.isfinite(value), f"{label} is non-finite")


def close_float(observed: Any, expected: Any, label: str) -> None:
    require(
        isinstance(observed, (int, float)) and not isinstance(observed, bool),
        f"{label} is not numeric",
    )
    require(
        math.isclose(float(observed), float(expected), rel_tol=1e-13, abs_tol=1e-15),
        f"{label} differs: {observed} != {expected}",
    )


def compare_tree(observed: Any, expected: Any, label: str) -> None:
    if isinstance(expected, dict):
        require(isinstance(observed, dict), f"{label} is not an object")
        require(set(observed) == set(expected), f"{label} key set differs")
        for key, value in expected.items():
            compare_tree(observed[key], value, f"{label}.{key}")
    elif isinstance(expected, list):
        require(isinstance(observed, list), f"{label} is not an array")
        require(len(observed) == len(expected), f"{label} length differs")
        for index, value in enumerate(expected):
            compare_tree(observed[index], value, f"{label}[{index}]")
    elif isinstance(expected, float):
        close_float(observed, expected, label)
    else:
        require(observed == expected, f"{label} differs: {observed!r} != {expected!r}")


def require_allclose(observed: Any, expected: Any, label: str) -> None:
    left = np.asarray(observed)
    right = np.asarray(expected)
    require(left.shape == right.shape, f"{label} shape differs: {left.shape} != {right.shape}")
    require(
        np.allclose(left, right, rtol=1e-13, atol=1e-15, equal_nan=False),
        f"{label} values differ",
    )


def merge_dicts(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def merged_config(path: Path, ancestors: frozenset[Path] = frozenset()) -> dict[str, Any]:
    resolved = path.resolve()
    require(resolved not in ancestors, f"config inheritance cycle: {resolved}")
    override = load_json(resolved)
    base_record = override.get("base_config")
    if base_record is None:
        return override
    base_path = repository_path(base_record, "base config")
    require(base_path.is_file(), f"base config is missing: {base_path}")
    update = {key: value for key, value in override.items() if key != "base_config"}
    return merge_dicts(merged_config(base_path, ancestors | {resolved}), update)


def expected_inventory_records() -> list[dict[str, str]]:
    records = [
        {
            "path": "materials/context_black_absorber.simplescattering",
            "role": "context_black_material",
        }
    ]
    kinds = (
        ("camera.Irradiance.xmp", "irradiance_xmp"),
        ("camera.xmp", "camera_xmp"),
        ("camera.hdr", "hdr"),
        ("camera.png", "png"),
        ("solver_report.html", "solver_html"),
    )
    for state_id in DETECTOR_IDS:
        for filename, suffix in kinds:
            records.append(
                {
                    "path": f"cases/{state_id}/{filename}",
                    "role": f"source_layer_anchor_{state_id.lower()}_{suffix}",
                }
            )
    records.extend(
        [
            {
                "path": "camera_source_layer_stack_float32.npz",
                "role": "source_layer_stack_extractor_npz",
            },
            {
                "path": "camera_source_layer_stack_summary.json",
                "role": "source_layer_stack_extractor_summary",
            },
            {
                "path": "camera_source_layer_anchor_comparison_float32.npz",
                "role": "source_layer_anchor_comparison_npz",
            },
        ]
    )
    return records


def validate_config_contract(config: dict[str, Any]) -> None:
    require(config.get("schema_version") == 1, "config schema version differs")
    require(
        config.get("manifest_id") == "polycamera-v7-camera-source-layer-anchor-config-v1",
        "config manifest ID differs",
    )
    require(
        config.get("audit_id") == "polycamera-v7-camera-source-layer-anchor-results-v1",
        "config audit ID differs",
    )
    require(config.get("ansys_release") == "261", "Ansys release differs")
    require(
        [record["state_id"] for record in config["detector_states"]] == list(DETECTOR_IDS),
        "detector-state order differs",
    )
    require(
        config["scene"]["source_feature_names"] == list(SOURCE_FEATURE_NAMES),
        "source feature names differ",
    )
    require(
        config["scene"]["source_polarizer_angles_deg"] == [135, 45],
        "source polarizer angles differ",
    )
    require(
        config["expected_detector_state_to_camera_angle_deg"]
        == {"DA000": 90, "DA045": 45, "DA090": 0, "DA135": 135},
        "calibrated detector mapping differs",
    )
    require(config["camera_frame_dofp_tile_deg"] == [[90, 45], [135, 0]], "DoFP tile differs")
    require(
        config["layer_mode"]
        == {
            "mode_id": "BY_SOURCE",
            "sensor_api_method": "set_layer_type_source",
            "expected_xmp_separation_mode": "Source",
            "expected_layer_name_set": list(SOURCE_FEATURE_NAMES),
        },
        "source-layer mode differs",
    )
    require(
        config["solver"]
        == {
            "simulation_type": "inverse",
            "compute_backend": "cpu",
            "stop_condition_passes": 4096,
            "number_of_gathering_rays_per_source": 16,
            "threads": 16,
            "splitting": False,
            "max_impacts": 20,
            "expected_ray_tracer_precision": "Double",
        },
        "solver contract differs",
    )
    acceptance = config["acceptance"]
    require(
        acceptance["expected_solve_count"] == 5
        and acceptance["expected_source_layer_count"] == 10
        and acceptance["expected_width_px"] == 612
        and acceptance["expected_height_px"] == 512,
        "solve, layer, or raster contract differs",
    )
    require(
        acceptance["strong_state_ids"] == ["NONE", "DA000", "DA045", "DA135"]
        and acceptance["weak_state_id"] == "DA090",
        "strong/weak state declaration differs",
    )
    require(
        acceptance["maximum_strong_integrated_flux_relative_difference"] == 0.05
        and acceptance["maximum_weak_integrated_flux_relative_difference"] == 0.20
        and acceptance["maximum_integrated_dolp_absolute_difference"] == 0.03
        and acceptance["maximum_physicality_violation_fraction_absolute_difference"] == 0.10,
        "preregistered quantitative gates differ",
    )
    require(
        acceptance["map_native_flux_relative_tolerance"] == 1e-6
        and acceptance["map_native_flux_absolute_tolerance_w"] == 1e-15,
        "integration tolerances differ",
    )
    require(
        acceptance["expected_xmp_is_irradiance"] is True
        and acceptance["expected_xmp_is_radiometric_flag"] is False
        and acceptance["expected_xmp_measure_type"] == 0
        and acceptance["expected_xmp_sensor_type"] == 3,
        "empirical XMP type metadata contract differs",
    )
    require(
        acceptance["require_all_ten_layers_positive"] is True
        and acceptance["require_unique_new_seeds"] is True
        and acceptance["require_new_seeds_disjoint_from_v8"] is True,
        "a required positive-layer or seed gate was disabled",
    )
    require(
        acceptance["map_symmetric_normalized_l1_is_diagnostic_only"] is True
        and acceptance["map_union_pearson_correlation_is_diagnostic_only"] is True,
        "map diagnostics must remain non-gating",
    )
    require(set(config["dependencies"]) == EXPECTED_DEPENDENCY_KEYS, "dependency key set differs")
    require(
        set(config["frozen_sha256"]) == EXPECTED_DEPENDENCY_KEYS,
        "every dependency must have exactly one frozen hash",
    )
    require(
        all(re.fullmatch(r"[0-9a-f]{64}", value) for value in config["frozen_sha256"].values()),
        "a frozen dependency hash is malformed",
    )
    require(
        config["implementation_files"]
        == {
            "runner": "hardware/simulation/run_pyspeos_v7_camera_source_layer_anchor.py",
            "source_layer_stack_extractor": "hardware/simulation/extract_speos_camera_source_layer_stack.py",
            "validator": "hardware/simulation/validate_v7_camera_source_layer_anchor_results.py",
        },
        "implementation file declaration differs",
    )
    require(
        config["extractor_contract"]["expected_npz_fields"] == list(EXTRACTOR_FIELDS)
        and config["extractor_contract"]["expected_maps_shape_state_source_y_x"]
        == [5, 2, 512, 612]
        and config["extractor_contract"]["native_xmp_to_camera_raster_transform"]
        == "horizontal_flip",
        "extractor contract differs",
    )
    outputs = config["outputs"]
    require(
        outputs["audit"]
        == "hardware/simulation/speos/v7_camera_source_layer_anchor_results_v1.json"
        and outputs["artifact_directory"]
        == "hardware/simulation/speos/results/v7_camera_source_layer_anchor_v1"
        and outputs["extractor_npz"] == "camera_source_layer_stack_float32.npz"
        and outputs["extractor_summary"] == "camera_source_layer_stack_summary.json"
        and outputs["final_npz"] == "camera_source_layer_anchor_comparison_float32.npz",
        "dedicated output paths differ",
    )
    require(outputs["package_inventory"] == expected_inventory_records(), "29-file inventory contract differs")


def png_header(path: Path) -> dict[str, int]:
    with path.open("rb") as stream:
        require(stream.read(8) == b"\x89PNG\r\n\x1a\n", f"not a PNG: {path}")
        length_bytes = stream.read(4)
        require(len(length_bytes) == 4, f"truncated PNG: {path}")
        length = struct.unpack(">I", length_bytes)[0]
        chunk_type = stream.read(4)
        data = stream.read(length)
        crc_bytes = stream.read(4)
    require(chunk_type == b"IHDR" and length == 13, f"invalid PNG IHDR: {path}")
    require(len(data) == 13 and len(crc_bytes) == 4, f"truncated PNG IHDR: {path}")
    observed_crc = struct.unpack(">I", crc_bytes)[0]
    expected_crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    require(observed_crc == expected_crc, f"PNG IHDR CRC differs: {path}")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(
        ">IIBBBBB", data
    )
    require(width > 0 and height > 0, f"PNG dimensions are invalid: {path}")
    return {
        "width_px": width,
        "height_px": height,
        "bit_depth": depth,
        "color_type": color,
        "compression_method": compression,
        "filter_method": filtering,
        "interlace_method": interlace,
    }


def _plain_html(fragment: str) -> str:
    without_tags = re.sub(r"<[^>]*>", "", fragment)
    return " ".join(html_module.unescape(without_tags).split())


def solver_html_metrics(path: Path) -> tuple[dict[str, Any], str]:
    html = path.read_text(encoding="utf-8")

    def table_text(label: str) -> str:
        match = re.search(
            rf"<th\b[^>]*>\s*{re.escape(label)}\s*</th>\s*<td\b[^>]*>(.*?)</td>",
            html,
            re.I | re.S,
        )
        require(match is not None, f"solver HTML omits {label}: {path}")
        return _plain_html(match.group(1))

    def table_integer(label: str) -> int:
        text = table_text(label)
        match = re.fullmatch(r"([\d,]+)", text)
        require(match is not None, f"solver HTML {label} is not an integer: {text!r}")
        return int(match.group(1).replace(",", ""))

    def optional_table_integer(label: str) -> int | None:
        match = re.search(
            rf"<th\b[^>]*>\s*{re.escape(label)}\s*</th>\s*<td\b[^>]*>(.*?)</td>",
            html,
            re.I | re.S,
        )
        if match is None:
            return None
        text = _plain_html(match.group(1))
        integer = re.fullmatch(r"([\d,]+)", text)
        require(integer is not None, f"solver HTML {label} is not an integer: {text!r}")
        return int(integer.group(1).replace(",", ""))

    def list_integer(label: str) -> int:
        match = re.search(
            rf"<li\b[^>]*>\s*{re.escape(label)}\s*:\s*([\d,]+)\s*</li>",
            html,
            re.I,
        )
        require(match is not None, f"solver HTML omits {label}: {path}")
        return int(match.group(1).replace(",", ""))

    seed = re.search(r"Main\s+Seed\s*:\s*(0x[0-9a-fA-F]+)LL", html, re.I)
    require(seed is not None, f"solver HTML omits its main seed: {path}")

    duration_text = table_text("Total duration")
    duration = re.fullmatch(
        r"\s*(?:(?P<hours>[\d,]+)\s*(?:h|hrs?|hours?)\s*)?"
        r"(?:(?P<minutes>[\d,]+)\s*(?:m|min(?:ute)?s?)\s*)?"
        r"(?P<seconds>[\d,]+)\s*(?:s|sec(?:ond)?s?)\s*",
        duration_text,
        re.I,
    )
    require(duration is not None, f"solver HTML duration format differs: {duration_text!r}")
    hours = int((duration.group("hours") or "0").replace(",", ""))
    minutes = int((duration.group("minutes") or "0").replace(",", ""))
    seconds = int(duration.group("seconds").replace(",", ""))
    require(minutes < 60 or hours == 0, f"solver HTML duration minutes are invalid: {duration_text!r}")
    require(seconds < 60 or (hours == 0 and minutes == 0), f"solver HTML duration seconds are invalid: {duration_text!r}")

    errors_text = table_text("Total number of errors")
    errors = re.fullmatch(r"([\d,]+)\s*\(([\d.eE+-]+)%\)", errors_text)
    require(errors is not None, f"solver HTML error metric differs: {errors_text!r}")

    pixel_block = re.search(
        r"Pixels\s+per\s+body\s*</button>\s*"
        r"<div\b[^>]*class=[\"'][^\"']*\bcontent\b[^\"']*[\"'][^>]*>\s*"
        r"<ul\b[^>]*>(.*?)</ul>",
        html,
        re.I | re.S,
    )
    require(pixel_block is not None, f"solver HTML omits pixels per body: {path}")
    pixels_per_body: dict[str, float] = {}
    for name, count in re.findall(
        r"<li\b[^>]*>\s*([^<:]+?)\s*:\s*([\d,.]+)\s*</li>",
        pixel_block.group(1),
        re.I,
    ):
        key = html_module.unescape(name).strip()
        require(key not in pixels_per_body, f"duplicate pixels-per-body entry: {key}")
        pixels_per_body[key] = float(count.replace(",", ""))
    require(pixels_per_body, f"solver HTML pixels-per-body list is empty: {path}")

    splitting_text = table_text("Splitting")
    if "\u2714" in splitting_text:
        splitting = True
    elif "\u2716" in splitting_text:
        splitting = False
    elif splitting_text.casefold() in {"true", "yes", "enabled", "on"}:
        splitting = True
    elif splitting_text.casefold() in {"false", "no", "disabled", "off"}:
        splitting = False
    else:
        raise RuntimeError(f"solver HTML splitting value differs: {splitting_text!r}")

    require(
        re.search(r"GPU\s+informations", html, re.I) is None,
        f"solver HTML identifies a GPU computation: {path}",
    )
    return (
        {
            "compute_backend": "cpu",
            "passes": list_integer("Number of passes"),
            "equivalent_cpu_passes": optional_table_integer("Equivalent CPU passes"),
            "emitted_photons": optional_table_integer("Number of emitted photons"),
            "total_errors": int(errors.group(1).replace(",", "")),
            "total_error_fraction": float(errors.group(2)) / 100.0,
            "source_count": table_integer("Number of sources"),
            "geometry_body_count": table_integer("Number of bodies"),
            "geometry_face_count": table_integer("Number of faces"),
            "geometry_triangle_count": table_integer("Number of triangles"),
            "gathering_rays_per_source": table_integer(
                "Number of gathering rays per source"
            ),
            "simulation_threads": table_integer("Total number of simulation threads"),
            "total_duration_seconds": 3600 * hours + 60 * minutes + seconds,
            "pixels_per_body": pixels_per_body,
            "main_seed_hex": seed.group(1).lower(),
            "ray_tracer_precision": table_text("Ray tracer precision"),
            "splitting": splitting,
            "maximum_surface_interactions": table_integer(
                "Maximum number of surface interactions"
            ),
        },
        html,
    )


def installed_paths(installed: dict[str, Any]) -> tuple[dict[str, Path], Path]:
    files = {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            f"parameter_{name}": Path(path).resolve()
            for name, path in installed["parameter_files"].items()
        },
    }
    return files, Path(installed["viewer_directory"]).resolve()


def validate_bound_evidence(
    config: dict[str, Any], audit: dict[str, Any], dependencies: dict[str, Path]
) -> dict[str, Any]:
    glass_config = merged_config(dependencies["glass_bridge_config_v8"])
    glass_audit = load_json(dependencies["glass_bridge_audit_v8"])
    glass_validation = load_json(dependencies["glass_bridge_validation_v1"])
    finite_tree(glass_config, "merged v8 config")
    finite_tree(glass_audit, "v8 audit")
    finite_tree(glass_validation, "v8 validation")
    require(glass_audit.get("execution_status") == "passed", "v8 audit did not pass")
    require(
        glass_audit.get("last_completed_stage") == "polarized_glass_camera_bridge_validated",
        "v8 audit did not reach its terminal stage",
    )
    require(
        glass_validation.get("status") == "passed"
        and glass_validation.get("failures") == [],
        "v8 independent validation did not pass",
    )
    require(
        glass_audit["input_sha256"]["config"]
        == sha256(dependencies["glass_bridge_config_v8"])
        and glass_audit["input_sha256"]["runner"]
        == sha256(dependencies["glass_bridge_runner"]),
        "v8 audit implementation binding is stale",
    )
    for validation_key, dependency_key in (
        ("config", "glass_bridge_config_v8"),
        ("audit", "glass_bridge_audit_v8"),
        ("runner", "glass_bridge_runner"),
    ):
        require(
            glass_validation["inputs"][validation_key]["sha256"]
            == sha256(dependencies[dependency_key]),
            f"v8 validation binding is stale: {validation_key}",
        )
    require(
        glass_validation["validator"]["sha256"]
        == sha256(dependencies["glass_bridge_validator"]),
        "v8 validator binding is stale",
    )

    glass_dependencies = {
        name: repository_path(relative, f"merged v8 dependency {name}")
        for name, relative in glass_config["dependencies"].items()
    }
    require(
        set(glass_config["frozen_sha256"]).issubset(glass_dependencies),
        "merged v8 frozen dependency key differs",
    )
    for name, path in glass_dependencies.items():
        require(path.is_file(), f"merged v8 dependency is missing: {name}")
        current = sha256(path)
        require(
            glass_audit["input_sha256"].get(name) == current,
            f"v8 audit dependency hash is stale: {name}",
        )
        if name in glass_config["frozen_sha256"]:
            require(
                current == glass_config["frozen_sha256"][name],
                f"merged v8 frozen dependency changed: {name}",
            )
    merged_hashes = {name: sha256(path) for name, path in glass_dependencies.items()}
    require(
        audit["input_sha256"]["merged_v8_scene_dependencies"] == merged_hashes,
        "anchor audit merged-v8 dependency bindings differ",
    )

    probe_config = load_json(dependencies["source_layer_probe_config_v1"])
    probe_audit = load_json(dependencies["source_layer_probe_audit_v1"])
    probe_validation = load_json(dependencies["source_layer_probe_validation_v1"])
    finite_tree(probe_config, "probe config")
    finite_tree(probe_audit, "probe audit")
    finite_tree(probe_validation, "probe validation")
    require(probe_audit.get("execution_status") == "passed", "probe audit did not pass")
    require(
        probe_audit.get("last_completed_stage")
        == "source_layer_contract_and_linear_sum_validated",
        "probe audit did not reach its terminal stage",
    )
    require(
        probe_validation.get("status") == "passed"
        and probe_validation.get("failures") == [],
        "probe independent validation did not pass",
    )
    require(
        config["acceptance"]["expected_xmp_is_irradiance"]
        == probe_config["acceptance"]["expected_xmp_is_irradiance"]
        and config["acceptance"]["expected_xmp_is_radiometric_flag"]
        == probe_config["acceptance"]["expected_xmp_is_radiometric_flag"],
        "anchor XMP type flags differ from probe evidence",
    )
    for validation_key, dependency_key in (
        ("config", "source_layer_probe_config_v1"),
        ("audit", "source_layer_probe_audit_v1"),
        ("runner", "source_layer_probe_runner"),
        ("extractor", "source_layer_probe_extractor"),
    ):
        require(
            probe_validation["inputs"][validation_key]["sha256"]
            == sha256(dependencies[dependency_key]),
            f"probe validation binding is stale: {validation_key}",
        )
    require(
        probe_validation["validator"]["sha256"]
        == sha256(dependencies["source_layer_probe_validator"]),
        "probe validator binding is stale",
    )
    for audit_key, dependency_key in (
        ("config", "source_layer_probe_config_v1"),
        ("runner", "source_layer_probe_runner"),
        ("extractor", "source_layer_probe_extractor"),
        ("validator", "source_layer_probe_validator"),
    ):
        require(
            probe_audit["input_sha256"][audit_key] == sha256(dependencies[dependency_key]),
            f"probe audit implementation binding is stale: {audit_key}",
        )
    probe_dependencies = {
        name: repository_path(relative, f"probe dependency {name}")
        for name, relative in probe_config["dependencies"].items()
    }
    require(
        set(probe_dependencies) == set(probe_config["frozen_sha256"]),
        "probe dependency/frozen-hash key sets differ",
    )
    for name, path in probe_dependencies.items():
        require(path.is_file(), f"probe dependency is missing: {name}")
        current = sha256(path)
        require(current == probe_config["frozen_sha256"][name], f"probe frozen hash differs: {name}")
        require(
            probe_audit["input_sha256"].get(name) == current,
            f"probe audit dependency binding is stale: {name}",
        )
    require(
        probe_validation["package"]["file_count"] == 14,
        "probe validated package count differs",
    )

    require(
        glass_config["installed_assets"] == probe_config["installed_assets"],
        "v8 and probe installed-asset declarations differ",
    )
    asset_files, viewer_directory = installed_paths(glass_config["installed_assets"])
    require(viewer_directory.is_dir(), f"Speos Viewer directory is missing: {viewer_directory}")
    require(
        set(asset_files) == set(probe_config["installed_sha256"]),
        "installed-asset hash key set differs",
    )
    asset_hashes: dict[str, str] = {}
    for name, path in asset_files.items():
        require(path.is_file(), f"installed asset is missing: {name}: {path}")
        current = sha256(path)
        asset_hashes[name] = current
        require(
            current == probe_config["installed_sha256"][name],
            f"installed asset hash differs: {name}",
        )
        require(
            glass_audit["input_sha256"].get(name) == current,
            f"v8 installed-asset binding is stale: {name}",
        )
        require(
            probe_audit["input_sha256"].get(name) == current,
            f"probe installed-asset binding is stale: {name}",
        )
    require(
        audit["input_sha256"]["installed_assets"] == asset_hashes,
        "anchor audit installed-asset bindings differ",
    )

    scene = config["scene"]
    bridge = glass_config["bridge_case"]
    require(
        bridge["polarization_case_id"] == scene["polarization_case_id"]
        and bridge["turntable_station_id"] == scene["turntable_station_id"]
        and float(bridge["commanded_angle_deg"]) == float(scene["commanded_angle_deg"])
        and bridge["target_geometry_id"] == scene["target_geometry_id"]
        and bridge["material_id"] == scene["material_id"]
        and [bridge["spot_0_angle_deg"], bridge["spot_1_angle_deg"]]
        == scene["source_polarizer_angles_deg"],
        "v8 scene anchor differs",
    )
    require(glass_config["detector_states"] == config["detector_states"], "v8 detector states differ")
    require(
        glass_config["camera_frame_dofp_tile_deg"] == config["camera_frame_dofp_tile_deg"],
        "v8 DoFP tile differs",
    )
    for key in (
        "simulation_type",
        "compute_backend",
        "stop_condition_passes",
        "number_of_gathering_rays_per_source",
        "threads",
        "splitting",
        "max_impacts",
    ):
        require(glass_config["solver"].get(key) == config["solver"].get(key), f"v8 solver differs: {key}")
    require(
        glass_audit["bridge_case"] == bridge
        and glass_audit["detector_states"] == config["detector_states"],
        "v8 audited scene declaration differs",
    )

    camera_contract = load_json(glass_dependencies["camera_smoke_config"])
    camera = camera_contract["camera"]
    require(glass_audit["camera"] == camera, "v8 audited camera differs")
    require(audit["camera"] == camera, "anchor audited camera differs")
    calibration_validation = load_json(glass_dependencies["analyzer_calibration_validation"])
    require(calibration_validation.get("status") == "passed", "analyzer calibration did not pass")
    calibrated_mapping = calibration_validation["calibration_validation"][
        "detector_state_to_canonical_camera_axis_angle_deg"
    ]
    require(
        calibrated_mapping
        == config["expected_detector_state_to_camera_angle_deg"]
        == glass_audit["detector_state_to_camera_angle_deg"]
        == audit["detector_state_to_camera_angle_deg"],
        "calibrated detector-state mapping differs",
    )
    require(
        [calibrated_mapping[state_id] for state_id in CANONICAL_STATE_IDS]
        == list(CANONICAL_ANGLES),
        "calibrated Stokes mapping is not DA090/DA045/DA000/DA135",
    )

    probe_scene = probe_config["scene"]
    require(
        all(
            probe_scene[key] == scene[key]
            for key in (
                "polarization_case_id",
                "turntable_station_id",
                "commanded_angle_deg",
                "target_geometry_id",
                "material_id",
                "wavelength_nm",
                "source_polarizer_angles_deg",
            )
        ),
        "probe scene anchor differs",
    )
    by_source = next(mode for mode in probe_config["layer_modes"] if mode["mode_id"] == "BY_SOURCE")
    require(
        by_source["sensor_api_method"] == "set_layer_type_source"
        and by_source["expected_xmp_separation_mode"] == "Source"
        and probe_audit["observed_layer_semantics"]["BY_SOURCE"]["separation_mode"] == "Source"
        and probe_audit["observed_layer_semantics"]["BY_SOURCE"]["layer_count"] == 2,
        "probe does not bind the two-layer BY_SOURCE contract",
    )

    reference_path = dependencies["glass_bridge_reference_npz_v8"]
    expected_reference_path = repository_path(
        glass_config["outputs"]["artifact_directory"]
        + "/"
        + glass_config["outputs"]["irradiance_extractor_npz"],
        "v8 aggregate reference",
    )
    require(reference_path == expected_reference_path, "configured v8 reference path differs")
    reference_records = [
        record
        for record in glass_audit["artifacts"]
        if record["role"] == "glass_bridge_irradiance_extractor_npz"
    ]
    require(len(reference_records) == 1, "v8 reference artifact record differs")
    require(
        reference_records[0]["path"] == repository_relative(reference_path)
        and reference_records[0]["file_size"] == reference_path.stat().st_size
        and reference_records[0]["sha256"] == sha256(reference_path),
        "v8 reference artifact binding is stale",
    )
    probe_reference = dependencies["source_layer_probe_reference_npz_v1"]
    expected_probe_reference = repository_path(
        probe_config["outputs"]["artifact_directory"]
        + "/"
        + probe_config["outputs"]["final_npz"],
        "probe reference",
    )
    require(probe_reference == expected_probe_reference, "configured probe reference path differs")
    probe_reference_records = [
        record
        for record in probe_audit["artifacts"]
        if record["role"] == "camera_source_layer_probe_npz"
    ]
    require(len(probe_reference_records) == 1, "probe reference artifact record differs")
    require(
        probe_reference_records[0]["path"] == repository_relative(probe_reference)
        and probe_reference_records[0]["file_size"] == probe_reference.stat().st_size
        and probe_reference_records[0]["sha256"] == sha256(probe_reference),
        "probe reference artifact binding is stale",
    )
    probe_summary_records = [
        record
        for record in probe_audit["artifacts"]
        if record["role"] == "source_layer_extractor_summary"
    ]
    require(len(probe_summary_records) == 1, "probe extractor summary artifact differs")
    probe_summary_path = repository_path(
        probe_summary_records[0]["path"], "probe extractor summary"
    )
    require(
        probe_summary_records[0]["file_size"] == probe_summary_path.stat().st_size
        and probe_summary_records[0]["sha256"] == sha256(probe_summary_path),
        "probe extractor summary binding is stale",
    )
    probe_summary = load_json(probe_summary_path)
    require(
        len(probe_summary.get("files", [])) == 2
        and all(record["is_irradiance"] is True for record in probe_summary["files"])
        and all(record["is_radiometric"] is False for record in probe_summary["files"])
        and all(record["measure_type"] == 0 for record in probe_summary["files"])
        and all(record["sensor_type"] == 3 for record in probe_summary["files"]),
        "probe extractor summary does not establish the expected XMP type metadata",
    )

    v8_cases = glass_audit["case_results"]
    require(
        [case["detector_state_id"] for case in v8_cases] == list(DETECTOR_IDS),
        "v8 detector-state case order differs",
    )
    v8_seeds = [case["solver_report"]["main_seed_hex"] for case in v8_cases]
    require(len(v8_seeds) == len(set(v8_seeds)) == 5, "v8 seed set differs")
    expected_bound_evidence = {
        "camera_glass_bridge_v8": {
            "engineering_status": glass_audit["engineering_status"],
            "execution_status": glass_audit["execution_status"],
            "validation_status": glass_validation["status"],
            "reference_npz": repository_relative(reference_path),
        },
        "camera_source_layer_probe_v1": {
            "engineering_status": probe_audit["engineering_status"],
            "execution_status": probe_audit["execution_status"],
            "validation_status": probe_validation["status"],
            "observed_by_source_layer_semantics": probe_audit["observed_layer_semantics"][
                "BY_SOURCE"
            ],
        },
    }
    require(audit["bound_evidence"] == expected_bound_evidence, "anchor bound-evidence summary differs")
    return {
        "glass_config": glass_config,
        "glass_audit": glass_audit,
        "probe_config": probe_config,
        "probe_audit": probe_audit,
        "camera": camera,
        "calibrated_mapping": calibrated_mapping,
        "v8_seeds": v8_seeds,
        "reference_path": reference_path,
        "asset_files": asset_files,
        "viewer_directory": viewer_directory,
        "report": {
            "camera_glass_bridge_v8": {
                "audit_status": glass_audit["execution_status"],
                "validation_status": glass_validation["status"],
                "reference_sha256": sha256(reference_path),
            },
            "camera_source_layer_probe_v1": {
                "audit_status": probe_audit["execution_status"],
                "validation_status": probe_validation["status"],
                "reference_sha256": sha256(probe_reference),
            },
            "installed_asset_sha256": asset_hashes,
        },
    }


def validate_package(
    config: dict[str, Any], audit: dict[str, Any]
) -> tuple[Path, dict[str, tuple[dict[str, Any], Path]], str, list[str]]:
    package = repository_path(config["outputs"]["artifact_directory"], "anchor package")
    require(package.is_dir(), f"anchor package is missing: {package}")
    expected_records = config["outputs"]["package_inventory"]
    expected_paths = [record["path"] for record in expected_records]
    expected_roles = [record["role"] for record in expected_records]
    require(len(expected_paths) == len(set(expected_paths)) == 29, "package path count differs")
    require(len(expected_roles) == len(set(expected_roles)) == 29, "package role count differs")
    observed_paths = sorted(
        str(path.relative_to(package)).replace("\\", "/")
        for path in package.rglob("*")
        if path.is_file()
    )
    require(observed_paths == sorted(expected_paths), "exact 29-file package inventory differs")
    require(len(audit["artifacts"]) == 29, "audit artifact count differs")
    artifact_by_role: dict[str, tuple[dict[str, Any], Path]] = {}
    for expected, record in zip(expected_records, audit["artifacts"], strict=True):
        require(
            set(record) == {"path", "role", "file_size", "sha256"},
            f"artifact metadata schema differs: {expected['role']}",
        )
        require(record["role"] == expected["role"], f"artifact role differs: {expected['role']}")
        path = package / expected["path"]
        require(path.is_file(), f"package artifact is missing: {expected['path']}")
        require(record["path"] == repository_relative(path), f"artifact path differs: {expected['role']}")
        require(record["file_size"] == path.stat().st_size, f"artifact size differs: {expected['role']}")
        require(record["sha256"] == sha256(path), f"artifact hash differs: {expected['role']}")
        artifact_by_role[record["role"]] = (record, path)
    require(
        audit["package"]
        == {
            "path": repository_relative(package),
            "file_count": 29,
            "inventory": observed_paths,
        },
        "audit package summary differs",
    )
    tree = hashlib.sha256()
    for relative in observed_paths:
        path = package / relative
        tree.update(relative.encode("utf-8"))
        tree.update(b"\0")
        tree.update(str(path.stat().st_size).encode("ascii"))
        tree.update(b"\0")
        tree.update(sha256(path).encode("ascii"))
        tree.update(b"\n")
    return package, artifact_by_role, tree.hexdigest(), observed_paths


def validate_cases(
    config: dict[str, Any],
    audit: dict[str, Any],
    artifacts: dict[str, tuple[dict[str, Any], Path]],
    plugin_path: Path,
    v8_seeds: list[str],
) -> tuple[list[Path], list[str], dict[str, Any]]:
    cases = audit["case_results"]
    require(len(cases) == 5, "case count differs")
    require([case["detector_state_id"] for case in cases] == list(DETECTOR_IDS), "case order differs")
    acceptance = config["acceptance"]
    solver = config["solver"]
    xmp_paths: list[Path] = []
    new_seeds: list[str] = []
    parsed_reports: dict[str, Any] = {}
    for ordinal, (state, case) in enumerate(
        zip(config["detector_states"], cases, strict=True), start=1
    ):
        state_id = state["state_id"]
        prefix = f"source_layer_anchor_{state_id.lower()}"
        require(case["solve_ordinal"] == ordinal, f"{state_id} solve ordinal differs")
        require(case["execution_status"] == "completed", f"{state_id} did not complete")
        require(
            "error" not in case and "project_cleanup_error" not in case,
            f"{state_id} case contains an error",
        )
        require(case["solver_job_state"] == "FINISHED", f"{state_id} solver state differs")
        require(case["source_feature_names"] == list(SOURCE_FEATURE_NAMES), f"{state_id} source names differ")
        require(
            case["camera_layer_configuration"]
            == {"mode_id": "BY_SOURCE", "sensor_api_method": "set_layer_type_source"},
            f"{state_id} layer configuration differs",
        )
        expected_angle = None if state_id == "NONE" else config[
            "expected_detector_state_to_camera_angle_deg"
        ][state_id]
        require(case["camera_angle_deg"] == expected_angle, f"{state_id} camera angle differs")

        expected_context = {
            "body_count": acceptance["expected_context_body_count"],
            "face_count": acceptance["expected_context_face_count"],
            "triangle_count": acceptance["expected_context_triangle_count"],
        }
        require(
            all(case["context_import"].get(key) == value for key, value in expected_context.items()),
            f"{state_id} imported context topology differs",
        )
        finite_tree(case["context_import"], f"{state_id} context import")

        expected_case_roles = [
            f"{prefix}_irradiance_xmp",
            f"{prefix}_camera_xmp",
            f"{prefix}_hdr",
            f"{prefix}_png",
            f"{prefix}_solver_html",
        ]
        require(
            [record["role"] for record in case["artifacts"]] == expected_case_roles,
            f"{state_id} case artifact roles differ",
        )
        for record in case["artifacts"]:
            require(record == artifacts[record["role"]][0], f"{state_id} case artifact metadata differs")

        html_path = artifacts[f"{prefix}_solver_html"][1]
        metrics, html = solver_html_metrics(html_path)
        compare_tree(case["solver_report"], metrics, f"{state_id} audited solver report")
        topology = "baseline" if state_id == "NONE" else "analyzer"
        require(metrics["compute_backend"] == "cpu", f"{state_id} backend differs")
        require(metrics["passes"] == solver["stop_condition_passes"] == 4096, f"{state_id} pass count differs")
        require(
            metrics["gathering_rays_per_source"]
            == solver["number_of_gathering_rays_per_source"]
            == 16,
            f"{state_id} gathering-ray count differs",
        )
        require(metrics["simulation_threads"] == solver["threads"] == 16, f"{state_id} thread count differs")
        require(metrics["splitting"] is False and solver["splitting"] is False, f"{state_id} splitting differs")
        require(
            metrics["maximum_surface_interactions"] == solver["max_impacts"] == 20,
            f"{state_id} maximum surface interactions differ",
        )
        require(metrics["ray_tracer_precision"] == "Double", f"{state_id} precision differs")
        require(metrics["source_count"] == 2, f"{state_id} source count differs")
        require(
            metrics["geometry_body_count"]
            == acceptance[f"expected_{topology}_scene_body_count"]
            and metrics["geometry_face_count"]
            == acceptance[f"expected_{topology}_scene_face_count"]
            and metrics["geometry_triangle_count"]
            == acceptance[f"expected_{topology}_scene_triangle_count"],
            f"{state_id} scene topology differs",
        )
        require(
            metrics["total_errors"] <= acceptance["maximum_solver_errors"],
            f"{state_id} solver error count exceeds its gate",
        )
        require(
            metrics["total_error_fraction"] <= acceptance["maximum_solver_error_fraction"],
            f"{state_id} solver error fraction exceeds its gate",
        )
        require(metrics["total_duration_seconds"] > 0, f"{state_id} duration is not positive")
        required_tokens = [
            "TARGET_PROCEDURAL_NBK7",
            *SOURCE_FEATURE_NAMES,
            "SOP: Optical Polished",
            "VOP: Optic",
            plugin_path.stem,
        ]
        if state_id != "NONE":
            required_tokens.append(f"DETECTOR_ANALYZER_{state_id}")
        for token in required_tokens:
            require(token in html, f"{state_id} solver HTML omits required token: {token}")

        png_path = artifacts[f"{prefix}_png"][1]
        header = png_header(png_path)
        require(
            header
            == {
                "width_px": acceptance["expected_width_px"],
                "height_px": acceptance["expected_height_px"],
                "bit_depth": 16,
                "color_type": 2,
                "compression_method": 0,
                "filter_method": 0,
                "interlace_method": 0,
            },
            f"{state_id} PNG header differs",
        )
        require(case["png"]["path"] == repository_relative(png_path), f"{state_id} PNG path differs")
        require(case["png"]["nonzero_pixel_count"] > 0, f"{state_id} PNG has no audited signal")
        for key, value in header.items():
            require(case["png"].get(key) == value, f"{state_id} audited PNG {key} differs")

        xmp_path = artifacts[f"{prefix}_irradiance_xmp"][1]
        require(case["irradiance_xmp"]["path"] == repository_relative(xmp_path), f"{state_id} XMP path differs")
        require(case["irradiance_xmp"]["sha256"] == sha256(xmp_path), f"{state_id} XMP hash differs")
        xmp_paths.append(xmp_path)
        new_seeds.append(metrics["main_seed_hex"])
        parsed_reports[state_id] = metrics

    require(len(new_seeds) == len(set(new_seeds)) == 5, "new solver seeds are not unique")
    require(set(new_seeds).isdisjoint(v8_seeds), "new solver seeds overlap v8 reference seeds")
    expected_seed_audit = {
        "new_seed_by_detector_state": dict(zip(DETECTOR_IDS, new_seeds, strict=True)),
        "v8_reference_seed_by_detector_state": dict(zip(DETECTOR_IDS, v8_seeds, strict=True)),
        "new_seeds_unique": True,
        "new_seeds_disjoint_from_v8": True,
    }
    require(audit["solver_seed_validation"] == expected_seed_audit, "audit seed validation differs")
    return xmp_paths, new_seeds, parsed_reports


def load_extractor_arrays(path: Path) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as payload:
        require(payload.files == list(EXTRACTOR_FIELDS), "extractor NPZ field order differs")
        arrays = {name: payload[name].copy() for name in payload.files}
    expected_shapes = {
        "detector_state_ids": (5,),
        "source_feature_names": (2,),
        "native_layer_names": (5, 2),
        "maps_w_m2": (5, 2, 512, 612),
        "bounds_mm": (5, 2, 4),
        "pixel_size_mm": (5, 2, 2),
        "integrated_flux_w": (5, 2),
        "native_radiometric_flux_w": (5, 2),
        "separation_modes": (5,),
        "source_paths": (5,),
    }
    for name, shape in expected_shapes.items():
        require(arrays[name].shape == shape, f"extractor {name} shape differs")
        require(not arrays[name].dtype.hasobject, f"extractor {name} uses object dtype")
    for name in (
        "detector_state_ids",
        "source_feature_names",
        "native_layer_names",
        "separation_modes",
        "source_paths",
    ):
        require(arrays[name].dtype.kind == "U", f"extractor {name} is not fixed-width Unicode")
    require(arrays["maps_w_m2"].dtype == np.float32, "extractor map dtype differs")
    for name in (
        "bounds_mm",
        "pixel_size_mm",
        "integrated_flux_w",
        "native_radiometric_flux_w",
    ):
        require(arrays[name].dtype == np.float64, f"extractor {name} dtype differs")
    return arrays


def validate_extractor(
    config: dict[str, Any],
    audit: dict[str, Any],
    artifacts: dict[str, tuple[dict[str, Any], Path]],
    xmp_paths: list[Path],
    viewer_python: Path,
    viewer_directory: Path,
    expected_is_radiometric: bool,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    npz_path = artifacts["source_layer_stack_extractor_npz"][1]
    summary_path = artifacts["source_layer_stack_extractor_summary"][1]
    arrays = load_extractor_arrays(npz_path)
    summary = load_json(summary_path)
    finite_tree(summary, "extractor summary")
    require(
        set(summary)
        == {
            "schema_version",
            "status",
            "quantity",
            "units",
            "array_layout",
            "native_xmp_to_camera_raster_transform",
            "detector_state_ids_canonical_order",
            "source_feature_names_canonical_order",
            "expected_native_layer_name_set",
            "integration_tolerance",
            "hash_convention",
            "software",
            "files",
            "input_sha256_by_detector_state",
            "observed_native_layer_order_by_detector_state",
            "observed_is_radiometric_by_detector_state",
            "npz",
            "output_sha256",
        },
        "extractor summary field set differs",
    )
    require(summary["schema_version"] == 1 and summary["status"] == "passed", "extractor summary did not pass")
    require(summary["quantity"] == "camera sensor-plane irradiance", "extractor quantity differs")
    require(summary["units"] == "W/m^2", "extractor units differ")
    require(
        summary["array_layout"]
        == "maps_w_m2[detector_state, source_feature, pixel_y, pixel_x]",
        "extractor array layout differs",
    )
    require(
        summary["native_xmp_to_camera_raster_transform"] == "horizontal_flip",
        "extractor horizontal-flip contract differs",
    )
    require(
        summary["detector_state_ids_canonical_order"] == list(DETECTOR_IDS)
        and summary["source_feature_names_canonical_order"] == list(SOURCE_FEATURE_NAMES)
        and summary["expected_native_layer_name_set"] == list(SOURCE_FEATURE_NAMES),
        "extractor canonical name declarations differ",
    )
    require(
        summary["integration_tolerance"]
        == {
            "relative": config["acceptance"]["map_native_flux_relative_tolerance"],
            "absolute_w": config["acceptance"]["map_native_flux_absolute_tolerance_w"],
        },
        "extractor integration tolerance differs",
    )
    require(
        summary["hash_convention"]
        == {
            "algorithm": "sha256",
            "recognized_text_suffixes": sorted(TEXT_HASH_SUFFIXES),
            "text_newline_normalization": "CRLF and CR converted to LF",
            "other_files": "raw bytes",
        },
        "extractor hash convention differs",
    )
    software = summary["software"]
    require(
        set(software)
        == {
            "python",
            "python_executable",
            "python_implementation",
            "architecture_bits",
            "viewer_directory",
        },
        "extractor software schema differs",
    )
    require(
        software["python_implementation"] == "CPython"
        and re.fullmatch(r"3\.10(?:\.\d+)?", software["python"]) is not None
        and software["architecture_bits"] == 64
        and Path(software["python_executable"]).resolve() == viewer_python
        and Path(software["viewer_directory"]).resolve() == viewer_directory,
        "extractor runtime binding differs",
    )

    detector_ids = arrays["detector_state_ids"].astype(str).tolist()
    source_names = arrays["source_feature_names"].astype(str).tolist()
    native_names = arrays["native_layer_names"].astype(str)
    separation_modes = arrays["separation_modes"].astype(str).tolist()
    source_paths = arrays["source_paths"].astype(str).tolist()
    expected_source_paths = [str(path.resolve()) for path in xmp_paths]
    require(detector_ids == list(DETECTOR_IDS), "extractor detector IDs differ")
    require(source_names == list(SOURCE_FEATURE_NAMES), "extractor source names differ")
    require(
        np.array_equal(native_names, np.tile(np.asarray(SOURCE_FEATURE_NAMES), (5, 1))),
        "extractor native exact-name order differs",
    )
    require(separation_modes == ["Source"] * 5, "extractor separation modes differ")
    require(
        [str(Path(path).resolve()) for path in source_paths] == expected_source_paths,
        "extractor source-path order differs",
    )

    maps = arrays["maps_w_m2"]
    bounds = arrays["bounds_mm"]
    pixel_size = arrays["pixel_size_mm"]
    integrated = arrays["integrated_flux_w"]
    native = arrays["native_radiometric_flux_w"]
    require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "extractor maps are non-physical")
    require(np.all(np.isfinite(bounds)), "extractor bounds are non-finite")
    require(
        np.all(np.isfinite(pixel_size)) and np.all(pixel_size > 0.0),
        "extractor pixel sizes are invalid",
    )
    require(np.all(np.isfinite(integrated)) and np.all(integrated > 0.0), "a source layer is not positive")
    require(np.all(np.isfinite(native)) and np.all(native > 0.0), "a native source layer is not positive")
    require(np.all(bounds == bounds[0, 0]), "extractor bounds differ by state or source")
    require(np.all(pixel_size == pixel_size[0, 0]), "extractor pixel size differs by state or source")
    require(
        bounds[0, 0, 1] > bounds[0, 0, 0] and bounds[0, 0, 3] > bounds[0, 0, 2],
        "extractor bounds are invalid",
    )
    derived_pixel_size = np.asarray(
        [
            (bounds[0, 0, 1] - bounds[0, 0, 0]) / 612,
            (bounds[0, 0, 3] - bounds[0, 0, 2]) / 512,
        ],
        dtype=np.float64,
    )
    require_allclose(pixel_size[0, 0], derived_pixel_size, "extractor pixel size from bounds")
    pixel_areas = np.prod(pixel_size, axis=-1, dtype=np.float64) * 1e-6
    reintegrated = maps.sum(axis=(2, 3), dtype=np.float64) * pixel_areas
    rtol = config["acceptance"]["map_native_flux_relative_tolerance"]
    atol = config["acceptance"]["map_native_flux_absolute_tolerance_w"]
    require(
        np.allclose(reintegrated, integrated, rtol=rtol, atol=atol),
        "extractor map reintegration differs",
    )
    require(np.allclose(integrated, native, rtol=rtol, atol=atol), "extractor native flux differs")
    require(
        np.all(np.count_nonzero(maps > 0.0, axis=(2, 3)) > 0),
        "a source-layer map has no positive pixels",
    )

    summary_files = summary["files"]
    require(len(summary_files) == 5, "extractor summary file count differs")
    observed_semantics: dict[str, Any] = {}
    for state_index, (state_id, path, record) in enumerate(
        zip(DETECTOR_IDS, xmp_paths, summary_files, strict=True)
    ):
        require(
            set(record)
            == {
                "state_index",
                "detector_state_id",
                "path",
                "file_size",
                "sha256",
                "pixel_dimensions_x_y",
                "bounds_mm",
                "pixel_size_mm",
                "pixel_area_m2",
                "measure_type",
                "sensor_type",
                "is_radiometric",
                "is_irradiance",
                "native_flux_accessor",
                "separation_mode_code",
                "separation_mode",
                "layer_count",
                "observed_layer_names_in_native_order",
                "canonical_layers",
            },
            f"{state_id} extractor summary record schema differs",
        )
        require(record["state_index"] == state_index, f"{state_id} summary index differs")
        require(record["detector_state_id"] == state_id, f"{state_id} summary ID differs")
        require(Path(record["path"]).resolve() == path.resolve(), f"{state_id} summary path differs")
        require(record["file_size"] == path.stat().st_size, f"{state_id} summary size differs")
        require(record["sha256"] == sha256(path), f"{state_id} summary hash differs")
        require(record["pixel_dimensions_x_y"] == [612, 512], f"{state_id} summary dimensions differ")
        require_allclose(record["bounds_mm"], bounds[state_index, 0], f"{state_id} summary bounds")
        require_allclose(record["pixel_size_mm"], pixel_size[state_index, 0], f"{state_id} summary pixel size")
        close_float(record["pixel_area_m2"], pixel_areas[state_index, 0], f"{state_id} pixel area")
        require(record["is_irradiance"] is True, f"{state_id} XMP is not irradiance")
        require(
            record["is_radiometric"] is expected_is_radiometric,
            f"{state_id} empirical radiometric flag differs from probe evidence",
        )
        require(
            record["is_irradiance"]
            is config["acceptance"]["expected_xmp_is_irradiance"]
            and record["is_radiometric"]
            is config["acceptance"]["expected_xmp_is_radiometric_flag"]
            and record["measure_type"]
            == config["acceptance"]["expected_xmp_measure_type"]
            and record["sensor_type"]
            == config["acceptance"]["expected_xmp_sensor_type"],
            f"{state_id} XMP type metadata differs",
        )
        require(record["native_flux_accessor"] == "GetRadiometricFlux", f"{state_id} flux accessor differs")
        require(
            record["separation_mode_code"] == 1
            and record["separation_mode"] == "Source"
            and record["layer_count"] == 2,
            f"{state_id} source separation metadata differs",
        )
        observed_order = record["observed_layer_names_in_native_order"]
        require(
            len(observed_order) == len(set(observed_order)) == 2
            and set(observed_order) == set(SOURCE_FEATURE_NAMES),
            f"{state_id} native source-layer names differ",
        )
        layers = record["canonical_layers"]
        require(len(layers) == 2, f"{state_id} canonical layer count differs")
        for source_index, layer in enumerate(layers):
            source_name = SOURCE_FEATURE_NAMES[source_index]
            require(
                set(layer)
                == {
                    "source_index",
                    "source_feature_name",
                    "native_layer_name",
                    "native_layer_index",
                    "minimum_w_m2",
                    "maximum_w_m2",
                    "nonzero_pixel_count",
                    "integrated_flux_w",
                    "native_radiometric_flux_w",
                    "integration_native_difference_w",
                },
                f"{state_id}/{source_name} summary layer schema differs",
            )
            image = maps[state_index, source_index]
            require(layer["source_index"] == source_index, f"{state_id}/{source_name} source index differs")
            require(
                layer["source_feature_name"] == source_name
                and layer["native_layer_name"] == source_name,
                f"{state_id}/{source_name} exact-name mapping differs",
            )
            require(
                layer["native_layer_index"] == observed_order.index(source_name),
                f"{state_id}/{source_name} native name index differs",
            )
            close_float(layer["minimum_w_m2"], float(image.min()), f"{state_id}/{source_name} minimum")
            close_float(layer["maximum_w_m2"], float(image.max()), f"{state_id}/{source_name} maximum")
            require(
                layer["nonzero_pixel_count"] == int(np.count_nonzero(image > 0.0)),
                f"{state_id}/{source_name} support differs",
            )
            close_float(
                layer["integrated_flux_w"], integrated[state_index, source_index],
                f"{state_id}/{source_name} integrated flux",
            )
            close_float(
                layer["native_radiometric_flux_w"], native[state_index, source_index],
                f"{state_id}/{source_name} native flux",
            )
            close_float(
                layer["integration_native_difference_w"],
                integrated[state_index, source_index] - native[state_index, source_index],
                f"{state_id}/{source_name} integration difference",
            )
        observed_semantics[state_id] = {
            "separation_mode": "Source",
            "layer_count": 2,
            "raw_names_in_native_order": observed_order,
        }

    expected_input_hashes = dict(
        zip(DETECTOR_IDS, [sha256(path) for path in xmp_paths], strict=True)
    )
    require(
        summary["input_sha256_by_detector_state"] == expected_input_hashes,
        "extractor summary input hashes differ",
    )
    require(
        summary["observed_native_layer_order_by_detector_state"]
        == {
            state_id: record["observed_layer_names_in_native_order"]
            for state_id, record in zip(DETECTOR_IDS, summary_files, strict=True)
        },
        "extractor observed native-layer order summary differs",
    )
    require(
        summary["observed_is_radiometric_by_detector_state"]
        == {state_id: expected_is_radiometric for state_id in DETECTOR_IDS},
        "extractor radiometric-flag summary differs",
    )
    axes = {
        "detector_state_ids": ["detector_state"],
        "source_feature_names": ["source_feature"],
        "native_layer_names": ["detector_state", "source_feature"],
        "maps_w_m2": ["detector_state", "source_feature", "pixel_y", "pixel_x"],
        "bounds_mm": ["detector_state", "source_feature", "x_min_x_max_y_min_y_max"],
        "pixel_size_mm": ["detector_state", "source_feature", "x_y"],
        "integrated_flux_w": ["detector_state", "source_feature"],
        "native_radiometric_flux_w": ["detector_state", "source_feature"],
        "separation_modes": ["detector_state"],
        "source_paths": ["detector_state"],
    }
    expected_npz_summary = {
        "path": str(npz_path.resolve()),
        "file_size": npz_path.stat().st_size,
        "sha256": sha256(npz_path),
        "field_names": list(EXTRACTOR_FIELDS),
        "allow_pickle_required": False,
        "schema": {
            name: {
                "dtype": str(arrays[name].dtype),
                "shape": list(arrays[name].shape),
                "axes": axes[name],
            }
            for name in EXTRACTOR_FIELDS
        },
    }
    require(summary["npz"] == expected_npz_summary, "extractor NPZ summary differs")
    require(summary["output_sha256"] == {"npz": sha256(npz_path)}, "extractor output hash differs")
    require(audit["observed_layer_semantics"] == observed_semantics, "audit layer semantics differ")
    extraction = audit["source_layer_stack_extraction"]
    require(
        extraction["return_code"] == 0
        and extraction["implementation"] == repository_relative(EXTRACTOR)
        and Path(extraction["viewer_python"]).resolve() == viewer_python
        and extraction["stderr"] == "",
        "audit extractor invocation differs",
    )
    return arrays, {
        "field_names": list(EXTRACTOR_FIELDS),
        "maps_shape_state_source_y_x": list(maps.shape),
        "maps_dtype": str(maps.dtype),
        "native_layer_order_by_detector_state": summary[
            "observed_native_layer_order_by_detector_state"
        ],
        "native_xmp_to_camera_raster_transform": "horizontal_flip",
        "maximum_map_native_relative_difference": float(
            np.max(np.abs(integrated - native) / native)
        ),
    }


def load_reference(
    path: Path,
    glass_audit: dict[str, Any],
    source_arrays: dict[str, np.ndarray],
    rtol: float,
    atol: float,
) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as payload:
        require(set(payload.files) == REFERENCE_FIELDS, "v8 aggregate NPZ field set differs")
        arrays = {name: payload[name].copy() for name in payload.files}
    expected_shapes = {
        "maps": (5, 512, 612),
        "source_paths": (5,),
        "layer_names": (5,),
        "bounds_mm": (5, 4),
        "pixel_size_mm": (5, 2),
        "integrated_flux_w": (5,),
        "native_radiometric_flux_w": (5,),
    }
    for name, shape in expected_shapes.items():
        require(arrays[name].shape == shape, f"v8 reference {name} shape differs")
        require(not arrays[name].dtype.hasobject, f"v8 reference {name} uses object dtype")
    require(arrays["maps"].dtype == np.float32, "v8 reference map dtype differs")
    for name in ("bounds_mm", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(arrays[name].dtype == np.float64, f"v8 reference {name} dtype differs")
    for name in ("source_paths", "layer_names"):
        require(arrays[name].dtype.kind == "U", f"v8 reference {name} is not fixed Unicode")
    maps = arrays["maps"]
    bounds = arrays["bounds_mm"]
    pixel_size = arrays["pixel_size_mm"]
    integrated = arrays["integrated_flux_w"]
    native = arrays["native_radiometric_flux_w"]
    require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "v8 reference maps are non-physical")
    require(np.all(np.isfinite(integrated)) and np.all(integrated > 0.0), "v8 reference flux is invalid")
    require(np.all(np.isfinite(native)) and np.all(native > 0.0), "v8 reference native flux is invalid")
    require(np.all(bounds == bounds[0]), "v8 reference bounds differ by state")
    require(np.all(pixel_size == pixel_size[0]) and np.all(pixel_size > 0.0), "v8 pixel sizes differ")
    require(
        np.array_equal(bounds, source_arrays["bounds_mm"][:, 0]),
        "v8 and source-layer bounds differ",
    )
    require(
        np.array_equal(pixel_size, source_arrays["pixel_size_mm"][:, 0]),
        "v8 and source-layer pixel sizes differ",
    )
    pixel_areas = np.prod(pixel_size, axis=1, dtype=np.float64) * 1e-6
    reintegrated = maps.sum(axis=(1, 2), dtype=np.float64) * pixel_areas
    require(np.allclose(reintegrated, integrated, rtol=rtol, atol=atol), "v8 map reintegration differs")
    require(np.allclose(integrated, native, rtol=rtol, atol=atol), "v8 native integration differs")
    expected_paths = [
        str(repository_path(case["irradiance_xmp"]["path"], "v8 case XMP"))
        for case in glass_audit["case_results"]
    ]
    require(
        [str(Path(value).resolve()) for value in arrays["source_paths"].astype(str).tolist()]
        == expected_paths,
        "v8 reference source-path order differs",
    )
    require(arrays["layer_names"].astype(str).tolist() == ["All Sources"] * 5, "v8 layer names differ")
    require_allclose(
        glass_audit["quantitative_validation"]["raw_integrated_flux_w"],
        integrated,
        "v8 audited raw flux",
    )
    return arrays


def stokes_metrics(
    maps: np.ndarray,
    flux: np.ndarray,
    pixel_area_m2: float,
    physicality_tolerance: float,
) -> dict[str, Any]:
    state_index = {state_id: index for index, state_id in enumerate(DETECTOR_IDS)}
    canonical_stack = np.stack([maps[state_index[state_id]] for state_id in CANONICAL_STATE_IDS]).astype(
        np.float32, copy=False
    )
    canonical_flux = np.asarray(
        [flux[state_index[state_id]] for state_id in CANONICAL_STATE_IDS], dtype=np.float64
    )
    i0, i45, i90, i135 = canonical_stack
    stokes_s0 = (0.5 * ((i0 + i90) + (i45 + i135))).astype(np.float32)
    stokes_s1 = (i0 - i90).astype(np.float32)
    stokes_s2 = (i45 - i135).astype(np.float32)
    integrated_stokes = np.asarray(
        [
            stokes_s0.sum(dtype=np.float64) * pixel_area_m2,
            stokes_s1.sum(dtype=np.float64) * pixel_area_m2,
            stokes_s2.sum(dtype=np.float64) * pixel_area_m2,
        ],
        dtype=np.float64,
    )
    require(np.all(np.isfinite(integrated_stokes)) and integrated_stokes[0] > 0.0, "integrated Stokes is invalid")
    integrated_dolp = float(math.hypot(integrated_stokes[1], integrated_stokes[2]) / integrated_stokes[0])
    positive_s0 = stokes_s0 > 0.0
    positive_count = int(np.count_nonzero(positive_s0))
    require(positive_count > 0, "Stokes S0 has no positive support")
    violation_mask = positive_s0 & (
        np.hypot(stokes_s1, stokes_s2)
        > stokes_s0 * (1.0 + physicality_tolerance)
    )
    violation_count = int(np.count_nonzero(violation_mask))
    return {
        "canonical_stack": canonical_stack,
        "canonical_flux": canonical_flux,
        "stokes_s0": stokes_s0,
        "stokes_s1": stokes_s1,
        "stokes_s2": stokes_s2,
        "integrated_stokes": integrated_stokes,
        "integrated_dolp": integrated_dolp,
        "positive_s0_count": positive_count,
        "violation_mask": violation_mask,
        "violation_count": violation_count,
        "violation_fraction": violation_count / positive_count,
    }


def validate_reference_stokes(reference: dict[str, np.ndarray], glass_audit: dict[str, Any]) -> dict[str, Any]:
    pixel_area = float(np.prod(reference["pixel_size_mm"][0], dtype=np.float64) * 1e-6)
    metrics = stokes_metrics(
        reference["maps"],
        reference["integrated_flux_w"],
        pixel_area,
        0.1,
    )
    quantitative = glass_audit["quantitative_validation"]
    require(quantitative["canonical_angle_order_deg"] == list(CANONICAL_ANGLES), "v8 canonical angles differ")
    require(
        quantitative["detector_state_for_canonical_angle"] == list(CANONICAL_STATE_IDS),
        "v8 canonical detector mapping differs",
    )
    require_allclose(quantitative["canonical_integrated_flux_w"], metrics["canonical_flux"], "v8 canonical flux")
    require_allclose(
        [quantitative["integrated_stokes_w"][name] for name in ("S0", "S1", "S2")],
        metrics["integrated_stokes"],
        "v8 integrated Stokes",
    )
    close_float(quantitative["integrated_linear_dop"], metrics["integrated_dolp"], "v8 integrated DoLP")
    require(quantitative["positive_s0_pixel_count"] == metrics["positive_s0_count"], "v8 S0 support differs")
    require(
        quantitative["linear_physicality_violation_pixel_count"] == metrics["violation_count"],
        "v8 physicality violation count differs",
    )
    close_float(
        quantitative["linear_physicality_violation_fraction"],
        metrics["violation_fraction"],
        "v8 physicality violation fraction",
    )
    return metrics


def build_acceptance_gates(
    config: dict[str, Any],
    source_flux: np.ndarray,
    source_native: np.ndarray,
    reintegrated: np.ndarray,
    new_seeds: list[str],
    v8_seeds: list[str],
    relative_difference: np.ndarray,
    dolp_difference: float,
    physicality_difference: float,
) -> list[dict[str, Any]]:
    acceptance = config["acceptance"]
    state_index = {state_id: index for index, state_id in enumerate(DETECTOR_IDS)}
    strong_indices = [state_index[state_id] for state_id in acceptance["strong_state_ids"]]
    weak_index = state_index[acceptance["weak_state_id"]]
    rtol = acceptance["map_native_flux_relative_tolerance"]
    atol = acceptance["map_native_flux_absolute_tolerance_w"]
    gates = [
        {
            "gate": "all_ten_source_layers_positive",
            "observed": bool(np.all(source_flux > 0.0) and np.all(source_native > 0.0)),
            "comparator": "eq",
            "threshold": True,
        },
        {
            "gate": "map_to_native_flux_integration",
            "observed_maximum_relative_difference": float(
                np.max(np.abs(source_flux - source_native) / source_native)
            ),
            "observed_maximum_absolute_difference_w": float(
                np.max(np.abs(source_flux - source_native))
            ),
            "relative_tolerance": rtol,
            "absolute_tolerance_w": atol,
        },
        {
            "gate": "five_new_seeds_unique",
            "observed": len(set(new_seeds)) == 5,
            "comparator": "eq",
            "threshold": True,
        },
        {
            "gate": "five_new_seeds_disjoint_from_v8",
            "observed": set(new_seeds).isdisjoint(v8_seeds),
            "comparator": "eq",
            "threshold": True,
        },
        {
            "gate": "strong_state_integrated_flux_relative_difference",
            "state_ids": acceptance["strong_state_ids"],
            "observed_maximum": float(relative_difference[strong_indices].max()),
            "comparator": "lte",
            "threshold": acceptance["maximum_strong_integrated_flux_relative_difference"],
        },
        {
            "gate": "weak_state_integrated_flux_relative_difference",
            "state_id": acceptance["weak_state_id"],
            "observed": float(relative_difference[weak_index]),
            "comparator": "lte",
            "threshold": acceptance["maximum_weak_integrated_flux_relative_difference"],
        },
        {
            "gate": "integrated_dolp_absolute_difference",
            "observed": dolp_difference,
            "comparator": "lte",
            "threshold": acceptance["maximum_integrated_dolp_absolute_difference"],
        },
        {
            "gate": "physicality_violation_fraction_absolute_difference",
            "observed": physicality_difference,
            "comparator": "lte",
            "threshold": acceptance[
                "maximum_physicality_violation_fraction_absolute_difference"
            ],
        },
    ]
    for gate in gates:
        if gate["gate"] == "map_to_native_flux_integration":
            passed = np.allclose(reintegrated, source_native, rtol=rtol, atol=atol)
        elif gate["comparator"] == "eq":
            passed = gate["observed"] == gate["threshold"]
        else:
            observed = gate.get("observed", gate.get("observed_maximum"))
            passed = observed <= gate["threshold"]
        gate["status"] = "passed" if passed else "failed"
    return gates


def validate_final_npz(path: Path, expected: dict[str, np.ndarray]) -> None:
    with np.load(path, allow_pickle=False) as payload:
        require(set(payload.files) == FINAL_FIELDS, "final comparison NPZ field set differs")
        require(len(payload.files) == len(FINAL_FIELDS) == 54, "final comparison field count differs")
        observed = {name: payload[name].copy() for name in payload.files}
    allclose_fields = {
        name
        for name, value in expected.items()
        if value.dtype.kind == "f" and value.dtype == np.float64
    }
    for name in FINAL_FIELDS:
        require(not observed[name].dtype.hasobject, f"final {name} uses object dtype")
        require(observed[name].dtype == expected[name].dtype, f"final {name} dtype differs")
        require(observed[name].shape == expected[name].shape, f"final {name} shape differs")
        if observed[name].dtype.kind == "f":
            require(np.all(np.isfinite(observed[name])), f"final {name} contains non-finite values")
        if name in allclose_fields:
            require_allclose(observed[name], expected[name], f"final {name}")
        else:
            require(np.array_equal(observed[name], expected[name]), f"final {name} values differ")


def validate_quantitative(
    config: dict[str, Any],
    audit: dict[str, Any],
    artifacts: dict[str, tuple[dict[str, Any], Path]],
    source_arrays: dict[str, np.ndarray],
    reference: dict[str, np.ndarray],
    reference_stokes: dict[str, Any],
    camera: dict[str, Any],
    glass_audit: dict[str, Any],
    new_seeds: list[str],
    v8_seeds: list[str],
) -> dict[str, Any]:
    maps = source_arrays["maps_w_m2"]
    source_flux = source_arrays["integrated_flux_w"]
    source_native = source_arrays["native_radiometric_flux_w"]
    pixel_size = source_arrays["pixel_size_mm"]
    bounds = source_arrays["bounds_mm"]
    pixel_area = float(np.prod(pixel_size[0, 0], dtype=np.float64) * 1e-6)
    source_sum_maps = maps.sum(axis=1, dtype=np.float64).astype(np.float32)
    source_sum_flux = source_flux.sum(axis=1, dtype=np.float64)
    source_sum_native = source_native.sum(axis=1, dtype=np.float64)
    source_sum_reintegrated = source_sum_maps.sum(axis=(1, 2), dtype=np.float64) * pixel_area
    rtol = config["acceptance"]["map_native_flux_relative_tolerance"]
    atol = config["acceptance"]["map_native_flux_absolute_tolerance_w"]
    require(
        np.allclose(source_sum_reintegrated, source_sum_flux, rtol=rtol, atol=atol)
        and np.allclose(source_sum_flux, source_sum_native, rtol=rtol, atol=atol),
        "source-summed map/native integration differs",
    )

    reference_maps = reference["maps"]
    reference_flux = reference["integrated_flux_w"]
    reference_native = reference["native_radiometric_flux_w"]
    difference_maps = (source_sum_maps - reference_maps).astype(np.float32)
    difference_flux = source_sum_flux - reference_flux
    relative_difference = np.abs(difference_flux) / np.maximum(
        np.abs(reference_flux), np.finfo(np.float64).tiny
    )
    symmetric_l1: list[float] = []
    union_correlation: list[float] = []
    union_correlation_defined: list[bool] = []
    union_counts: list[int] = []
    for image, reference_image in zip(
        source_sum_maps.astype(np.float64), reference_maps.astype(np.float64), strict=True
    ):
        denominator = 0.5 * float(
            np.abs(image).sum(dtype=np.float64)
            + np.abs(reference_image).sum(dtype=np.float64)
        )
        require(denominator > 0.0, "map L1 diagnostic denominator is zero")
        symmetric_l1.append(
            float(np.abs(image - reference_image).sum(dtype=np.float64) / denominator)
        )
        union = (image > 0.0) | (reference_image > 0.0)
        union_count = int(np.count_nonzero(union))
        correlation = 0.0
        correlation_defined = False
        if union_count >= 2:
            image_union = image[union]
            reference_union = reference_image[union]
            if float(np.ptp(image_union)) > 0.0 and float(np.ptp(reference_union)) > 0.0:
                candidate = float(np.corrcoef(image_union, reference_union)[0, 1])
                if math.isfinite(candidate):
                    correlation = candidate
                    correlation_defined = True
        union_correlation.append(correlation)
        union_correlation_defined.append(correlation_defined)
        union_counts.append(union_count)
    symmetric_l1_array = np.asarray(symmetric_l1, dtype=np.float64)
    union_correlation_array = np.asarray(union_correlation, dtype=np.float64)
    union_correlation_defined_array = np.asarray(
        union_correlation_defined, dtype=np.bool_
    )

    new_stokes = stokes_metrics(
        source_sum_maps,
        source_sum_flux,
        pixel_area,
        config["acceptance"]["pixel_linear_physicality_relative_tolerance"],
    )
    dolp_difference = abs(new_stokes["integrated_dolp"] - reference_stokes["integrated_dolp"])
    physicality_difference = abs(
        new_stokes["violation_fraction"] - reference_stokes["violation_fraction"]
    )
    gates = build_acceptance_gates(
        config,
        source_flux,
        source_native,
        maps.sum(axis=(2, 3), dtype=np.float64)
        * np.prod(pixel_size, axis=-1, dtype=np.float64)
        * 1e-6,
        new_seeds,
        v8_seeds,
        relative_difference,
        dolp_difference,
        physicality_difference,
    )
    require(all(gate["status"] == "passed" for gate in gates), "a preregistered gate failed")

    require(
        np.max(relative_difference[[0, 1, 2, 4]]) <= 0.05,
        "5 percent strong-state integrated-flux gate failed",
    )
    require(relative_difference[3] <= 0.20, "20 percent DA090 integrated-flux gate failed")
    require(dolp_difference <= 0.03, "0.03 integrated-DoLP gate failed")
    require(physicality_difference <= 0.10, "0.10 physicality-fraction gate failed")

    analytic_bounds = np.asarray(audit["analytic_target_bounds_px"], dtype=np.float64)
    require(analytic_bounds.shape == (4,) and np.all(np.isfinite(analytic_bounds)), "analytic bounds differ")
    require_allclose(
        analytic_bounds,
        glass_audit["analytic_target_bounds_px"],
        "analytic target bounds against v8",
    )
    final_path = artifacts["source_layer_anchor_comparison_npz"][1]
    expected_final = {
        "detector_state_ids": np.asarray(DETECTOR_IDS),
        "source_feature_names": np.asarray(SOURCE_FEATURE_NAMES),
        "source_polarizer_angles_deg": np.asarray([135, 45], dtype=np.int16),
        "source_maps_w_m2": maps,
        "source_sum_maps_w_m2": source_sum_maps,
        "reference_aggregate_maps_w_m2": reference_maps,
        "difference_maps_w_m2": difference_maps,
        "source_integrated_flux_w": source_flux,
        "source_native_flux_w": source_native,
        "source_sum_integrated_flux_w": source_sum_flux,
        "source_sum_native_flux_w": source_sum_native,
        "reference_integrated_flux_w": reference_flux,
        "reference_native_flux_w": reference_native,
        "difference_integrated_flux_w": difference_flux,
        "integrated_flux_relative_difference": relative_difference,
        "map_symmetric_normalized_l1_difference": symmetric_l1_array,
        "map_union_pearson_correlation": union_correlation_array,
        "map_union_pearson_correlation_defined": union_correlation_defined_array,
        "canonical_analyzer_angles_deg": np.asarray(CANONICAL_ANGLES, dtype=np.int16),
        "detector_state_for_canonical_angle": np.asarray(CANONICAL_STATE_IDS),
        "canonical_source_sum_maps_w_m2": new_stokes["canonical_stack"],
        "canonical_source_sum_integrated_flux_w": new_stokes["canonical_flux"],
        "stokes_s0_w_m2": new_stokes["stokes_s0"],
        "stokes_s1_w_m2": new_stokes["stokes_s1"],
        "stokes_s2_w_m2": new_stokes["stokes_s2"],
        "integrated_stokes_w": new_stokes["integrated_stokes"],
        "integrated_linear_dolp": np.asarray(new_stokes["integrated_dolp"], dtype=np.float64),
        "linear_physicality_violation_mask": new_stokes["violation_mask"],
        "positive_s0_pixel_count": np.asarray(new_stokes["positive_s0_count"], dtype=np.int64),
        "linear_physicality_violation_pixel_count": np.asarray(
            new_stokes["violation_count"], dtype=np.int64
        ),
        "linear_physicality_violation_fraction": np.asarray(
            new_stokes["violation_fraction"], dtype=np.float64
        ),
        "reference_integrated_linear_dolp": np.asarray(
            reference_stokes["integrated_dolp"], dtype=np.float64
        ),
        "integrated_dolp_absolute_difference": np.asarray(dolp_difference, dtype=np.float64),
        "reference_linear_physicality_violation_fraction": np.asarray(
            reference_stokes["violation_fraction"], dtype=np.float64
        ),
        "physicality_violation_fraction_absolute_difference": np.asarray(
            physicality_difference, dtype=np.float64
        ),
        "units": np.asarray("W/m^2"),
        "integrated_flux_units": np.asarray("W"),
        "pixel_size_mm": pixel_size[0, 0],
        "sensor_bounds_mm": bounds[0, 0],
        "native_xmp_to_camera_raster_transform": np.asarray("horizontal_flip"),
        "intrinsics_render_px": np.asarray(camera["intrinsics_render_px"], dtype=np.float64),
        "camera_origin_world_mm": np.asarray(camera["origin_world_mm"], dtype=np.float64),
        "camera_axes_world": np.asarray(
            [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
            dtype=np.float64,
        ),
        "camera_active_raster_mm": np.asarray(camera["active_raster_mm"], dtype=np.float64),
        "camera_render_resolution_px": np.asarray(camera["render_resolution_px"], dtype=np.int32),
        "camera_native_resolution_px": np.asarray(camera["native_resolution_px"], dtype=np.int32),
        "camera_field_matched_focal_length_mm": np.asarray(
            camera["field_matched_focal_length_mm"], dtype=np.float64
        ),
        "camera_id": np.asarray(camera["camera_id"]),
        "camera_model": np.asarray(camera["camera_model"]),
        "analytic_target_bounds_px": analytic_bounds,
        "target_geometry_id": np.asarray(config["scene"]["target_geometry_id"]),
        "material_id": np.asarray(config["scene"]["material_id"]),
        "turntable_station_id": np.asarray(config["scene"]["turntable_station_id"]),
        "camera_frame_dofp_tile_deg": np.asarray(config["camera_frame_dofp_tile_deg"], dtype=np.int16),
    }
    require(set(expected_final) == FINAL_FIELDS, "internal final-field contract differs")
    validate_final_npz(final_path, expected_final)

    canonical_source_indices = np.tile(np.arange(2, dtype=np.int32), (5, 1))
    expected_quantitative = {
        "units": "W/m^2",
        "integrated_flux_units": "W",
        "raw_detector_state_order": list(DETECTOR_IDS),
        "canonical_source_order": list(SOURCE_FEATURE_NAMES),
        "canonical_source_indices": canonical_source_indices.tolist(),
        "source_integrated_flux_w": source_flux.tolist(),
        "source_native_flux_w": source_native.tolist(),
        "source_sum_integrated_flux_w": source_sum_flux.tolist(),
        "source_sum_native_flux_w": source_sum_native.tolist(),
        "reference_integrated_flux_w": reference_flux.tolist(),
        "integrated_flux_difference_w": difference_flux.tolist(),
        "integrated_flux_relative_difference": relative_difference.tolist(),
        "map_symmetric_normalized_l1_difference_diagnostic": symmetric_l1_array.tolist(),
        "map_union_pearson_correlation_diagnostic": union_correlation_array.tolist(),
        "map_union_pearson_correlation_defined": (
            union_correlation_defined_array.tolist()
        ),
        "map_union_pixel_count": union_counts,
        "map_diagnostics_are_acceptance_gates": False,
        "canonical_angle_order_deg": list(CANONICAL_ANGLES),
        "detector_state_for_canonical_angle": list(CANONICAL_STATE_IDS),
        "canonical_source_sum_integrated_flux_w": new_stokes["canonical_flux"].tolist(),
        "integrated_stokes_w": {
            "S0": float(new_stokes["integrated_stokes"][0]),
            "S1": float(new_stokes["integrated_stokes"][1]),
            "S2": float(new_stokes["integrated_stokes"][2]),
        },
        "integrated_linear_dolp": new_stokes["integrated_dolp"],
        "reference_integrated_linear_dolp": reference_stokes["integrated_dolp"],
        "integrated_dolp_absolute_difference": dolp_difference,
        "positive_s0_pixel_count": new_stokes["positive_s0_count"],
        "linear_physicality_violation_pixel_count": new_stokes["violation_count"],
        "linear_physicality_violation_fraction": new_stokes["violation_fraction"],
        "reference_linear_physicality_violation_fraction": reference_stokes[
            "violation_fraction"
        ],
        "physicality_violation_fraction_absolute_difference": physicality_difference,
        "acceptance_gates": gates,
        "final_npz": {
            "path": repository_relative(final_path),
            "field_names": sorted(FINAL_FIELDS),
            "source_maps_shape_state_source_y_x": list(maps.shape),
            "source_sum_maps_shape_state_y_x": list(source_sum_maps.shape),
            "reference_maps_shape_state_y_x": list(reference_maps.shape),
            "stokes_map_shape_y_x": list(new_stokes["stokes_s0"].shape),
        },
    }
    compare_tree(audit["quantitative_validation"], expected_quantitative, "audit quantitative validation")
    return {
        "source_integrated_flux_w": source_flux.tolist(),
        "source_sum_integrated_flux_w": source_sum_flux.tolist(),
        "reference_integrated_flux_w": reference_flux.tolist(),
        "integrated_flux_relative_difference": relative_difference.tolist(),
        "map_symmetric_normalized_l1_difference_diagnostic": symmetric_l1_array.tolist(),
        "map_union_pearson_correlation_diagnostic": union_correlation_array.tolist(),
        "map_union_pearson_correlation_defined": (
            union_correlation_defined_array.tolist()
        ),
        "canonical_mapping": dict(zip(CANONICAL_ANGLES, CANONICAL_STATE_IDS, strict=True)),
        "integrated_stokes_w": new_stokes["integrated_stokes"].tolist(),
        "integrated_linear_dolp": new_stokes["integrated_dolp"],
        "reference_integrated_linear_dolp": reference_stokes["integrated_dolp"],
        "integrated_dolp_absolute_difference": dolp_difference,
        "linear_physicality_violation_fraction": new_stokes["violation_fraction"],
        "reference_linear_physicality_violation_fraction": reference_stokes[
            "violation_fraction"
        ],
        "physicality_violation_fraction_absolute_difference": physicality_difference,
        "acceptance_gates": gates,
    }


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    require(config_path == DEFAULT_CONFIG.resolve(), "validator accepts only the dedicated v1 anchor config")
    require(audit_path == DEFAULT_AUDIT.resolve(), "validator accepts only the dedicated v1 anchor audit")
    require(config_path.is_file(), f"config is missing: {config_path}")
    require(audit_path.is_file(), f"audit is missing: {audit_path}")
    require(RUNNER.is_file(), f"runner is missing: {RUNNER}")
    require(EXTRACTOR.is_file(), f"extractor is missing: {EXTRACTOR}")
    require(sha256(config_path) == EXPECTED_CONFIG_SHA256, "current config hash differs")
    require(sha256(RUNNER) == EXPECTED_RUNNER_SHA256, "current runner hash differs")
    require(sha256(EXTRACTOR) == EXPECTED_EXTRACTOR_SHA256, "current extractor hash differs")

    config = load_json(config_path)
    audit = load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    validate_config_contract(config)
    require(audit.get("schema_version") == 1, "audit schema version differs")
    require(
        audit.get("audit_id") == "polycamera-v7-camera-source-layer-anchor-results-v1",
        "audit ID differs",
    )
    require(audit.get("execution_status") == "passed", "anchor audit did not pass")
    require(audit.get("last_completed_stage") == TERMINAL_STAGE, "anchor audit did not reach its terminal stage")
    require(audit.get("failures") == [], "anchor audit contains failures")
    require(audit.get("config_path") == repository_relative(config_path), "audit config path differs")
    require(audit.get("hash_convention") == HASH_CONVENTION, "audit hash convention differs")
    require(audit["input_sha256"]["config"] == EXPECTED_CONFIG_SHA256, "audit config hash is stale")
    for key in (
        "date",
        "engineering_status",
        "claim_boundary",
        "scene",
        "detector_states",
        "expected_detector_state_to_camera_angle_deg",
        "camera_frame_dofp_tile_deg",
        "layer_mode",
        "solver",
        "acceptance",
        "extractor_contract",
    ):
        require(audit[key] == config[key], f"audit {key} differs from config")

    implementation_paths = {
        name: repository_path(relative, f"implementation {name}")
        for name, relative in config["implementation_files"].items()
    }
    require(implementation_paths["runner"] == RUNNER.resolve(), "configured runner path differs")
    require(
        implementation_paths["source_layer_stack_extractor"] == EXTRACTOR.resolve(),
        "configured extractor path differs",
    )
    require(
        implementation_paths["validator"] == Path(__file__).resolve(),
        "configured validator path differs",
    )
    implementation_hashes = {name: sha256(path) for name, path in implementation_paths.items()}
    require(
        audit["input_sha256"]["implementation_files"] == implementation_hashes,
        "audit implementation hashes differ from current files",
    )

    dependencies = {
        name: repository_path(relative, f"dependency {name}")
        for name, relative in config["dependencies"].items()
    }
    dependency_hashes: dict[str, str] = {}
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}: {path}")
        current = sha256(path)
        dependency_hashes[name] = current
        require(current == config["frozen_sha256"][name], f"frozen dependency hash differs: {name}")
    require(
        audit["input_sha256"]["dependencies"] == dependency_hashes,
        "audit frozen-dependency hashes differ",
    )

    evidence = validate_bound_evidence(config, audit, dependencies)
    package, artifacts, tree_sha256, inventory = validate_package(config, audit)
    require(
        artifacts["context_black_material"][1].read_bytes()
        == CONTEXT_MATERIAL_BYTES,
        "anchor context material differs from the exact material contract",
    )
    xmp_paths, new_seeds, parsed_reports = validate_cases(
        config,
        audit,
        artifacts,
        evidence["asset_files"]["plugin_sop"],
        evidence["v8_seeds"],
    )
    source_arrays, extractor_report = validate_extractor(
        config,
        audit,
        artifacts,
        xmp_paths,
        evidence["asset_files"]["viewer_python"],
        evidence["viewer_directory"],
        evidence["probe_config"]["acceptance"]["expected_xmp_is_radiometric_flag"],
    )
    reference = load_reference(
        evidence["reference_path"],
        evidence["glass_audit"],
        source_arrays,
        config["acceptance"]["map_native_flux_relative_tolerance"],
        config["acceptance"]["map_native_flux_absolute_tolerance_w"],
    )
    reference_stokes = validate_reference_stokes(reference, evidence["glass_audit"])
    quantitative = validate_quantitative(
        config,
        audit,
        artifacts,
        source_arrays,
        reference,
        reference_stokes,
        evidence["camera"],
        evidence["glass_audit"],
        new_seeds,
        evidence["v8_seeds"],
    )
    return {
        "inputs": {
            "config": {
                "path": repository_relative(config_path),
                "sha256": EXPECTED_CONFIG_SHA256,
            },
            "audit": {
                "path": repository_relative(audit_path),
                "sha256": sha256(audit_path),
            },
            "runner": {
                "path": repository_relative(RUNNER),
                "sha256": EXPECTED_RUNNER_SHA256,
            },
            "extractor": {
                "path": repository_relative(EXTRACTOR),
                "sha256": EXPECTED_EXTRACTOR_SHA256,
            },
            "frozen_dependency_sha256": dependency_hashes,
        },
        "bound_evidence": evidence["report"],
        "package": {
            "path": repository_relative(package),
            "file_count": len(inventory),
            "tree_sha256": tree_sha256,
            "tree_hash_convention": TREE_HASH_CONVENTION,
        },
        "solver_validation": {
            "detector_state_order": list(DETECTOR_IDS),
            "new_seed_by_detector_state": dict(zip(DETECTOR_IDS, new_seeds, strict=True)),
            "v8_seed_by_detector_state": dict(
                zip(DETECTOR_IDS, evidence["v8_seeds"], strict=True)
            ),
            "reports": parsed_reports,
        },
        "extractor_validation": extractor_report,
        "quantitative_validation": quantitative,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    validator_path = Path(__file__).resolve()
    report: dict[str, Any] = {
        "validation_id": "polycamera-v7-camera-source-layer-anchor-validation-v1",
        "schema_version": 1,
        "hash_convention": HASH_CONVENTION,
        "validator": {
            "path": repository_relative(validator_path),
            "sha256": sha256(validator_path),
        },
        "status": "failed",
        "failures": [],
    }

    requested_output = args.output.resolve()
    output_path = requested_output
    try:
        require_within(requested_output, SPEOS_ROOT, "validation output")
        require(requested_output.suffix.lower() == ".json", "validation output must use .json")
    except Exception as error:
        output_path = DEFAULT_OUTPUT.resolve()
        report["failures"].append(f"{type(error).__name__}: {error}")

    try:
        result = validate(args.config.resolve(), args.audit.resolve())
        report.update(result)
        if not report["failures"]:
            report["status"] = "passed"
    except Exception as error:
        report["failures"].append(f"{type(error).__name__}: {error}")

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
