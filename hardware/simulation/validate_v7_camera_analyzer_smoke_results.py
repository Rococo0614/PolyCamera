#!/usr/bin/env python3
"""Independently validate the TT03 four-angle camera-analyzer control package."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import struct
from typing import Any
import zlib

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = REPO_ROOT / "hardware/simulation"
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_analyzer_smoke_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_camera_analyzer_smoke_results_v1.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_camera_analyzer_smoke_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_camera_analyzer_smoke.py"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
ANGLES = [0, 45, 90, 135]
TILE = [[90, 45], [135, 0]]


class ValidationError(RuntimeError):
    """A camera-analyzer package invariant did not hold."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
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


def repository_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError as exc:
        raise ValidationError(f"path is outside the repository: {path}") from exc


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
    abs_tol: float = 1e-15,
) -> None:
    left = float(actual)
    right = float(expected)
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
    raise ValidationError(f"{label} contains unsupported type {type(value).__name__}")


def merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def merged_config(path: Path) -> dict[str, Any]:
    override = load_json(path)
    base_record = override.get("base_config")
    require(isinstance(base_record, str), "analyzer config does not declare base_config")
    base_path = repository_path(base_record, "base_config")
    require(base_path.is_file(), f"base config is missing: {base_path}")
    base = load_json(base_path)
    return merge_dicts(
        base,
        {key: value for key, value in override.items() if key != "base_config"},
    )


def validate_artifacts(
    records: list[dict[str, Any]], package: Path
) -> dict[str, tuple[dict[str, Any], Path]]:
    require(isinstance(records, list), "audit artifacts is not a list")
    by_role: dict[str, tuple[dict[str, Any], Path]] = {}
    listed_paths: set[Path] = set()
    for record in records:
        require(
            isinstance(record, dict)
            and {"path", "role", "file_size", "sha256"}.issubset(record),
            "artifact metadata is incomplete",
        )
        role = record["role"]
        require(isinstance(role, str) and role not in by_role, f"duplicate artifact role: {role}")
        path = repository_path(record["path"], role)
        require_within(path, package, role)
        require(path not in listed_paths, f"duplicate artifact path: {record['path']}")
        listed_paths.add(path)
        require(path.is_file(), f"artifact is missing: {record['path']}")
        require(path.stat().st_size == record["file_size"], f"artifact size differs: {role}")
        require(sha256(path) == record["sha256"], f"artifact hash differs: {role}")
        by_role[role] = (record, path)
    actual_paths = {path.resolve() for path in package.rglob("*") if path.is_file()}
    require(actual_paths == listed_paths, "package files and published artifact paths differ")
    return by_role


def paeth(left: int, up: int, upper_left: int) -> int:
    estimate = left + up - upper_left
    distances = (abs(estimate - left), abs(estimate - up), abs(estimate - upper_left))
    return (left, up, upper_left)[distances.index(min(distances))]


