#!/usr/bin/env python3
"""Independently validate the four-case TT03 camera polarization matrix."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from contextlib import contextmanager
import hashlib
import html as html_module
import io
import json
import math
import os
from pathlib import Path
import platform
import re
import struct
import tempfile
from typing import Any, Iterator
import zipfile
import zlib

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt03_camera_polarization_matrix_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_tt03_camera_polarization_matrix_results_v1.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_tt03_camera_polarization_matrix_validation_v1.json"
RUNNER = SIMULATION_ROOT / "run_pyspeos_v7_tt03_camera_polarization_matrix.py"
EXTRACTOR = SIMULATION_ROOT / "extract_speos_camera_source_layer_matrix.py"

EXPECTED_CONFIG_SHA256 = "1a772245a04093ac0083a4d41bb9ba7898f32fc87592f96de1a907e7b600fc8b"
EXPECTED_EXTRACTOR_SHA256 = "2022178624095c0af288e59cecc6a21d70ba6054ccfae1287bd32e08726bc9f6"
# Updated only after the runner is finalized. This one-way binding avoids a hash cycle.
EXPECTED_RUNNER_SHA256 = "77f864ca66dd5e27ddda23b44ebdd977e0a4e7ce58d0bc0839ffc781bfce24cb"

TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
TREE_HASH_CONVENTION = (
    "SHA-256 over sorted UTF-8 records relative_path NUL file_size NUL "
    "repository-normalized-file-sha256 LF"
)
TERMINAL_STAGE = "camera_polarization_matrix_validated_and_packaged"
CASE_IDS = (
    "TT03_S0_A000_S1_A090",
    "TT03_S0_A045_S1_A135",
    "TT03_S0_A090_S1_A000",
    "TT03_S0_A135_S1_A045",
)
SOURCE_POLARIZER_ANGLES_DEG = ((0, 90), (45, 135), (90, 0), (135, 45))
DETECTOR_STATE_IDS = ("NONE", "DA000", "DA045", "DA090", "DA135")
SOURCE_FEATURE_NAMES = ("SOURCE_SPOT_0_POLARIZED", "SOURCE_SPOT_90_POLARIZED")
BASE_SOURCE_IDS = ("SOURCE_SPOT_0", "SOURCE_SPOT_90")
CANONICAL_ANGLES = (0, 45, 90, 135)
CANONICAL_STATE_IDS = ("DA090", "DA045", "DA000", "DA135")
RAW_FIELDS = (
    "polarization_case_ids",
    "source_polarizer_angles_deg",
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
SINGLE_CASE_FIELDS = RAW_FIELDS[2:]
SINGLE_CASE_AXES = {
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
MATRIX_AXES = {
    "polarization_case_ids": ["polarization_case"],
    "source_polarizer_angles_deg": ["polarization_case", "source_feature"],
    "detector_state_ids": ["detector_state"],
    "source_feature_names": ["source_feature"],
    "native_layer_names": ["polarization_case", "detector_state", "source_feature"],
    "maps_w_m2": [
        "polarization_case",
        "detector_state",
        "source_feature",
        "pixel_y",
        "pixel_x",
    ],
    "bounds_mm": [
        "polarization_case",
        "detector_state",
        "source_feature",
        "x_min_x_max_y_min_y_max",
    ],
    "pixel_size_mm": ["polarization_case", "detector_state", "source_feature", "x_y"],
    "integrated_flux_w": ["polarization_case", "detector_state", "source_feature"],
    "native_radiometric_flux_w": ["polarization_case", "detector_state", "source_feature"],
    "separation_modes": ["polarization_case", "detector_state"],
    "source_paths": ["polarization_case", "detector_state"],
}
FINAL_FIELDS = (
    "polarization_case_ids",
    "source_feature_names",
    "detector_state_ids",
    "canonical_analyzer_angles_deg",
    "detector_state_for_canonical_angle",
    "bounds_mm",
    "pixel_size_mm",
    "source_sum_integrated_flux_w",
    "per_source_stokes_s0_w_m2",
    "per_source_stokes_s1_w_m2",
    "per_source_stokes_s2_w_m2",
    "source_summed_stokes_s0_w_m2",
    "source_summed_stokes_s1_w_m2",
    "source_summed_stokes_s2_w_m2",
    "per_source_integrated_stokes_w",
    "per_source_integrated_linear_dolp",
    "per_source_positive_s0_pixel_count",
    "per_source_physicality_violation_pixel_count",
    "per_source_physicality_violation_fraction",
    "source_summed_integrated_stokes_w",
    "source_summed_integrated_linear_dolp",
    "source_summed_positive_s0_pixel_count",
    "source_summed_physicality_violation_pixel_count",
    "source_summed_physicality_violation_fraction",
    "anchor_repeat_case_index",
    "anchor_reference_integrated_flux_w",
    "anchor_repeat_integrated_flux_relative_difference",
    "anchor_repeat_map_symmetric_normalized_l1_difference",
    "anchor_repeat_map_union_pearson_correlation",
    "anchor_repeat_map_union_pearson_correlation_defined",
    "anchor_reference_integrated_linear_dolp",
    "anchor_repeat_integrated_dolp_absolute_difference",
    "anchor_reference_physicality_violation_fraction",
    "anchor_repeat_physicality_violation_fraction_absolute_difference",
    "anchor_repeat_strong_flux_gate_passed",
    "anchor_repeat_weak_flux_gate_passed",
    "anchor_repeat_integrated_dolp_gate_passed",
    "anchor_repeat_physicality_gate_passed",
    "anchor_repeat_all_quantitative_gates_passed",
)
COMPLETED_CASE_FIELDS = {
    "solve_ordinal",
    "case_index",
    "polarization_case_id",
    "source_polarizer_angles_deg",
    "detector_state_index",
    "detector_state_id",
    "camera_angle_deg",
    "execution_status",
    "source_feature_names",
    "camera_layer_configuration",
    "artifacts",
    "solver_job_state",
    "context_import",
    "png",
    "hdr_preview",
    "irradiance_xmp",
    "camera_xmp",
    "solver_report",
    "material_provenance",
    "duration_seconds",
}
XMP_SIGNATURE = b"YYZOPTIS - newXMP file v"
WHOLE_RUN_LOCK_SCHEMA = "polycamera-v7-tt03-camera-polarization-matrix-whole-run-lock-v1"
CONTEXT_MATERIAL_BYTES = (
    b"OPTIS - Simple scattering surface file v2.0\r\n"
    b"PolyCamera source-layer anchor context black absorber\r\n"
    b"Reflection\r\n"
    b"100 0 0 25\r\n"
)


def require(condition: Any, message: str) -> None:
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
    require(type(payload) is dict, f"JSON root is not an object: {path}")
    return payload


def loads_strict(text: str, label: str) -> dict[str, Any]:
    payload = json.loads(
        text,
        object_pairs_hook=_strict_object,
        parse_constant=_reject_json_constant,
    )
    require(type(payload) is dict, f"{label} JSON root is not an object")
    finite_tree(payload, label)
    return payload


def exact_int(value: Any, label: str) -> int:
    require(type(value) is int, f"{label} is not an exact JSON integer")
    return value


def exact_number(value: Any, label: str) -> int | float:
    require(type(value) in {int, float}, f"{label} is not an exact JSON number")
    require(type(value) is int or math.isfinite(value), f"{label} is non-finite")
    return value


def exact_keys(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, f"{label} schema differs")
    return value


def exact_tree_equal(observed: Any, expected: Any) -> bool:
    if type(observed) is not type(expected):
        return False
    if type(expected) is dict:
        return set(observed) == set(expected) and all(
            exact_tree_equal(observed[key], value) for key, value in expected.items()
        )
    if type(expected) is list:
        return len(observed) == len(expected) and all(
            exact_tree_equal(left, right)
            for left, right in zip(observed, expected, strict=True)
        )
    return observed == expected


def require_exact_tree(observed: Any, expected: Any, label: str) -> None:
    require(exact_tree_equal(observed, expected), f"{label} differs")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    require(not path.is_symlink() and not path.is_dir(), f"validation output is symbolic or a directory: {path}")
    if temporary.exists() or temporary.is_symlink():
        require(
            temporary.is_file() and not temporary.is_symlink(),
            f"validation temporary path is not a real file: {temporary}",
        )
        temporary.unlink()
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def raw_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_file(path: Path) -> dict[str, Any]:
    require(path.is_file() and not path.is_symlink(), f"snapshot input is missing or symbolic: {path}")
    resolved = path.resolve()
    before = resolved.stat()
    descriptor = os.open(resolved, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        opened = os.fstat(descriptor)
        digest = hashlib.sha256()
        while True:
            block = os.read(descriptor, 1024 * 1024)
            if not block:
                break
            digest.update(block)
    finally:
        os.close(descriptor)
    after = resolved.stat()
    identity = (int(opened.st_dev), int(opened.st_ino))
    require(identity != (0, 0), f"snapshot input identity is unusable: {resolved}")
    require(
        identity
        == (int(before.st_dev), int(before.st_ino))
        == (int(after.st_dev), int(after.st_ino))
        and opened.st_size == before.st_size == after.st_size,
        f"snapshot input changed while hashing: {resolved}",
    )
    return {
        "path": str(resolved),
        "device": identity[0],
        "inode": identity[1],
        "file_size": int(opened.st_size),
        "sha256": digest.hexdigest(),
        "hash_convention": "raw bytes",
    }


def whole_run_lock_path() -> Path:
    protected = [
        DEFAULT_AUDIT.with_name(DEFAULT_AUDIT.name + ".tmp"),
        DEFAULT_AUDIT,
        DEFAULT_OUTPUT.with_name(DEFAULT_OUTPUT.name + ".tmp"),
        DEFAULT_OUTPUT,
        SPEOS_ROOT / "results" / "v7_tt03_camera_polarization_matrix_v1",
    ]
    canonical = [
        os.path.normcase(os.path.normpath(str(path.resolve()))) for path in protected
    ]
    binding = hashlib.sha256(
        (WHOLE_RUN_LOCK_SCHEMA + "\n" + "\n".join(canonical)).encode("utf-8")
    ).hexdigest()
    return Path(tempfile.gettempdir()).resolve() / f"{binding}.polycamera-whole-run.lock"


@contextmanager
def validation_whole_run_lock() -> Iterator[None]:
    lock_path = whole_run_lock_path()
    require(not lock_path.is_symlink(), f"whole-run lock path is symbolic: {lock_path}")
    if os.name == "nt":
        try:
            import msvcrt
        except ImportError as error:
            raise RuntimeError("msvcrt whole-run lock backend is unavailable") from error
        backend = msvcrt
    elif os.name == "posix":
        try:
            import fcntl
        except ImportError as error:
            raise RuntimeError("fcntl whole-run lock backend is unavailable") from error
        backend = fcntl
    else:
        raise RuntimeError(f"whole-run advisory locking is unavailable on {os.name!r}")
    descriptor = os.open(
        lock_path,
        os.O_CREAT
        | os.O_RDWR
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    locked = False
    try:
        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b"\0")
            os.fsync(descriptor)
        os.lseek(descriptor, 0, os.SEEK_SET)
        try:
            if os.name == "nt":
                backend.locking(descriptor, backend.LK_NBLCK, 1)
            else:
                backend.flock(descriptor, backend.LOCK_EX | backend.LOCK_NB)
        except (OSError, PermissionError) as error:
            raise RuntimeError(f"matrix whole-run lock is already held: {lock_path}") from error
        locked = True
        yield
    finally:
        if locked:
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                if os.name == "nt":
                    backend.locking(descriptor, backend.LK_UNLCK, 1)
                else:
                    backend.flock(descriptor, backend.LOCK_UN)
            finally:
                os.close(descriptor)
        else:
            os.close(descriptor)


def repository_path(relative: str, label: str) -> Path:
    require(type(relative) is str, f"{label} path is not a string")
    candidate = Path(relative)
    require(not candidate.is_absolute(), f"{label} must be repository-relative")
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
    return relative.as_posix()


def merged_json_config(path: Path, ancestors: tuple[Path, ...] = ()) -> dict[str, Any]:
    resolved = path.resolve()
    require(resolved not in ancestors, f"config inheritance cycle: {resolved}")
    override = load_json(resolved)
    base_record = override.pop("base_config", None)
    if base_record is None:
        return override
    base_path = repository_path(base_record, "base inherited config")
    require(base_path.is_file(), f"base inherited config is missing: {base_path}")

    def merge(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        result = dict(base)
        for key, value in update.items():
            if type(value) is dict and type(result.get(key)) is dict:
                result[key] = merge(result[key], value)
            else:
                result[key] = value
        return result

    return merge(merged_json_config(base_path, (*ancestors, resolved)), override)


def expected_asset_paths(config: dict[str, Any], package: Path) -> dict[str, Path]:
    dependencies = {
        name: repository_path(relative, f"matrix dependency {name}")
        for name, relative in config["dependencies"].items()
    }
    implementations = {
        name: repository_path(relative, f"matrix implementation {name}")
        for name, relative in config["implementation_files"].items()
    }
    anchor_config = load_json(dependencies["anchor_config_v1"])
    glass_config_path = repository_path(
        anchor_config["dependencies"]["glass_bridge_config_v8"],
        "glass bridge v8 config",
    )
    glass_config = merged_json_config(glass_config_path)
    glass_dependencies = {
        name: repository_path(relative, f"merged glass dependency {name}")
        for name, relative in glass_config["dependencies"].items()
    }
    installed = glass_config["installed_assets"]
    installed_paths = {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            f"parameter_{name}": Path(path).resolve()
            for name, path in installed["parameter_files"].items()
        },
    }
    paths = {
        "matrix:config": DEFAULT_CONFIG.resolve(),
        "scene:config:glass_bridge_v8": glass_config_path,
        **{
            f"matrix:dependency:{name}": path
            for name, path in sorted(dependencies.items())
        },
        **{
            f"matrix:implementation:{name}": path
            for name, path in sorted(implementations.items())
        },
        **{
            f"scene:dependency:{name}": path
            for name, path in sorted(glass_dependencies.items())
        },
        **{
            f"runtime:helper:{name}": SIMULATION_ROOT / filename
            for name, filename in {
                "camera_glass_bridge": "run_pyspeos_v7_camera_glass_bridge.py",
                "camera_imaging_smoke": "run_pyspeos_v7_camera_imaging_smoke.py",
                "camera_source_layer_probe": "run_pyspeos_v7_camera_source_layer_probe.py",
                "l0_matrix": "run_pyspeos_v7_l0_matrix.py",
                "dual_spot_polarization": "run_pyspeos_v7_tt03_dual_spot_polarization.py",
            }.items()
        },
        "installed:plugin_sop": installed_paths["plugin_sop"],
        "installed:viewer_python": installed_paths["viewer_python"],
        **{
            f"installed:parameter:{name.removeprefix('parameter_')}": path
            for name, path in sorted(installed_paths.items())
            if name.startswith("parameter_")
        },
        **{
            f"installed:viewer_runtime:{name}": Path(record["path"]).resolve()
            for name, record in sorted(
                config["extractor_contract"]["viewer_runtime_files"].items()
            )
        },
    }
    unique: dict[str, Path] = {}
    seen: set[Path] = set()
    for label, path in paths.items():
        resolved = path.resolve()
        if resolved not in seen:
            unique[label] = resolved
            seen.add(resolved)
    context_material = (package / config["outputs"]["context_material"]).resolve()
    require(context_material not in seen, "context material aliases a static producer asset")
    unique["package:context_material"] = context_material
    return unique


def validate_asset_snapshot_map(
    snapshots: Any, expected_paths: dict[str, Path]
) -> None:
    require(type(snapshots) is dict, "asset snapshots are not an object")
    require(set(snapshots) == set(expected_paths), "asset snapshot label set differs")
    for label, expected_path in expected_paths.items():
        require_exact_tree(
            snapshots[label],
            snapshot_file(expected_path),
            f"asset snapshot {label}",
        )


def require_no_symbolic_components(path: Path, root: Path, label: str) -> None:
    relative = path.relative_to(root)
    cursor = root
    for part in relative.parts:
        cursor /= part
        require(not cursor.is_symlink(), f"{label} has a symbolic path component: {cursor}")


def finite_tree(value: Any, label: str) -> None:
    if type(value) is dict:
        for key, child in value.items():
            finite_tree(child, f"{label}.{key}")
    elif type(value) is list:
        for index, child in enumerate(value):
            finite_tree(child, f"{label}[{index}]")
    elif type(value) is float:
        require(math.isfinite(value), f"{label} is non-finite")


def artifact_metadata(path: Path, role: str) -> dict[str, Any]:
    require(path.is_file(), f"artifact is missing: {path}")
    return {
        "path": repository_relative(path),
        "role": role,
        "file_size": path.stat().st_size,
        "sha256": sha256(path),
    }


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
    for case_index, case_id in enumerate(CASE_IDS):
        for state_id in DETECTOR_STATE_IDS:
            for filename, suffix in kinds:
                records.append(
                    {
                        "path": f"cases/{case_id}/{state_id}/{filename}",
                        "role": f"matrix_{case_index:02d}_{state_id.lower()}_{suffix}",
                    }
                )
    records.extend(
        [
            {
                "path": "camera_source_layer_matrix_float32.npz",
                "role": "source_layer_matrix_extractor_npz",
            },
            {
                "path": "camera_source_layer_matrix_summary.json",
                "role": "source_layer_matrix_extractor_summary",
            },
            {
                "path": "camera_polarization_matrix_float32.npz",
                "role": "camera_polarization_matrix_final_npz",
            },
        ]
    )
    return records


def final_npz_stage_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.stage")


def validate_config_contract(config: dict[str, Any]) -> None:
    require(config.get("manifest_id") == "polycamera-v7-tt03-camera-polarization-matrix-config-v1", "config manifest differs")
    require(exact_int(config.get("schema_version"), "config schema_version") == 1, "config schema differs")
    require(config.get("audit_id") == "polycamera-v7-tt03-camera-polarization-matrix-results-v1", "config audit ID differs")
    require(config.get("ansys_release") == "261", "ANSYS release differs")
    expected_cases = [
        {
            "case_index": index,
            "case_id": case_id,
            "source_polarizer_angles_deg": list(angles),
            "validation_scope": (
                "anchor_repeat_quantitative_gates"
                if index == 3
                else "structural_and_physical_diagnostics_only"
            ),
        }
        for index, (case_id, angles) in enumerate(
            zip(CASE_IDS, SOURCE_POLARIZER_ANGLES_DEG, strict=True)
        )
    ]
    require_exact_tree(config.get("polarization_cases"), expected_cases, "polarization cases")
    require(
        [record.get("state_id") for record in config.get("detector_states", [])]
        == list(DETECTOR_STATE_IDS),
        "detector-state order differs",
    )
    require(
        type(config.get("detector_states")) is list
        and len(config["detector_states"]) == len(DETECTOR_STATE_IDS),
        "detector-state records differ",
    )
    for state_index, record in enumerate(config["detector_states"]):
        require(
            exact_int(record.get("state_index"), f"detector state {state_index} index")
            == state_index,
            f"detector state {state_index} index differs",
        )
    require_exact_tree(
        config.get("solve_order"),
        {
            "flattening": "case-major/state-major",
            "ordered_case_ids": list(CASE_IDS),
            "ordered_detector_state_ids": list(DETECTOR_STATE_IDS),
        },
        "solve order",
    )
    require_exact_tree(
        config.get("expected_detector_state_to_camera_angle_deg"),
        {"DA000": 90, "DA045": 45, "DA090": 0, "DA135": 135},
        "detector mapping",
    )
    require_exact_tree(
        config.get("camera_frame_dofp_tile_deg"), [[90, 45], [135, 0]], "DoFP tile"
    )
    require_exact_tree(
        config.get("solver"),
        {
            "simulation_type": "inverse",
            "compute_backend": "cpu",
            "stop_condition_passes": 4096,
            "number_of_gathering_rays_per_source": 16,
            "threads": 16,
            "splitting": False,
            "max_impacts": 20,
            "expected_ray_tracer_precision": "Double",
        },
        "solver contract",
    )
    acceptance = config["acceptance"]
    for key in (
        "expected_solve_count",
        "expected_source_layer_count",
        "expected_positive_source_layer_count",
        "expected_width_px",
        "expected_height_px",
        "expected_context_body_count",
        "expected_context_face_count",
        "expected_context_triangle_count",
        "expected_baseline_scene_body_count",
        "expected_baseline_scene_face_count",
        "expected_baseline_scene_triangle_count",
        "expected_analyzer_scene_body_count",
        "expected_analyzer_scene_face_count",
        "expected_analyzer_scene_triangle_count",
        "maximum_solver_errors",
        "expected_xmp_measure_type",
        "expected_xmp_sensor_type",
    ):
        exact_int(acceptance[key], f"acceptance {key}")
    require(
        exact_int(acceptance["expected_solve_count"], "expected solve count") == 20
        and exact_int(acceptance["expected_source_layer_count"], "expected source-layer count") == 40
        and exact_int(acceptance["expected_positive_source_layer_count"], "expected positive source-layer count") == 40
        and exact_int(acceptance["expected_width_px"], "expected width") == 612
        and exact_int(acceptance["expected_height_px"], "expected height") == 512,
        "solve, source-layer, or raster contract differs",
    )
    require(
        acceptance["require_unique_new_seeds"] is True
        and acceptance["require_new_seeds_disjoint_from_anchor"] is True
        and acceptance["require_new_seeds_disjoint_from_v8"] is True,
        "seed independence requirements differ",
    )
    require_exact_tree(config["extractor_contract"]["expected_npz_fields"], list(RAW_FIELDS), "raw NPZ fields")
    require_exact_tree(config["final_npz_contract"]["field_order"], list(FINAL_FIELDS), "final NPZ fields")
    require_exact_tree(
        [record["name"] for record in config["final_npz_contract"]["fields"]],
        list(FINAL_FIELDS),
        "final NPZ schema order",
    )
    outputs = config["outputs"]
    require(exact_int(outputs["expected_package_file_count"], "package count") == 104, "package count differs")
    require_exact_tree(outputs["package_inventory"], expected_inventory_records(), "104-file inventory")


def png_rgb16(path: Path) -> tuple[np.ndarray, dict[str, int]]:
    payload = path.read_bytes()
    require(payload[:8] == b"\x89PNG\r\n\x1a\n", f"not a PNG: {path}")
    offset = 8
    header: tuple[int, int, int, int, int, int, int] | None = None
    compressed = bytearray()
    ended = False
    idat_seen = False
    idat_ended = False
    chunk_index = 0
    while offset < len(payload):
        require(offset + 12 <= len(payload), f"truncated PNG chunk: {path}")
        length = struct.unpack(">I", payload[offset : offset + 4])[0]
        chunk_type = payload[offset + 4 : offset + 8]
        end = offset + 12 + length
        require(len(chunk_type) == 4 and end <= len(payload), f"truncated PNG payload: {path}")
        chunk = payload[offset + 8 : offset + 8 + length]
        observed_crc = struct.unpack(">I", payload[offset + 8 + length : end])[0]
        require(observed_crc == (zlib.crc32(chunk_type + chunk) & 0xFFFFFFFF), f"PNG CRC differs: {path}")
        offset = end
        if chunk_type == b"IHDR":
            require(chunk_index == 0 and header is None and length == 13, f"invalid PNG IHDR: {path}")
            header = struct.unpack(">IIBBBBB", chunk)
        elif chunk_type == b"IDAT":
            require(header is not None and not idat_ended, f"noncontiguous PNG IDAT: {path}")
            idat_seen = True
            compressed.extend(chunk)
        elif chunk_type == b"IEND":
            require(header is not None and idat_seen and length == 0, f"invalid PNG IEND: {path}")
            ended = True
            break
        else:
            if idat_seen:
                idat_ended = True
            require(chunk_type[0] & 0x20, f"unsupported critical PNG chunk {chunk_type!r}: {path}")
        chunk_index += 1
    require(header is not None and ended and offset == len(payload), f"incomplete PNG: {path}")
    width, height, depth, color, compression, filtering, interlace = header
    require((depth, color, compression, filtering, interlace) == (16, 2, 0, 0, 0), f"PNG encoding differs: {header}")
    bytes_per_pixel = 6
    stride = width * bytes_per_pixel
    expected_size = height * (stride + 1)
    inflater = zlib.decompressobj()
    raw = inflater.decompress(bytes(compressed), expected_size + 1) + inflater.flush()
    require(
        inflater.eof
        and not inflater.unused_data
        and not inflater.unconsumed_tail
        and len(raw) == expected_size,
        f"PNG compressed stream differs: {path}",
    )
    decoded = bytearray(height * stride)
    previous = bytearray(stride)
    source_offset = 0
    for row_index in range(height):
        filter_type = raw[source_offset]
        source_offset += 1
        require(filter_type in {0, 1, 2, 3, 4}, f"unsupported PNG filter: {filter_type}")
        current = bytearray(raw[source_offset : source_offset + stride])
        source_offset += stride
        for byte_index in range(stride):
            left = current[byte_index - bytes_per_pixel] if byte_index >= bytes_per_pixel else 0
            above = previous[byte_index]
            upper_left = previous[byte_index - bytes_per_pixel] if byte_index >= bytes_per_pixel else 0
            if filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = above
            elif filter_type == 3:
                predictor = (left + above) // 2
            elif filter_type == 4:
                estimate = left + above - upper_left
                distances = (abs(estimate - left), abs(estimate - above), abs(estimate - upper_left))
                predictor = (left, above, upper_left)[distances.index(min(distances))]
            else:
                predictor = 0
            current[byte_index] = (current[byte_index] + predictor) & 0xFF
        start = row_index * stride
        decoded[start : start + stride] = current
        previous = current
    pixels = np.frombuffer(decoded, dtype=">u2").reshape((height, width, 3))
    require(np.any(pixels > 0), f"PNG contains no positive pixels: {path}")
    metadata = {
        "width_px": width,
        "height_px": height,
        "bit_depth": depth,
        "color_type": color,
        "compression_method": compression,
        "filter_method": filtering,
        "interlace_method": interlace,
    }
    return pixels, metadata


def radiance_hdr_rgb(path: Path) -> np.ndarray:
    payload = path.read_bytes()
    offset = 0

    def line() -> bytes:
        nonlocal offset
        end = payload.find(b"\n", offset)
        require(end >= 0, f"truncated Radiance HDR header: {path}")
        value = payload[offset:end].rstrip(b"\r")
        offset = end + 1
        return value

    require(line() in {b"#?RADIANCE", b"#?RGBE"}, f"not a Radiance HDR: {path}")
    format_count = 0
    while True:
        header_line = line()
        if not header_line:
            break
        format_count += int(header_line == b"FORMAT=32-bit_rle_rgbe")
    require(format_count == 1, f"unsupported Radiance HDR format: {path}")
    resolution = line().decode("ascii")
    match = re.fullmatch(r"([+-])Y\s+(\d+)\s+([+-])X\s+(\d+)", resolution)
    require(match is not None, f"unsupported Radiance HDR orientation: {resolution}")
    y_sign, height_text, x_sign, width_text = match.groups()
    height, width = int(height_text), int(width_text)
    require(8 <= width <= 32767 and height > 0, f"unsupported Radiance HDR dimensions: {width}x{height}")
    rgbe = np.empty((height, width, 4), dtype=np.uint8)
    for row in range(height):
        require(offset + 4 <= len(payload), f"truncated Radiance HDR scanline: {path}")
        marker = payload[offset : offset + 4]
        offset += 4
        require(marker[:2] == b"\x02\x02" and (marker[2] << 8 | marker[3]) == width, f"unsupported Radiance HDR scanline: {path}")
        channels = np.empty((4, width), dtype=np.uint8)
        for channel in range(4):
            column = 0
            while column < width:
                require(offset < len(payload), f"truncated Radiance HDR RLE data: {path}")
                count = payload[offset]
                offset += 1
                if count > 128:
                    run = count - 128
                    require(run > 0 and offset < len(payload) and column + run <= width, f"invalid Radiance HDR run: {path}")
                    channels[channel, column : column + run] = payload[offset]
                    offset += 1
                    column += run
                else:
                    require(count > 0 and offset + count <= len(payload) and column + count <= width, f"invalid Radiance HDR literal: {path}")
                    channels[channel, column : column + count] = np.frombuffer(payload[offset : offset + count], dtype=np.uint8)
                    offset += count
                    column += count
        rgbe[row] = channels.T
    require(offset == len(payload), f"Radiance HDR has trailing data: {path}")
    exponent = rgbe[:, :, 3].astype(np.int32)
    scale = np.zeros((height, width), dtype=np.float32)
    valid = exponent > 0
    scale[valid] = np.ldexp(1.0, exponent[valid] - 136)
    rgb = rgbe[:, :, :3].astype(np.float32) * scale[:, :, None]
    if y_sign == "+":
        rgb = rgb[::-1]
    if x_sign == "-":
        rgb = rgb[:, ::-1]
    integrated = float(np.sum(rgb[:, :, 0], dtype=np.float64))
    require(
        np.all(np.isfinite(rgb)) and math.isfinite(integrated) and integrated > 0.0,
        f"Radiance HDR signal is not positive and finite: {path}",
    )
    return rgb


def validate_xmp_payload(
    payload: bytes, kind: str, label: str, expected_filename: str | None = None
) -> dict[str, Any]:
    require(kind in {"camera", "irradiance"}, f"unsupported XMP kind: {kind}")
    require(
        len(payload) >= 64 and payload.startswith(XMP_SIGNATURE),
        f"{kind} XMP header differs: {label}",
    )
    version = struct.unpack_from("<f", payload, 24)[0]
    payload_size = struct.unpack_from("<I", payload, 28)[0]
    section_count = struct.unpack_from("<I", payload, 36)[0]
    record_type = struct.unpack_from("<I", payload, 40)[0]
    expected_type = 13 if kind == "camera" else 16
    cmf, flg = payload[56], payload[57]
    require(
        math.isclose(version, 10.3, rel_tol=0.0, abs_tol=1e-6),
        f"{kind} XMP version differs: {label}",
    )
    require(
        0 < payload_size < len(payload)
        and section_count == 1
        and record_type == expected_type,
        f"{kind} XMP structure differs: {label}",
    )
    require(
        payload[44:48] == b"\0\0\0\0"
        and cmf == 0x78
        and ((cmf << 8) | flg) % 31 == 0,
        f"{kind} XMP compressed header differs: {label}",
    )
    offset = 56
    stream_count = 0
    decompressed_size = 0

    def consume_stream(
        expected_size: int | None, retain: bool = False
    ) -> tuple[int, int, bytes | None]:
        limit = 16 * 1024 * 1024 if expected_size is None else expected_size
        require(
            0 <= limit <= 128 * 1024 * 1024,
            f"{kind} XMP member is too large: {label}",
        )
        inflater = zlib.decompressobj()
        position = offset
        produced = 0
        retained = bytearray() if retain else None
        while not inflater.eof:
            require(
                position < len(payload),
                f"{kind} XMP member is truncated: {label}",
            )
            end = min(position + 4096, len(payload))
            chunk = memoryview(payload)[position:end]
            output = inflater.decompress(chunk, limit - produced + 1)
            produced += len(output)
            if retained is not None:
                retained.extend(output)
            require(
                produced <= limit and not inflater.unconsumed_tail,
                f"{kind} XMP member exceeds its size: {label}",
            )
            consumed_chunk = len(chunk) - len(inflater.unused_data)
            require(
                consumed_chunk > 0,
                f"{kind} XMP member made no progress: {label}",
            )
            position += consumed_chunk
        tail = inflater.flush()
        produced += len(tail)
        if retained is not None:
            retained.extend(tail)
        consumed = position - offset
        require(
            inflater.eof
            and produced <= limit
            and consumed > 0
            and (expected_size is None or produced == expected_size),
            f"{kind} XMP compressed member differs: {label}",
        )
        return consumed, produced, None if retained is None else bytes(retained)

    consumed, produced, metadata_member = consume_stream(None, retain=True)
    require(
        produced > 0 and metadata_member is not None,
        f"{kind} XMP metadata member is empty: {label}",
    )
    require(
        len(metadata_member) >= 9,
        f"{kind} XMP metadata structure differs: {label}",
    )
    metadata_size, reserved = struct.unpack_from("<II", metadata_member)
    require(
        reserved == 0
        and 0 < metadata_size <= len(metadata_member) - 8
        and metadata_member[8 + metadata_size - 1] == 0,
        f"{kind} XMP metadata structure differs: {label}",
    )
    metadata_bytes = metadata_member[8 : 8 + metadata_size - 1]
    require(
        b"\0" not in metadata_bytes,
        f"{kind} XMP metadata contains an embedded NUL: {label}",
    )
    try:
        metadata_text = metadata_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RuntimeError(f"{kind} XMP metadata is not UTF-8: {label}") from error
    filename_lines = re.findall(r"(?m)^Filename:[^\r\n]*", metadata_text)
    require(
        len(filename_lines) == 1,
        f"{kind} XMP metadata must contain exactly one Filename line: {label}",
    )
    filename_match = re.fullmatch(
        r"Filename:\t\t([A-Za-z0-9][A-Za-z0-9_.-]*\.xmp)", filename_lines[0]
    )
    require(
        filename_match is not None,
        f"{kind} XMP embedded Filename is malformed: {label}",
    )
    embedded_filename = filename_match.group(1)
    if expected_filename is not None:
        require(
            type(expected_filename) is str,
            f"{kind} XMP expected Filename is not a string: {label}",
        )
        require(
            embedded_filename == expected_filename,
            f"{kind} XMP embedded Filename differs: {label}",
        )
    offset += consumed
    stream_count += 1
    decompressed_size += produced
    while offset < len(payload):
        require(
            offset + 8 <= len(payload),
            f"{kind} XMP member header is truncated: {label}",
        )
        member_type, expected_size = struct.unpack_from("<II", payload, offset)
        require(member_type > 0, f"{kind} XMP member type differs: {label}")
        offset += 8
        consumed, produced, _retained = consume_stream(expected_size)
        offset += consumed
        stream_count += 1
        decompressed_size += produced
    require(
        offset == len(payload) and stream_count > 1,
        f"{kind} XMP member layout differs: {label}",
    )
    return {
        "format_signature": XMP_SIGNATURE.decode("ascii"),
        "format_version": float(version),
        "record_type": record_type,
        "compressed_stream_count": stream_count,
        "decompressed_byte_count": decompressed_size,
        "embedded_filename": embedded_filename,
        "header_validated": True,
    }


def validate_xmp_file(
    path: Path, kind: str, expected_filename: str | None = None
) -> dict[str, Any]:
    payload = path.read_bytes()
    return {
        "path": repository_relative(path),
        "sha256": sha256(path),
        "file_size": len(payload),
        **validate_xmp_payload(payload, kind, str(path), expected_filename),
    }


def canonical_seed(seed: str) -> tuple[str, int]:
    require(type(seed) is str, "solver seed is not a string")
    match = re.fullmatch(r"0x([0-9a-f]+)", seed)
    require(
        match is not None,
        f"solver seed is not canonical lowercase hexadecimal: {seed!r}",
    )
    digits = match.group(1)
    require(
        digits == "0" or not digits.startswith("0"),
        f"solver seed has a leading-zero alias: {seed!r}",
    )
    value = int(digits, 16)
    require(
        0 <= value < 2**64 and seed == f"0x{value:x}",
        f"solver seed is not canonical uint64: {seed!r}",
    )
    return seed, value


def canonical_seed_from_html(report: str) -> tuple[str, int]:
    labels = re.findall(r"Main\s+Seed\s*:", report, re.I)
    require(len(labels) == 1, "solver HTML must contain exactly one Main Seed label")
    values = re.findall(r"Main\s+Seed\s*:\s*(0x[0-9a-f]+)LL", report)
    require(
        len(values) == 1,
        "solver HTML must contain exactly one canonical Main Seed",
    )
    return canonical_seed(values[0])


def expected_material_provenance(
    config: dict[str, Any], dual_config: dict[str, Any], case_index: int, state_index: int
) -> dict[str, Any]:
    installed = dual_config["installed_assets"]
    plugin_path = Path(installed["plugin_sop"]).resolve()

    def record(
        owner_kind: str,
        owner_id: str,
        angle: int,
        geometry_prefix: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        definition = dual_config["polarizer_definitions"][str(angle)]
        parameter_key = definition["parameter_file_key"]
        parameter_path = Path(installed["parameter_files"][parameter_key]).resolve()
        rotation_value = exact_number(
            definition["mapping_rotation_deg"], f"{owner_id} mapping rotation"
        )
        require(
            float(rotation_value).is_integer()
            and 0.0 <= float(rotation_value) < 360.0,
            f"{owner_id} mapping rotation differs",
        )
        rotation = int(rotation_value)
        stem = f"{geometry_prefix}_A{angle:03d}_R{rotation:03d}"
        return {
            "owner_kind": owner_kind,
            "owner_id": owner_id,
            **extra,
            "material_angle_deg": angle,
            "geometry_stem": stem,
            "body_name": stem + "_GEOMETRY",
            "face_name": stem + "_FACE",
            "parameter_file_key": parameter_key,
            "parameter_file": parameter_path.name,
            "parameter_path": str(parameter_path),
            "parameter_sha256": sha256(parameter_path),
            "mapping_rotation_deg": rotation,
            "plugin_file": plugin_path.name,
            "plugin_path": str(plugin_path),
            "plugin_sha256": sha256(plugin_path),
        }

    sources = [
        record(
            "source_polarizer",
            source_name,
            angle,
            f"POLARIZER_{base_id}",
            {"source_feature_name": source_name, "base_source_id": base_id},
        )
        for source_name, base_id, angle in zip(
            SOURCE_FEATURE_NAMES,
            BASE_SOURCE_IDS,
            SOURCE_POLARIZER_ANGLES_DEG[case_index],
            strict=True,
        )
    ]
    state = config["detector_states"][state_index]
    state_id = state["state_id"]
    detector = None
    if state_id != "NONE":
        angle = int(state_id.removeprefix("DA"))
        calibrated = exact_int(
            config["expected_detector_state_to_camera_angle_deg"][state_id],
            f"{state_id} calibrated angle",
        )
        detector = record(
            "detector_analyzer",
            state_id,
            angle,
            f"DETECTOR_ANALYZER_{state_id}_C{calibrated:03d}",
            {
                "detector_state_id": state_id,
                "calibrated_camera_angle_deg": calibrated,
            },
        )
        require(
            detector["parameter_file_key"] == state["parameter_file_key"]
            and detector["mapping_rotation_deg"]
            == int(exact_number(state["mapping_rotation_deg"], state_id + " rotation")),
            f"{state_id} immutable material definition differs",
        )
    return {"source_polarizers": sources, "detector_analyzer": detector}


def _plain_html(fragment: str) -> str:
    return " ".join(html_module.unescape(re.sub(r"<[^>]*>", "", fragment)).split())


def validate_html_provenance(
    report: str,
    simulation_name: str,
    result_name: str,
    provenance: dict[str, Any],
    metrics: dict[str, Any],
) -> None:
    titles = [
        _plain_html(value)
        for value in re.findall(r"<title>(.*?)</title>", report, re.I | re.S)
    ]
    require(titles == [simulation_name], "solver HTML title differs")
    information_names = [
        _plain_html(value)
        for value in re.findall(r"<li>\s*<b>(.*?)</b>\s*</li>", report, re.I | re.S)
    ]
    require(
        information_names == [simulation_name],
        "solver HTML simulation identity differs",
    )
    result_headers = [
        _plain_html(value)
        for value in re.findall(r"<h2>(.*?)</h2>", report, re.I | re.S)
        if _plain_html(value) == result_name
    ]
    require(result_headers == [result_name], "solver HTML result identity differs")
    file_pattern = rf"<li>\s*File:\s*<a\b[^>]*href=[\"']{re.escape(result_name)}\.png[\"'][^>]*>\s*{re.escape(result_name)}\.png\s*</a>\s*</li>"
    require(
        len(re.findall(file_pattern, report, re.I | re.S)) == 1,
        "solver HTML result file binding differs",
    )
    source_names = [
        _plain_html(value)
        for value in re.findall(
            r"<th\b[^>]*>\s*Surface source\s*</th>\s*<th\b[^>]*>(.*?)</th>",
            report,
            re.I | re.S,
        )
    ]
    require(source_names == list(SOURCE_FEATURE_NAMES), "solver HTML ordered source list differs")
    body_tables = re.findall(
        r"<h2>\s*Body List\s*</h2>\s*<table>(.*?)</table>", report, re.I | re.S
    )
    require(len(body_tables) == 1, "solver HTML Body List differs")
    rows: list[list[str]] = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", body_tables[0], re.I | re.S):
        cells = [
            _plain_html(value)
            for value in re.findall(
                r"<(?:th|td)\b[^>]*>(.*?)</(?:th|td)>", row, re.I | re.S
            )
        ]
        require(len(cells) == 2, "solver HTML Body List row schema differs")
        rows.append(cells)
    expected_rows = [
        ["TARGET_PROCEDURAL_NBK7", "Context: TARGET_PROCEDURAL_NBK7"],
        ["", "VOP: Optic (Index 1.52141, Absorption 0)"],
        ["TARGET_PROCEDURAL_NBK7_FACE_001", "SOP: Optical Polished"],
    ]
    for source_name, material in zip(
        SOURCE_FEATURE_NAMES, provenance["source_polarizers"], strict=True
    ):
        source_body = source_name + "_GEOMETRY"
        expected_rows.extend(
            [
                [source_body, f"Context: {source_body} (Surface body)"],
                [source_name + "_FACE", f"Source: {source_name}"],
                [
                    material["body_name"],
                    f"Context: {material['body_name']} (Surface body)",
                ],
                [
                    material["face_name"],
                    f"FOP: Multi layered 1) Plugin {Path(material['plugin_file']).stem} with {material['parameter_file']} : Diffraction Grating Surface Plugin",
                ],
            ]
        )
    detector = provenance["detector_analyzer"]
    if detector is not None:
        expected_rows.extend(
            [
                [
                    detector["body_name"],
                    f"Context: {detector['body_name']} (Surface body)",
                ],
                [
                    detector["face_name"],
                    f"FOP: Multi layered 1) Plugin {Path(detector['plugin_file']).stem} with {detector['parameter_file']} : Diffraction Grating Surface Plugin",
                ],
            ]
        )
    require(
        rows[: len(expected_rows)] == expected_rows
        and len(rows) == len(expected_rows) + 2,
        "solver HTML ordered material associations differ",
    )
    context_header, context_face = rows[-2:]
    require(
        context_header
        == [
            "V7_FIXED_PLUS_ROTATING_CONTEXT_TT03",
            "Context: V7_CONTEXT_TT03/V7_FIXED_PLUS_ROTATING_CONTEXT_TT03 (Surface body)",
        ],
        "solver HTML context body association differs",
    )
    require(
        re.fullmatch(r"face_[0-9a-f]{4}(?:-[0-9a-f]{4}){3}", context_face[0])
        is not None,
        "solver HTML context face identity differs",
    )
    require(
        re.fullmatch(
            r"FOP: context_black_absorber_[0-9a-f]{4}(?:-[0-9a-f]{4}){3}\.\.simplescattering",
            context_face[1],
        )
        is not None,
        "solver HTML context material differs",
    )
    expected_pixel_keys = (
        {"TARGET_PROCEDURAL_NBK7", "V7_FIXED_PLUS_ROTATING_CONTEXT_TT03"}
        if detector is None
        else {detector["body_name"]}
    )
    pixels = metrics["pixels_per_body"]
    require(set(pixels) == expected_pixel_keys, "solver HTML pixels-per-body keys differ")
    require(
        all(
            type(value) is float and math.isfinite(value) and value > 0.0
            for value in pixels.values()
        ),
        "solver HTML pixels-per-body counts are not positive finite floats",
    )


def solver_html_metrics(path: Path) -> tuple[dict[str, Any], str]:
    report = path.read_text(encoding="utf-8")

    def table_text(label: str) -> str:
        match = re.search(
            rf"<th\b[^>]*>\s*{re.escape(label)}\s*</th>\s*<td\b[^>]*>(.*?)</td>",
            report,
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
            report,
            re.I | re.S,
        )
        if match is None:
            return None
        text = _plain_html(match.group(1))
        integer = re.fullmatch(r"([\d,]+)", text)
        require(integer is not None, f"solver HTML {label} is not an integer: {text!r}")
        return int(integer.group(1).replace(",", ""))

    def list_integer(label: str) -> int:
        match = re.search(rf"<li\b[^>]*>\s*{re.escape(label)}\s*:\s*([\d,]+)\s*</li>", report, re.I)
        require(match is not None, f"solver HTML omits {label}: {path}")
        return int(match.group(1).replace(",", ""))

    seed, _seed_value = canonical_seed_from_html(report)
    duration_text = table_text("Total duration")
    duration = re.fullmatch(
        r"\s*(?:(?P<hours>[\d,]+)\s*(?:h|hrs?|hours?)\s*)?"
        r"(?:(?P<minutes>[\d,]+)\s*(?:m|min(?:ute)?s?)\s*)?"
        r"(?P<seconds>[\d,]+)\s*(?:s|sec(?:ond)?s?)\s*",
        duration_text,
        re.I,
    )
    require(duration is not None, f"solver HTML duration differs: {duration_text!r}")
    hours = int((duration.group("hours") or "0").replace(",", ""))
    minutes = int((duration.group("minutes") or "0").replace(",", ""))
    seconds = int(duration.group("seconds").replace(",", ""))
    require(minutes < 60 or hours == 0, f"solver duration minutes are invalid: {duration_text!r}")
    require(seconds < 60 or (hours == 0 and minutes == 0), f"solver duration seconds are invalid: {duration_text!r}")
    errors_text = table_text("Total number of errors")
    errors = re.fullmatch(r"([\d,]+)\s*\(([\d.eE+-]+)%\)", errors_text)
    require(errors is not None, f"solver HTML error metric differs: {errors_text!r}")
    pixel_block = re.search(
        r"Pixels\s+per\s+body\s*</button>\s*"
        r"<div\b[^>]*class=[\"'][^\"']*\bcontent\b[^\"']*[\"'][^>]*>\s*"
        r"<ul\b[^>]*>(.*?)</ul>",
        report,
        re.I | re.S,
    )
    require(pixel_block is not None, f"solver HTML omits pixels per body: {path}")
    pixels_per_body: dict[str, float] = {}
    for name, count in re.findall(r"<li\b[^>]*>\s*([^<:]+?)\s*:\s*([\d,.]+)\s*</li>", pixel_block.group(1), re.I):
        key = html_module.unescape(name).strip()
        require(key not in pixels_per_body, f"duplicate pixels-per-body entry: {key}")
        pixels_per_body[key] = float(count.replace(",", ""))
    require(pixels_per_body, f"solver HTML pixels-per-body list is empty: {path}")
    require(
        all(math.isfinite(value) and value > 0.0 for value in pixels_per_body.values()),
        f"solver HTML pixels-per-body values are not positive finite: {path}",
    )
    splitting_text = table_text("Splitting")
    if "\u2714" in splitting_text or splitting_text.casefold() in {"true", "yes", "enabled", "on"}:
        splitting = True
    elif "\u2716" in splitting_text or splitting_text.casefold() in {"false", "no", "disabled", "off"}:
        splitting = False
    else:
        raise RuntimeError(f"solver HTML splitting value differs: {splitting_text!r}")
    require(re.search(r"GPU\s+informations", report, re.I) is None, f"solver HTML identifies GPU compute: {path}")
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
            "gathering_rays_per_source": table_integer("Number of gathering rays per source"),
            "simulation_threads": table_integer("Total number of simulation threads"),
            "total_duration_seconds": 3600 * hours + 60 * minutes + seconds,
            "pixels_per_body": pixels_per_body,
            "main_seed_hex": seed,
            "ray_tracer_precision": table_text("Ray tracer precision"),
            "splitting": splitting,
            "maximum_surface_interactions": table_integer("Maximum number of surface interactions"),
        },
        report,
    )


def load_npz(path: Path, expected_fields: tuple[str, ...], label: str) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as payload:
        require(tuple(payload.files) == expected_fields, f"{label} field order differs")
        arrays = {name: payload[name].copy() for name in payload.files}
    require(all(not value.dtype.hasobject for value in arrays.values()), f"{label} contains object arrays")
    return arrays


def deterministic_npz_bytes(arrays: dict[str, np.ndarray]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
        strict_timestamps=True,
    ) as archive:
        for name, array in arrays.items():
            member = io.BytesIO()
            np.save(member, array, allow_pickle=False)
            info = zipfile.ZipInfo(
                f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0)
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o600 << 16
            archive.writestr(
                info,
                member.getvalue(),
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )
    return buffer.getvalue()


def validate_deterministic_npz(
    path: Path, arrays: dict[str, np.ndarray], expected_fields: tuple[str, ...], label: str
) -> dict[str, Any]:
    require(tuple(arrays) == expected_fields, f"{label} array order differs")
    with zipfile.ZipFile(path, mode="r") as archive:
        require(archive.comment == b"", f"{label} ZIP comment differs")
        records = archive.infolist()
        require(
            [record.filename for record in records]
            == [f"{name}.npy" for name in expected_fields],
            f"{label} ZIP member order differs",
        )
        require(archive.testzip() is None, f"{label} ZIP member CRC differs")
        for record in records:
            require(
                record.date_time == (1980, 1, 1, 0, 0, 0)
                and record.compress_type == zipfile.ZIP_DEFLATED
                and record.create_system == 3
                and record.external_attr == 0o600 << 16
                and record.flag_bits == 0
                and record.extra == b""
                and record.comment == b"",
                f"{label} ZIP metadata differs: {record.filename}",
            )
    regenerated = deterministic_npz_bytes(arrays)
    observed = path.read_bytes()
    require(observed == regenerated, f"{label} deterministic byte regeneration differs")
    return {
        "path": repository_relative(path),
        "sha256": raw_sha256(path),
        "byte_count": len(observed),
        "member_count": len(expected_fields),
        "byte_for_byte_regeneration_passed": True,
    }


def _stokes_from_state_maps(state_maps: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    require(state_maps.dtype == np.float32 and state_maps.shape[0] == 5, "state-map input differs")
    i0 = state_maps[3]
    i45 = state_maps[2]
    i90 = state_maps[1]
    i135 = state_maps[4]
    pair_0_90 = np.add(i0, i90, dtype=np.float32)
    pair_45_135 = np.add(i45, i135, dtype=np.float32)
    pair_sum = np.add(pair_0_90, pair_45_135, dtype=np.float32)
    s0 = np.multiply(np.float32(0.5), pair_sum, dtype=np.float32)
    s1 = np.subtract(i0, i90, dtype=np.float32)
    s2 = np.subtract(i45, i135, dtype=np.float32)
    return s0, s1, s2


def _integrated_metrics(
    s0: np.ndarray, s1: np.ndarray, s2: np.ndarray, pixel_area_m2: np.float64
) -> tuple[np.ndarray, np.float64, np.int64, np.int64, np.float64]:
    integrated = np.asarray(
        [
            np.sum(s0, dtype=np.float64) * pixel_area_m2,
            np.sum(s1, dtype=np.float64) * pixel_area_m2,
            np.sum(s2, dtype=np.float64) * pixel_area_m2,
        ],
        dtype=np.float64,
    )
    dolp = np.float64(
        math.hypot(float(integrated[1]), float(integrated[2]))
        / max(abs(float(integrated[0])), np.finfo(np.float64).tiny)
    )
    positive = s0 > np.float32(0.0)
    magnitude = np.hypot(s1, s2)
    threshold = np.multiply(s0, np.float32(1.1), dtype=np.float32)
    violations = positive & (magnitude > threshold)
    positive_count = np.int64(np.count_nonzero(positive))
    violation_count = np.int64(np.count_nonzero(violations))
    fraction = np.float64(
        float(violation_count) / float(positive_count) if positive_count else 0.0
    )
    return integrated, dolp, positive_count, violation_count, fraction


def _symmetric_l1(candidate: np.ndarray, reference: np.ndarray) -> np.float64:
    left = candidate.astype(np.float64, copy=False)
    right = reference.astype(np.float64, copy=False)
    numerator = np.sum(np.abs(left - right), dtype=np.float64)
    denominator = np.float64(0.5) * (
        np.sum(np.abs(left), dtype=np.float64) + np.sum(np.abs(right), dtype=np.float64)
    )
    return np.float64(0.0 if denominator == 0.0 else numerator / denominator)


def _pearson_union(candidate: np.ndarray, reference: np.ndarray) -> tuple[np.float64, np.bool_]:
    left = candidate.astype(np.float64, copy=False)
    right = reference.astype(np.float64, copy=False)
    union = (left > 0.0) | (right > 0.0)
    count = int(np.count_nonzero(union))
    if count < 2:
        return np.float64(0.0), np.bool_(False)
    x, y = left[union], right[union]
    if not (np.ptp(x) > 0.0 and np.ptp(y) > 0.0):
        return np.float64(0.0), np.bool_(False)
    mean_x = np.sum(x, dtype=np.float64) / np.float64(count)
    mean_y = np.sum(y, dtype=np.float64) / np.float64(count)
    dx, dy = x - mean_x, y - mean_y
    numerator = np.sum(dx * dy, dtype=np.float64)
    sum_x2 = np.sum(dx * dx, dtype=np.float64)
    sum_y2 = np.sum(dy * dy, dtype=np.float64)
    if not (sum_x2 > 0.0 and sum_y2 > 0.0):
        return np.float64(0.0), np.bool_(False)
    denominator = np.sqrt(np.float64(sum_x2 * sum_y2))
    if not (np.isfinite(denominator) and denominator > 0.0):
        return np.float64(0.0), np.bool_(False)
    correlation = np.float64(numerator / denominator)
    if not np.isfinite(correlation):
        return np.float64(0.0), np.bool_(False)
    return correlation, np.bool_(True)


def require_positive_raw_support(
    maps: np.ndarray, integrated: np.ndarray, native: np.ndarray
) -> np.ndarray:
    positive_pixels_per_map = np.count_nonzero(
        maps > np.float32(0.0), axis=(-2, -1)
    )
    require(
        np.all(positive_pixels_per_map > 0),
        "each raw source-layer map must contain a positive pixel",
    )
    require(
        np.all(integrated > 0.0) and np.all(native > 0.0),
        "each raw source-layer flux must be positive",
    )
    return positive_pixels_per_map


def validate_raw_arrays(
    arrays: dict[str, np.ndarray], config: dict[str, Any], xmp_paths: list[Path]
) -> dict[str, Any]:
    expected_shape = (4, 5, 2, 512, 612)
    require(arrays["polarization_case_ids"].dtype.kind == "U" and arrays["polarization_case_ids"].tolist() == list(CASE_IDS), "raw case IDs differ")
    require(arrays["source_polarizer_angles_deg"].dtype == np.dtype("int16") and arrays["source_polarizer_angles_deg"].tolist() == [list(value) for value in SOURCE_POLARIZER_ANGLES_DEG], "raw source angles differ")
    require(arrays["detector_state_ids"].dtype.kind == "U" and arrays["detector_state_ids"].tolist() == list(DETECTOR_STATE_IDS), "raw detector states differ")
    require(arrays["source_feature_names"].dtype.kind == "U" and arrays["source_feature_names"].tolist() == list(SOURCE_FEATURE_NAMES), "raw source names differ")
    require(arrays["native_layer_names"].dtype.kind == "U" and arrays["native_layer_names"].shape == (4, 5, 2), "raw native layer schema differs")
    require(np.all(arrays["native_layer_names"] == np.asarray(SOURCE_FEATURE_NAMES)[None, None, :]), "raw native source assignment differs")
    require(arrays["maps_w_m2"].dtype == np.dtype("float32") and arrays["maps_w_m2"].shape == expected_shape, "raw map schema differs")
    for name, shape in (
        ("bounds_mm", (4, 5, 2, 4)),
        ("pixel_size_mm", (4, 5, 2, 2)),
        ("integrated_flux_w", (4, 5, 2)),
        ("native_radiometric_flux_w", (4, 5, 2)),
    ):
        require(arrays[name].dtype == np.dtype("float64") and arrays[name].shape == shape, f"raw {name} schema differs")
    require(arrays["separation_modes"].dtype.kind == "U" and arrays["separation_modes"].shape == (4, 5) and np.all(arrays["separation_modes"] == "Source"), "raw separation mode differs")
    expected_sources = [repository_relative(path) for path in xmp_paths]
    require(arrays["source_paths"].dtype.kind == "U" and arrays["source_paths"].shape == (4, 5) and arrays["source_paths"].reshape(-1).tolist() == expected_sources, "raw source paths differ")
    maps = arrays["maps_w_m2"]
    bounds = arrays["bounds_mm"]
    pixel_size = arrays["pixel_size_mm"]
    integrated = arrays["integrated_flux_w"]
    native = arrays["native_radiometric_flux_w"]
    require(np.all(np.isfinite(maps)) and np.all(maps >= 0.0), "raw maps are not finite and nonnegative")
    positive_pixels_per_map = require_positive_raw_support(maps, integrated, native)
    require(
        np.all(np.isfinite(bounds))
        and np.all(bounds == bounds[0, 0, 0])
        and np.all(bounds[..., 1] > bounds[..., 0])
        and np.all(bounds[..., 3] > bounds[..., 2]),
        "raw bounds are invalid or not common",
    )
    require(np.all(np.isfinite(pixel_size)) and np.all(pixel_size > 0.0) and np.all(pixel_size == pixel_size[0, 0, 0]), "raw pixel size is invalid or not common")
    require(np.all(np.isfinite(integrated)) and np.all(np.isfinite(native)), "all 40 source-layer fluxes must be finite")
    area = np.prod(pixel_size[0, 0, 0].astype(np.float64), dtype=np.float64) * np.float64(1e-6)
    reintegrated = np.sum(maps, axis=(-2, -1), dtype=np.float64) * area
    rtol = config["acceptance"]["map_native_flux_relative_tolerance"]
    atol = config["acceptance"]["map_native_flux_absolute_tolerance_w"]
    require(np.allclose(reintegrated, integrated, rtol=rtol, atol=atol) and np.allclose(integrated, native, rtol=rtol, atol=atol), "raw map/native integration differs")
    return {
        "pixel_area_m2": np.float64(area),
        "positive_pixels_per_map": positive_pixels_per_map,
        "reintegrated_flux_w": reintegrated,
        "maximum_map_native_absolute_difference_w": float(np.max(np.abs(reintegrated - native))),
        "maximum_map_native_relative_difference": float(np.max(np.abs(reintegrated - native) / np.maximum(np.abs(native), np.finfo(np.float64).tiny))),
    }


def load_anchor_arrays(
    config: dict[str, Any], dependencies: dict[str, Path]
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    stack_fields = (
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
    stack = load_npz(dependencies["anchor_stack_npz_v1"], stack_fields, "anchor stack NPZ")
    require(stack["detector_state_ids"].tolist() == list(DETECTOR_STATE_IDS), "anchor detector order differs")
    require(stack["source_feature_names"].tolist() == list(SOURCE_FEATURE_NAMES), "anchor source order differs")
    require(stack["maps_w_m2"].dtype == np.float32 and stack["maps_w_m2"].shape == (5, 2, 512, 612), "anchor map schema differs")
    require(stack["bounds_mm"].dtype == np.float64 and stack["bounds_mm"].shape == (5, 2, 4), "anchor bounds schema differs")
    require(stack["pixel_size_mm"].dtype == np.float64 and stack["pixel_size_mm"].shape == (5, 2, 2), "anchor pixel schema differs")
    require(stack["integrated_flux_w"].dtype == np.float64 and stack["integrated_flux_w"].shape == (5, 2), "anchor flux schema differs")
    require(np.all(np.isfinite(stack["maps_w_m2"])) and np.all(stack["maps_w_m2"] >= 0.0), "anchor maps are invalid")
    require(np.all(stack["integrated_flux_w"] > 0.0), "anchor flux is not positive")
    require(np.all(stack["bounds_mm"] == stack["bounds_mm"][0, 0]), "anchor bounds are not common")
    require(np.all(stack["pixel_size_mm"] == stack["pixel_size_mm"][0, 0]), "anchor pixel size is not common")
    area = np.prod(stack["pixel_size_mm"], axis=-1, dtype=np.float64) * np.float64(1e-6)
    reintegrated = np.sum(stack["maps_w_m2"], axis=(-2, -1), dtype=np.float64) * area
    require(
        np.allclose(
            reintegrated,
            stack["integrated_flux_w"],
            rtol=config["acceptance"]["map_native_flux_relative_tolerance"],
            atol=config["acceptance"]["map_native_flux_absolute_tolerance_w"],
        ),
        "anchor map integration differs",
    )
    with np.load(dependencies["anchor_final_npz_v1"], allow_pickle=False) as payload:
        required = {
            "source_sum_maps_w_m2",
            "stokes_s0_w_m2",
            "stokes_s1_w_m2",
            "stokes_s2_w_m2",
            "integrated_linear_dolp",
            "positive_s0_pixel_count",
            "linear_physicality_violation_pixel_count",
            "linear_physicality_violation_fraction",
        }
        require(required.issubset(payload.files), "anchor final NPZ omits required fields")
        final = {name: payload[name].copy() for name in required}
    require(all(not value.dtype.hasobject for value in final.values()), "anchor final NPZ contains object arrays")
    return stack, final


def derive_final_arrays(
    raw: dict[str, np.ndarray],
    anchor_stack: dict[str, np.ndarray],
    anchor_final: dict[str, np.ndarray],
    config: dict[str, Any],
    pixel_area_m2: np.float64,
) -> dict[str, np.ndarray]:
    require(np.all(raw["bounds_mm"] == anchor_stack["bounds_mm"][0, 0]), "matrix and anchor bounds differ")
    require(np.all(raw["pixel_size_mm"] == anchor_stack["pixel_size_mm"][0, 0]), "matrix and anchor pixel size differ")
    maps = raw["maps_w_m2"]
    per_s0 = np.empty((4, 2, 512, 612), dtype=np.float32)
    per_s1 = np.empty_like(per_s0)
    per_s2 = np.empty_like(per_s0)
    for case_index in range(4):
        for source_index in range(2):
            values = _stokes_from_state_maps(maps[case_index, :, source_index])
            per_s0[case_index, source_index] = values[0]
            per_s1[case_index, source_index] = values[1]
            per_s2[case_index, source_index] = values[2]
    summed_s0 = np.sum(per_s0, axis=1, dtype=np.float64).astype(np.float32)
    summed_s1 = np.sum(per_s1, axis=1, dtype=np.float64).astype(np.float32)
    summed_s2 = np.sum(per_s2, axis=1, dtype=np.float64).astype(np.float32)
    per_integrated = np.empty((4, 2, 3), dtype=np.float64)
    per_dolp = np.empty((4, 2), dtype=np.float64)
    per_positive = np.empty((4, 2), dtype=np.int64)
    per_violations = np.empty((4, 2), dtype=np.int64)
    per_fraction = np.empty((4, 2), dtype=np.float64)
    summed_integrated = np.empty((4, 3), dtype=np.float64)
    summed_dolp = np.empty(4, dtype=np.float64)
    summed_positive = np.empty(4, dtype=np.int64)
    summed_violations = np.empty(4, dtype=np.int64)
    summed_fraction = np.empty(4, dtype=np.float64)
    for case_index in range(4):
        for source_index in range(2):
            values = _integrated_metrics(
                per_s0[case_index, source_index],
                per_s1[case_index, source_index],
                per_s2[case_index, source_index],
                pixel_area_m2,
            )
            per_integrated[case_index, source_index] = values[0]
            per_dolp[case_index, source_index] = values[1]
            per_positive[case_index, source_index] = values[2]
            per_violations[case_index, source_index] = values[3]
            per_fraction[case_index, source_index] = values[4]
        values = _integrated_metrics(
            summed_s0[case_index], summed_s1[case_index], summed_s2[case_index], pixel_area_m2
        )
        summed_integrated[case_index] = values[0]
        summed_dolp[case_index] = values[1]
        summed_positive[case_index] = values[2]
        summed_violations[case_index] = values[3]
        summed_fraction[case_index] = values[4]
    require(
        np.all(per_positive > 0) and np.all(summed_positive > 0),
        "derived Stokes S0 support is empty",
    )

    reference_maps = np.sum(anchor_stack["maps_w_m2"], axis=1, dtype=np.float64).astype(np.float32)
    reference_flux = np.sum(anchor_stack["integrated_flux_w"], axis=1, dtype=np.float64)
    reference_s0, reference_s1, reference_s2 = _stokes_from_state_maps(reference_maps)
    reference_metrics = _integrated_metrics(reference_s0, reference_s1, reference_s2, pixel_area_m2)
    exact_anchor_fields = {
        "source_sum_maps_w_m2": reference_maps,
        "stokes_s0_w_m2": reference_s0,
        "stokes_s1_w_m2": reference_s1,
        "stokes_s2_w_m2": reference_s2,
        "integrated_linear_dolp": np.asarray(reference_metrics[1], dtype=np.float64),
        "positive_s0_pixel_count": np.asarray(reference_metrics[2], dtype=np.int64),
        "linear_physicality_violation_pixel_count": np.asarray(reference_metrics[3], dtype=np.int64),
        "linear_physicality_violation_fraction": np.asarray(reference_metrics[4], dtype=np.float64),
    }
    for name, expected in exact_anchor_fields.items():
        require(anchor_final[name].dtype == expected.dtype and np.array_equal(anchor_final[name], expected), f"anchor final recomputation differs: {name}")

    candidate_maps = np.sum(maps[3], axis=1, dtype=np.float64).astype(np.float32)
    relative_flux = np.abs(np.sum(raw["integrated_flux_w"][3], axis=1, dtype=np.float64) - reference_flux) / np.maximum(np.abs(reference_flux), np.finfo(np.float64).tiny)
    l1 = np.asarray([_symmetric_l1(candidate, reference) for candidate, reference in zip(candidate_maps, reference_maps, strict=True)], dtype=np.float64)
    correlations: list[np.float64] = []
    correlation_defined: list[np.bool_] = []
    for candidate, reference in zip(candidate_maps, reference_maps, strict=True):
        value, defined = _pearson_union(candidate, reference)
        correlations.append(value)
        correlation_defined.append(defined)
    correlations_array = np.asarray(correlations, dtype=np.float64)
    correlation_defined_array = np.asarray(correlation_defined, dtype=np.bool_)
    repeat = config["acceptance"]["anchor_repeat_quantitative_gates"]
    state_index = {state_id: index for index, state_id in enumerate(DETECTOR_STATE_IDS)}
    strong_passed = bool(
        np.all(
            relative_flux[[state_index[value] for value in repeat["strong_state_ids"]]]
            <= repeat["maximum_strong_integrated_flux_relative_difference"]
        )
    )
    weak_passed = bool(
        relative_flux[state_index[repeat["weak_state_id"]]]
        <= repeat["maximum_weak_integrated_flux_relative_difference"]
    )
    dolp_difference = np.float64(abs(summed_dolp[3] - reference_metrics[1]))
    physicality_difference = np.float64(abs(summed_fraction[3] - reference_metrics[4]))
    dolp_passed = bool(dolp_difference <= repeat["maximum_integrated_dolp_absolute_difference"])
    physicality_passed = bool(physicality_difference <= repeat["maximum_physicality_violation_fraction_absolute_difference"])
    arrays = {
        "polarization_case_ids": np.asarray(CASE_IDS, dtype="<U20"),
        "source_feature_names": np.asarray(SOURCE_FEATURE_NAMES, dtype="<U24"),
        "detector_state_ids": np.asarray(DETECTOR_STATE_IDS, dtype="<U5"),
        "canonical_analyzer_angles_deg": np.asarray(CANONICAL_ANGLES, dtype=np.int16),
        "detector_state_for_canonical_angle": np.asarray(CANONICAL_STATE_IDS, dtype="<U5"),
        "bounds_mm": raw["bounds_mm"][0, 0, 0].copy(),
        "pixel_size_mm": raw["pixel_size_mm"][0, 0, 0].copy(),
        "source_sum_integrated_flux_w": np.sum(raw["integrated_flux_w"], axis=2, dtype=np.float64),
        "per_source_stokes_s0_w_m2": per_s0,
        "per_source_stokes_s1_w_m2": per_s1,
        "per_source_stokes_s2_w_m2": per_s2,
        "source_summed_stokes_s0_w_m2": summed_s0,
        "source_summed_stokes_s1_w_m2": summed_s1,
        "source_summed_stokes_s2_w_m2": summed_s2,
        "per_source_integrated_stokes_w": per_integrated,
        "per_source_integrated_linear_dolp": per_dolp,
        "per_source_positive_s0_pixel_count": per_positive,
        "per_source_physicality_violation_pixel_count": per_violations,
        "per_source_physicality_violation_fraction": per_fraction,
        "source_summed_integrated_stokes_w": summed_integrated,
        "source_summed_integrated_linear_dolp": summed_dolp,
        "source_summed_positive_s0_pixel_count": summed_positive,
        "source_summed_physicality_violation_pixel_count": summed_violations,
        "source_summed_physicality_violation_fraction": summed_fraction,
        "anchor_repeat_case_index": np.asarray(3, dtype=np.int16),
        "anchor_reference_integrated_flux_w": reference_flux,
        "anchor_repeat_integrated_flux_relative_difference": relative_flux,
        "anchor_repeat_map_symmetric_normalized_l1_difference": l1,
        "anchor_repeat_map_union_pearson_correlation": correlations_array,
        "anchor_repeat_map_union_pearson_correlation_defined": correlation_defined_array,
        "anchor_reference_integrated_linear_dolp": np.asarray(reference_metrics[1], dtype=np.float64),
        "anchor_repeat_integrated_dolp_absolute_difference": np.asarray(dolp_difference, dtype=np.float64),
        "anchor_reference_physicality_violation_fraction": np.asarray(reference_metrics[4], dtype=np.float64),
        "anchor_repeat_physicality_violation_fraction_absolute_difference": np.asarray(physicality_difference, dtype=np.float64),
        "anchor_repeat_strong_flux_gate_passed": np.asarray(strong_passed, dtype=np.bool_),
        "anchor_repeat_weak_flux_gate_passed": np.asarray(weak_passed, dtype=np.bool_),
        "anchor_repeat_integrated_dolp_gate_passed": np.asarray(dolp_passed, dtype=np.bool_),
        "anchor_repeat_physicality_gate_passed": np.asarray(physicality_passed, dtype=np.bool_),
        "anchor_repeat_all_quantitative_gates_passed": np.asarray(strong_passed and weak_passed and dolp_passed and physicality_passed, dtype=np.bool_),
    }
    validate_final_schema(arrays, config)
    return arrays


def validate_final_schema(arrays: dict[str, np.ndarray], config: dict[str, Any]) -> None:
    require(tuple(arrays) == FINAL_FIELDS, "derived final field order differs")
    schema = {record["name"]: record for record in config["final_npz_contract"]["fields"]}
    for name, array in arrays.items():
        record = schema[name]
        require(str(array.dtype) == record["dtype"], f"final {name} dtype differs: {array.dtype}")
        require(list(array.shape) == record["shape"], f"final {name} shape differs: {array.shape}")
        require(not array.dtype.hasobject, f"final {name} is an object array")
        if array.dtype.kind in "f":
            require(np.all(np.isfinite(array)), f"final {name} is non-finite")


def quantitative_report(
    arrays: dict[str, np.ndarray], raw: dict[str, np.ndarray], raw_validation: dict[str, Any]
) -> dict[str, Any]:
    all_gates = bool(arrays["anchor_repeat_all_quantitative_gates_passed"])
    return {
        "positive_source_layer_count": int(np.count_nonzero(raw["integrated_flux_w"] > 0.0)),
        "maximum_map_native_absolute_difference_w": raw_validation["maximum_map_native_absolute_difference_w"],
        "maximum_map_native_relative_difference": raw_validation["maximum_map_native_relative_difference"],
        "source_sum_integrated_flux_w": arrays["source_sum_integrated_flux_w"].tolist(),
        "per_source_integrated_stokes_w": arrays["per_source_integrated_stokes_w"].tolist(),
        "per_source_integrated_linear_dolp": arrays["per_source_integrated_linear_dolp"].tolist(),
        "per_source_positive_s0_pixel_count": arrays["per_source_positive_s0_pixel_count"].tolist(),
        "per_source_physicality_violation_pixel_count": arrays["per_source_physicality_violation_pixel_count"].tolist(),
        "per_source_physicality_violation_fraction": arrays["per_source_physicality_violation_fraction"].tolist(),
        "source_summed_integrated_stokes_w": arrays["source_summed_integrated_stokes_w"].tolist(),
        "source_summed_integrated_linear_dolp": arrays["source_summed_integrated_linear_dolp"].tolist(),
        "source_summed_positive_s0_pixel_count": arrays["source_summed_positive_s0_pixel_count"].tolist(),
        "source_summed_physicality_violation_pixel_count": arrays["source_summed_physicality_violation_pixel_count"].tolist(),
        "source_summed_physicality_violation_fraction": arrays["source_summed_physicality_violation_fraction"].tolist(),
        "non_reference_case_ids": list(CASE_IDS[:3]),
        "non_reference_case_policy": "structural_and_physical_diagnostics_only_no_quantitative_reference_gates",
        "anchor_repeat": {
            "case_id": CASE_IDS[3],
            "integrated_flux_relative_difference": arrays["anchor_repeat_integrated_flux_relative_difference"].tolist(),
            "map_symmetric_normalized_l1_difference_diagnostic": arrays["anchor_repeat_map_symmetric_normalized_l1_difference"].tolist(),
            "map_union_pearson_correlation_diagnostic": arrays["anchor_repeat_map_union_pearson_correlation"].tolist(),
            "map_union_pearson_correlation_defined": arrays["anchor_repeat_map_union_pearson_correlation_defined"].tolist(),
            "integrated_dolp_absolute_difference": float(arrays["anchor_repeat_integrated_dolp_absolute_difference"]),
            "physicality_violation_fraction_absolute_difference": float(arrays["anchor_repeat_physicality_violation_fraction_absolute_difference"]),
            "strong_flux_gate_passed": bool(arrays["anchor_repeat_strong_flux_gate_passed"]),
            "weak_flux_gate_passed": bool(arrays["anchor_repeat_weak_flux_gate_passed"]),
            "integrated_dolp_gate_passed": bool(arrays["anchor_repeat_integrated_dolp_gate_passed"]),
            "physicality_gate_passed": bool(arrays["anchor_repeat_physicality_gate_passed"]),
            "all_quantitative_gates_passed": all_gates,
        },
        "acceptance_gates": {
            "all_forty_source_layers_positive": int(np.count_nonzero(raw["integrated_flux_w"] > 0.0)) == 40,
            "map_to_native_flux_integration": bool(
                np.allclose(
                    raw_validation["reintegrated_flux_w"],
                    raw["native_radiometric_flux_w"],
                    rtol=1e-6,
                    atol=1e-15,
                )
            ),
            "anchor_repeat_all_quantitative_gates_passed": all_gates,
        },
    }


def require_distinct_file_identities(paths: list[Path], label: str) -> int:
    identities: dict[tuple[int, int], Path] = {}
    for path in paths:
        stat_result = path.stat()
        identity = (int(stat_result.st_dev), int(stat_result.st_ino))
        require(identity != (0, 0), f"{label} identity is unusable: {path}")
        require(
            identity not in identities,
            f"{label} files are hardlink aliases: {path} and {identities.get(identity)}",
        )
        identities[identity] = path
    return len(identities)


def validate_package(
    config: dict[str, Any], audit: dict[str, Any]
) -> tuple[
    Path,
    dict[str, tuple[dict[str, Any], Path]],
    str,
    list[str],
    dict[str, Any],
]:
    package = repository_path(config["outputs"]["artifact_directory"], "matrix package")
    require(
        package.is_dir() and not package.is_symlink(),
        f"matrix package is missing or symbolic: {package}",
    )
    expected = config["outputs"]["package_inventory"]
    observed = sorted(
        path.relative_to(package).as_posix()
        for path in package.rglob("*")
        if path.is_file()
    )
    require(observed == sorted(record["path"] for record in expected), "exact 104-file package inventory differs")
    require(len(observed) == len(expected) == 104, "package file count differs")
    require(type(audit.get("artifacts")) is list and len(audit["artifacts"]) == 104, "audit artifact count differs")
    by_role: dict[str, tuple[dict[str, Any], Path]] = {}
    solve_paths: list[Path] = []
    solve_hashes: dict[str, list[str]] = {
        "irradiance_xmp": [],
        "camera_xmp": [],
        "hdr": [],
        "png": [],
        "solver_html": [],
    }
    for expected_record, audited in zip(expected, audit["artifacts"], strict=True):
        require(type(audited) is dict and set(audited) == {"path", "role", "file_size", "sha256"}, f"artifact schema differs: {expected_record['role']}")
        require(
            type(audited["path"]) is str
            and type(audited["role"]) is str
            and type(audited["file_size"]) is int
            and type(audited["sha256"]) is str
            and re.fullmatch(r"[0-9a-f]{64}", audited["sha256"]) is not None,
            f"artifact JSON types differ: {expected_record['role']}",
        )
        require(audited["role"] == expected_record["role"], f"artifact role differs: {expected_record['role']}")
        path = package / expected_record["path"]
        require_no_symbolic_components(path, package, expected_record["role"])
        require(path.is_file() and not path.is_symlink(), f"artifact is missing or symbolic: {path}")
        require_exact_tree(
            audited,
            artifact_metadata(path, expected_record["role"]),
            f"artifact binding {expected_record['role']}",
        )
        by_role[audited["role"]] = (audited, path)
        if audited["role"].startswith("matrix_"):
            solve_paths.append(path)
            for suffix in solve_hashes:
                if audited["role"].endswith("_" + suffix):
                    solve_hashes[suffix].append(audited["sha256"])
                    break
    tree = hashlib.sha256()
    for relative in observed:
        path = package / relative
        tree.update(relative.encode("utf-8"))
        tree.update(b"\0")
        tree.update(str(path.stat().st_size).encode("ascii"))
        tree.update(b"\0")
        tree.update(sha256(path).encode("ascii"))
        tree.update(b"\n")
    tree_hash = tree.hexdigest()
    require_exact_tree(
        audit.get("package"),
        {
            "path": repository_relative(package),
            "file_count": 104,
            "inventory": observed,
            "tree_sha256": tree_hash,
            "tree_hash_convention": TREE_HASH_CONVENTION,
        },
        "audit package summary",
    )
    require(
        require_distinct_file_identities(solve_paths, "per-solve artifact") == 100,
        "per-solve artifact identity count differs",
    )
    for suffix, hashes in solve_hashes.items():
        require(len(hashes) == 20, f"{suffix} artifact count differs")
    return package, by_role, tree_hash, observed, {
        "per_solve_artifact_count": 100,
        "hardlink_alias_count": 0,
        "unique_content_hash_count_by_role": {
            suffix: len(set(hashes)) for suffix, hashes in solve_hashes.items()
        },
    }


def validate_cases(
    config: dict[str, Any],
    audit: dict[str, Any],
    artifacts: dict[str, tuple[dict[str, Any], Path]],
    anchor_audit: dict[str, Any],
    dual_config: dict[str, Any],
    anchor_seeds: set[str],
    v8_seeds: set[str],
) -> tuple[list[Path], list[str], dict[str, Any]]:
    cases = audit.get("case_results")
    require(type(cases) is list and len(cases) == 20, "case result count differs")
    acceptance, solver = config["acceptance"], config["solver"]
    expected_context = anchor_audit["case_results"][0]["context_import"]
    xmp_paths: list[Path] = []
    seeds: list[str] = []
    seed_values: list[int] = []
    anchor_seed_values = {canonical_seed(seed)[1] for seed in anchor_seeds}
    v8_seed_values = {canonical_seed(seed)[1] for seed in v8_seeds}
    require(
        len(anchor_seed_values) == len(v8_seed_values) == 5
        and anchor_seed_values.isdisjoint(v8_seed_values),
        "numeric reference seed sets differ",
    )
    reports: dict[str, Any] = {}
    for solve_index, case_result in enumerate(cases):
        case_index, state_index = divmod(solve_index, 5)
        case_id, state_id = CASE_IDS[case_index], DETECTOR_STATE_IDS[state_index]
        prefix = f"matrix_{case_index:02d}_{state_id.lower()}"
        require(type(case_result) is dict and set(case_result) == COMPLETED_CASE_FIELDS, f"{case_id}/{state_id} field set differs")
        require(exact_int(case_result.get("solve_ordinal"), f"{case_id}/{state_id} solve ordinal") == solve_index + 1, f"{case_id}/{state_id} solve ordinal differs")
        require(exact_int(case_result.get("case_index"), f"{case_id}/{state_id} case index") == case_index and case_result.get("polarization_case_id") == case_id, f"{case_id}/{state_id} case identity differs")
        require_exact_tree(
            case_result.get("source_polarizer_angles_deg"),
            list(SOURCE_POLARIZER_ANGLES_DEG[case_index]),
            f"{case_id}/{state_id} source angles",
        )
        require(exact_int(case_result.get("detector_state_index"), f"{case_id}/{state_id} state index") == state_index and case_result.get("detector_state_id") == state_id, f"{case_id}/{state_id} detector identity differs")
        require(case_result.get("execution_status") == "completed" and case_result.get("solver_job_state") == "FINISHED", f"{case_id}/{state_id} did not complete")
        require("error" not in case_result and "project_cleanup_error" not in case_result, f"{case_id}/{state_id} contains an error")
        duration = case_result.get("duration_seconds")
        require(type(duration) is float, f"{case_id}/{state_id} duration is not an exact JSON float")
        require(duration > 0.0, f"{case_id}/{state_id} duration is not positive")
        require_exact_tree(case_result.get("source_feature_names"), list(SOURCE_FEATURE_NAMES), f"{case_id}/{state_id} source names")
        require_exact_tree(case_result.get("camera_layer_configuration"), {"mode_id": "BY_SOURCE", "sensor_api_method": "set_layer_type_source"}, f"{case_id}/{state_id} layer mode")
        expected_angle = config["expected_detector_state_to_camera_angle_deg"].get(state_id)
        if expected_angle is None:
            require(case_result.get("camera_angle_deg") is None, f"{case_id}/{state_id} camera angle differs")
        else:
            require(exact_int(case_result.get("camera_angle_deg"), f"{case_id}/{state_id} camera angle") == expected_angle, f"{case_id}/{state_id} camera angle differs")
        require_exact_tree(case_result.get("context_import"), expected_context, f"{case_id}/{state_id} context import")
        provenance = expected_material_provenance(
            config, dual_config, case_index, state_index
        )
        require_exact_tree(
            case_result.get("material_provenance"),
            provenance,
            f"{case_id}/{state_id} material provenance",
        )
        roles = [
            f"{prefix}_irradiance_xmp",
            f"{prefix}_camera_xmp",
            f"{prefix}_hdr",
            f"{prefix}_png",
            f"{prefix}_solver_html",
        ]
        require([record["role"] for record in case_result.get("artifacts", [])] == roles, f"{case_id}/{state_id} artifact roles differ")
        for record in case_result["artifacts"]:
            require_exact_tree(record, artifacts[record["role"]][0], f"{case_id}/{state_id} artifact metadata")
        metrics, html = solver_html_metrics(artifacts[f"{prefix}_solver_html"][1])
        require_exact_tree(
            case_result.get("solver_report"),
            metrics,
            f"{case_id}/{state_id} solver report audit",
        )
        topology = "baseline" if state_id == "NONE" else "analyzer"
        require(metrics["compute_backend"] == "cpu" and metrics["passes"] == solver["stop_condition_passes"], f"{case_id}/{state_id} backend or pass count differs")
        require(metrics["gathering_rays_per_source"] == solver["number_of_gathering_rays_per_source"] and metrics["simulation_threads"] == solver["threads"], f"{case_id}/{state_id} ray or thread count differs")
        require(metrics["splitting"] is False and metrics["maximum_surface_interactions"] == solver["max_impacts"] and metrics["ray_tracer_precision"] == "Double", f"{case_id}/{state_id} ray-tracer settings differ")
        require(metrics["source_count"] == 2, f"{case_id}/{state_id} source count differs")
        require(metrics["geometry_body_count"] == acceptance[f"expected_{topology}_scene_body_count"] and metrics["geometry_face_count"] == acceptance[f"expected_{topology}_scene_face_count"] and metrics["geometry_triangle_count"] == acceptance[f"expected_{topology}_scene_triangle_count"], f"{case_id}/{state_id} topology differs")
        require(metrics["total_errors"] <= acceptance["maximum_solver_errors"] and metrics["total_error_fraction"] <= acceptance["maximum_solver_error_fraction"], f"{case_id}/{state_id} solver errors exceed the gate")
        validate_html_provenance(
            html,
            f"V7_CAMERA_MATRIX_{case_id}_{state_id}",
            f"CAMERA_MATRIX_{case_id}_{state_id}",
            provenance,
            metrics,
        )
        png_path = artifacts[f"{prefix}_png"][1]
        png_pixels, png_header = png_rgb16(png_path)
        expected_header = {
            "width_px": 612,
            "height_px": 512,
            "bit_depth": 16,
            "color_type": 2,
            "compression_method": 0,
            "filter_method": 0,
            "interlace_method": 0,
        }
        require(png_header == expected_header and png_pixels.shape == (512, 612, 3), f"{case_id}/{state_id} PNG differs")
        expected_png = {
            "path": repository_relative(png_path),
            "nonzero_pixel_count": int(np.count_nonzero(np.max(png_pixels, axis=2) > 0)),
            **png_header,
        }
        require_exact_tree(case_result.get("png"), expected_png, f"{case_id}/{state_id} PNG audit")
        require(expected_png["nonzero_pixel_count"] > 0, f"{case_id}/{state_id} PNG has no positive support")
        hdr_path = artifacts[f"{prefix}_hdr"][1]
        hdr = radiance_hdr_rgb(hdr_path)
        channel_delta = float(np.ptp(hdr.astype(np.float64), axis=2).max())
        require(hdr.shape == (512, 612, 3) and np.all(np.isfinite(hdr)) and channel_delta <= acceptance["maximum_monochromatic_hdr_channel_delta"], f"{case_id}/{state_id} HDR differs")
        require_exact_tree(case_result.get("hdr_preview"), {"path": repository_relative(hdr_path), "integrated_signal": float(np.sum(hdr[:, :, 0], dtype=np.float64)), "maximum_channel_delta": channel_delta}, f"{case_id}/{state_id} HDR audit")
        xmp_path = artifacts[f"{prefix}_irradiance_xmp"][1]
        camera_xmp_path = artifacts[f"{prefix}_camera_xmp"][1]
        result_name = f"CAMERA_MATRIX_{case_id}_{state_id}"
        require_exact_tree(
            case_result.get("irradiance_xmp"),
            validate_xmp_file(
                xmp_path, "irradiance", f"{result_name}.Irradiance.xmp"
            ),
            f"{case_id}/{state_id} Irradiance XMP audit",
        )
        require_exact_tree(
            case_result.get("camera_xmp"),
            validate_xmp_file(
                camera_xmp_path, "camera", f"{result_name}.Irradiance.xmp"
            ),
            f"{case_id}/{state_id} camera XMP audit",
        )
        require(
            all(not xmp_path.samefile(prior) for prior in xmp_paths),
            f"{case_id}/{state_id} XMP aliases an earlier solve",
        )
        xmp_paths.append(xmp_path)
        seed, seed_value = canonical_seed(metrics["main_seed_hex"])
        seeds.append(seed)
        seed_values.append(seed_value)
        reports[f"{case_id}/{state_id}"] = metrics
    require(len(set(seed_values)) == 20, "new matrix seeds are not numerically unique")
    require(set(seed_values).isdisjoint(anchor_seed_values), "new matrix seeds overlap anchor seeds")
    require(set(seed_values).isdisjoint(v8_seed_values), "new matrix seeds overlap v8 seeds")
    expected_seed_record = {
        "new_seed_by_case_and_detector_state": {
            case_id: dict(zip(DETECTOR_STATE_IDS, seeds[index * 5 : index * 5 + 5], strict=True))
            for index, case_id in enumerate(CASE_IDS)
        },
        "anchor_reference_seeds": sorted(anchor_seeds),
        "v8_reference_seeds": sorted(v8_seeds),
        "new_seed_uint64_by_case_and_detector_state": {
            case_id: dict(
                zip(
                    DETECTOR_STATE_IDS,
                    seed_values[index * 5 : index * 5 + 5],
                    strict=True,
                )
            )
            for index, case_id in enumerate(CASE_IDS)
        },
        "anchor_reference_seed_uint64": sorted(anchor_seed_values),
        "v8_reference_seed_uint64": sorted(v8_seed_values),
        "canonical_lowercase_hex": True,
        "single_main_seed_occurrence_per_report": True,
        "new_seeds_unique": True,
        "new_seeds_disjoint_from_anchor": True,
        "new_seeds_disjoint_from_v8": True,
    }
    require_exact_tree(audit.get("solver_seed_validation"), expected_seed_record, "audit seed validation")
    return xmp_paths, seeds, reports


def validate_extraction_binding_records(
    validated: Any,
    viewer_files: Any,
    config: dict[str, Any],
    implementation_hashes: dict[str, str],
    dependency_hashes: dict[str, str],
) -> None:
    exact_keys(
        validated,
        {"runner", "matrix_extractor", "validator", "single_case_anchor_extractor"},
        "extraction implementation bindings",
    )
    for name, relative in config["implementation_files"].items():
        path = repository_path(relative, f"implementation {name}")
        require_exact_tree(
            validated[name],
            {
                "path": relative,
                "present": True,
                "file_size": path.stat().st_size,
                "sha256": implementation_hashes[name],
            },
            f"extraction production implementation binding {name}",
        )
    child_extractor = repository_path(
        config["dependencies"]["anchor_extractor"], "anchor extractor"
    )
    require_exact_tree(
        validated["single_case_anchor_extractor"],
        {
            "path": repository_relative(child_extractor),
            "present": True,
            "file_size": child_extractor.stat().st_size,
            "sha256": dependency_hashes["anchor_extractor"],
            "invocation_count": 4,
            "xmp_count_per_invocation": 5,
        },
        "extraction child binding",
    )

    runtime_contract = config["extractor_contract"]["viewer_runtime_files"]
    exact_keys(viewer_files, set(runtime_contract), "extraction Viewer runtime files")
    for name, expected in runtime_contract.items():
        path = Path(expected["path"]).resolve()
        require(
            path.is_file() and raw_sha256(path) == expected["sha256"],
            f"current Viewer runtime differs: {name}",
        )
        require_exact_tree(
            viewer_files[name],
            {
                "path": str(path),
                "file_size": path.stat().st_size,
                "sha256": expected["sha256"],
                "hash_convention": "raw bytes",
            },
            f"extraction Viewer runtime binding {name}",
        )


def validate_extraction_summary(
    summary: dict[str, Any],
    config: dict[str, Any],
    xmp_paths: list[Path],
    implementation_hashes: dict[str, str],
    dependency_hashes: dict[str, str],
    raw_path: Path,
    raw: dict[str, np.ndarray],
) -> None:
    contract = config["extraction_summary_contract"]
    require(list(summary) == contract["required_top_level_fields"], "extraction summary top-level order differs")
    require(exact_int(summary["schema_version"], "extraction summary schema") == 1 and summary["status"] == "passed_extraction_contract_only" and summary["status_scope"] == contract["status_scope"], "extraction summary status differs")
    require(summary["manifest_id"] == config["manifest_id"], "extraction summary manifest differs")
    require(summary["quantity"] == "camera sensor-plane irradiance by polarization case, detector state and source feature" and summary["units"] == "W/m^2", "extraction summary quantity differs")
    require(summary["array_layout"] == "maps_w_m2[polarization_case, detector_state, source_feature, pixel_y, pixel_x]" and summary["native_xmp_to_camera_raster_transform"] == "horizontal_flip", "extraction summary layout differs")
    require_exact_tree(summary["hash_convention"], {"algorithm": "sha256", "recognized_text_suffixes": sorted(TEXT_HASH_SUFFIXES), "text_newline_normalization": "CRLF and CR converted to LF", "other_files": "raw bytes"}, "extraction hash convention")
    require(summary["deterministic_npz_scope"] == config["extractor_contract"]["deterministic_npz_scope"], "extraction deterministic-NPZ scope differs")
    require_exact_tree(summary["frozen_order"], {"flattening": "case-major/state-major", "polarization_case_ids": list(CASE_IDS), "source_polarizer_angles_deg": [list(value) for value in SOURCE_POLARIZER_ANGLES_DEG], "detector_state_ids": list(DETECTOR_STATE_IDS), "source_feature_names": list(SOURCE_FEATURE_NAMES)}, "extraction frozen order")
    require_exact_tree(
        summary["config"],
        {
            "path": repository_relative(DEFAULT_CONFIG),
            "file_size": DEFAULT_CONFIG.stat().st_size,
            "sha256": EXPECTED_CONFIG_SHA256,
            "structure_sha256": "6fc96dc0cc9308d9c03f7029c956f8dc83592e16a189f321e831b53b140a7e8e",
            "structure_record_count": 1194,
            "manifest_id": config["manifest_id"],
            "validated_frozen_dependency_sha256": config["frozen_sha256"],
        },
        "extraction config binding",
    )
    require_exact_tree(summary["implementation"], {"path": repository_relative(EXTRACTOR), "file_size": EXTRACTOR.stat().st_size, "sha256": EXPECTED_EXTRACTOR_SHA256}, "extraction implementation binding")
    runtime = summary["runtime_binding"]
    expected_python = Path(config["extractor_contract"]["viewer_python_path"]).resolve()
    expected_viewer_directory = Path(config["extractor_contract"]["viewer_directory"]).resolve()
    require(set(runtime) == {"python_executable", "python_sha256", "viewer_directory", "anchor_audit_dependency", "viewer_files", "subprocess_timeout_seconds", "launcher_gate_timeout_seconds", "launcher_python_flags", "combined_log_byte_limit", "log_tail_bytes", "log_capture", "taskkill_path", "process_tree_containment", "subprocess_cwd", "environment_passthrough_names", "environment_overrides"}, "extraction runtime schema differs")
    require(Path(runtime["python_executable"]).resolve() == expected_python and runtime["python_sha256"] == config["extractor_contract"]["viewer_python_sha256"], "extraction Viewer Python binding differs")
    require(Path(runtime["viewer_directory"]).resolve() == expected_viewer_directory, "extraction Viewer directory differs")
    require(runtime["anchor_audit_dependency"] == "anchor_audit_v1" and exact_int(runtime["subprocess_timeout_seconds"], "extractor subprocess timeout") == config["extractor_contract"]["single_case_subprocess_timeout_seconds"] and exact_int(runtime["launcher_gate_timeout_seconds"], "extractor launcher timeout") == config["extractor_contract"]["single_case_launcher_gate_timeout_seconds"], "extraction runtime timeout binding differs")
    require_exact_tree(runtime["launcher_python_flags"], config["extractor_contract"]["single_case_launcher_python_flags"], "extraction launcher Python flags")
    require(exact_int(runtime["combined_log_byte_limit"], "extractor combined log limit") == config["extractor_contract"]["single_case_combined_log_byte_limit"] and exact_int(runtime["log_tail_bytes"], "extractor log tail") == config["extractor_contract"]["single_case_log_tail_bytes"], "extraction child-launch binding differs")
    require(runtime["log_capture"] == "pre-read shared hard-budget reservations with joined bounded-tail pipe readers" and runtime["taskkill_path"] == config["extractor_contract"]["taskkill_path"] and runtime["subprocess_cwd"] == ".", "extraction process-containment binding differs")
    require(type(runtime["process_tree_containment"]) is str and "kill-on-close Windows Job Object" in runtime["process_tree_containment"], "extraction process-tree containment differs")
    require_exact_tree(runtime["environment_passthrough_names"], config["extractor_contract"]["subprocess_environment_passthrough"], "extraction environment passthrough")
    require_exact_tree(runtime["environment_overrides"], config["extractor_contract"]["subprocess_environment_overrides"], "extraction environment overrides")
    require(raw_sha256(expected_python) == runtime["python_sha256"], "current Viewer Python raw hash differs")
    validate_extraction_binding_records(
        summary["validated_implementations"],
        runtime["viewer_files"],
        config,
        implementation_hashes,
        dependency_hashes,
    )
    software = summary["software"]
    require(set(software) == {"python", "python_executable", "python_implementation", "architecture_bits", "numpy", "zlib_compile_version", "zlib_runtime_version", "viewer_directory"}, "extraction software schema differs")
    require(
        software["python_implementation"] == "CPython"
        and re.fullmatch(r"3\.10(?:\.\d+)?", software["python"]) is not None
        and exact_int(software["architecture_bits"], "extractor architecture") == 64
        and Path(software["python_executable"]).resolve() == expected_python
        and Path(software["viewer_directory"]).resolve() == expected_viewer_directory
        and all(type(software[name]) is str and software[name] for name in ("numpy", "zlib_compile_version", "zlib_runtime_version")),
        "extraction software binding differs",
    )
    require(len(summary["inputs"]) == 20, "extraction input count differs")
    for solve_index, (record, path) in enumerate(zip(summary["inputs"], xmp_paths, strict=True)):
        case_index, state_index = divmod(solve_index, 5)
        exact_keys(record, {"solve_ordinal", "case_index", "polarization_case_id", "source_polarizer_angles_deg", "detector_state_index", "detector_state_id", "path", "file_size", "sha256"}, f"extraction input {solve_index}")
        require(exact_int(record["solve_ordinal"], f"extraction input {solve_index} ordinal") == solve_index + 1 and exact_int(record["case_index"], f"extraction input {solve_index} case") == case_index and record["polarization_case_id"] == CASE_IDS[case_index] and exact_int(record["detector_state_index"], f"extraction input {solve_index} state") == state_index and record["detector_state_id"] == DETECTOR_STATE_IDS[state_index], f"extraction input identity differs at {solve_index}")
        require_exact_tree(record["source_polarizer_angles_deg"], list(SOURCE_POLARIZER_ANGLES_DEG[case_index]), f"extraction input source angles at {solve_index}")
        require(record["path"] == repository_relative(path) and exact_int(record["file_size"], f"extraction input {solve_index} size") == path.stat().st_size and record["sha256"] == sha256(path), f"extraction input binding differs at {solve_index}")
    expected_hashes_by_case = {
        case_id: {
            state_id: sha256(xmp_paths[case_index * 5 + state_index])
            for state_index, state_id in enumerate(DETECTOR_STATE_IDS)
        }
        for case_index, case_id in enumerate(CASE_IDS)
    }
    require(summary["input_sha256_by_case_and_detector_state"] == expected_hashes_by_case, "extraction input hash matrix differs")
    require(len(summary["case_summaries"]) == 4, "extraction child summary count differs")
    transient = contract["transient_single_case_summary"]
    file_keys = {
        "state_index", "detector_state_id", "path", "file_size", "sha256",
        "pixel_dimensions_x_y", "bounds_mm", "pixel_size_mm", "pixel_area_m2",
        "measure_type", "sensor_type", "is_radiometric", "is_irradiance",
        "native_flux_accessor", "separation_mode_code", "separation_mode",
        "layer_count", "observed_layer_names_in_native_order", "canonical_layers",
    }
    layer_keys = {
        "source_index", "source_feature_name", "native_layer_name",
        "native_layer_index", "minimum_w_m2", "maximum_w_m2",
        "nonzero_pixel_count", "integrated_flux_w", "native_radiometric_flux_w",
        "integration_native_difference_w",
    }
    for index, record in enumerate(summary["case_summaries"]):
        require(list(record) == transient["required_fields"] and exact_int(record["case_index"], f"transient case {index} index") == index and record["polarization_case_id"] == CASE_IDS[index], f"transient extraction summary differs at case {index}")
        require(record["schema_id"] == transient["schema_id"] and record["status"] == transient["status"] and record["status_scope"] == transient["status_scope"], f"transient extraction status differs at case {index}")
        case_paths = xmp_paths[index * 5 : index * 5 + 5]
        expected_hashes = {
            state_id: sha256(path)
            for state_id, path in zip(DETECTOR_STATE_IDS, case_paths, strict=True)
        }
        require_exact_tree(record["source_polarizer_angles_deg"], list(SOURCE_POLARIZER_ANGLES_DEG[index]), f"transient extraction source angles at case {index}")
        require_exact_tree(record["detector_state_ids"], list(DETECTOR_STATE_IDS), f"transient extraction detector states at case {index}")
        require_exact_tree(record["source_feature_names"], list(SOURCE_FEATURE_NAMES), f"transient extraction source names at case {index}")
        require(record["input_sha256_by_detector_state"] == expected_hashes, f"transient extraction hashes differ at case {index}")
        require(set(record["observed_native_layer_order_by_detector_state"]) == set(DETECTOR_STATE_IDS), f"transient native-order state set differs at case {index}")
        require_exact_tree(record["observed_is_radiometric_by_detector_state"], {state_id: False for state_id in DETECTOR_STATE_IDS}, f"transient radiometric metadata at case {index}")
        require(record["native_xmp_to_camera_raster_transform"] == "horizontal_flip", f"transient extraction raster transform differs at case {index}")
        require_exact_tree(record["integration_tolerance"], {"relative": 1e-6, "absolute_w": 1e-15}, f"transient extraction integration tolerance at case {index}")
        require(len(record["files"]) == 5, f"transient extraction file count differs at case {index}")
        for state_index, (file_record, state_id, path) in enumerate(zip(record["files"], DETECTOR_STATE_IDS, case_paths, strict=True)):
            exact_keys(file_record, file_keys, f"transient file {index}/{state_id}")
            native_order = file_record["observed_layer_names_in_native_order"]
            require(exact_int(file_record["state_index"], f"transient {index}/{state_id} state") == state_index and file_record["detector_state_id"] == state_id and file_record["path"] == repository_relative(path) and exact_int(file_record["file_size"], f"transient {index}/{state_id} size") == path.stat().st_size and file_record["sha256"] == sha256(path), f"transient extraction input differs at {index}/{state_id}")
            require_exact_tree(file_record["pixel_dimensions_x_y"], [612, 512], f"transient {index}/{state_id} pixel dimensions")
            require(exact_int(file_record["measure_type"], f"transient {index}/{state_id} measure type") == 0 and exact_int(file_record["sensor_type"], f"transient {index}/{state_id} sensor type") == 3 and file_record["is_radiometric"] is False and file_record["is_irradiance"] is True, f"transient extraction XMP metadata differs at {index}/{state_id}")
            require(file_record["native_flux_accessor"] == "GetRadiometricFlux" and exact_int(file_record["separation_mode_code"], f"transient {index}/{state_id} separation code") == 1 and file_record["separation_mode"] == "Source" and exact_int(file_record["layer_count"], f"transient {index}/{state_id} layer count") == 2 and type(native_order) is list and len(native_order) == 2 and len(set(native_order)) == 2 and set(native_order) == set(SOURCE_FEATURE_NAMES), f"transient extraction native layers differ at {index}/{state_id}")
            require(record["observed_native_layer_order_by_detector_state"][state_id] == native_order, f"transient native-order summary differs at {index}/{state_id}")
            expected_bounds = raw["bounds_mm"][index, state_index, 0]
            expected_pixel_size = raw["pixel_size_mm"][index, state_index, 0]
            require(file_record["bounds_mm"] == expected_bounds.tolist() and all(type(value) is float for value in file_record["bounds_mm"]), f"transient bounds differ at {index}/{state_id}")
            require(file_record["pixel_size_mm"] == expected_pixel_size.tolist() and all(type(value) is float for value in file_record["pixel_size_mm"]), f"transient pixel size differs at {index}/{state_id}")
            expected_area = float(np.prod(expected_pixel_size, dtype=np.float64) * np.float64(1e-6))
            require(type(file_record["pixel_area_m2"]) is float and file_record["pixel_area_m2"] == expected_area, f"transient pixel area differs at {index}/{state_id}")
            layers = file_record["canonical_layers"]
            require(type(layers) is list and len(layers) == 2, f"transient layer count differs at {index}/{state_id}")
            for source_index, (layer, source_name) in enumerate(zip(layers, SOURCE_FEATURE_NAMES, strict=True)):
                label = f"transient {index}/{state_id}/{source_name}"
                exact_keys(layer, layer_keys, label)
                values = raw["maps_w_m2"][index, state_index, source_index]
                integrated = float(raw["integrated_flux_w"][index, state_index, source_index])
                native = float(raw["native_radiometric_flux_w"][index, state_index, source_index])
                require(exact_int(layer["source_index"], label + " source index") == source_index and layer["source_feature_name"] == source_name and layer["native_layer_name"] == source_name and exact_int(layer["native_layer_index"], label + " native index") == native_order.index(source_name), label + " identity differs")
                require(type(layer["minimum_w_m2"]) is float and layer["minimum_w_m2"] == float(values.min()) and type(layer["maximum_w_m2"]) is float and layer["maximum_w_m2"] == float(values.max()), label + " extrema differ")
                require(exact_int(layer["nonzero_pixel_count"], label + " nonzero count") == int(np.count_nonzero(values > np.float32(0.0))) and layer["nonzero_pixel_count"] > 0, label + " positive support differs")
                require(type(layer["integrated_flux_w"]) is float and layer["integrated_flux_w"] == integrated and type(layer["native_radiometric_flux_w"]) is float and layer["native_radiometric_flux_w"] == native and type(layer["integration_native_difference_w"]) is float and layer["integration_native_difference_w"] == integrated - native, label + " flux summary differs")
        child_npz = record["child_npz"]
        require(set(child_npz) == {"file_size", "sha256", "field_names", "allow_pickle_required", "schema"} and exact_int(child_npz["file_size"], f"transient child NPZ {index} size") > 0 and re.fullmatch(r"[0-9a-f]{64}", child_npz["sha256"]) is not None, f"transient child NPZ binding differs at case {index}")
        require(child_npz["field_names"] == config["extractor_contract"]["single_case_expected_npz_fields"] and child_npz["allow_pickle_required"] is False and set(child_npz["schema"]) == set(child_npz["field_names"]), f"transient child NPZ schema differs at case {index}")
        for name in SINGLE_CASE_FIELDS:
            if name == "source_paths":
                array = np.asarray([str(path) for path in case_paths], dtype=np.str_)
            else:
                array = raw[name] if name in {"detector_state_ids", "source_feature_names"} else raw[name][index]
            require_exact_tree(child_npz["schema"][name], {"dtype": str(array.dtype), "shape": list(array.shape), "axes": SINGLE_CASE_AXES[name]}, f"transient child NPZ field schema at {index}/{name}")
        require_exact_tree(record["software"], {name: software[name] for name in ("python", "python_executable", "python_implementation", "architecture_bits", "viewer_directory")}, f"transient child software at case {index}")
        require_exact_tree(record["temporary_outputs"], {"retained": False, "paths_recorded": False, "deleted_by_temporary_directory": True}, f"transient extraction outputs at case {index}")
    require_exact_tree(summary["temporary_single_case_outputs"], {"retained": False, "paths_recorded": False, "package_artifacts": False, "temporary_directory_count": 4}, "temporary extraction output contract")
    npz_record = summary["npz"]
    require(set(npz_record) == {"path", "file_size", "sha256", "field_names", "allow_pickle_required", "object_arrays_present", "source_path_representation", "compression", "schema"}, "raw NPZ summary schema differs")
    require(npz_record["path"] == repository_relative(raw_path) and exact_int(npz_record["file_size"], "raw NPZ summary size") == raw_path.stat().st_size and npz_record["sha256"] == sha256(raw_path) and npz_record["field_names"] == list(RAW_FIELDS), "raw NPZ summary binding differs")
    require(npz_record["allow_pickle_required"] is False and npz_record["object_arrays_present"] is False and npz_record["source_path_representation"] == "repository-relative POSIX" and npz_record["compression"] == "ZIP_DEFLATED level 9 with fixed 1980-01-01 entry timestamps", "raw NPZ serialization contract differs")
    require(set(npz_record["schema"]) == set(RAW_FIELDS) and all(set(record) == {"dtype", "shape", "axes"} for record in npz_record["schema"].values()), "raw NPZ field schema differs")
    for name in RAW_FIELDS:
        require_exact_tree(
            npz_record["schema"][name],
            {
                "dtype": str(raw[name].dtype),
                "shape": list(raw[name].shape),
                "axes": MATRIX_AXES[name],
            },
            f"raw NPZ summary schema {name}",
        )
    require_exact_tree(summary["output_sha256"], {"npz": sha256(raw_path)}, "raw NPZ output hash")
    publication = summary["publication"]
    exact_keys(
        publication,
        {
            "overwrite_requested", "lock_filename", "lock_schema_id",
            "run_binding_sha256", "stale_lock_recovery", "advisory_guard",
            "staging", "stage_identity_and_hash_rechecked",
            "published_destination_identity_and_hash_captured",
            "completion_marker_rechecked_before_metadata_lock_removal",
            "rollback_requires_identity_and_hash_match",
            "foreign_replacement_preserved_and_reported",
            "durable_publication_primitive", "lock_cleanup_required_before_success_output",
            "summary_marker_removed_on_lock_cleanup_failure", "publication_order",
            "completion_marker", "summary_published_last",
        },
        "extractor publication",
    )
    require(type(publication["overwrite_requested"]) is bool, "extractor overwrite type differs")
    require(re.fullmatch(r"[0-9a-f]{64}", publication["run_binding_sha256"]) is not None and publication["lock_filename"] == config["extractor_contract"]["publication_lock_filename"] and publication["lock_schema_id"] == config["extractor_contract"]["publication_lock_schema_id"], "extractor publication lock binding differs")
    require(publication["stage_identity_and_hash_rechecked"] is True and publication["published_destination_identity_and_hash_captured"] is True and publication["completion_marker_rechecked_before_metadata_lock_removal"] is True, "extractor publication verification differs")
    require(publication["rollback_requires_identity_and_hash_match"] is True and publication["foreign_replacement_preserved_and_reported"] is True and publication["lock_cleanup_required_before_success_output"] is True and publication["summary_marker_removed_on_lock_cleanup_failure"] is True, "extractor publication cleanup contract differs")
    require(publication["summary_published_last"] is True and publication["completion_marker"] == config["outputs"]["publication_completion_marker"], "extractor publication marker differs")
    require_exact_tree(publication["publication_order"], [config["outputs"]["extractor_npz"], config["outputs"]["extractor_summary"]], "extractor publication order")
    require(publication["staging"] == "lock-registered descriptor-backed random exclusive same-directory files", "extractor staging contract differs")
    expected_primitive = (
        "MoveFileExW MOVEFILE_WRITE_THROUGH"
        + (" with MOVEFILE_REPLACE_EXISTING" if publication["overwrite_requested"] else " without replacement")
        if os.name == "nt"
        else (
            "POSIX os.replace plus parent fsync"
            if publication["overwrite_requested"]
            else "POSIX hard-link plus parent fsync"
        )
    )
    require(publication["durable_publication_primitive"] == expected_primitive, "extractor publication primitive differs")
    recovery = exact_keys(
        publication["stale_lock_recovery"],
        {"performed", "reason", "prior_pid", "prior_hostname", "prior_process_creation_identity", "removed_stage_files", "already_missing_stage_files"},
        "extractor stale-lock recovery",
    )
    require(type(recovery["performed"]) is bool and type(recovery["removed_stage_files"]) is list and type(recovery["already_missing_stage_files"]) is list, "extractor stale-lock recovery types differ")
    if recovery["performed"]:
        require(recovery["reason"] in {"owner_dead", "pid_reused"} and type(recovery["prior_pid"]) is int and type(recovery["prior_hostname"]) is str and type(recovery["prior_process_creation_identity"]) is dict, "extractor performed stale-lock recovery differs")
    else:
        require_exact_tree(recovery, {"performed": False, "reason": None, "prior_pid": None, "prior_hostname": None, "prior_process_creation_identity": None, "removed_stage_files": [], "already_missing_stage_files": []}, "extractor no-recovery record")
    guard = exact_keys(publication["advisory_guard"], {"path", "backend", "outside_artifact_root", "acquired_before_metadata_lock", "held_through_metadata_lock_cleanup", "package_artifact"}, "extractor advisory guard")
    npz_output = raw_path.resolve()
    summary_output = (raw_path.parent / config["outputs"]["extractor_summary"]).resolve()
    key = "\n".join(("polycamera-publication-advisory-guard-v1", os.path.normcase(os.path.normpath(str(REPO_ROOT.resolve()))), os.path.normcase(os.path.normpath(str(npz_output))), os.path.normcase(os.path.normpath(str(summary_output))))).encode("utf-8")
    expected_guard_path = Path(tempfile.gettempdir()).resolve() / "polycamera-publication-guards-v1" / f"{hashlib.sha256(key).hexdigest()}.guard"
    expected_backend = "msvcrt.locking(LK_NBLCK, one byte)" if os.name == "nt" else "fcntl.flock(LOCK_EX|LOCK_NB)"
    require_exact_tree(guard, {"path": str(expected_guard_path), "backend": expected_backend, "outside_artifact_root": True, "acquired_before_metadata_lock": True, "held_through_metadata_lock_cleanup": True, "package_artifact": False}, "extractor advisory guard binding")


def validate_whole_run_controls(
    audit: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    package = repository_path(config["outputs"]["artifact_directory"], "matrix package")
    validation = repository_path(config["outputs"]["validation"], "validation")
    final_path = package / config["outputs"]["final_npz"]
    final_stage = final_npz_stage_path(final_path)
    protected = [
        DEFAULT_AUDIT.with_name(DEFAULT_AUDIT.name + ".tmp"),
        DEFAULT_AUDIT,
        validation.with_name(validation.name + ".tmp"),
        validation,
        package,
    ]
    canonical = [
        os.path.normcase(os.path.normpath(str(path.resolve()))) for path in protected
    ]
    binding = hashlib.sha256(
        (WHOLE_RUN_LOCK_SCHEMA + "\n" + "\n".join(canonical)).encode("utf-8")
    ).hexdigest()
    lock_path = Path(tempfile.gettempdir()).resolve() / f"{binding}.polycamera-whole-run.lock"
    backend = (
        "msvcrt.locking(LK_NBLCK, one byte)"
        if os.name == "nt"
        else "fcntl.flock(LOCK_EX|LOCK_NB)"
    )
    require_exact_tree(
        audit.get("whole_run_lock"),
        {
            "schema_id": WHOLE_RUN_LOCK_SCHEMA,
            "path": str(lock_path),
            "backend": backend,
            "binding_sha256": binding,
            "protected_paths": [str(path.resolve()) for path in protected],
            "acquired_before_state_inspection": True,
            "held_through_final_audit_write": True,
        },
        "whole-run lock record",
    )

    configured_cleanup = [
        str(DEFAULT_AUDIT.with_name(DEFAULT_AUDIT.name + ".tmp").resolve()),
        str(validation.with_name(validation.name + ".tmp").resolve()),
        str(validation.resolve()),
        str(package.resolve()),
        str(Path(os.path.abspath(final_stage))),
        *[
            str((package / "cases" / case_id / state_id).resolve())
            for case_id in CASE_IDS
            for state_id in DETECTOR_STATE_IDS
        ],
    ]
    cleanup = exact_keys(
        audit.get("whole_run_cleanup"),
        {"configured_paths", "removed_paths", "policy"},
        "whole-run cleanup",
    )
    require_exact_tree(
        cleanup["configured_paths"], configured_cleanup, "whole-run cleanup allowlist"
    )
    require(
        cleanup["policy"]
        == "only exact fixed outputs, the deterministic final-NPZ stage, and the twenty configured solve directories may be removed",
        "whole-run cleanup policy differs",
    )
    require(
        type(cleanup["removed_paths"]) is list
        and len(cleanup["removed_paths"]) == len(set(cleanup["removed_paths"]))
        and set(cleanup["removed_paths"]).issubset(configured_cleanup),
        "whole-run cleanup record differs",
    )
    require(
        not final_stage.exists() and not final_stage.is_symlink(),
        "deterministic final-NPZ stage remains after publication",
    )

    integrity = exact_keys(
        audit.get("asset_integrity"),
        {"snapshots", "checks", "final_status", "policy"},
        "asset integrity",
    )
    require(
        integrity["final_status"] == "passed"
        and integrity["policy"]
        == "exact path identity, size and hash rechecked immediately before and after every new solve and around extractor/final publication",
        "asset-integrity policy or status differs",
    )
    snapshots = integrity["snapshots"]
    expected_paths = expected_asset_paths(config, package)
    validate_asset_snapshot_map(snapshots, expected_paths)
    require(
        len(expected_paths) == len(set(expected_paths.values())),
        "asset snapshot paths are duplicated",
    )
    require(
        expected_paths["package:context_material"].read_bytes()
        == CONTEXT_MATERIAL_BYTES,
        "snapshotted context material bytes differ",
    )
    reused = 0
    if "resume" in audit:
        reused = exact_int(
            audit["resume"]["reused_completed_solve_count"],
            "resume reused solve count",
        )
        require(0 <= reused <= 20, "resume reused solve count differs")
    expected_checkpoints = [
        checkpoint
        for solve_index in range(reused + 1, 21)
        for checkpoint in (f"before_solve_{solve_index:02d}", f"after_solve_{solve_index:02d}")
    ]
    expected_checkpoints.extend(
        [
            "before_matrix_extractor_publication",
            "after_matrix_extractor_publication",
            "before_final_npz_publication",
            "after_final_npz_publication",
            "before_final_audit_publication",
        ]
    )
    checks = integrity["checks"]
    require(type(checks) is list and len(checks) == len(expected_checkpoints), "asset recheck count differs")
    for record, checkpoint in zip(checks, expected_checkpoints, strict=True):
        require_exact_tree(
            record,
            {
                "checkpoint": checkpoint,
                "asset_count": len(snapshots),
                "status": "passed",
            },
            f"asset recheck {checkpoint}",
        )
    limitations = [
        "Positive finite PNG/HDR parsing establishes preview integrity but does not establish pixelwise support equivalence with native XMP source layers."
    ]
    require_exact_tree(
        audit.get("residual_provenance_limitations"),
        limitations,
        "residual provenance limitation",
    )
    return {
        "lock_binding_sha256": binding,
        "asset_count": len(snapshots),
        "recheck_count": len(checks),
        "status": "passed",
    }


def validate_runner_software(software: Any, config: dict[str, Any]) -> None:
    expected_serializer = {
        "container": "ZIP_DEFLATED",
        "compresslevel": 9,
        "member_timestamp": [1980, 1, 1, 0, 0, 0],
        "member_create_system": 3,
        "member_mode_octal": "0600",
        "numpy_save_allow_pickle": False,
    }
    exact_keys(
        software,
        {
            "ansys_release", "ansys_speos_core_version", "solver_python",
            "solver_python_executable", "python_implementation", "architecture_bits",
            "numpy", "zlib_compile_version", "zlib_runtime_version", "viewer_python",
            "final_npz_serializer",
        },
        "runner software",
    )
    require(
        software["ansys_release"] == "261"
        and type(software["ansys_speos_core_version"]) is str
        and bool(software["ansys_speos_core_version"])
        and software["solver_python"] == platform.python_version()
        and Path(software["solver_python_executable"]).resolve() == Path(sys.executable).resolve()
        and software["python_implementation"] == platform.python_implementation()
        and exact_int(software["architecture_bits"], "runner architecture")
        == struct.calcsize("P") * 8
        and software["numpy"] == np.__version__
        and software["zlib_compile_version"] == zlib.ZLIB_VERSION
        and software["zlib_runtime_version"] == zlib.ZLIB_RUNTIME_VERSION
        and Path(software["viewer_python"]).resolve()
        == Path(config["extractor_contract"]["viewer_python_path"]).resolve()
        and exact_tree_equal(software["final_npz_serializer"], expected_serializer),
        "runner software/version binding differs",
    )


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    require(config_path == DEFAULT_CONFIG.resolve(), "validator accepts only the dedicated matrix config")
    require(audit_path == DEFAULT_AUDIT.resolve(), "validator accepts only the dedicated matrix audit")
    require(config_path.is_file(), f"config is missing: {config_path}")
    require(audit_path.is_file(), f"audit is missing: {audit_path}")
    require(RUNNER.is_file() and EXTRACTOR.is_file(), "matrix implementation file is missing")
    require(sha256(config_path) == EXPECTED_CONFIG_SHA256, "current config hash differs")
    require(sha256(RUNNER) == EXPECTED_RUNNER_SHA256, "current runner hash differs")
    require(sha256(EXTRACTOR) == EXPECTED_EXTRACTOR_SHA256, "current extractor hash differs")
    config, audit = load_json(config_path), load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    validate_config_contract(config)
    dependencies = {
        name: repository_path(relative, f"dependency {name}")
        for name, relative in config["dependencies"].items()
    }
    dependency_hashes: dict[str, str] = {}
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}")
        dependency_hashes[name] = sha256(path)
        require(dependency_hashes[name] == config["frozen_sha256"][name], f"frozen dependency differs: {name}")
    implementation_paths = {
        name: repository_path(relative, f"implementation {name}")
        for name, relative in config["implementation_files"].items()
    }
    require(implementation_paths == {"runner": RUNNER.resolve(), "matrix_extractor": EXTRACTOR.resolve(), "validator": Path(__file__).resolve()}, "implementation paths differ")
    implementation_hashes = {name: sha256(path) for name, path in implementation_paths.items()}
    require(implementation_hashes["runner"] == EXPECTED_RUNNER_SHA256 and implementation_hashes["matrix_extractor"] == EXPECTED_EXTRACTOR_SHA256, "implementation hashes differ")
    anchor_audit = load_json(dependencies["anchor_audit_v1"])
    anchor_validation = load_json(dependencies["anchor_validation_v1"])
    anchor_config = load_json(dependencies["anchor_config_v1"])
    require(anchor_audit.get("execution_status") == "passed" and anchor_validation.get("status") == "passed", "anchor evidence is not passed")
    require(anchor_validation["inputs"]["audit"]["sha256"] == dependency_hashes["anchor_audit_v1"], "anchor validation audit binding differs")
    require(anchor_validation["inputs"]["config"]["sha256"] == dependency_hashes["anchor_config_v1"], "anchor validation config binding differs")
    require(anchor_validation["inputs"]["runner"]["sha256"] == dependency_hashes["anchor_runner"], "anchor validation runner binding differs")
    require(anchor_validation["inputs"]["extractor"]["sha256"] == dependency_hashes["anchor_extractor"], "anchor validation extractor binding differs")
    require(anchor_validation["validator"]["sha256"] == dependency_hashes["anchor_validator"], "anchor validation validator binding differs")
    matrix_detector_states = [
        {key: value for key, value in record.items() if key != "state_index"}
        for record in config["detector_states"]
    ]
    require_exact_tree(matrix_detector_states, anchor_config["detector_states"], "matrix detector analyzers")
    require_exact_tree(config["expected_detector_state_to_camera_angle_deg"], anchor_config["expected_detector_state_to_camera_angle_deg"], "matrix detector mapping")
    require_exact_tree(config["camera_frame_dofp_tile_deg"], anchor_config["camera_frame_dofp_tile_deg"], "matrix DoFP tile")
    require_exact_tree(config["layer_mode"], anchor_config["layer_mode"], "matrix layer contract")
    require_exact_tree(config["solver"], anchor_config["solver"], "matrix solver contract")
    for key in ("turntable_station_id", "commanded_angle_deg", "target_geometry_id", "material_id", "target_surface_finish", "wavelength_nm"):
        require_exact_tree(config["scene"][key], anchor_config["scene"][key], f"matrix anchor scene {key}")
    dual_config = load_json(dependencies["dual_spot_polarization_config_v1"])
    selected_dual_cases = {
        record["case_id"]: [record["spot_0_angle_deg"], record["spot_1_angle_deg"]]
        for record in dual_config["cases"]
        if record["case_id"] in CASE_IDS
    }
    require_exact_tree(selected_dual_cases, dict(zip(CASE_IDS, (list(value) for value in SOURCE_POLARIZER_ANGLES_DEG), strict=True)), "matrix source-polarizer cases")
    anchor_seeds = set(anchor_validation["solver_validation"]["new_seed_by_detector_state"].values())
    v8_seeds = set(anchor_validation["solver_validation"]["v8_seed_by_detector_state"].values())
    require(len(anchor_seeds) == len(v8_seeds) == 5 and anchor_seeds.isdisjoint(v8_seeds), "frozen reference seed sets differ")
    require(exact_int(audit.get("schema_version"), "audit schema_version") == 1 and audit.get("audit_id") == config["audit_id"], "audit identity differs")
    require(audit.get("execution_status") == "passed" and audit.get("last_completed_stage") == TERMINAL_STAGE, "matrix audit did not pass")
    require_exact_tree(audit.get("failures"), [], "audit failures")
    expected_audit_fields = {
        "audit_id",
        "schema_version",
        "config_path",
        "hash_convention",
        "execution_status",
        "last_completed_stage",
        "date",
        "engineering_status",
        "claim_boundary",
        "scene",
        "polarization_cases",
        "detector_states",
        "solve_order",
        "expected_detector_state_to_camera_angle_deg",
        "detector_state_to_camera_angle_deg",
        "camera_frame_dofp_tile_deg",
        "layer_mode",
        "solver",
        "acceptance",
        "extractor_contract",
        "final_npz_contract",
        "camera",
        "input_sha256",
        "bound_evidence",
        "preflight",
        "whole_run_lock",
        "whole_run_cleanup",
        "asset_integrity",
        "residual_provenance_limitations",
        "resolved_inputs",
        "case_results",
        "artifacts",
        "failures",
        "software",
        "solver_seed_validation",
        "matrix_extraction",
        "quantitative_validation",
        "final_npz",
        "package",
        "duration_seconds",
    }
    require(
        frozenset(audit)
        in {
            frozenset(expected_audit_fields),
            frozenset(expected_audit_fields | {"resume"}),
        },
        "passed audit field set differs",
    )
    if "resume" in audit:
        resume = exact_keys(
            audit["resume"],
            {
                "prior_audit_sha256", "prior_execution_status",
                "reused_completed_solve_count", "discarded_suffix_record_count",
                "first_invalid_record_reason", "policy",
            },
            "resume",
        )
        require(
            re.fullmatch(r"[0-9a-f]{64}", resume["prior_audit_sha256"])
            is not None
            and resume["prior_execution_status"] in {"not_run", "running", "failed"}
            and 0
            <= exact_int(resume["reused_completed_solve_count"], "resume reused count")
            <= 20
            and exact_int(resume["discarded_suffix_record_count"], "resume discarded count")
            >= 0
            and (
                resume["first_invalid_record_reason"] is None
                or type(resume["first_invalid_record_reason"]) is str
            )
            and resume["policy"]
            == "exact verified contiguous prefix; first invalid record and all later records discarded",
            "resume record differs",
        )
    require(
        type(audit["duration_seconds"]) is float and audit["duration_seconds"] > 0.0,
        "audit duration is not a positive exact JSON float",
    )
    require(audit.get("config_path") == repository_relative(config_path) and audit.get("hash_convention") == HASH_CONVENTION, "audit config binding differs")
    for key in ("date", "engineering_status", "claim_boundary", "scene", "polarization_cases", "detector_states", "solve_order", "expected_detector_state_to_camera_angle_deg", "camera_frame_dofp_tile_deg", "layer_mode", "solver", "acceptance", "extractor_contract", "final_npz_contract"):
        require_exact_tree(audit.get(key), config[key], f"audit {key}")
    expected_input_hashes = {
        "config": EXPECTED_CONFIG_SHA256,
        "dependencies": dependency_hashes,
        "implementation_files": implementation_hashes,
        "anchor_transitive_scene_dependencies": anchor_audit["input_sha256"]["merged_v8_scene_dependencies"],
        "installed_assets": anchor_audit["input_sha256"]["installed_assets"],
    }
    require_exact_tree(audit.get("input_sha256"), expected_input_hashes, "audit input hashes")
    require_exact_tree(audit.get("camera"), anchor_audit["camera"], "audit camera contract")
    require_exact_tree(audit.get("detector_state_to_camera_angle_deg"), config["expected_detector_state_to_camera_angle_deg"], "audited detector mapping")
    anchor_resolved = anchor_audit["resolved_inputs"]
    expected_resolved = {
        "context_glb": anchor_resolved["context_glb"],
        "target_geometry": anchor_resolved["target_geometry"],
        "source_feature_names": list(SOURCE_FEATURE_NAMES),
        "source_frames": [
            {
                key: value
                for key, value in record.items()
                if key != "polarizer_plugin_label_deg"
            }
            for record in anchor_resolved["source_frames"]
        ],
        "source_cosine_exponent": anchor_resolved["source_cosine_exponent"],
        "analytic_target_bounds_px": anchor_audit["analytic_target_bounds_px"],
    }
    require_exact_tree(audit.get("resolved_inputs"), expected_resolved, "audit resolved scene inputs")
    require_exact_tree(
        audit.get("bound_evidence"),
        {
            "anchor_audit_status": "passed",
            "anchor_validation_status": "passed",
            "anchor_package_file_count": 29,
            "anchor_repeat_case_id": CASE_IDS[3],
        },
        "audit bound-evidence summary",
    )
    require_exact_tree(
        audit.get("preflight"),
        {
            "static_only": True,
            "ansys_speos_imported": False,
            "rpc_or_license_contacted": False,
            "config_hash_matches_validator": True,
            "runner_hash_matches_validator": True,
            "extractor_hash_matches_validator": True,
            "frozen_dependencies_validated": True,
            "anchor_evidence_validated": True,
            "installed_assets_validated": True,
        },
        "audit preflight summary",
    )
    whole_run_validation = validate_whole_run_controls(audit, config)
    validate_runner_software(audit.get("software"), config)
    package, artifacts, tree_hash, inventory, artifact_validation = validate_package(config, audit)
    require(artifacts["context_black_material"][1].read_bytes() == CONTEXT_MATERIAL_BYTES, "context material bytes differ")
    xmp_paths, seeds, parsed_reports = validate_cases(
        config,
        audit,
        artifacts,
        anchor_audit,
        dual_config,
        anchor_seeds,
        v8_seeds,
    )
    raw_path = artifacts["source_layer_matrix_extractor_npz"][1]
    summary_path = artifacts["source_layer_matrix_extractor_summary"][1]
    final_path = artifacts["camera_polarization_matrix_final_npz"][1]
    summary = load_json(summary_path)
    finite_tree(summary, "extractor summary")
    raw = load_npz(raw_path, RAW_FIELDS, "raw matrix NPZ")
    validate_extraction_summary(
        summary,
        config,
        xmp_paths,
        implementation_hashes,
        dependency_hashes,
        raw_path,
        raw,
    )
    extraction_record = audit.get("matrix_extraction", {})
    exact_keys(
        extraction_record,
        {"invocation_count", "command", "timeout_seconds", "overwrite_requested", "environment_passthrough_names", "environment_overrides", "return_code", "stdout", "stderr", "raw_npz_sha256", "summary_sha256"},
        "matrix extractor invocation",
    )
    require(exact_int(extraction_record["invocation_count"], "matrix extractor invocation count") == 1 and exact_int(extraction_record["timeout_seconds"], "matrix extractor timeout") == 5400 and exact_int(extraction_record["return_code"], "matrix extractor return code") == 0 and extraction_record["stderr"] == "", "matrix extractor invocation differs")
    require(extraction_record.get("raw_npz_sha256") == sha256(raw_path) and extraction_record.get("summary_sha256") == sha256(summary_path), "matrix extractor output binding differs")
    overwrite_requested = extraction_record.get("overwrite_requested")
    require(type(overwrite_requested) is bool and summary["publication"]["overwrite_requested"] is overwrite_requested, "matrix extractor overwrite binding differs")
    expected_command = [
        str(Path(config["extractor_contract"]["viewer_python_path"]).resolve()),
        str(implementation_paths["matrix_extractor"]),
        *[str(path) for path in xmp_paths],
        "--config",
        str(config_path),
        "--single-case-extractor",
        str(dependencies["anchor_extractor"]),
        "--npz-output",
        str(raw_path),
        "--summary-output",
        str(summary_path),
        "--viewer-directory",
        str(Path(config["extractor_contract"]["viewer_directory"]).resolve()),
    ]
    if overwrite_requested:
        expected_command.append("--overwrite")
    require_exact_tree(extraction_record.get("command"), expected_command, "matrix extractor command")
    require_exact_tree(extraction_record.get("environment_passthrough_names"), config["extractor_contract"]["subprocess_environment_passthrough"], "matrix extractor environment passthrough")
    require_exact_tree(extraction_record.get("environment_overrides"), config["extractor_contract"]["subprocess_environment_overrides"], "matrix extractor environment overrides")
    require(type(extraction_record["stdout"]) is str, "matrix extractor stdout type differs")
    stdout_lines = extraction_record["stdout"].splitlines()
    require(len(stdout_lines) == 1 and stdout_lines[0] == stdout_lines[0].strip(), "matrix extractor success output differs")
    success_record = loads_strict(stdout_lines[0], "matrix extractor stdout")
    require_exact_tree(success_record, {"status": "passed_extraction_contract_only", "shape": [4, 5, 2, 512, 612], "npz": repository_relative(raw_path), "summary": repository_relative(summary_path)}, "matrix extractor success record")
    for name, array in raw.items():
        schema_record = summary["npz"]["schema"][name]
        require(schema_record["dtype"] == str(array.dtype) and schema_record["shape"] == list(array.shape), f"raw NPZ summary field differs: {name}")
    shared_child_fields = {"detector_state_ids", "source_feature_names"}
    for case_index, case_summary in enumerate(summary["case_summaries"]):
        for name in config["extractor_contract"]["single_case_expected_npz_fields"]:
            if name == "source_paths":
                array = np.asarray(
                    [str(path) for path in xmp_paths[case_index * 5 : case_index * 5 + 5]],
                    dtype=np.str_,
                )
            else:
                array = raw[name] if name in shared_child_fields else raw[name][case_index]
            schema_record = case_summary["child_npz"]["schema"][name]
            require(schema_record["dtype"] == str(array.dtype) and schema_record["shape"] == list(array.shape), f"transient child NPZ summary field differs: {case_index}/{name}")
    raw_validation = validate_raw_arrays(raw, config, xmp_paths)
    raw_determinism = validate_deterministic_npz(
        raw_path, raw, RAW_FIELDS, "raw matrix NPZ"
    )
    matrix_native_differences = np.abs(
        raw["integrated_flux_w"] - raw["native_radiometric_flux_w"]
    )
    require_exact_tree(
        summary["integration_validation"],
        {
            "positive_map_integrated_layer_count": int(
                np.count_nonzero(raw["integrated_flux_w"] > 0.0)
            ),
            "positive_native_layer_count": int(
                np.count_nonzero(raw["native_radiometric_flux_w"] > 0.0)
            ),
            "maximum_map_native_absolute_difference_w": float(
                np.max(matrix_native_differences)
            ),
            "maximum_map_native_relative_difference": float(
                np.max(
                    matrix_native_differences
                    / raw["native_radiometric_flux_w"]
                )
            ),
            "relative_tolerance": 1e-6,
            "absolute_tolerance_w": 1e-15,
        },
        "extraction integration summary",
    )
    anchor_stack, anchor_final = load_anchor_arrays(config, dependencies)
    expected_final = derive_final_arrays(raw, anchor_stack, anchor_final, config, raw_validation["pixel_area_m2"])
    observed_final = load_npz(final_path, FINAL_FIELDS, "final matrix NPZ")
    for name, expected in expected_final.items():
        observed = observed_final[name]
        require(observed.dtype == expected.dtype and np.array_equal(observed, expected), f"final NPZ field differs: {name}")
    final_determinism = validate_deterministic_npz(
        final_path, observed_final, FINAL_FIELDS, "final matrix NPZ"
    )
    expected_quantitative = quantitative_report(expected_final, raw, raw_validation)
    require_exact_tree(audit.get("quantitative_validation"), expected_quantitative, "audit quantitative validation")
    require(all(expected_quantitative["acceptance_gates"].values()), "one or more acceptance gates failed")
    expected_final_record = {
        "path": repository_relative(final_path),
        "sha256": sha256(final_path),
        "field_names": list(FINAL_FIELDS),
        "field_count": 39,
        "raw_source_maps_duplicated": False,
    }
    require_exact_tree(audit.get("final_npz"), expected_final_record, "audit final NPZ record")
    return {
        "inputs": {
            "config": {"path": repository_relative(config_path), "sha256": EXPECTED_CONFIG_SHA256},
            "audit": {"path": repository_relative(audit_path), "sha256": sha256(audit_path)},
            "runner": {"path": repository_relative(RUNNER), "sha256": EXPECTED_RUNNER_SHA256},
            "extractor": {"path": repository_relative(EXTRACTOR), "sha256": EXPECTED_EXTRACTOR_SHA256},
            "frozen_dependency_sha256": dependency_hashes,
        },
        "package": {
            "path": repository_relative(package),
            "file_count": len(inventory),
            "tree_sha256": tree_hash,
            "tree_hash_convention": TREE_HASH_CONVENTION,
        },
        "artifact_validation": artifact_validation,
        "whole_run_validation": whole_run_validation,
        "solver_validation": {
            "solve_order": [f"{CASE_IDS[index // 5]}/{DETECTOR_STATE_IDS[index % 5]}" for index in range(20)],
            "new_seeds": seeds,
            "reports": parsed_reports,
        },
        "extractor_validation": {
            "field_names": list(RAW_FIELDS),
            "maps_shape_case_state_source_y_x": list(raw["maps_w_m2"].shape),
            "maps_dtype": str(raw["maps_w_m2"].dtype),
            "status": summary["status"],
            "deterministic_npz": raw_determinism,
        },
        "quantitative_validation": expected_quantitative,
        "final_npz_validation": {
            **expected_final_record,
            "deterministic_npz": final_determinism,
        },
        "residual_provenance_limitations": [
            "Positive finite PNG/HDR parsing establishes preview integrity but does not establish pixelwise support equivalence with native XMP source layers."
        ],
    }


def record_validation_failure(report: dict[str, Any], error: Exception) -> None:
    report["status"] = "failed"
    report["failures"].append(f"{type(error).__name__}: {error}")


def self_test() -> None:
    def expect_failure(action: Any, text: str) -> None:
        try:
            action()
        except (RuntimeError, ValueError) as error:
            require(text in str(error), f"self-test failure text differs: {error}")
        else:
            raise RuntimeError(f"self-test mutation unexpectedly passed: {text}")

    require(len(expected_inventory_records()) == 104, "self-test inventory count differs")
    states = np.zeros((5, 2, 2), dtype=np.float32)
    states[3] = np.asarray([[10.0, 2.0], [1.0, 4.0]], dtype=np.float32)
    states[2] = np.asarray([[3.0, 8.0], [5.0, 0.0]], dtype=np.float32)
    states[1] = np.asarray([[2.0, 6.0], [1.0, 1.0]], dtype=np.float32)
    states[4] = np.asarray([[1.0, 4.0], [3.0, 2.0]], dtype=np.float32)
    s0, s1, s2 = _stokes_from_state_maps(states)
    require(np.array_equal(s0, np.asarray([[8.0, 10.0], [5.0, 3.5]], dtype=np.float32)), "self-test asymmetric S0 differs")
    require(np.array_equal(s1, np.asarray([[8.0, -4.0], [0.0, 3.0]], dtype=np.float32)), "self-test asymmetric S1 differs")
    require(np.array_equal(s2, np.asarray([[2.0, 4.0], [2.0, -2.0]], dtype=np.float32)), "self-test asymmetric S2 differs")
    integrated = _integrated_metrics(s0, s1, s2, np.float64(0.25))
    require(
        np.array_equal(integrated[0], np.asarray([6.625, 1.75, 1.5], dtype=np.float64))
        and integrated[1] == np.float64(math.hypot(1.75, 1.5) / 6.625)
        and integrated[2:] == (np.int64(4), np.int64(0), np.float64(0.0)),
        "self-test integrated metrics differ",
    )
    correlation, defined = _pearson_union(
        np.asarray([[0.0, 1.0, 2.0]], dtype=np.float32),
        np.asarray([[0.0, 2.0, 4.0]], dtype=np.float32),
    )
    require(defined and correlation == np.float64(1.0), "self-test Pearson differs")
    undefined, is_defined = _pearson_union(
        np.ones((2, 2), dtype=np.float32), np.ones((2, 2), dtype=np.float32)
    )
    require(not is_defined and undefined == 0.0, "self-test undefined Pearson differs")
    require(_symmetric_l1(np.zeros((2, 2), dtype=np.float32), np.zeros((2, 2), dtype=np.float32)) == 0.0, "self-test zero L1 differs")
    require(
        _symmetric_l1(
            np.asarray([0.0, 1.0, 3.0], dtype=np.float32),
            np.asarray([0.0, 2.0, 1.0], dtype=np.float32),
        )
        == np.float64(6.0 / 7.0),
        "self-test asymmetric L1 differs",
    )

    support_maps = np.ones((2, 2, 2), dtype=np.float32)
    support_flux = np.asarray([1.0, 1.0], dtype=np.float64)
    require(
        require_positive_raw_support(support_maps, support_flux, support_flux).tolist()
        == [4, 4],
        "self-test positive support differs",
    )
    zero_map = support_maps.copy()
    zero_map[0] = np.float32(0.0)
    tiny_flux = np.asarray([1e-16, 1.0], dtype=np.float64)
    expect_failure(
        lambda: require_positive_raw_support(zero_map, tiny_flux, tiny_flux),
        "positive pixel",
    )
    expect_failure(lambda: canonical_seed("0x00ff"), "leading-zero")
    expect_failure(lambda: canonical_seed("0xFF"), "canonical lowercase")
    expect_failure(
        lambda: canonical_seed_from_html(
            "<!-- Main Seed: 0x1LL --><!-- Main Seed: 0x2LL -->"
        ),
        "exactly one Main Seed label",
    )
    expect_failure(lambda: exact_int(True, "mutation"), "exact JSON integer")
    require(
        not exact_tree_equal({"value": True}, {"value": 1})
        and not exact_tree_equal({"value": 0.0}, {"value": 0}),
        "self-test bool/integer type distinction differs",
    )
    config = load_json(DEFAULT_CONFIG)
    mutated_config = loads_strict(json.dumps(config), "self-test config mutation")
    mutated_config["schema_version"] = True
    expect_failure(
        lambda: validate_config_contract(mutated_config),
        "exact JSON integer",
    )
    mutated_config = loads_strict(json.dumps(config), "self-test angle mutation")
    mutated_config["polarization_cases"][0]["source_polarizer_angles_deg"][0] = False
    expect_failure(
        lambda: validate_config_contract(mutated_config),
        "polarization cases differs",
    )
    mutated_config = loads_strict(json.dumps(config), "self-test index mutation")
    mutated_config["polarization_cases"][0]["case_index"] = 0.0
    expect_failure(
        lambda: validate_config_contract(mutated_config),
        "polarization cases differs",
    )
    mutated_config = loads_strict(json.dumps(config), "self-test detector index mutation")
    mutated_config["detector_states"][0]["state_index"] = False
    expect_failure(
        lambda: validate_config_contract(mutated_config),
        "exact JSON integer",
    )
    mutated_config = loads_strict(json.dumps(config), "self-test count mutation")
    mutated_config["acceptance"]["expected_context_body_count"] = True
    expect_failure(
        lambda: validate_config_contract(mutated_config),
        "exact JSON integer",
    )
    mutated_config = loads_strict(json.dumps(config), "self-test zero mutation")
    mutated_config["acceptance"]["expected_xmp_measure_type"] = False
    expect_failure(
        lambda: validate_config_contract(mutated_config),
        "exact JSON integer",
    )
    package = repository_path(config["outputs"]["artifact_directory"], "self-test package")
    producer_assets = expected_asset_paths(config, package)
    require(
        len(producer_assets) == 63
        and producer_assets["package:context_material"]
        == (package / config["outputs"]["context_material"]).resolve(),
        "self-test exact producer asset map differs",
    )
    with tempfile.TemporaryDirectory(prefix="polycamera-validator-selftest-") as temporary_root:
        temporary = Path(temporary_root)
        first_asset = temporary / "first.bin"
        second_asset = temporary / "second.bin"
        first_asset.write_bytes(b"first")
        second_asset.write_bytes(b"second")
        expected_paths = {"asset:first": first_asset, "asset:second": second_asset}
        snapshots = {
            label: snapshot_file(path) for label, path in expected_paths.items()
        }
        validate_asset_snapshot_map(snapshots, expected_paths)

        viewer_fixture = temporary / "viewer-runtime.bin"
        viewer_fixture.write_bytes(b"synthetic viewer runtime")
        binding_config = loads_strict(
            json.dumps(config), "self-test extraction binding config"
        )
        binding_config["extractor_contract"]["viewer_runtime_files"] = {
            "viewer-runtime.bin": {
                "path": str(viewer_fixture.resolve()),
                "sha256": raw_sha256(viewer_fixture),
            }
        }
        binding_implementation_hashes = {
            name: sha256(repository_path(relative, f"self-test implementation {name}"))
            for name, relative in binding_config["implementation_files"].items()
        }
        child_path = repository_path(
            binding_config["dependencies"]["anchor_extractor"],
            "self-test anchor extractor",
        )
        binding_dependency_hashes = {"anchor_extractor": sha256(child_path)}
        binding_implementations = {
            name: {
                "path": relative,
                "present": True,
                "file_size": repository_path(
                    relative, f"self-test implementation {name}"
                ).stat().st_size,
                "sha256": binding_implementation_hashes[name],
            }
            for name, relative in binding_config["implementation_files"].items()
        }
        binding_implementations["single_case_anchor_extractor"] = {
            "path": repository_relative(child_path),
            "present": True,
            "file_size": child_path.stat().st_size,
            "sha256": binding_dependency_hashes["anchor_extractor"],
            "invocation_count": 4,
            "xmp_count_per_invocation": 5,
        }
        binding_viewer_files = {
            "viewer-runtime.bin": {
                "path": str(viewer_fixture.resolve()),
                "file_size": viewer_fixture.stat().st_size,
                "sha256": raw_sha256(viewer_fixture),
                "hash_convention": "raw bytes",
            }
        }
        validate_extraction_binding_records(
            binding_implementations,
            binding_viewer_files,
            binding_config,
            binding_implementation_hashes,
            binding_dependency_hashes,
        )

        mutated_bindings = loads_strict(
            json.dumps(binding_implementations), "self-test implementation extra-key mutation"
        )
        mutated_bindings["unexpected_implementation"] = mutated_bindings["runner"]
        expect_failure(
            lambda: validate_extraction_binding_records(
                mutated_bindings,
                binding_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "extraction implementation bindings schema differs",
        )
        mutated_bindings = loads_strict(
            json.dumps(binding_implementations), "self-test implementation record mutation"
        )
        mutated_bindings["runner"]["extra"] = None
        expect_failure(
            lambda: validate_extraction_binding_records(
                mutated_bindings,
                binding_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "production implementation binding runner differs",
        )
        mutated_bindings = loads_strict(
            json.dumps(binding_implementations), "self-test implementation type mutation"
        )
        mutated_bindings["runner"]["present"] = 1
        expect_failure(
            lambda: validate_extraction_binding_records(
                mutated_bindings,
                binding_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "production implementation binding runner differs",
        )
        mutated_bindings = loads_strict(
            json.dumps(binding_implementations), "self-test invocation type mutation"
        )
        mutated_bindings["single_case_anchor_extractor"]["invocation_count"] = True
        expect_failure(
            lambda: validate_extraction_binding_records(
                mutated_bindings,
                binding_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "extraction child binding differs",
        )
        mutated_bindings = loads_strict(
            json.dumps(binding_implementations), "self-test invocation count mutation"
        )
        mutated_bindings["single_case_anchor_extractor"][
            "xmp_count_per_invocation"
        ] = 5.0
        expect_failure(
            lambda: validate_extraction_binding_records(
                mutated_bindings,
                binding_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "extraction child binding differs",
        )
        mutated_viewer_files = loads_strict(
            json.dumps(binding_viewer_files), "self-test Viewer extra-key mutation"
        )
        mutated_viewer_files["viewer-runtime.bin"]["extra"] = False
        expect_failure(
            lambda: validate_extraction_binding_records(
                binding_implementations,
                mutated_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "Viewer runtime binding viewer-runtime.bin differs",
        )
        mutated_viewer_files = loads_strict(
            json.dumps(binding_viewer_files), "self-test Viewer size type mutation"
        )
        mutated_viewer_files["viewer-runtime.bin"]["file_size"] = float(
            viewer_fixture.stat().st_size
        )
        expect_failure(
            lambda: validate_extraction_binding_records(
                binding_implementations,
                mutated_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "Viewer runtime binding viewer-runtime.bin differs",
        )
        mutated_viewer_files = loads_strict(
            json.dumps(binding_viewer_files), "self-test Viewer path mutation"
        )
        mutated_viewer_files["viewer-runtime.bin"]["path"] = (
            viewer_fixture.resolve().as_posix()
        )
        expect_failure(
            lambda: validate_extraction_binding_records(
                binding_implementations,
                mutated_viewer_files,
                binding_config,
                binding_implementation_hashes,
                binding_dependency_hashes,
            ),
            "Viewer runtime binding viewer-runtime.bin differs",
        )

        omitted = dict(snapshots)
        omitted.pop("asset:second")
        expect_failure(
            lambda: validate_asset_snapshot_map(omitted, expected_paths),
            "asset snapshot label set differs",
        )
        substituted = dict(snapshots)
        substituted["asset:first"], substituted["asset:second"] = (
            substituted["asset:second"],
            substituted["asset:first"],
        )
        expect_failure(
            lambda: validate_asset_snapshot_map(substituted, expected_paths),
            "asset snapshot asset:first differs",
        )
        context_asset = temporary / "context.simplescattering"
        context_asset.write_bytes(CONTEXT_MATERIAL_BYTES)
        context_paths = {"package:context_material": context_asset}
        context_snapshots = {
            "package:context_material": snapshot_file(context_asset)
        }
        context_asset.write_bytes(CONTEXT_MATERIAL_BYTES + b"mutation")
        expect_failure(
            lambda: validate_asset_snapshot_map(context_snapshots, context_paths),
            "asset snapshot package:context_material differs",
        )

    synthetic_arrays = {
        "asymmetric": np.asarray([[1.0, -2.5], [3.25, 4.0]], dtype=np.float32),
        "labels": np.asarray(["left", "right"], dtype="<U5"),
    }
    first_npz = deterministic_npz_bytes(synthetic_arrays)
    second_npz = deterministic_npz_bytes(synthetic_arrays)
    require(first_npz == second_npz, "self-test deterministic NPZ bytes differ")
    with zipfile.ZipFile(io.BytesIO(first_npz), mode="r") as archive:
        require(
            [record.filename for record in archive.infolist()]
            == ["asymmetric.npy", "labels.npy"]
            and all(
                record.date_time == (1980, 1, 1, 0, 0, 0)
                and record.compress_type == zipfile.ZIP_DEFLATED
                and record.create_system == 3
                and record.external_attr == 0o600 << 16
                for record in archive.infolist()
            ),
            "self-test deterministic NPZ metadata differs",
        )

    anchor_case_root = (
        SPEOS_ROOT
        / "results"
        / "v7_camera_source_layer_anchor_v1"
        / "cases"
    )
    anchor_case = anchor_case_root / "NONE"
    png_pixels, png_header = png_rgb16(anchor_case / "camera.png")
    hdr = radiance_hdr_rgb(anchor_case / "camera.hdr")
    require(
        png_pixels.shape == hdr.shape == (512, 612, 3)
        and png_header["bit_depth"] == 16,
        "self-test frozen preview fixture differs",
    )
    with tempfile.TemporaryDirectory(prefix="polycamera-preview-selftest-") as temporary_root:
        temporary = Path(temporary_root)
        duplicate_pngs = [temporary / f"preview-{index}.png" for index in range(2)]
        duplicate_hdrs = [temporary / f"preview-{index}.hdr" for index in range(2)]
        for path in duplicate_pngs:
            path.write_bytes((anchor_case / "camera.png").read_bytes())
        for path in duplicate_hdrs:
            path.write_bytes((anchor_case / "camera.hdr").read_bytes())
        require(
            raw_sha256(duplicate_pngs[0]) == raw_sha256(duplicate_pngs[1])
            and raw_sha256(duplicate_hdrs[0]) == raw_sha256(duplicate_hdrs[1])
            and all(png_rgb16(path)[0].shape == (512, 612, 3) for path in duplicate_pngs)
            and all(radiance_hdr_rgb(path).shape == (512, 612, 3) for path in duplicate_hdrs)
            and require_distinct_file_identities(duplicate_pngs, "duplicate PNG preview") == 2
            and require_distinct_file_identities(duplicate_hdrs, "duplicate HDR preview") == 2,
            "self-test legitimate duplicate preview acceptance differs",
        )
    fixture_directories = sorted(
        path for path in anchor_case_root.iterdir() if path.is_dir()
    )
    require(len(fixture_directories) == 5, "self-test native XMP fixture count differs")
    for fixture_directory in fixture_directories:
        expected_name = (
            f"CAMERA_SOURCE_LAYER_ANCHOR_{fixture_directory.name}.Irradiance.xmp"
        )
        camera_record = validate_xmp_file(
            fixture_directory / "camera.xmp", "camera", expected_name
        )
        irradiance_record = validate_xmp_file(
            fixture_directory / "camera.Irradiance.xmp", "irradiance", expected_name
        )
        require(
            camera_record["record_type"] == 13
            and irradiance_record["record_type"] == 16
            and camera_record["embedded_filename"]
            == irradiance_record["embedded_filename"]
            == expected_name,
            f"self-test native XMP fixture differs: {fixture_directory.name}",
        )
    expect_failure(
        lambda: validate_xmp_file(
            anchor_case / "camera.xmp",
            "camera",
            "CAMERA_SOURCE_LAYER_ANCHOR_DA000.Irradiance.xmp",
        ),
        "embedded Filename differs",
    )
    metrics, fixture_html = solver_html_metrics(anchor_case / "solver_report.html")
    dual_config = load_json(
        repository_path(
            config["dependencies"]["dual_spot_polarization_config_v1"],
            "self-test dual-spot config",
        )
    )
    provenance = expected_material_provenance(config, dual_config, 3, 0)
    transformed = fixture_html.replace(
        "V7_CAMERA_SOURCE_LAYER_ANCHOR_NONE",
        f"V7_CAMERA_MATRIX_{CASE_IDS[3]}_NONE",
    ).replace(
        "CAMERA_SOURCE_LAYER_ANCHOR_NONE", f"CAMERA_MATRIX_{CASE_IDS[3]}_NONE"
    )
    for base_id, material in zip(
        BASE_SOURCE_IDS, provenance["source_polarizers"], strict=True
    ):
        transformed = transformed.replace(
            f"POLARIZER_{base_id}_GEOMETRY", material["body_name"]
        ).replace(f"POLARIZER_{base_id}_FACE", material["face_name"])
    validate_html_provenance(
        transformed,
        f"V7_CAMERA_MATRIX_{CASE_IDS[3]}_NONE",
        f"CAMERA_MATRIX_{CASE_IDS[3]}_NONE",
        provenance,
        metrics,
    )
    failure_report = {"status": "passed", "failures": []}
    record_validation_failure(failure_report, RuntimeError("synthetic failure"))
    require(
        failure_report
        == {"status": "failed", "failures": ["RuntimeError: synthetic failure"]},
        "self-test failure report differs",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-write", action="store_true", help="validate without writing the validation JSON")
    parser.add_argument("--self-test", action="store_true", help="run artifact-free pure-function tests")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        print(json.dumps({"status": "self_test_passed"}, sort_keys=True))
        return 0
    output_path = args.output.resolve()
    if output_path != DEFAULT_OUTPUT.resolve():
        parser.error("this validator writes only its dedicated v1 validation path")
    try:
        with validation_whole_run_lock():
            validator_path = Path(__file__).resolve()
            report: dict[str, Any] = {
                "validation_id": "polycamera-v7-tt03-camera-polarization-matrix-validation-v1",
                "schema_version": 1,
                "hash_convention": HASH_CONVENTION,
                "validator": {
                    "path": repository_relative(validator_path),
                    "sha256": sha256(validator_path),
                },
                "runtime": {
                    "python": platform.python_version(),
                    "python_executable": sys.executable,
                    "python_implementation": platform.python_implementation(),
                    "architecture_bits": struct.calcsize("P") * 8,
                    "numpy": np.__version__,
                    "zlib_compile_version": zlib.ZLIB_VERSION,
                    "zlib_runtime_version": zlib.ZLIB_RUNTIME_VERSION,
                },
                "status": "failed",
                "failures": [],
            }
            try:
                report.update(validate(args.config.resolve(), args.audit.resolve()))
                report["status"] = "passed"
            except Exception as error:
                record_validation_failure(report, error)
            if not args.no_write:
                write_json(output_path, report)
    except Exception as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "failure_count": 1,
                    "output": None,
                },
                sort_keys=True,
            )
        )
        print(f"FAIL: {type(error).__name__}: {error}")
        return 1
    print(
        json.dumps(
            {
                "status": report["status"],
                "failure_count": len(report["failures"]),
                "output": None if args.no_write else str(output_path),
            },
            sort_keys=True,
        )
    )
    for failure in report["failures"]:
        print(f"FAIL: {failure}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
