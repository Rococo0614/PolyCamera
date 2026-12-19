#!/usr/bin/env python3
"""Independently validate the v1 SensorCamera source-layer probe package."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import struct
from typing import Any

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_source_layer_probe_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_camera_source_layer_probe_results_v1.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_camera_source_layer_probe_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_camera_source_layer_probe.py"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
SOURCE_IDS = ("SOURCE_SPOT_0", "SOURCE_SPOT_90")
MODE_IDS = ("ALL_SOURCES", "BY_SOURCE")
FLAT_FIELDS = {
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
FINAL_FIELDS = {
    "all_sources_map_w_m2",
    "source_maps_w_m2",
    "source_sum_map_w_m2",
    "difference_map_w_m2",
    "all_sources_integrated_flux_w",
    "all_sources_native_flux_w",
    "source_integrated_flux_w",
    "source_native_flux_w",
    "source_sum_integrated_flux_w",
    "difference_integrated_flux_w",
    "source_ids",
    "source_polarizer_angles_deg",
    "units",
    "pixel_size_mm",
    "sensor_bounds_mm",
    "intrinsics_render_px",
    "camera_origin_world_mm",
    "camera_axes_world",
    "native_xmp_to_camera_raster_transform",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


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
    path = (REPO_ROOT / relative).resolve()
    try:
        path.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise RuntimeError(f"{label} is outside the repository: {path}") from exc
    return path


def repository_relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT)).replace("\\", "/")
    except ValueError as exc:
        raise RuntimeError(f"path is outside the repository: {path}") from exc


def finite_tree(value: Any, label: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            finite_tree(child, f"{label}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            finite_tree(child, f"{label}[{index}]")
    elif isinstance(value, float):
        require(math.isfinite(value), f"{label} is non-finite")


def merged_config(path: Path, ancestors: frozenset[Path] = frozenset()) -> dict[str, Any]:
    resolved = path.resolve()
    require(resolved not in ancestors, f"config inheritance cycle: {resolved}")
    override = load_json(resolved)
    base_record = override.pop("base_config", None)
    if base_record is None:
        return override

    def merge(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        result = dict(base)
        for key, value in update.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = merge(result[key], value)
            else:
                result[key] = value
        return result

    base_path = repository_path(base_record, "base config")
    require(base_path.is_file(), f"base config is missing: {base_path}")
    return merge(merged_config(base_path, ancestors | {resolved}), override)


def png_header(path: Path) -> dict[str, int]:
    with path.open("rb") as stream:
        require(stream.read(8) == b"\x89PNG\r\n\x1a\n", f"not a PNG: {path}")
        length = struct.unpack(">I", stream.read(4))[0]
        require(stream.read(4) == b"IHDR" and length == 13, f"invalid PNG IHDR: {path}")
        width, height, depth, color, compression, filtering, interlace = struct.unpack(
            ">IIBBBBB", stream.read(13)
        )
    return {
        "width_px": width,
        "height_px": height,
        "bit_depth": depth,
        "color_type": color,
        "compression_method": compression,
        "filter_method": filtering,
        "interlace_method": interlace,
    }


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
    errors = re.search(
        r"<th>Total number of errors</th>\s*<td>([\d,]+)\s*\(([\d.]+)%\)",
        html,
        re.I,
    )
    pixel_block = re.search(
        r"Pixels per body</button>\s*<div class=\"content\">\s*<ul>(.*?)</ul>",
        html,
        re.I | re.S,
    )
    threads = re.search(
        r"<th>Total number of simulation threads</th>\s*<td>([\d,]+)", html, re.I
    )
    precision = re.search(r"<th>Ray tracer precision</th>\s*<td>([^<]+)</td>", html, re.I)
    splitting = re.search(r"<th>Splitting</th>\s*<td>(.*?)</td>", html, re.I | re.S)
    require(
        all(
            item is not None
            for item in (seed, duration, errors, pixel_block, threads, precision, splitting)
        ),
        f"CPU inverse solver HTML structure differs: {path}",
    )
    pixels_per_body = {
        name.strip(): float(count.replace(",", ""))
        for name, count in re.findall(
            r"<li>([^<:]+):\s*([\d,.]+)</li>", pixel_block.group(1)
        )
    }
    return {
        "compute_backend": "cpu",
        "passes": list_integer("Number of passes"),
        "equivalent_cpu_passes": None,
        "emitted_photons": None,
        "total_errors": int(errors.group(1).replace(",", "")),
        "total_error_fraction": float(errors.group(2)) / 100.0,
        "source_count": table_integer("Number of sources"),
        "geometry_body_count": table_integer("Number of bodies"),
        "geometry_face_count": table_integer("Number of faces"),
        "geometry_triangle_count": table_integer("Number of triangles"),
        "gathering_rays_per_source": table_integer(
            "Number of gathering rays per source"
        ),
        "simulation_threads": int(threads.group(1).replace(",", "")),
        "total_duration_seconds": 3600 * int(duration.group(1) or 0)
        + 60 * int(duration.group(2) or 0)
        + int(duration.group(3).replace(",", "")),
        "pixels_per_body": pixels_per_body,
        "main_seed_hex": seed.group(1).lower(),
        "ray_tracer_precision": precision.group(1).strip(),
        "splitting": "\u2714" in splitting.group(1),
    }


def close_float(observed: float, expected: float, label: str) -> None:
    require(
        math.isclose(float(observed), float(expected), rel_tol=1e-13, abs_tol=1e-15),
        f"{label} differs: {observed} != {expected}",
    )


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    config = load_json(config_path)
    audit = load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    require(audit.get("execution_status") == "passed", "probe audit did not pass")
    require(
        audit.get("last_completed_stage")
        == "source_layer_contract_and_linear_sum_validated",
        "probe audit did not reach its terminal stage",
    )
    require(audit["claim_boundary"] == config["claim_boundary"], "claim boundary differs")
    require(audit["engineering_status"] == config["engineering_status"], "status differs")
    require(audit["config_path"] == repository_relative(config_path), "config path differs")
    require(audit["hash_convention"] == HASH_CONVENTION, "hash convention differs")
    require(audit["input_sha256"]["config"] == sha256(config_path), "config hash is stale")
    require(audit["input_sha256"]["runner"] == sha256(RUNNER), "runner hash is stale")
    require(audit["scene"] == config["scene"], "audit scene differs")
    require(audit["solver"] == config["solver"], "audit solver differs")
    require(audit["acceptance"] == config["acceptance"], "audit acceptance differs")
    require(audit["layer_modes"] == config["layer_modes"], "audit layer modes differ")
    require(config["scene"]["detector_state_id"] == "NONE", "detector state is not NONE")
    require(
        config["scene"]["source_feature_names"] == list(SOURCE_IDS),
        "source feature contract differs",
    )

    dependencies = {
        name: repository_path(relative, f"dependency {name}")
        for name, relative in config["dependencies"].items()
    }
    require(set(dependencies) == set(config["frozen_sha256"]), "dependency key set differs")
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}")
        current = sha256(path)
        require(current == config["frozen_sha256"][name], f"frozen hash differs: {name}")
        require(audit["input_sha256"][name] == current, f"audit dependency hash is stale: {name}")

    implementation_paths = {
        name: repository_path(relative, f"implementation {name}")
        for name, relative in config["implementation_files"].items()
    }
    for name, path in implementation_paths.items():
        require(path.is_file(), f"implementation is missing: {name}")
        require(audit["input_sha256"][name] == sha256(path), f"implementation hash is stale: {name}")

    installed = config["installed_assets"]
    installed_files = {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            f"parameter_{name}": Path(path).resolve()
            for name, path in installed["parameter_files"].items()
        },
    }
    require(Path(installed["viewer_directory"]).is_dir(), "Viewer directory is missing")
    for name, path in installed_files.items():
        require(path.is_file(), f"installed asset is missing: {name}")
        current = sha256(path)
        require(current == config["installed_sha256"][name], f"installed hash differs: {name}")
        require(audit["input_sha256"][name] == current, f"audit installed hash is stale: {name}")

    camera_audit = load_json(dependencies["camera_smoke_audit"])
    glass_config = merged_config(dependencies["glass_bridge_config_v8"])
    glass_audit = load_json(dependencies["glass_bridge_audit_v8"])
    glass_validation = load_json(dependencies["glass_bridge_validation_v1"])
    polarization_config = merged_config(dependencies["polarization_config_v2"])
    polarization_audit = load_json(dependencies["polarization_audit_v2"])
    polarization_validation = load_json(dependencies["polarization_validation_v1"])
    analyzer_config = load_json(dependencies["analyzer_config_v1"])
    analyzer_audit = load_json(dependencies["analyzer_audit_v1"])
    analyzer_validation = load_json(dependencies["analyzer_validation_v1"])
    expected_evidence = {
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
    require(audit["bound_evidence"] == expected_evidence, "bound evidence claims differ")
    require(glass_config["claim_boundary"] == glass_audit["claim_boundary"], "glass claims differ")
    require(
        polarization_config["claim_boundary"] == polarization_audit["claim_boundary"],
        "polarization claims differ",
    )
    require(analyzer_config["claim_boundary"] == analyzer_audit["claim_boundary"], "analyzer claims differ")
    require(
        camera_audit["execution_status"]
        == glass_audit["execution_status"]
        == polarization_audit["execution_status"]
        == analyzer_audit["execution_status"]
        == "passed",
        "a bound evidence audit is no longer passed",
    )
    require(
        glass_validation["status"]
        == polarization_validation["status"]
        == analyzer_validation["status"]
        == "passed",
        "a bound evidence validation is no longer passed",
    )

    package = repository_path(config["outputs"]["artifact_directory"], "package")
    require(package.is_dir(), "probe package is missing")
    expected_inventory_records = config["outputs"]["package_inventory"]
    expected_inventory = [record["path"] for record in expected_inventory_records]
    observed_inventory = sorted(
        str(path.relative_to(package)).replace("\\", "/")
        for path in package.rglob("*")
        if path.is_file()
    )
    require(observed_inventory == sorted(expected_inventory), "exact package inventory differs")
    require(len(audit["artifacts"]) == len(expected_inventory_records), "artifact count differs")
    artifact_by_role: dict[str, tuple[dict[str, Any], Path]] = {}
    for expected, record in zip(expected_inventory_records, audit["artifacts"], strict=True):
        require(record["role"] == expected["role"], f"artifact role differs: {expected['role']}")
        path = package / expected["path"]
        require(record["path"] == repository_relative(path), f"artifact path differs: {expected['role']}")
        require(record["file_size"] == path.stat().st_size, f"artifact size differs: {expected['role']}")
        require(record["sha256"] == sha256(path), f"artifact hash differs: {expected['role']}")
        artifact_by_role[record["role"]] = (record, path)

    cases = audit["case_results"]
    require([case["mode_id"] for case in cases] == list(MODE_IDS), "case order differs")
    seeds: list[str] = []
    xmp_paths: dict[str, Path] = {}
    for case, mode_definition in zip(cases, config["layer_modes"], strict=True):
        mode_id = case["mode_id"]
        prefix = "all_sources" if mode_id == "ALL_SOURCES" else "by_source"
        require(case["execution_status"] == "completed", f"{mode_id} did not complete")
        require(case["solver_job_state"] == "FINISHED", f"{mode_id} job state differs")
        require(case["source_feature_names"] == list(SOURCE_IDS), f"{mode_id} source names differ")
        require(
            case["sensor_api_method"] == mode_definition["sensor_api_method"]
            and case["camera_layer_configuration"]
            == {
                "mode_id": mode_id,
                "sensor_api_method": mode_definition["sensor_api_method"],
            },
            f"{mode_id} layer API declaration differs",
        )
        html_path = artifact_by_role[f"{prefix}_solver_html"][1]
        metrics = solver_html_metrics(html_path)
        require(metrics == case["solver_report"], f"{mode_id} solver metrics differ")
        solver = config["solver"]
        acceptance = config["acceptance"]
        require(metrics["passes"] == solver["stop_condition_passes"], f"{mode_id} passes differ")
        require(
            metrics["gathering_rays_per_source"]
            == solver["number_of_gathering_rays_per_source"],
            f"{mode_id} gathering rays differ",
        )
        require(metrics["simulation_threads"] == solver["threads"], f"{mode_id} threads differ")
        require(metrics["splitting"] == solver["splitting"], f"{mode_id} splitting differs")
        require(
            metrics["ray_tracer_precision"] == solver["expected_ray_tracer_precision"],
            f"{mode_id} precision differs",
        )
        require(metrics["source_count"] == 2, f"{mode_id} source count differs")
        for metric in ("body", "face", "triangle"):
            require(
                metrics[f"geometry_{metric}_count"]
                == acceptance[f"expected_scene_{metric}_count"],
                f"{mode_id} scene {metric} count differs",
            )
        require(metrics["total_errors"] <= acceptance["maximum_solver_errors"], f"{mode_id} error count failed")
        require(metrics["total_error_fraction"] <= acceptance["maximum_solver_error_fraction"], f"{mode_id} error fraction failed")
        expected_context = {
            "body_count": acceptance["expected_context_body_count"],
            "face_count": acceptance["expected_context_face_count"],
            "triangle_count": acceptance["expected_context_triangle_count"],
        }
        require(
            all(case["context_import"][key] == value for key, value in expected_context.items()),
            f"{mode_id} context topology differs",
        )
        header = png_header(artifact_by_role[f"{prefix}_png"][1])
        require(header == case["png_header"], f"{mode_id} PNG header audit differs")
        require(
            (header["width_px"], header["height_px"], header["bit_depth"])
            == (acceptance["expected_width_px"], acceptance["expected_height_px"], 16),
            f"{mode_id} PNG raster differs",
        )
        html = html_path.read_text(encoding="utf-8")
        for token in (
            "TARGET_PROCEDURAL_NBK7",
            "SOURCE_SPOT_0",
            "SOURCE_SPOT_90",
            "SOP: Optical Polished",
            "VOP: Optic",
        ):
            require(token in html, f"{mode_id} HTML omits {token}")
        xmp_path = artifact_by_role[f"{prefix}_irradiance_xmp"][1]
        require(case["irradiance_xmp"]["path"] == repository_relative(xmp_path), f"{mode_id} XMP path differs")
        require(case["irradiance_xmp"]["sha256"] == sha256(xmp_path), f"{mode_id} XMP hash differs")
        seeds.append(metrics["main_seed_hex"])
        xmp_paths[mode_id] = xmp_path
    require(len(set(seeds)) == 2, "solver seeds are not independent")

    summary_path = artifact_by_role["source_layer_extractor_summary"][1]
    flat_path = artifact_by_role["source_layer_extractor_npz"][1]
    summary = load_json(summary_path)
    finite_tree(summary, "extractor summary")
    require(summary["status"] == "passed" and summary["contract_errors"] == [], "extractor summary failed")
    require(summary["quantity"] == "camera sensor-plane irradiance", "summary quantity differs")
    require(summary["units"] == "W/m^2", "summary units differ")
    require(summary["native_xmp_to_camera_raster_transform"] == "horizontal_flip", "summary transform differs")
    require(summary["expected_source_names_canonical_order"] == list(SOURCE_IDS), "summary source order differs")
    require(summary["npz"]["sha256"] == sha256(flat_path), "summary NPZ hash differs")
    require(summary["npz"]["layer_record_count"] == 3, "summary layer count differs")
    require(summary["npz"]["maps_shape_layer_y_x"] == [3, 512, 612], "summary map shape differs")
    require(summary["npz"]["maps_dtype"] == "float32", "summary map dtype differs")
    require(set(summary["npz"]["field_names"]) == FLAT_FIELDS, "summary field set differs")
    require([record["mode_id"] for record in summary["files"]] == list(MODE_IDS), "summary file order differs")
    expected_semantics = {
        "ALL_SOURCES": ("_None", ["All Sources"]),
        "BY_SOURCE": ("Source", None),
    }
    for file_index, file_record in enumerate(summary["files"]):
        mode_id = file_record["mode_id"]
        path = xmp_paths[mode_id]
        require(file_record["file_index"] == file_index, f"{mode_id} file index differs")
        require(Path(file_record["path"]).resolve() == path.resolve(), f"{mode_id} source path differs")
        require(file_record["file_size"] == path.stat().st_size, f"{mode_id} source size differs")
        require(file_record["sha256"] == sha256(path), f"{mode_id} source hash differs")
        require(file_record["pixel_dimensions_x_y"] == [612, 512], f"{mode_id} dimensions differ")
        require(
            file_record["is_irradiance"]
            == config["acceptance"]["expected_xmp_is_irradiance"],
            f"{mode_id} irradiance flag differs",
        )
        require(
            file_record["is_radiometric"]
            == config["acceptance"]["expected_xmp_is_radiometric_flag"],
            f"{mode_id} empirical radiometric flag differs",
        )
        require(
            file_record["native_flux_accessor"] == "GetRadiometricFlux",
            f"{mode_id} native flux accessor differs",
        )
        expected_mode, exact_names = expected_semantics[mode_id]
        names = file_record["observed_layer_names_in_native_order"]
        require(file_record["separation_mode"] == expected_mode, f"{mode_id} separation differs")
        require(file_record["layer_count"] == len(names), f"{mode_id} layer count differs")
        if exact_names is not None:
            require(names == exact_names, "ALL_SOURCES names/order differ")
        else:
            require(len(names) == 2 and len(set(names)) == 2 and set(names) == set(SOURCE_IDS), "BY_SOURCE name set differs")
            require("All Sources" not in names, "All Sources unexpectedly appears in source mode")
    expected_observed = {
        record["mode_id"]: {
            "separation_mode": record["separation_mode"],
            "layer_count": record["layer_count"],
            "raw_names_in_native_order": record["observed_layer_names_in_native_order"],
        }
        for record in summary["files"]
    }
    require(audit["observed_layer_semantics"] == expected_observed, "audit layer semantics differ")

    with np.load(flat_path, allow_pickle=False) as payload:
        require(set(payload.files) == FLAT_FIELDS, "flat NPZ field set differs")
        arrays = {name: payload[name].copy() for name in payload.files}
    expected_dtypes = {
        "file_indices": np.dtype("int32"),
        "layer_indices": np.dtype("int32"),
        "separation_mode_codes": np.dtype("int32"),
        "maps_w_m2": np.dtype("float32"),
        "bounds_mm": np.dtype("float64"),
        "pixel_size_mm": np.dtype("float64"),
        "integrated_flux_w": np.dtype("float64"),
        "native_radiometric_flux_w": np.dtype("float64"),
    }
    for name, dtype in expected_dtypes.items():
        require(arrays[name].dtype == dtype, f"flat {name} dtype differs")
    for name in ("file_mode_ids", "source_paths", "raw_layer_names", "separation_modes"):
        require(arrays[name].dtype.kind == "U", f"flat {name} is not fixed Unicode")
    require(arrays["file_indices"].shape == (3,), "flat file-index shape differs")
    require(arrays["layer_indices"].shape == (3,), "flat layer-index shape differs")
    require(arrays["maps_w_m2"].shape == (3, 512, 612), "flat map shape differs")
    require(arrays["bounds_mm"].shape == (3, 4), "flat bounds shape differs")
    require(arrays["pixel_size_mm"].shape == (3, 2), "flat pixel-size shape differs")
    require(arrays["integrated_flux_w"].shape == (3,), "flat flux shape differs")
    require(arrays["native_radiometric_flux_w"].shape == (3,), "flat native shape differs")
    require(arrays["file_indices"].tolist() == [0, 1, 1], "flat file indices differ")
    require(arrays["layer_indices"].tolist() == [0, 0, 1], "flat layer indices differ")
    mode_ids = arrays["file_mode_ids"].astype(str).tolist()
    raw_names = arrays["raw_layer_names"].astype(str).tolist()
    separation_modes = arrays["separation_modes"].astype(str).tolist()
    require(mode_ids == ["ALL_SOURCES", "BY_SOURCE", "BY_SOURCE"], "flat mode IDs differ")
    require(separation_modes == ["_None", "Source", "Source"], "flat separation modes differ")
    require(raw_names[0] == "All Sources", "flat aggregate name differs")
    require(set(raw_names[1:]) == set(SOURCE_IDS), "flat source names differ")
    require(
        arrays["source_paths"].astype(str).tolist()
        == [str(xmp_paths["ALL_SOURCES"]), str(xmp_paths["BY_SOURCE"]), str(xmp_paths["BY_SOURCE"])],
        "flat source paths differ",
    )
    maps = arrays["maps_w_m2"]
    require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "flat maps are non-physical")
    require(np.all(np.isfinite(arrays["bounds_mm"])), "flat bounds are non-finite")
    require(np.all(np.isfinite(arrays["pixel_size_mm"])) and np.all(arrays["pixel_size_mm"] > 0.0), "flat pixel sizes are invalid")
    require(np.all(arrays["bounds_mm"] == arrays["bounds_mm"][0]), "flat bounds differ by layer")
    require(np.all(arrays["pixel_size_mm"] == arrays["pixel_size_mm"][0]), "flat pixel sizes differ by layer")
    pixel_area_m2 = float(np.prod(arrays["pixel_size_mm"][0], dtype=np.float64) * 1e-6)
    reintegrated = maps.sum(axis=(1, 2), dtype=np.float64) * pixel_area_m2
    tolerance = config["acceptance"]
    require(
        np.allclose(
            reintegrated,
            arrays["integrated_flux_w"],
            rtol=tolerance["map_native_flux_relative_tolerance"],
            atol=tolerance["map_native_flux_absolute_tolerance_w"],
        ),
        "flat map integration differs",
    )
    require(
        np.allclose(
            arrays["integrated_flux_w"],
            arrays["native_radiometric_flux_w"],
            rtol=tolerance["map_native_flux_relative_tolerance"],
            atol=tolerance["map_native_flux_absolute_tolerance_w"],
        ),
        "flat native integration differs",
    )
    require(np.all(arrays["integrated_flux_w"] > 0.0), "a flat layer has no signal")
    for file_record in summary["files"]:
        for layer in file_record["layers"]:
            index_matches = np.flatnonzero(
                (arrays["file_indices"] == layer["file_index"])
                & (arrays["layer_indices"] == layer["layer_index"])
            )
            require(index_matches.size == 1, "summary layer does not identify one flat record")
            index = int(index_matches[0])
            require(raw_names[index] == layer["name"], "summary layer name differs")
            close_float(layer["integrated_flux_w"], arrays["integrated_flux_w"][index], "summary integrated flux")
            close_float(layer["native_radiometric_flux_w"], arrays["native_radiometric_flux_w"][index], "summary native flux")

    def named_index(mode_id: str, layer_name: str) -> int:
        matches = [
            index
            for index, (mode, name) in enumerate(zip(mode_ids, raw_names, strict=True))
            if mode == mode_id and name == layer_name
        ]
        require(len(matches) == 1, f"name mapping differs for {mode_id}/{layer_name}")
        return matches[0]

    all_index = named_index("ALL_SOURCES", "All Sources")
    source_indices = [named_index("BY_SOURCE", source_id) for source_id in SOURCE_IDS]
    all_map = maps[all_index]
    source_maps = np.stack([maps[index] for index in source_indices]).astype(np.float32)
    source_sum = (source_maps[0] + source_maps[1]).astype(np.float32)
    difference = (all_map - source_sum).astype(np.float32)
    all_flux = float(arrays["integrated_flux_w"][all_index])
    all_native = float(arrays["native_radiometric_flux_w"][all_index])
    source_flux = arrays["integrated_flux_w"][source_indices]
    source_native = arrays["native_radiometric_flux_w"][source_indices]
    source_sum_flux = float(source_flux.sum(dtype=np.float64))
    difference_flux = all_flux - source_sum_flux

    final_path = artifact_by_role["camera_source_layer_probe_npz"][1]
    with np.load(final_path, allow_pickle=False) as payload:
        require(set(payload.files) == FINAL_FIELDS, "final NPZ field set differs")
        final = {name: payload[name].copy() for name in payload.files}
    float32_maps = (
        "all_sources_map_w_m2",
        "source_maps_w_m2",
        "source_sum_map_w_m2",
        "difference_map_w_m2",
    )
    for name in float32_maps:
        require(final[name].dtype == np.float32, f"final {name} dtype differs")
        require(np.all(np.isfinite(final[name])), f"final {name} is non-finite")
    require(final["all_sources_map_w_m2"].shape == (512, 612), "final aggregate shape differs")
    require(final["source_maps_w_m2"].shape == (2, 512, 612), "final source shape differs")
    require(final["source_sum_map_w_m2"].shape == (512, 612), "final sum shape differs")
    require(final["difference_map_w_m2"].shape == (512, 612), "final difference shape differs")
    require(np.all(final["all_sources_map_w_m2"] >= 0.0), "final aggregate is negative")
    require(np.all(final["source_maps_w_m2"] >= 0.0), "final source map is negative")
    require(np.all(final["source_sum_map_w_m2"] >= 0.0), "final source sum is negative")
    require(np.array_equal(final["all_sources_map_w_m2"], all_map), "final aggregate map differs")
    require(np.array_equal(final["source_maps_w_m2"], source_maps), "final canonical source maps differ")
    require(np.array_equal(final["source_sum_map_w_m2"], source_sum), "final source sum differs")
    require(np.array_equal(final["difference_map_w_m2"], difference), "final difference map differs")
    scalar_flux_fields = (
        "all_sources_integrated_flux_w",
        "all_sources_native_flux_w",
        "source_sum_integrated_flux_w",
        "difference_integrated_flux_w",
    )
    for name in scalar_flux_fields:
        require(final[name].shape == () and final[name].dtype == np.float64, f"final {name} schema differs")
        require(math.isfinite(float(final[name])), f"final {name} is non-finite")
    require(final["source_integrated_flux_w"].shape == (2,) and final["source_integrated_flux_w"].dtype == np.float64, "final source flux schema differs")
    require(final["source_native_flux_w"].shape == (2,) and final["source_native_flux_w"].dtype == np.float64, "final source native schema differs")
    close_float(final["all_sources_integrated_flux_w"], all_flux, "final aggregate flux")
    close_float(final["all_sources_native_flux_w"], all_native, "final aggregate native flux")
    require(np.array_equal(final["source_integrated_flux_w"], source_flux), "final source flux differs")
    require(np.array_equal(final["source_native_flux_w"], source_native), "final source native flux differs")
    close_float(final["source_sum_integrated_flux_w"], source_sum_flux, "final source sum flux")
    close_float(final["difference_integrated_flux_w"], difference_flux, "final difference flux")
    require(final["source_ids"].dtype.kind == "U" and final["source_ids"].astype(str).tolist() == list(SOURCE_IDS), "final source IDs differ")
    require(final["source_polarizer_angles_deg"].dtype == np.int16 and final["source_polarizer_angles_deg"].tolist() == [135, 45], "final source angles differ")
    require(final["units"].dtype.kind == "U" and str(final["units"].item()) == "W/m^2", "final units differ")
    require(
        final["native_xmp_to_camera_raster_transform"].dtype.kind == "U"
        and str(final["native_xmp_to_camera_raster_transform"].item()) == "horizontal_flip",
        "final native transform differs",
    )
    camera = audit["camera"]
    require(final["pixel_size_mm"].shape == (2,) and final["pixel_size_mm"].dtype == np.float64, "final pixel size schema differs")
    require(final["sensor_bounds_mm"].shape == (4,) and final["sensor_bounds_mm"].dtype == np.float64, "final bounds schema differs")
    require(np.array_equal(final["pixel_size_mm"], arrays["pixel_size_mm"][0]), "final pixel size differs")
    require(np.array_equal(final["sensor_bounds_mm"], arrays["bounds_mm"][0]), "final bounds differ")
    require(final["intrinsics_render_px"].shape == (3, 3) and final["intrinsics_render_px"].dtype == np.float64, "final intrinsics schema differs")
    require(final["camera_origin_world_mm"].shape == (3,) and final["camera_origin_world_mm"].dtype == np.float64, "final origin schema differs")
    require(final["camera_axes_world"].shape == (3, 3) and final["camera_axes_world"].dtype == np.float64, "final axes schema differs")
    require(np.array_equal(final["intrinsics_render_px"], np.asarray(camera["intrinsics_render_px"])), "final intrinsics differ")
    require(np.array_equal(final["camera_origin_world_mm"], np.asarray(camera["origin_world_mm"])), "final origin differs")
    require(
        np.array_equal(
            final["camera_axes_world"],
            np.asarray([camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]]),
        ),
        "final camera axes differ",
    )
    final_source_sum_integral = float(source_sum.sum(dtype=np.float64) * pixel_area_m2)
    require(
        math.isclose(
            final_source_sum_integral,
            source_sum_flux,
            rel_tol=tolerance["map_native_flux_relative_tolerance"],
            abs_tol=tolerance["map_native_flux_absolute_tolerance_w"],
        ),
        "final source-sum map integration differs",
    )

    integrated_relative_difference = abs(difference_flux) / all_flux
    all64 = all_map.astype(np.float64)
    sum64 = source_sum.astype(np.float64)
    symmetric_l1 = float(
        np.abs(all64 - sum64).sum(dtype=np.float64)
        / (0.5 * (np.abs(all64).sum(dtype=np.float64) + np.abs(sum64).sum(dtype=np.float64)))
    )
    union = (all64 > 0.0) | (sum64 > 0.0)
    union_correlation = float(np.corrcoef(all64[union], sum64[union])[0, 1])
    require(math.isfinite(union_correlation), "recomputed union correlation is non-finite")
    quantitative = audit["quantitative_validation"]
    require(quantitative["native_xmp_to_camera_raster_transform"] == "horizontal_flip", "audit transform differs")
    require(quantitative["all_sources_layer_name"] == "All Sources", "audit aggregate name differs")
    require(quantitative["observed_by_source_layer_order"] == raw_names[1:], "audit observed source order differs")
    require(quantitative["canonical_source_order"] == list(SOURCE_IDS), "audit canonical source order differs")
    require(quantitative["canonical_source_record_indices"] == source_indices, "audit name mapping differs")
    close_float(quantitative["all_sources_integrated_flux_w"], all_flux, "audit aggregate flux")
    close_float(quantitative["all_sources_native_flux_w"], all_native, "audit aggregate native")
    require(np.allclose(quantitative["source_integrated_flux_w"], source_flux, rtol=1e-14, atol=1e-15), "audit source flux differs")
    require(np.allclose(quantitative["source_native_flux_w"], source_native, rtol=1e-14, atol=1e-15), "audit source native differs")
    close_float(quantitative["source_sum_integrated_flux_w"], source_sum_flux, "audit source sum")
    close_float(quantitative["difference_integrated_flux_w"], difference_flux, "audit difference flux")
    close_float(
        quantitative["all_sources_to_source_sum_integrated_relative_difference"],
        integrated_relative_difference,
        "audit integrated relative difference",
    )
    close_float(
        quantitative["map_symmetric_normalized_l1_difference_diagnostic"],
        symmetric_l1,
        "audit map L1 diagnostic",
    )
    close_float(
        quantitative["map_union_pearson_correlation_diagnostic"],
        union_correlation,
        "audit map correlation diagnostic",
    )
    require(quantitative["map_union_pixel_count"] == int(np.count_nonzero(union)), "audit union count differs")
    require(
        quantitative["positive_pixel_count_by_canonical_source"]
        == [int(np.count_nonzero(image > 0.0)) for image in source_maps],
        "audit source support differs",
    )
    require(quantitative["solver_seeds_by_mode"] == dict(zip(MODE_IDS, seeds, strict=True)), "audit seeds differ")
    gate_limit = tolerance[
        "maximum_all_sources_to_source_sum_integrated_relative_difference"
    ]
    require(integrated_relative_difference <= gate_limit, "integrated sum smoke gate failed")
    gates = {gate["gate"]: gate for gate in quantitative["acceptance_gates"]}
    require(
        set(gates)
        == {
            "all_native_layers_have_positive_integrated_signal",
            "map_to_native_flux_integration",
            "all_sources_to_source_sum_integrated_relative_difference",
        },
        "acceptance gate set differs",
    )
    require(all(gate["status"] == "passed" for gate in gates.values()), "an audit gate did not pass")
    close_float(
        gates["all_sources_to_source_sum_integrated_relative_difference"]["observed"],
        integrated_relative_difference,
        "sum-gate observation",
    )
    require(
        gates["all_sources_to_source_sum_integrated_relative_difference"]["threshold"]
        == gate_limit,
        "sum-gate threshold differs",
    )
    maximum_native_relative_difference = float(
        np.max(
            np.abs(arrays["integrated_flux_w"] - arrays["native_radiometric_flux_w"])
            / arrays["native_radiometric_flux_w"]
        )
    )
    close_float(
        gates["map_to_native_flux_integration"]["observed_maximum_relative_difference"],
        maximum_native_relative_difference,
        "native integration gate",
    )

    tree_digest = hashlib.sha256()
    for relative in observed_inventory:
        path = package / relative
        tree_digest.update(relative.encode("utf-8"))
        tree_digest.update(b"\0")
        tree_digest.update(str(path.stat().st_size).encode("ascii"))
        tree_digest.update(b"\0")
        tree_digest.update(sha256(path).encode("ascii"))
        tree_digest.update(b"\n")
    return {
        "inputs": {
            "config": {"path": repository_relative(config_path), "sha256": sha256(config_path)},
            "audit": {"path": repository_relative(audit_path), "sha256": sha256(audit_path)},
            "runner": {"path": repository_relative(RUNNER), "sha256": sha256(RUNNER)},
            "extractor": {
                "path": repository_relative(implementation_paths["extractor"]),
                "sha256": sha256(implementation_paths["extractor"]),
            },
        },
        "claim_boundaries_checked": sorted(expected_evidence),
        "package": {
            "path": repository_relative(package),
            "file_count": len(observed_inventory),
            "tree_sha256": tree_digest.hexdigest(),
            "tree_hash_convention": (
                "SHA-256 over sorted UTF-8 records relative_path NUL file_size NUL "
                "repository-normalized-file-sha256 LF"
            ),
        },
        "observed_layer_semantics": expected_observed,
        "quantitative_validation": {
            "all_sources_integrated_flux_w": all_flux,
            "source_integrated_flux_w": source_flux.tolist(),
            "source_sum_integrated_flux_w": source_sum_flux,
            "integrated_relative_difference": integrated_relative_difference,
            "map_symmetric_normalized_l1_diagnostic": symmetric_l1,
            "map_union_pearson_correlation_diagnostic": union_correlation,
            "solver_seeds_by_mode": dict(zip(MODE_IDS, seeds, strict=True)),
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
        "validation_id": "polycamera-v7-camera-source-layer-probe-validation-v1",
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
    try:
        output_path.relative_to(SPEOS_ROOT.resolve())
    except ValueError as exc:
        raise RuntimeError("validation output must be inside the Speos directory") from exc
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