def png_rgb16(path: Path) -> np.ndarray:
    data = path.read_bytes()
    require(data[:8] == b"\x89PNG\r\n\x1a\n", f"invalid PNG signature: {path}")
    offset = 8
    ihdr = None
    compressed = bytearray()
    while offset < len(data):
        require(offset + 12 <= len(data), f"truncated PNG chunk: {path}")
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        chunk_type = data[offset + 4 : offset + 8]
        start = offset + 8
        end = start + length
        require(end + 4 <= len(data), f"truncated PNG payload: {path}")
        payload = data[start:end]
        expected_crc = struct.unpack(">I", data[end : end + 4])[0]
        require(
            zlib.crc32(chunk_type + payload) & 0xFFFFFFFF == expected_crc,
            f"PNG CRC differs: {path}",
        )
        if chunk_type == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif chunk_type == b"IDAT":
            compressed.extend(payload)
        elif chunk_type == b"IEND":
            break
        offset = end + 4
    require(ihdr is not None, f"PNG omits IHDR: {path}")
    width, height, bit_depth, color_type, compression, filtering, interlace = ihdr
    require(
        (bit_depth, color_type, compression, filtering, interlace) == (16, 2, 0, 0, 0),
        f"PNG format differs from non-interlaced 16-bit RGB: {path}",
    )
    bytes_per_pixel = 6
    stride = width * bytes_per_pixel
    decoded = zlib.decompress(bytes(compressed))
    require(len(decoded) == height * (stride + 1), f"PNG scanline size differs: {path}")
    rows = bytearray(height * stride)
    previous = bytearray(stride)
    position = 0
    for row_index in range(height):
        filter_type = decoded[position]
        position += 1
        source = decoded[position : position + stride]
        position += stride
        require(filter_type in range(5), f"unsupported PNG filter {filter_type}: {path}")
        current = bytearray(stride)
        for index, raw in enumerate(source):
            left = current[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
            up = previous[index]
            upper_left = previous[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
            predictor = (0, left, up, (left + up) // 2, paeth(left, up, upper_left))[
                filter_type
            ]
            current[index] = (raw + predictor) & 0xFF
        rows[row_index * stride : (row_index + 1) * stride] = current
        previous = current
    return np.frombuffer(rows, dtype=">u2").reshape(height, width, 3).astype(np.uint16)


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
    duration = re.search(r"<th>Total duration</th>\s*<td>([\d,]+) sec", html, re.I)
    pixel_block = re.search(
        r"Pixels per body</button>\s*<div class=\"content\">\s*<ul>(.*?)</ul>",
        html,
        re.I | re.S,
    )
    require(seed is not None and duration is not None and pixel_block is not None, "solver HTML structure differs")
    pixels_per_body = {
        name.strip(): float(count.replace(",", ""))
        for name, count in re.findall(r"<li>([^<:]+):\s*([\d,.]+)</li>", pixel_block.group(1))
    }
    return {
        "passes": list_integer("Number of passes"),
        "total_errors": table_integer("Total number of errors"),
        "source_count": table_integer("Number of sources"),
        "geometry_body_count": table_integer("Number of bodies"),
        "geometry_face_count": table_integer("Number of faces"),
        "geometry_triangle_count": table_integer("Number of triangles"),
        "gathering_rays_per_source": table_integer("Number of gathering rays per source"),
        "simulation_threads": table_integer("Total number of simulation threads"),
        "total_duration_seconds": int(duration.group(1).replace(",", "")),
        "pixels_per_body": pixels_per_body,
        "main_seed_hex": seed.group(1).lower(),
    }


def nonzero_bounds(image: np.ndarray) -> list[int]:
    rows, columns = np.nonzero(image > 0)
    require(rows.size > 0, "image has no positive samples")
    return [int(columns.min()), int(rows.min()), int(columns.max()), int(rows.max())]


def relative_span(values: np.ndarray) -> float:
    mean = float(np.mean(values, dtype=np.float64))
    require(math.isfinite(mean) and mean > 0.0, "relative-span mean is not positive")
    return float((values.max() - values.min()) / mean)


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    config = merged_config(config_path)
    audit = load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    require(audit.get("execution_status") == "passed", "generator audit did not pass")
    require(
        audit.get("last_completed_stage") == "four_analyzers_and_dofp_validated",
        "generator audit did not reach its terminal stage",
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
    for name, expected in config["frozen_sha256"].items():
        require(sha256(dependencies[name]) == expected, f"frozen dependency hash differs: {name}")

    installed = config["installed_assets"]
    plugin = Path(installed["plugin_sop"]).resolve()
    viewer_python = Path(installed["viewer_python"]).resolve()
    require(plugin.is_file() and viewer_python.is_file(), "installed executable or plugin is missing")
    require(audit["input_sha256"]["plugin_sop"] == sha256(plugin), "plugin hash is stale")
    require(
        audit["input_sha256"]["viewer_python"] == sha256(viewer_python),
        "Viewer Python hash is stale",
    )
    for name, value in installed["parameter_files"].items():
        path = Path(value).resolve()
        require(path.is_file(), f"installed parameter file is missing: {name}")
        require(
            audit["input_sha256"][f"parameter_{name}"] == sha256(path),
            f"parameter file hash is stale: {name}",
        )

    require(config["detector_analyzer"]["angles_deg"] == ANGLES, "analyzer angle order differs")
    require(
        config["detector_analyzer"]["nominal_plugin_label_tile_deg"] == TILE,
        "nominal plugin-label tile differs",
    )
    width, height = [int(value) for value in config["camera"]["render_resolution_px"]]
    expected_map_shape = (5, height, width)
    package = repository_path(config["outputs"]["artifact_directory"], "artifact directory")
    require(package.is_dir(), "artifact directory is missing")
    artifacts = validate_artifacts(audit["artifacts"], package)
    expected_roles = {
        "context_black_material",
        "camera_irradiance_extractor_npz",
        "camera_irradiance_extractor_summary",
        "irradiance_analyzer_and_dofp_npz",
    }
    for angle in ANGLES:
        case_id = f"a{angle:03d}"
        expected_roles.update(
            {
                f"analyzer_{case_id}_irradiance_xmp",
                f"analyzer_{case_id}_hdr",
                f"analyzer_{case_id}_camera_xmp",
                f"analyzer_{case_id}_png",
                f"analyzer_{case_id}_html",
            }
        )
    require(set(artifacts) == expected_roles, "published artifact role set differs")

    cases = audit["case_results"]
    require(
        [case["case_id"] for case in cases] == [f"A{angle:03d}" for angle in ANGLES],
        "case order differs",
    )
    png_images: dict[int, np.ndarray] = {}
    xmp_paths: list[Path] = [dependencies["camera_smoke_irradiance_xmp"]]
    for angle, case in zip(ANGLES, cases, strict=True):
        case_id = f"A{angle:03d}"
        role_prefix = f"analyzer_{case_id.lower()}"
        require(case["analyzer_angle_deg"] == angle, f"{case_id} angle differs")
        require(case["execution_status"] == "completed", f"{case_id} did not complete")
        require(case["acceptance_status"] == "passed", f"{case_id} did not pass")
        require(case["solver_job_state"] == "FINISHED", f"{case_id} solver state differs")
        nested_roles = {record["role"] for record in case["artifacts"]}
        expected_case_roles = {
            f"{role_prefix}_irradiance_xmp",
            f"{role_prefix}_hdr",
            f"{role_prefix}_camera_xmp",
            f"{role_prefix}_png",
            f"{role_prefix}_html",
        }
        require(nested_roles == expected_case_roles, f"{case_id} artifact roles differ")
        for record in case["artifacts"]:
            require(record == artifacts[record["role"]][0], f"{case_id} artifact metadata differs")

        png_path = artifacts[f"{role_prefix}_png"][1]
        png = png_rgb16(png_path)
        require(png.shape == (height, width, 3), f"{case_id} PNG shape differs")
        require(case["png"]["bit_depth"] == 16, f"{case_id} PNG bit depth differs")
        require(case["png"]["width_px"] == width, f"{case_id} PNG width differs")
        require(case["png"]["height_px"] == height, f"{case_id} PNG height differs")
        png_images[angle] = png

        html_metrics = solver_html_metrics(artifacts[f"{role_prefix}_html"][1])
        require(html_metrics == case["solver_report"], f"{case_id} solver metrics differ")
        require(html_metrics["passes"] == config["solver"]["stop_condition_passes"], f"{case_id} pass count differs")
        require(html_metrics["total_errors"] == 0, f"{case_id} solver errors are nonzero")
        require(html_metrics["source_count"] == 1, f"{case_id} source count differs")
        for metric in ("body", "face", "triangle"):
            require(
                html_metrics[f"geometry_{metric}_count"]
                == config["acceptance"][f"expected_scene_{metric}_count"],
                f"{case_id} scene {metric} count differs",
            )
        hdr = case["hdr"]
        require(hdr["png_signal_outside_hdr_pixel_count"] == 0, f"{case_id} PNG exceeds HDR support")
        close_float(
            hdr["png_quantized_away_hdr_fraction"],
            hdr["png_quantized_away_hdr_pixel_count"] / hdr["nonzero_pixel_count"],
            f"{case_id} PNG quantized-away fraction",
        )
        require(
            hdr["png_quantized_away_hdr_fraction"]
            <= config["acceptance"]["maximum_png_quantized_away_hdr_fraction"],
            f"{case_id} PNG quantized-away gate failed",
        )
        xmp_path = artifacts[f"{role_prefix}_irradiance_xmp"][1]
        require(case["irradiance_xmp"]["path"] == repository_relative(xmp_path), f"{case_id} XMP path differs")
        require(case["irradiance_xmp"]["sha256"] == sha256(xmp_path), f"{case_id} XMP hash differs")
        xmp_paths.append(xmp_path)

    summary_path = artifacts["camera_irradiance_extractor_summary"][1]
    extractor_npz_path = artifacts["camera_irradiance_extractor_npz"][1]
    summary = load_json(summary_path)
    finite_tree(summary, "extractor summary")
    require(summary["quantity"] == "camera sensor-plane irradiance", "summary quantity differs")
    require(summary["units"] == "W/m^2", "summary units differ")
    require(summary["array_layout"] == "maps[case_index, pixel_y, pixel_x]", "summary layout differs")
    require(summary["npz"]["sha256"] == sha256(extractor_npz_path), "extractor NPZ hash differs")
    require(summary["npz"]["maps_shape_case_y_x"] == list(expected_map_shape), "summary shape differs")
    require(summary["npz"]["maps_dtype"] == "float32", "summary dtype differs")
    require(
        summary["npz"]["native_xmp_to_camera_raster_transform"] == "horizontal_flip",
        "summary raster transform differs",
    )
    require(len(summary["files"]) == len(xmp_paths), "summary source count differs")
    for path, record in zip(xmp_paths, summary["files"], strict=True):
        require(Path(record["path"]).resolve() == path.resolve(), "summary source path differs")
        require(record["file_size"] == path.stat().st_size, "summary source size differs")
        require(record["sha256"] == sha256(path), "summary source hash differs")

    with np.load(extractor_npz_path, allow_pickle=False) as payload:
        maps = payload["maps"].copy()
        source_paths = payload["source_paths"].astype(str).tolist()
        layer_names = payload["layer_names"].astype(str).tolist()
        bounds_mm = payload["bounds_mm"].astype(np.float64, copy=True)
        pixel_size_mm = payload["pixel_size_mm"].astype(np.float64, copy=True)
        integrated_flux_w = payload["integrated_flux_w"].astype(np.float64, copy=True)
        native_flux_w = payload["native_radiometric_flux_w"].astype(np.float64, copy=True)
    require(maps.shape == expected_map_shape and maps.dtype == np.float32, "extractor map schema differs")
    require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "extractor maps are non-physical")
    require(source_paths == [str(path.resolve()) for path in xmp_paths], "extractor source order differs")
    require(layer_names == ["All Sources"] * 5, "extractor layer names differ")
    require(bounds_mm.shape == (5, 4) and pixel_size_mm.shape == (5, 2), "extractor geometry arrays differ")
    require(np.all(pixel_size_mm > 0.0), "extractor pixel size is not positive")
    reintegrated = maps.sum(axis=(1, 2), dtype=np.float64) * np.prod(pixel_size_mm, axis=1) * 1e-6
    require(np.allclose(reintegrated, integrated_flux_w, rtol=1e-6, atol=1e-15), "map integration differs")
    require(np.allclose(integrated_flux_w, native_flux_w, rtol=1e-6, atol=1e-15), "native flux differs")
    for index, record in enumerate(summary["files"]):
        close_float(record["integrated_flux_w"], integrated_flux_w[index], f"summary flux {index}")
        close_float(record["native_radiometric_flux_w"], native_flux_w[index], f"summary native flux {index}")

    final_npz_path = artifacts["irradiance_analyzer_and_dofp_npz"][1]
    with np.load(final_npz_path, allow_pickle=False) as payload:
        final_angles = payload["analyzer_angles_deg"].astype(int).tolist()
        analyzer_stack = payload["analyzer_stack"].copy()
        baseline_irradiance = payload["baseline_irradiance"].copy()
        nominal_plugin_mosaic = payload["nominal_plugin_label_mosaic"].copy()
        nominal_plugin_tile = payload["nominal_plugin_label_tile_deg"].astype(int).tolist()
        final_units = str(payload["units"].item())
        final_pixel_size = payload["pixel_size_mm"].astype(np.float64, copy=True)
        final_bounds = payload["sensor_bounds_mm"].astype(np.float64, copy=True)
        final_baseline_flux = float(payload["baseline_integrated_flux_w"])
        final_analyzer_flux = payload["analyzer_integrated_flux_w"].astype(np.float64, copy=True)
        final_ratios = payload["analyzer_to_baseline_integrated_flux_ratio"].astype(np.float64, copy=True)
        final_source_paths = payload["source_xmp_paths"].astype(str).tolist()
        final_source_hashes = payload["source_xmp_sha256"].astype(str).tolist()
        final_transform = str(payload["native_xmp_to_camera_raster_transform"].item())
        final_intrinsics = payload["intrinsics_render_px"].astype(np.float64, copy=True)
        final_origin = payload["camera_origin_world_mm"].astype(np.float64, copy=True)
        final_axes = payload["camera_axes_world"].astype(np.float64, copy=True)
    require(
        final_angles == ANGLES and nominal_plugin_tile == TILE,
        "final NPZ plugin-label metadata differs",
    )
    require(final_units == "W/m^2" and final_transform == "horizontal_flip", "final NPZ units or transform differs")
    require(np.array_equal(baseline_irradiance, maps[0]), "final baseline map differs from extractor")
    require(np.array_equal(analyzer_stack, maps[1:]), "final analyzer stack differs from extractor")
    require(
        nominal_plugin_mosaic.shape == (height, width),
        "nominal plugin-label mosaic shape differs",
    )
    for row_offset in range(2):
        for column_offset in range(2):
            angle = TILE[row_offset][column_offset]
            angle_index = ANGLES.index(angle)
            require(
                np.array_equal(
                    nominal_plugin_mosaic[row_offset::2, column_offset::2],
                    analyzer_stack[angle_index, row_offset::2, column_offset::2],
                ),
                f"plugin-label mosaic samples differ at tile offset {(row_offset, column_offset)}",
            )
    require(np.array_equal(final_pixel_size, pixel_size_mm[0]), "final pixel size differs")
    require(np.array_equal(final_bounds, bounds_mm[0]), "final sensor bounds differ")
    close_float(final_baseline_flux, integrated_flux_w[0], "final baseline flux")
    require(np.array_equal(final_analyzer_flux, integrated_flux_w[1:]), "final analyzer flux differs")
    ratios = integrated_flux_w[1:] / integrated_flux_w[0]
    require(np.allclose(final_ratios, ratios, rtol=1e-14, atol=1e-15), "final ratios differ")
    require(final_source_paths == source_paths, "final source paths differ")
    require(final_source_hashes == [sha256(path) for path in xmp_paths], "final source hashes differ")
    require(
        np.allclose(final_intrinsics, config["camera"]["intrinsics_render_px"], rtol=0.0, atol=0.0),
        "final intrinsics differ",
    )
    require(np.allclose(final_origin, config["camera"]["origin_world_mm"], rtol=0.0, atol=0.0), "final origin differs")
    require(
        np.allclose(
            final_axes,
            [
                config["camera"]["axis_x_world"],
                config["camera"]["axis_y_world"],
                config["camera"]["axis_z_world"],
            ],
            rtol=0.0,
            atol=0.0,
        ),
        "final camera axes differ",
    )

    analytic_bounds = np.asarray(audit["analytic_target_bounds_px"], dtype=float)
    edge_limit = float(config["acceptance"]["maximum_analyzer_projection_edge_error_px"])
    for index, (angle, case) in enumerate(zip(ANGLES, cases, strict=True), start=1):
        bounds = nonzero_bounds(maps[index])
        png_bounds = nonzero_bounds(np.max(png_images[angle], axis=2))
        require(bounds == png_bounds, f"A{angle:03d} XMP and PNG bounds differ")
        edge_errors = np.abs(np.asarray(bounds, dtype=float) - analytic_bounds)
        require(float(edge_errors.max()) <= edge_limit, f"A{angle:03d} projection gate failed")
        require(case["irradiance"]["nonzero_bounds_px"] == bounds, f"A{angle:03d} audit bounds differ")
        require(case["irradiance"]["nonzero_pixel_count"] == int(np.count_nonzero(maps[index] > 0.0)), f"A{angle:03d} audit support differs")
        close_float(case["irradiance"]["integrated_flux_w"], integrated_flux_w[index], f"A{angle:03d} audit flux")
        close_float(case["irradiance"]["analyzer_to_baseline_integrated_flux_ratio"], ratios[index - 1], f"A{angle:03d} audit ratio")

    ratio_minimum = float(config["acceptance"]["minimum_analyzer_to_baseline_integrated_irradiance_ratio"])
    ratio_maximum = float(config["acceptance"]["maximum_analyzer_to_baseline_integrated_irradiance_ratio"])
    require(np.all((ratios >= ratio_minimum) & (ratios <= ratio_maximum)), "irradiance ratio gate failed")
    span = relative_span(integrated_flux_w[1:])
    require(
        span <= config["acceptance"]["maximum_analyzer_integrated_irradiance_relative_span"],
        "irradiance angle-span gate failed",
    )
    aggregate = audit["aggregate_validation"]
    require(
        np.allclose(
            aggregate["integrated_irradiance_fluxes_w"],
            integrated_flux_w[1:],
            rtol=1e-14,
            atol=1e-15,
        ),
        "aggregate fluxes differ",
    )
    require(
        np.allclose(
            aggregate["analyzer_to_baseline_integrated_irradiance_ratios"],
            ratios,
            rtol=1e-14,
            atol=1e-15,
        ),
        "aggregate ratios differ",
    )
    close_float(aggregate["integrated_irradiance_relative_span"], span, "aggregate span")
    require(aggregate["analyzer_to_baseline_ratio_failed_cases"] == [], "aggregate ratio failures are nonempty")

    return {
        "inputs": {
            "config": {"path": repository_relative(config_path), "sha256": sha256(config_path)},
            "audit": {"path": repository_relative(audit_path), "sha256": sha256(audit_path)},
            "runner": {"path": repository_relative(RUNNER), "sha256": sha256(RUNNER)},
        },
        "package": {
            "path": repository_relative(package),
            "artifact_count": len(artifacts),
            "case_count": len(cases),
        },
        "quantitative_validation": {
            "units": "W/m^2",
            "map_shape_case_y_x": list(maps.shape),
            "analyzer_angles_deg": ANGLES,
            "nominal_plugin_label_tile_deg": TILE,
            "camera_frame_angle_use": "none until inverse-camera Malus calibration",
            "baseline_integrated_flux_w": float(integrated_flux_w[0]),
            "analyzer_integrated_fluxes_w": [float(value) for value in integrated_flux_w[1:]],
            "analyzer_to_baseline_integrated_flux_ratios": [float(value) for value in ratios],
            "analyzer_integrated_flux_relative_span": span,
            "native_xmp_to_camera_raster_transform": "horizontal_flip",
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
        "validation_id": "polycamera-v7-camera-analyzer-smoke-validation-v1",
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
