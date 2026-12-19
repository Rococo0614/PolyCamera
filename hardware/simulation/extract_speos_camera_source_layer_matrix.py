#!/usr/bin/env python3
"""Combine four frozen five-state SensorCamera source-layer extractions."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import platform
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Iterator
import zipfile
import zlib

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "hardware/simulation/speos/v7_tt03_camera_polarization_matrix_config_v1.json"
EXPECTED_CONFIG_SHA256 = "1a772245a04093ac0083a4d41bb9ba7898f32fc87592f96de1a907e7b600fc8b"
EXPECTED_CONFIG_STRUCTURE_SHA256 = "6fc96dc0cc9308d9c03f7029c956f8dc83592e16a189f321e831b53b140a7e8e"
EXPECTED_CONFIG_STRUCTURE_RECORD_COUNT = 1194
MANIFEST_ID = "polycamera-v7-tt03-camera-polarization-matrix-config-v1"
ENGINEERING_STATUS = (
    "PROVISIONAL FOUR-CASE TT03 SENSORCAMERA POLARIZATION/SOURCE-LAYER MATRIX - "
    "NOT PRODUCTION DATASET EVIDENCE"
)
EXTRACTION_STATUS = "passed_extraction_contract_only"
TRANSIENT_SUMMARY_SCHEMA_ID = "polycamera-transient-single-case-source-layer-summary-v1"
TRANSIENT_SUMMARY_STATUS = "validated_transient_child_extraction"
TRANSIENT_SUMMARY_STATUS_SCOPE = (
    "The frozen child extractor output was validated for one case and sanitized before "
    "its temporary files were deleted."
)
CASE_IDS = (
    "TT03_S0_A000_S1_A090",
    "TT03_S0_A045_S1_A135",
    "TT03_S0_A090_S1_A000",
    "TT03_S0_A135_S1_A045",
)
SOURCE_POLARIZER_ANGLES_DEG = ((0, 90), (45, 135), (90, 0), (135, 45))
DETECTOR_STATE_IDS = ("NONE", "DA000", "DA045", "DA090", "DA135")
SOURCE_FEATURE_NAMES = (
    "SOURCE_SPOT_0_POLARIZED",
    "SOURCE_SPOT_90_POLARIZED",
)
EXPECTED_DIMENSIONS = (612, 512)
EXPECTED_MEASURE_TYPE = 0
EXPECTED_SENSOR_TYPE = 3
EXPECTED_IS_RADIOMETRIC = False
EXPECTED_IS_IRRADIANCE = True
EXPECTED_SEPARATION_MODE = "Source"
INTEGRATION_RELATIVE_TOLERANCE = 1e-6
INTEGRATION_ABSOLUTE_TOLERANCE_W = 1e-15
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}

EXPECTED_DEPENDENCIES = {
    "anchor_config_v1": "hardware/simulation/speos/v7_camera_source_layer_anchor_config_v1.json",
    "anchor_runner": "hardware/simulation/run_pyspeos_v7_camera_source_layer_anchor.py",
    "anchor_audit_v1": "hardware/simulation/speos/v7_camera_source_layer_anchor_results_v1.json",
    "anchor_extractor": "hardware/simulation/extract_speos_camera_source_layer_stack.py",
    "anchor_validator": "hardware/simulation/validate_v7_camera_source_layer_anchor_results.py",
    "anchor_validation_v1": "hardware/simulation/speos/v7_camera_source_layer_anchor_validation_v1.json",
    "anchor_stack_npz_v1": (
        "hardware/simulation/speos/results/v7_camera_source_layer_anchor_v1/"
        "camera_source_layer_stack_float32.npz"
    ),
    "anchor_final_npz_v1": (
        "hardware/simulation/speos/results/v7_camera_source_layer_anchor_v1/"
        "camera_source_layer_anchor_comparison_float32.npz"
    ),
    "dual_spot_polarization_config_v1": (
        "hardware/simulation/speos/v7_tt03_dual_spot_polarization_config_v1.json"
    ),
}
EXPECTED_IMPLEMENTATION_FILES = {
    "runner": "hardware/simulation/run_pyspeos_v7_tt03_camera_polarization_matrix.py",
    "matrix_extractor": "hardware/simulation/extract_speos_camera_source_layer_matrix.py",
    "validator": "hardware/simulation/validate_v7_tt03_camera_polarization_matrix_results.py",
}
EXPECTED_VIEWER_RUNTIME_FILES = {
    "IllumineCore_pywrap.py": {
        "path": "C:/Program Files/ANSYS Inc/v261/Optical Products/Viewers/IllumineCore_pywrap.py",
        "sha256": "3f4438918156a771431f8d94a988d451084414d349b58e87ab193ba3d3b12a0f",
    },
    "IllumineSpeos_pywrap.py": {
        "path": "C:/Program Files/ANSYS Inc/v261/Optical Products/Viewers/IllumineSpeos_pywrap.py",
        "sha256": "ee890d69e3cabe55cda7b9f167f9489119901e9f6180e0710ea3e5896ba9ecc7",
    },
    "_IllumineCore_pywrap.pyd": {
        "path": "C:/Program Files/ANSYS Inc/v261/Optical Products/Viewers/_IllumineCore_pywrap.pyd",
        "sha256": "6aea48f040de502b1bcbbbf1addac2277a1affc00ec7ed0ce4e700e12dbff42f",
    },
    "_IllumineSpeos_pywrap.pyd": {
        "path": "C:/Program Files/ANSYS Inc/v261/Optical Products/Viewers/_IllumineSpeos_pywrap.pyd",
        "sha256": "53bbf796607ea32c685574328d978e5201a1a4d51a08cbe52177df35ec9be5de",
    },
}
PUBLICATION_LOCK_SCHEMA_ID = "polycamera-camera-source-layer-matrix-publication-lock-v1"
VIEWER_LAUNCHER_FLAGS = ("-I", "-S", "-B")
VIEWER_GATE_LAUNCHER = "\n".join(
    [
        "import os, subprocess, sys, time",
        "gate_path = sys.argv[1]",
        "release_token = sys.argv[2].encode('ascii')",
        "deadline = time.monotonic() + float(sys.argv[3])",
        "target = sys.argv[4:]",
        "if not target: raise SystemExit(126)",
        "while True:",
        "    try:",
        "        with open(gate_path, 'rb', buffering=0) as stream:",
        "            gate_value = stream.read(len(release_token) + 1)",
        "    except OSError:",
        "        gate_value = b''",
        "    if gate_value == release_token:",
        "        exec_argv = [subprocess.list2cmdline([item]) for item in target] if os.name == 'nt' else target",
        "        os.execv(target[0], exec_argv)",
        "    if time.monotonic() >= deadline:",
        "        sys.stderr.write('launcher gate timeout\\n')",
        "        raise SystemExit(124)",
        "    time.sleep(0.01)",
    ]
)
SINGLE_CASE_FIELDS = (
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
MATRIX_FIELDS = (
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
SINGLE_CASE_SHAPES = {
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
MATRIX_SHAPES = {
    "polarization_case_ids": (4,),
    "source_polarizer_angles_deg": (4, 2),
    "detector_state_ids": (5,),
    "source_feature_names": (2,),
    "native_layer_names": (4, 5, 2),
    "maps_w_m2": (4, 5, 2, 512, 612),
    "bounds_mm": (4, 5, 2, 4),
    "pixel_size_mm": (4, 5, 2, 2),
    "integrated_flux_w": (4, 5, 2),
    "native_radiometric_flux_w": (4, 5, 2),
    "separation_modes": (4, 5),
    "source_paths": (4, 5),
}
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
    "native_radiometric_flux_w": [
        "polarization_case",
        "detector_state",
        "source_feature",
    ],
    "separation_modes": ["polarization_case", "detector_state"],
    "source_paths": ["polarization_case", "detector_state"],
}
SINGLE_CASE_SUMMARY_KEYS = {
    "array_layout",
    "detector_state_ids_canonical_order",
    "expected_native_layer_name_set",
    "files",
    "hash_convention",
    "input_sha256_by_detector_state",
    "integration_tolerance",
    "native_xmp_to_camera_raster_transform",
    "npz",
    "observed_is_radiometric_by_detector_state",
    "observed_native_layer_order_by_detector_state",
    "output_sha256",
    "quantity",
    "schema_version",
    "software",
    "source_feature_names_canonical_order",
    "status",
    "units",
}
HASH_CONVENTION = {
    "algorithm": "sha256",
    "recognized_text_suffixes": sorted(TEXT_HASH_SUFFIXES),
    "text_newline_normalization": "CRLF and CR converted to LF",
    "other_files": "raw bytes",
}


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
    require(isinstance(payload, dict), f"JSON root is not an object: {path}")
    return payload


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def raw_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized_path(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(str(Path(path).resolve())))


def require_exact_path(observed: Path | str, expected: Path | str, label: str) -> None:
    require(
        normalized_path(observed) == normalized_path(expected),
        f"{label} must use the exact canonical path: {Path(expected).resolve()}",
    )


def _json_pointer_component(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def config_structure_fingerprint(payload: Any) -> tuple[str, int]:
    records: list[str] = []

    def visit(value: Any, pointer: str) -> None:
        if isinstance(value, dict):
            keys = sorted(value)
            records.append(
                "dict " + pointer + " " + json.dumps(keys, separators=(",", ":"), ensure_ascii=True)
            )
            for key in keys:
                visit(value[key], pointer + "/" + _json_pointer_component(key))
            return
        if isinstance(value, list):
            records.append(f"list {pointer} {len(value)}")
            for index, item in enumerate(value):
                visit(item, f"{pointer}/{index}")
            return
        if value is None:
            leaf_type = "null"
        elif type(value) is bool:
            leaf_type = "bool"
        elif type(value) is int:
            leaf_type = "int"
        elif type(value) is float:
            leaf_type = "float"
        elif type(value) is str:
            leaf_type = "str"
        else:
            raise RuntimeError(f"unsupported config leaf type at {pointer}: {type(value).__name__}")
        records.append(f"{leaf_type} {pointer}")

    visit(payload, "")
    encoded = "\n".join(records).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest(), len(records)


def fixed_unicode_array(values: Any) -> np.ndarray:
    array = np.asarray(values, dtype=np.str_)
    require(
        array.dtype.kind == "U" and not array.dtype.hasobject,
        "string metadata could not be represented as fixed-width Unicode",
    )
    return array


def repository_path(relative: str, label: str) -> Path:
    require(isinstance(relative, str), f"{label} is not a string")
    candidate = Path(relative)
    require(not candidate.is_absolute(), f"{label} is not repository-relative: {relative}")
    path = (REPO_ROOT / candidate).resolve()
    try:
        path.relative_to(REPO_ROOT.resolve())
    except ValueError as error:
        raise RuntimeError(f"{label} is outside the repository: {path}") from error
    return path


def repository_relative(path: Path, label: str) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT.resolve())
    except ValueError as error:
        raise RuntimeError(f"{label} is outside the repository: {path}") from error
    return relative.as_posix()


def same_path(left: Path | str, right: Path | str) -> bool:
    left_path = Path(left)
    right_path = Path(right)
    if left_path.exists() and right_path.exists():
        try:
            if os.path.samefile(left_path, right_path):
                return True
        except OSError:
            pass
    return os.path.normcase(str(left_path.resolve())) == os.path.normcase(str(right_path.resolve()))


def file_identity(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    identity = (int(stat.st_dev), int(stat.st_ino))
    return identity if identity != (0, 0) else None


def strict_compare(observed: Any, expected: Any, label: str) -> None:
    require(type(observed) is type(expected), f"{label} JSON type differs")
    if isinstance(expected, dict):
        require(set(observed) == set(expected), f"{label} key set differs")
        for key, value in expected.items():
            strict_compare(observed[key], value, f"{label}.{key}")
    elif isinstance(expected, list):
        require(len(observed) == len(expected), f"{label} length differs")
        for index, value in enumerate(expected):
            strict_compare(observed[index], value, f"{label}[{index}]")
    else:
        require(observed == expected, f"{label} differs: {observed!r} != {expected!r}")


def close_float(observed: Any, expected: Any, label: str) -> None:
    require(
        isinstance(observed, (int, float)) and not isinstance(observed, bool),
        f"{label} is not numeric",
    )
    require(
        math.isclose(float(observed), float(expected), rel_tol=1e-13, abs_tol=1e-15),
        f"{label} differs: {observed} != {expected}",
    )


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


def validate_dual_config_semantics(config: dict[str, Any], dual_config: dict[str, Any]) -> None:
    require(
        dual_config.get("parent_case")
        == {
            "case_index": 44,
            "case_id": (
                "V7_L0_RELATIVE_LIGHTING__TT03__near_sphere_80__"
                "MAT_GLASS_NBK7_SMOOTH__SPOT_PAIR_CANDIDATE__CAMERA_BASELINE"
            ),
            "turntable_station_id": "TT03",
            "commanded_angle_deg": 135.0,
            "target_geometry_id": "near_sphere_80",
            "material_id": "MAT_GLASS_NBK7_SMOOTH",
            "light_state_id": "SPOT_PAIR_CANDIDATE",
            "camera_profile_id": "CAMERA_BASELINE",
        },
        "dual-spot parent material/geometry selection differs",
    )
    require(
        config["scene"]
        == {
            "turntable_station_id": dual_config["parent_case"]["turntable_station_id"],
            "commanded_angle_deg": dual_config["parent_case"]["commanded_angle_deg"],
            "target_geometry_id": dual_config["parent_case"]["target_geometry_id"],
            "material_id": dual_config["parent_case"]["material_id"],
            "target_surface_finish": "optical_polished",
            "wavelength_nm": dual_config["experiment"]["wavelength_nm"],
        },
        "matrix scene does not match the frozen dual-spot material selection",
    )
    dual_cases = {record["case_id"]: record for record in dual_config["cases"]}
    require(len(dual_cases) == len(dual_config["cases"]) == 16, "dual-spot case set differs")
    for case_id, angles in zip(CASE_IDS, SOURCE_POLARIZER_ANGLES_DEG, strict=True):
        require(
            dual_cases.get(case_id)
            == {
                "case_id": case_id,
                "spot_0_angle_deg": angles[0],
                "spot_1_angle_deg": angles[1],
            },
            f"selected matrix case is not frozen by dual-spot config: {case_id}",
        )

    expected_polarizers = {
        "0": ("linear_x_polarizer", 0.0),
        "45": ("linear_45_degree_polarizer", 0.0),
        "90": ("linear_y_polarizer", 0.0),
        "135": ("linear_45_degree_polarizer", 90.0),
    }
    for angle, (parameter_key, rotation) in expected_polarizers.items():
        record = dual_config["polarizer_definitions"][angle]
        require(
            record["parameter_file_key"] == parameter_key
            and record["mapping_rotation_deg"] == rotation,
            f"dual-spot polarizer material mapping differs at {angle} degrees",
        )
        require(
            parameter_key in dual_config["installed_assets"]["parameter_files"],
            f"dual-spot polarizer parameter file is missing: {parameter_key}",
        )
    expected_detector_materials = {
        "DA000": expected_polarizers["0"],
        "DA045": expected_polarizers["45"],
        "DA090": expected_polarizers["90"],
        "DA135": expected_polarizers["135"],
    }
    for record in config["detector_states"][1:]:
        require(
            (record["parameter_file_key"], record["mapping_rotation_deg"])
            == expected_detector_materials[record["state_id"]],
            f"matrix detector material mapping differs: {record['state_id']}",
        )
    require(
        config["camera_frame_dofp_tile_deg"]
        == dual_config["experiment"]["camera_proxy"]["receiver_frame_polarization_tile_deg"]
        == [[90, 45], [135, 0]],
        "matrix and dual-spot receiver polarization tiles differ",
    )
    require(
        config["expected_detector_state_to_camera_angle_deg"]
        == {"DA000": 90, "DA045": 45, "DA090": 0, "DA135": 135},
        "calibrated detector-state mapping differs",
    )


def validate_config(
    config: dict[str, Any], config_path: Path = CONFIG_PATH
) -> dict[str, Path]:
    require(
        config_path.resolve() == CONFIG_PATH.resolve(),
        f"--config must be the dedicated repository config: {CONFIG_PATH}",
    )
    structure_hash, structure_count = config_structure_fingerprint(config)
    require(
        structure_hash == EXPECTED_CONFIG_STRUCTURE_SHA256
        and structure_count == EXPECTED_CONFIG_STRUCTURE_RECORD_COUNT,
        "config structure/type fingerprint differs from the independently frozen schema",
    )
    require(
        sha256(config_path) == EXPECTED_CONFIG_SHA256,
        "dedicated matrix config hash differs from the reviewed contract",
    )
    canonical = load_json(CONFIG_PATH)
    strict_compare(config, canonical, "config")
    require(config.get("manifest_id") == MANIFEST_ID, "config manifest_id differs")
    require(config.get("schema_version") == 1, "config schema_version differs")
    require(
        config.get("audit_id") == "polycamera-v7-tt03-camera-polarization-matrix-results-v1",
        "config audit_id differs",
    )
    require(config.get("ansys_release") == "261", "config ANSYS release differs")
    require(config.get("dependencies") == EXPECTED_DEPENDENCIES, "dependency paths differ")
    frozen = config.get("frozen_sha256")
    require(isinstance(frozen, dict), "frozen_sha256 is not an object")
    require(set(frozen) == set(EXPECTED_DEPENDENCIES), "frozen dependency key set differs")
    require(
        all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in frozen.values()),
        "a frozen dependency hash is malformed",
    )
    dependency_paths: dict[str, Path] = {}
    for name, relative in EXPECTED_DEPENDENCIES.items():
        path = repository_path(relative, f"dependency {name}")
        require(path.is_file(), f"dependency is missing: {path}")
        require(sha256(path) == frozen[name], f"frozen dependency hash differs: {name}")
        dependency_paths[name] = path

    anchor_audit = load_json(dependency_paths["anchor_audit_v1"])
    require(anchor_audit.get("execution_status") == "passed", "anchor audit is not passed")
    require(
        anchor_audit.get("audit_id") == "polycamera-v7-camera-source-layer-anchor-results-v1",
        "anchor audit_id differs",
    )
    anchor_validation = load_json(dependency_paths["anchor_validation_v1"])
    require(anchor_validation.get("status") == "passed", "anchor validation is not passed")
    require(
        anchor_validation.get("validation_id")
        == "polycamera-v7-camera-source-layer-anchor-validation-v1",
        "anchor validation_id differs",
    )
    dual_config = load_json(dependency_paths["dual_spot_polarization_config_v1"])
    require(
        dual_config.get("manifest_id") == "polycamera-v7-tt03-dual-spot-polarization-config-v1",
        "dual-spot v1 manifest_id differs",
    )
    validate_dual_config_semantics(config, dual_config)
    require(
        config.get("implementation_files") == EXPECTED_IMPLEMENTATION_FILES,
        "implementation file contract differs",
    )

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
    require(config.get("polarization_cases") == expected_cases, "polarization case contract differs")
    detector_states = config.get("detector_states")
    require(isinstance(detector_states, list) and len(detector_states) == 5, "detector states differ")
    require(
        [record.get("state_index") for record in detector_states] == list(range(5))
        and [record.get("state_id") for record in detector_states] == list(DETECTOR_STATE_IDS),
        "detector state order differs",
    )
    require(
        config.get("solve_order")
        == {
            "flattening": "case-major/state-major",
            "ordered_case_ids": list(CASE_IDS),
            "ordered_detector_state_ids": list(DETECTOR_STATE_IDS),
        },
        "solve flattening contract differs",
    )
    layer_mode = config.get("layer_mode", {})
    require(layer_mode.get("mode_id") == "BY_SOURCE", "layer mode differs")
    require(layer_mode.get("expected_xmp_separation_mode") == "Source", "separation mode differs")
    require(
        layer_mode.get("expected_layer_name_set") == list(SOURCE_FEATURE_NAMES),
        "source feature name contract differs",
    )
    require(
        config.get("solver")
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

    acceptance = config.get("acceptance", {})
    expected_acceptance = {
        "expected_solve_count": 20,
        "expected_source_layer_count": 40,
        "expected_positive_source_layer_count": 40,
        "expected_width_px": 612,
        "expected_height_px": 512,
        "expected_context_body_count": 1,
        "expected_context_face_count": 1,
        "expected_context_triangle_count": 412722,
        "expected_baseline_scene_body_count": 6,
        "expected_baseline_scene_face_count": 6,
        "expected_baseline_scene_triangle_count": 414938,
        "expected_analyzer_scene_body_count": 7,
        "expected_analyzer_scene_face_count": 7,
        "expected_analyzer_scene_triangle_count": 414940,
        "maximum_solver_errors": 256000,
        "maximum_solver_error_fraction": 0.0001,
        "maximum_monochromatic_hdr_channel_delta": 1e-12,
        "expected_xmp_is_irradiance": True,
        "expected_xmp_is_radiometric_flag": False,
        "expected_xmp_measure_type": 0,
        "expected_xmp_sensor_type": 3,
        "map_native_flux_relative_tolerance": INTEGRATION_RELATIVE_TOLERANCE,
        "map_native_flux_absolute_tolerance_w": INTEGRATION_ABSOLUTE_TOLERANCE_W,
        "require_all_forty_source_layers_positive": True,
        "require_unique_new_seeds": True,
        "require_new_seeds_disjoint_from_anchor": True,
        "require_new_seeds_disjoint_from_v8": True,
        "reference_seed_source_dependency": "anchor_validation_v1",
        "pixel_linear_physicality_relative_tolerance": 0.1,
    }
    for key, expected in expected_acceptance.items():
        require(acceptance.get(key) == expected, f"acceptance.{key} differs")
    require(
        acceptance.get("non_reference_case_ids") == list(CASE_IDS[:3]),
        "non-reference case scope differs",
    )
    require(
        acceptance.get("non_reference_case_policy")
        == "structural_and_physical_diagnostics_only_no_quantitative_reference_gates",
        "non-reference case policy differs",
    )
    repeat = acceptance.get("anchor_repeat_quantitative_gates", {})
    expected_repeat = {
        "case_id": CASE_IDS[3],
        "source_stack_reference_dependency": "anchor_stack_npz_v1",
        "final_reference_dependency": "anchor_final_npz_v1",
        "strong_state_ids": ["NONE", "DA000", "DA045", "DA135"],
        "weak_state_id": "DA090",
        "maximum_strong_integrated_flux_relative_difference": 0.05,
        "maximum_weak_integrated_flux_relative_difference": 0.2,
        "maximum_integrated_dolp_absolute_difference": 0.03,
        "maximum_physicality_violation_fraction_absolute_difference": 0.1,
        "map_symmetric_normalized_l1_is_diagnostic_only": True,
        "map_union_pearson_correlation_is_diagnostic_only": True,
    }
    require(repeat == expected_repeat, "fourth-case anchor repeat gates differ")

    contract = config.get("extractor_contract", {})
    require(contract.get("positional_xmp_count") == 20, "positional XMP count differs")
    require(contract.get("single_case_xmp_count") == 5, "single-case XMP count differs")
    require(
        contract.get("single_case_subprocess_timeout_seconds") == 1200
        and contract.get("single_case_launcher_gate_timeout_seconds") == 30
        and contract.get("single_case_launcher_python_flags")
        == list(VIEWER_LAUNCHER_FLAGS)
        and contract.get("single_case_combined_log_byte_limit") == 1048576
        and contract.get("single_case_log_tail_bytes") == 4000,
        "child timeout/gate/log bounds differ",
    )
    require(
        contract.get("taskkill_path") == "C:/Windows/System32/taskkill.exe",
        "absolute taskkill path differs",
    )
    require(
        contract.get("viewer_runtime_files") == EXPECTED_VIEWER_RUNTIME_FILES,
        "Viewer runtime file bindings differ",
    )
    require(
        contract.get("publication_lock_filename")
        == ".camera_source_layer_matrix.publication.lock",
        "publication lock filename differs",
    )
    require(
        contract.get("publication_lock_schema_id") == PUBLICATION_LOCK_SCHEMA_ID,
        "publication lock schema ID differs",
    )
    require(
        contract.get("single_case_extractor_dependency") == "anchor_extractor",
        "single-case extractor dependency differs",
    )
    require(
        contract.get("single_case_expected_npz_fields") == list(SINGLE_CASE_FIELDS),
        "single-case NPZ fields differ",
    )
    require(contract.get("expected_npz_fields") == list(MATRIX_FIELDS), "matrix NPZ fields differ")
    require(contract.get("allow_pickle_required") is False, "allow_pickle contract differs")
    require(contract.get("object_arrays_forbidden") is True, "object-array contract differs")
    require(
        contract.get("temporary_single_case_outputs_are_package_artifacts") is False,
        "temporary-output package contract differs",
    )
    require(
        contract.get("expected_maps_shape_case_state_source_y_x") == [4, 5, 2, 512, 612],
        "matrix map shape contract differs",
    )
    require(
        contract.get("native_xmp_to_camera_raster_transform") == "horizontal_flip",
        "raster transform differs",
    )
    expected_schema = {
        name: {
            "dtype": (
                "fixed Unicode"
                if name
                in {
                    "polarization_case_ids",
                    "detector_state_ids",
                    "source_feature_names",
                    "native_layer_names",
                    "separation_modes",
                    "source_paths",
                }
                else "int16" if name == "source_polarizer_angles_deg" else "float32" if name == "maps_w_m2" else "float64"
            ),
            "shape": list(MATRIX_SHAPES[name]),
        }
        for name in MATRIX_FIELDS
    }
    require(contract.get("expected_npz_schema") == expected_schema, "matrix NPZ schema differs")

    outputs = config.get("outputs", {})
    require(
        outputs.get("audit")
        == "hardware/simulation/speos/v7_tt03_camera_polarization_matrix_results_v1.json",
        "audit output path differs",
    )
    require(
        outputs.get("validation")
        == "hardware/simulation/speos/v7_tt03_camera_polarization_matrix_validation_v1.json",
        "validation output path differs",
    )
    require(
        outputs.get("artifact_directory")
        == "hardware/simulation/speos/results/v7_tt03_camera_polarization_matrix_v1",
        "artifact directory differs",
    )
    require(
        outputs.get("context_material") == "materials/context_black_absorber.simplescattering",
        "context material output differs",
    )
    require(outputs.get("extractor_npz") == "camera_source_layer_matrix_float32.npz", "raw NPZ name differs")
    require(
        outputs.get("extractor_summary") == "camera_source_layer_matrix_summary.json",
        "extractor summary name differs",
    )
    require(outputs.get("final_npz") == "camera_polarization_matrix_float32.npz", "final NPZ name differs")
    require(outputs.get("expected_package_file_count") == 104, "package file count differs")
    expected_inventory = expected_inventory_records()
    require(len(expected_inventory) == 104, "internal package inventory count differs")
    require(outputs.get("package_inventory") == expected_inventory, "104-file package inventory differs")
    final_contract = config["final_npz_contract"]
    final_field_order = final_contract["field_order"]
    final_fields = final_contract["fields"]
    require(
        final_field_order == [record["name"] for record in final_fields]
        and len(final_field_order) == len(set(final_field_order)) == 39,
        "final NPZ ordered field contract differs",
    )
    require(
        all(
            set(record) == {"name", "dtype", "shape", "axes", "unit", "definition"}
            and len(record["shape"]) == len(record["axes"])
            for record in final_fields
        ),
        "final NPZ field schema differs",
    )
    summary_contract = config["extraction_summary_contract"]
    require(
        summary_contract["status"] == EXTRACTION_STATUS
        and "not solver" in summary_contract["status_scope"]
        and summary_contract["transient_single_case_summary"]["schema_id"]
        == TRANSIENT_SUMMARY_SCHEMA_ID
        and summary_contract["transient_single_case_summary"]["status"]
        == TRANSIENT_SUMMARY_STATUS
        and summary_contract["transient_single_case_summary"]["temporary_outputs_retained"]
        is False
        and summary_contract["transient_single_case_summary"]["temporary_paths_recorded"]
        is False,
        "extraction summary status scope differs",
    )
    return dependency_paths


def validate_runtime(
    config: dict[str, Any],
    dependency_paths: dict[str, Path],
    viewer_directory: Path,
) -> dict[str, Any]:
    require(platform.python_implementation() == "CPython", "Viewer extraction requires CPython")
    require(sys.version_info[:2] == (3, 10), "Viewer extraction requires CPython 3.10")
    require(sys.maxsize > 2**32, "Viewer extraction requires 64-bit CPython")
    contract = config["extractor_contract"]
    expected_python = Path(contract["viewer_python_path"]).resolve()
    expected_viewer_directory = Path(contract["viewer_directory"]).resolve()
    require(expected_python.is_file(), f"frozen Viewer Python is missing: {expected_python}")
    require_exact_path(sys.executable, expected_python, "running Python executable")
    python_hash = raw_sha256(expected_python)
    require(
        python_hash == contract["viewer_python_sha256"],
        "Viewer Python hash differs from the config binding",
    )
    require_exact_path(viewer_directory, expected_viewer_directory, "--viewer-directory")
    require(
        contract["viewer_runtime_file_hash_convention"]
        == "SHA-256 over raw installed-file bytes without text newline normalization"
        and contract["viewer_runtime_files"] == EXPECTED_VIEWER_RUNTIME_FILES,
        "Viewer runtime-file contract differs",
    )
    viewer_files: dict[str, dict[str, Any]] = {}
    for name, record in EXPECTED_VIEWER_RUNTIME_FILES.items():
        path = Path(record["path"]).resolve()
        require(path.is_file(), f"frozen Viewer runtime file is missing: {path}")
        require_exact_path(path.parent, expected_viewer_directory, f"Viewer runtime parent for {name}")
        digest = raw_sha256(path)
        require(digest == record["sha256"], f"Viewer runtime file hash differs: {name}")
        viewer_files[name] = {
            "path": str(path),
            "file_size": path.stat().st_size,
            "sha256": digest,
            "hash_convention": "raw bytes",
        }
    anchor_audit = load_json(dependency_paths["anchor_audit_v1"])
    require(
        anchor_audit["software"]["viewer_python"] == str(expected_python)
        and anchor_audit["input_sha256"]["installed_assets"]["viewer_python"]
        == python_hash,
        "passed anchor audit Viewer Python binding differs",
    )
    dual_config = load_json(dependency_paths["dual_spot_polarization_config_v1"])
    require(
        normalized_path(dual_config["installed_assets"]["viewer_python"])
        == normalized_path(expected_python)
        and normalized_path(dual_config["installed_assets"]["viewer_directory"])
        == normalized_path(expected_viewer_directory),
        "dual-spot installed Viewer assets differ",
    )
    return {
        "python_executable": str(expected_python),
        "python_sha256": python_hash,
        "viewer_directory": str(expected_viewer_directory),
        "anchor_audit_dependency": "anchor_audit_v1",
        "viewer_files": viewer_files,
    }


def validate_xmp_paths(paths: list[Path], artifact_root: Path) -> list[str]:
    require(len(paths) == 20, "exactly 20 XMP paths are required")
    resolved_root = artifact_root.resolve()
    expected_paths = [
        (artifact_root / "cases" / case_id / state_id / "camera.Irradiance.xmp").resolve()
        for case_id in CASE_IDS
        for state_id in DETECTOR_STATE_IDS
    ]
    normalized = [os.path.normcase(str(path.resolve())) for path in paths]
    require(len(set(normalized)) == 20, "the 20 XMP paths must be path-unique")
    identities: set[tuple[int, int]] = set()
    repository_paths: list[str] = []
    for solve_index, path in enumerate(paths):
        case_index, state_index = divmod(solve_index, len(DETECTOR_STATE_IDS))
        require(path.is_file(), f"XMP file does not exist: {path}")
        require(
            path.resolve() == expected_paths[solve_index],
            f"XMP is not the exact configured artifact at solve {solve_index + 1}: {path}",
        )
        try:
            path.resolve().relative_to(resolved_root)
        except ValueError as error:
            raise RuntimeError(f"XMP is outside the configured artifact root: {path}") from error
        require(
            path.parent.name == DETECTOR_STATE_IDS[state_index]
            and path.parent.parent.name == CASE_IDS[case_index]
            and path.parent.parent.parent.name == "cases",
            f"XMP path is not in frozen case/state order at solve {solve_index + 1}: {path}",
        )
        identity = file_identity(path)
        if identity is not None:
            require(identity not in identities, f"XMP hardlink/file identity is duplicated: {path}")
            identities.add(identity)
        for prior in paths[:solve_index]:
            require(not same_path(path, prior), f"XMP aliases an earlier input: {path}")
        repository_paths.append(repository_relative(path, f"XMP {solve_index + 1}"))
    return repository_paths


def configured_output_paths(
    config: dict[str, Any], npz_argument: Path, summary_argument: Path
) -> tuple[Path, Path, Path]:
    outputs = config["outputs"]
    artifact_root = repository_path(outputs["artifact_directory"], "artifact directory")
    expected_npz = (artifact_root / outputs["extractor_npz"]).resolve()
    expected_summary = (artifact_root / outputs["extractor_summary"]).resolve()
    require(
        npz_argument.resolve() == expected_npz,
        f"--npz-output must be the configured dedicated output: {expected_npz}",
    )
    require(
        summary_argument.resolve() == expected_summary,
        f"--summary-output must be the configured dedicated output: {expected_summary}",
    )
    require(not same_path(expected_npz, expected_summary), "configured outputs alias each other")
    return artifact_root, expected_npz, expected_summary


def implementation_paths(config: dict[str, Any]) -> dict[str, Path]:
    return {
        name: repository_path(relative, f"implementation {name}")
        for name, relative in config["implementation_files"].items()
    }


def require_production_implementations(
    config: dict[str, Any], running_file: Path
) -> dict[str, Path]:
    paths = implementation_paths(config)
    require_exact_path(
        running_file, paths["matrix_extractor"], "running matrix extractor __file__"
    )
    for name, path in paths.items():
        require(path.is_file(), f"configured production implementation is missing: {name}: {path}")
    return paths


def protect_output_paths(
    outputs: list[Path], protected: dict[str, Path]
) -> None:
    for output_index, output in enumerate(outputs):
        for other in outputs[:output_index]:
            require(not same_path(output, other), f"output paths alias: {output} and {other}")
        for label, path in protected.items():
            require(
                not same_path(output, path),
                f"output path aliases protected {label}: {output}",
            )


def require_output_policy(outputs: list[Path], overwrite: bool, stage: str) -> None:
    existing = [str(path) for path in outputs if path.exists()]
    require(
        overwrite or not existing,
        f"{stage}: configured outputs already exist; pass --overwrite to replace both: {existing}",
    )
    for path in outputs:
        require(not path.exists() or path.is_file(), f"{stage}: output is not a regular file: {path}")


def snapshot_paths(
    paths: dict[str, Path], raw_hash_labels: set[str] | None = None
) -> dict[str, dict[str, Any]]:
    raw_labels = raw_hash_labels or set()
    snapshots: dict[str, dict[str, Any]] = {}
    for label, path in paths.items():
        if path.is_file():
            raw_hash = label in raw_labels
            snapshots[label] = {
                "path": path,
                "exists": True,
                "identity": file_identity(path),
                "file_size": path.stat().st_size,
                "sha256": raw_sha256(path) if raw_hash else sha256(path),
                "hash_convention": "raw bytes" if raw_hash else "repository-normalized",
            }
        else:
            snapshots[label] = {"path": path, "exists": False}
    return snapshots


def recheck_snapshots(snapshots: dict[str, dict[str, Any]], stage: str) -> None:
    for label, record in snapshots.items():
        path = record["path"]
        if record["exists"]:
            require(path.is_file(), f"{stage}: protected file disappeared: {label}")
            current_identity = file_identity(path)
            if record["identity"] is not None and current_identity is not None:
                require(
                    current_identity == record["identity"],
                    f"{stage}: protected file identity changed: {label}",
                )
            require(path.stat().st_size == record["file_size"], f"{stage}: protected file size changed: {label}")
            current_hash = (
                raw_sha256(path)
                if record["hash_convention"] == "raw bytes"
                else sha256(path)
            )
            require(current_hash == record["sha256"], f"{stage}: protected file hash changed: {label}")
        else:
            require(not path.exists(), f"{stage}: previously absent implementation appeared: {label}")


def recheck_frozen_dependencies(
    config: dict[str, Any], dependency_paths: dict[str, Path], stage: str
) -> None:
    for name, path in dependency_paths.items():
        require(path.is_file(), f"{stage}: frozen dependency is missing: {name}")
        require(
            sha256(path) == config["frozen_sha256"][name],
            f"{stage}: frozen dependency hash differs: {name}",
        )


def load_single_case_npz(path: Path, input_paths: list[Path]) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as archive:
        require(tuple(archive.files) == SINGLE_CASE_FIELDS, "single-case NPZ field order differs")
        arrays = {name: archive[name].copy() for name in SINGLE_CASE_FIELDS}
    require(not any(array.dtype.hasobject for array in arrays.values()), "single-case NPZ contains an object array")
    for name, shape in SINGLE_CASE_SHAPES.items():
        require(arrays[name].shape == shape, f"single-case {name} shape differs")
    for name in ("detector_state_ids", "source_feature_names", "native_layer_names", "separation_modes", "source_paths"):
        require(arrays[name].dtype.kind == "U", f"single-case {name} is not fixed-width Unicode")
    require(arrays["maps_w_m2"].dtype == np.dtype("float32"), "single-case maps dtype differs")
    for name in ("bounds_mm", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(arrays[name].dtype == np.dtype("float64"), f"single-case {name} dtype differs")
    require(arrays["detector_state_ids"].tolist() == list(DETECTOR_STATE_IDS), "single-case detector IDs differ")
    require(arrays["source_feature_names"].tolist() == list(SOURCE_FEATURE_NAMES), "single-case source names differ")
    require(
        np.all(arrays["native_layer_names"] == np.asarray(SOURCE_FEATURE_NAMES)[None, :]),
        "single-case canonical native layer names differ",
    )
    require(
        arrays["separation_modes"].tolist() == [EXPECTED_SEPARATION_MODE] * 5,
        "single-case separation modes differ",
    )
    require(arrays["source_paths"].tolist() == [str(path) for path in input_paths], "single-case source paths differ")
    return arrays


def validate_single_case_summary(
    case_index: int,
    summary: dict[str, Any],
    npz_path: Path,
    arrays: dict[str, np.ndarray],
    input_paths: list[Path],
    input_hashes: list[str],
    viewer_directory: Path,
) -> dict[str, Any]:
    require(set(summary) == SINGLE_CASE_SUMMARY_KEYS, "single-case summary key set differs")
    require(summary.get("schema_version") == 1, "single-case summary schema_version differs")
    require(summary.get("status") == "passed", "single-case extraction did not pass")
    require(summary.get("quantity") == "camera sensor-plane irradiance", "single-case quantity differs")
    require(summary.get("units") == "W/m^2", "single-case units differ")
    require(
        summary.get("array_layout")
        == "maps_w_m2[detector_state, source_feature, pixel_y, pixel_x]",
        "single-case array layout differs",
    )
    require(
        summary.get("native_xmp_to_camera_raster_transform") == "horizontal_flip",
        "single-case raster transform differs",
    )
    require(summary.get("detector_state_ids_canonical_order") == list(DETECTOR_STATE_IDS), "single-case detector order differs")
    require(summary.get("source_feature_names_canonical_order") == list(SOURCE_FEATURE_NAMES), "single-case source order differs")
    require(summary.get("expected_native_layer_name_set") == list(SOURCE_FEATURE_NAMES), "single-case layer-name set differs")
    require(summary.get("hash_convention") == HASH_CONVENTION, "single-case hash convention differs")
    require(
        summary.get("integration_tolerance")
        == {"relative": INTEGRATION_RELATIVE_TOLERANCE, "absolute_w": INTEGRATION_ABSOLUTE_TOLERANCE_W},
        "single-case integration tolerance differs",
    )

    actual_npz_hash = sha256(npz_path)
    npz_record = summary.get("npz")
    require(isinstance(npz_record, dict), "single-case NPZ summary is not an object")
    require(
        set(npz_record)
        == {"path", "file_size", "sha256", "field_names", "allow_pickle_required", "schema"},
        "single-case NPZ summary key set differs",
    )
    require(same_path(npz_record.get("path", ""), npz_path), "single-case NPZ summary path differs")
    require(npz_record.get("file_size") == npz_path.stat().st_size, "single-case NPZ size differs")
    require(npz_record.get("sha256") == actual_npz_hash, "single-case NPZ hash differs")
    require(npz_record.get("field_names") == list(SINGLE_CASE_FIELDS), "single-case NPZ summary fields differ")
    require(npz_record.get("allow_pickle_required") is False, "single-case allow_pickle contract differs")
    require(summary.get("output_sha256") == {"npz": actual_npz_hash}, "single-case output hash differs")
    schema = npz_record.get("schema")
    require(isinstance(schema, dict) and set(schema) == set(SINGLE_CASE_FIELDS), "single-case NPZ schema key set differs")
    for name in SINGLE_CASE_FIELDS:
        require(
            schema[name]
            == {
                "dtype": str(arrays[name].dtype),
                "shape": list(arrays[name].shape),
                "axes": SINGLE_CASE_AXES[name],
            },
            f"single-case NPZ schema differs for {name}",
        )

    expected_hash_map = dict(zip(DETECTOR_STATE_IDS, input_hashes, strict=True))
    require(summary.get("input_sha256_by_detector_state") == expected_hash_map, "single-case input hash map differs")
    observed_orders = summary.get("observed_native_layer_order_by_detector_state")
    observed_radiometric = summary.get("observed_is_radiometric_by_detector_state")
    require(isinstance(observed_orders, dict) and set(observed_orders) == set(DETECTOR_STATE_IDS), "single-case layer-order map differs")
    require(
        observed_radiometric == {state_id: False for state_id in DETECTOR_STATE_IDS},
        "single-case radiometric metadata map differs",
    )
    files = summary.get("files")
    require(isinstance(files, list) and len(files) == 5, "single-case summary file count differs")
    expected_file_keys = {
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
    }
    expected_layer_keys = {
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
    }
    for state_index, (record, state_id, input_path, input_hash) in enumerate(
        zip(files, DETECTOR_STATE_IDS, input_paths, input_hashes, strict=True)
    ):
        require(isinstance(record, dict) and set(record) == expected_file_keys, f"{state_id} summary file schema differs")
        require(record["state_index"] == state_index, f"{state_id} state index differs")
        require(record["detector_state_id"] == state_id, f"{state_id} detector ID differs")
        require(same_path(record["path"], input_path), f"{state_id} summary input path differs")
        require(record["file_size"] == input_path.stat().st_size, f"{state_id} input size differs")
        require(record["sha256"] == input_hash, f"{state_id} input hash differs")
        require(record["pixel_dimensions_x_y"] == list(EXPECTED_DIMENSIONS), f"{state_id} dimensions differ")
        require(np.array_equal(np.asarray(record["bounds_mm"]), arrays["bounds_mm"][state_index, 0]), f"{state_id} bounds differ")
        require(np.array_equal(np.asarray(record["pixel_size_mm"]), arrays["pixel_size_mm"][state_index, 0]), f"{state_id} pixel size differs")
        pixel_area = float(np.prod(arrays["pixel_size_mm"][state_index, 0], dtype=np.float64) * 1e-6)
        close_float(record["pixel_area_m2"], pixel_area, f"{state_id} pixel area")
        require(record["measure_type"] == EXPECTED_MEASURE_TYPE, f"{state_id} measure_type differs")
        require(record["sensor_type"] == EXPECTED_SENSOR_TYPE, f"{state_id} sensor_type differs")
        require(record["is_radiometric"] is EXPECTED_IS_RADIOMETRIC, f"{state_id} radiometric flag differs")
        require(record["is_irradiance"] is EXPECTED_IS_IRRADIANCE, f"{state_id} irradiance flag differs")
        require(record["native_flux_accessor"] == "GetRadiometricFlux", f"{state_id} native flux accessor differs")
        require(record["separation_mode_code"] == 1, f"{state_id} separation code differs")
        require(record["separation_mode"] == EXPECTED_SEPARATION_MODE, f"{state_id} separation mode differs")
        require(record["layer_count"] == 2, f"{state_id} layer count differs")
        native_order = record["observed_layer_names_in_native_order"]
        require(
            isinstance(native_order, list)
            and len(native_order) == 2
            and len(set(native_order)) == 2
            and set(native_order) == set(SOURCE_FEATURE_NAMES),
            f"{state_id} native layer names differ",
        )
        require(observed_orders[state_id] == native_order, f"{state_id} observed layer-order summary differs")
        layers = record["canonical_layers"]
        require(isinstance(layers, list) and len(layers) == 2, f"{state_id} canonical layer count differs")
        for source_index, (layer, source_name) in enumerate(zip(layers, SOURCE_FEATURE_NAMES, strict=True)):
            label = f"{state_id}/{source_name}"
            require(isinstance(layer, dict) and set(layer) == expected_layer_keys, f"{label} summary schema differs")
            require(layer["source_index"] == source_index, f"{label} source index differs")
            require(layer["source_feature_name"] == source_name, f"{label} source name differs")
            require(layer["native_layer_name"] == source_name, f"{label} native name differs")
            require(layer["native_layer_index"] == native_order.index(source_name), f"{label} native index differs")
            values = arrays["maps_w_m2"][state_index, source_index]
            close_float(layer["minimum_w_m2"], float(values.min()), f"{label} minimum")
            close_float(layer["maximum_w_m2"], float(values.max()), f"{label} maximum")
            require(layer["nonzero_pixel_count"] == int(np.count_nonzero(values > 0.0)), f"{label} nonzero count differs")
            integrated = float(arrays["integrated_flux_w"][state_index, source_index])
            native = float(arrays["native_radiometric_flux_w"][state_index, source_index])
            close_float(layer["integrated_flux_w"], integrated, f"{label} integrated flux")
            close_float(layer["native_radiometric_flux_w"], native, f"{label} native flux")
            close_float(layer["integration_native_difference_w"], integrated - native, f"{label} integration difference")

    software = summary.get("software")
    require(isinstance(software, dict), "single-case software record differs")
    require(
        set(software)
        == {
            "python",
            "python_executable",
            "python_implementation",
            "architecture_bits",
            "viewer_directory",
        },
        "single-case software key set differs",
    )
    require(software.get("python") == platform.python_version(), "single-case Python version differs")
    require(software.get("python_implementation") == "CPython", "single-case Python implementation differs")
    require(software.get("architecture_bits") == 64, "single-case Python architecture differs")
    require_exact_path(
        software.get("python_executable", ""),
        sys.executable,
        "single-case Python executable",
    )
    require_exact_path(
        software.get("viewer_directory", ""),
        viewer_directory,
        "single-case Viewer directory",
    )

    sanitized_files: list[dict[str, Any]] = []
    for record, input_path in zip(files, input_paths, strict=True):
        sanitized_record = dict(record)
        sanitized_record["path"] = repository_relative(input_path, "single-case XMP")
        sanitized_files.append(sanitized_record)
    return {
        "schema_id": TRANSIENT_SUMMARY_SCHEMA_ID,
        "status": TRANSIENT_SUMMARY_STATUS,
        "status_scope": TRANSIENT_SUMMARY_STATUS_SCOPE,
        "case_index": case_index,
        "polarization_case_id": CASE_IDS[case_index],
        "source_polarizer_angles_deg": list(SOURCE_POLARIZER_ANGLES_DEG[case_index]),
        "detector_state_ids": list(DETECTOR_STATE_IDS),
        "source_feature_names": list(SOURCE_FEATURE_NAMES),
        "input_sha256_by_detector_state": expected_hash_map,
        "files": sanitized_files,
        "observed_native_layer_order_by_detector_state": observed_orders,
        "observed_is_radiometric_by_detector_state": observed_radiometric,
        "integration_tolerance": summary["integration_tolerance"],
        "native_xmp_to_camera_raster_transform": "horizontal_flip",
        "child_npz": {
            "file_size": npz_record["file_size"],
            "sha256": actual_npz_hash,
            "field_names": list(SINGLE_CASE_FIELDS),
            "allow_pickle_required": False,
            "schema": schema,
        },
        "software": software,
        "temporary_outputs": {
            "retained": False,
            "paths_recorded": False,
            "deleted_by_temporary_directory": True,
        },
    }


def validate_single_case_numeric(arrays: dict[str, np.ndarray], case_id: str) -> None:
    for name in ("maps_w_m2", "bounds_mm", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(np.all(np.isfinite(arrays[name])), f"{case_id} {name} contains non-finite values")
    for name in ("maps_w_m2", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(np.all(arrays[name] >= 0.0), f"{case_id} {name} contains negative values")
    require(np.all(arrays["pixel_size_mm"] > 0.0), f"{case_id} pixel size is not positive")
    bounds = arrays["bounds_mm"]
    require(np.all(bounds[..., 1] > bounds[..., 0]) and np.all(bounds[..., 3] > bounds[..., 2]), f"{case_id} bounds are invalid")
    require(np.all(bounds == bounds[0, 0]), f"{case_id} bounds are not common")
    require(np.all(arrays["pixel_size_mm"] == arrays["pixel_size_mm"][0, 0]), f"{case_id} pixel size is not common")
    pixel_areas_m2 = np.prod(arrays["pixel_size_mm"], axis=-1, dtype=np.float64) * 1e-6
    reintegrated = arrays["maps_w_m2"].sum(axis=(-2, -1), dtype=np.float64) * pixel_areas_m2
    require(
        np.allclose(
            reintegrated,
            arrays["integrated_flux_w"],
            rtol=INTEGRATION_RELATIVE_TOLERANCE,
            atol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
        ),
        f"{case_id} stored map integration differs",
    )
    require(
        np.allclose(
            arrays["integrated_flux_w"],
            arrays["native_radiometric_flux_w"],
            rtol=INTEGRATION_RELATIVE_TOLERANCE,
            atol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
        ),
        f"{case_id} map/native integration differs",
    )


class BoundedPipeCapture:
    def __init__(self, combined_limit: int, tail_limit: int) -> None:
        require(combined_limit > 0, "combined log byte limit must be positive")
        require(tail_limit > 0, "log tail byte limit must be positive")
        self.combined_limit = combined_limit
        self.tail_limit = tail_limit
        self.total_bytes = 0
        self.in_flight_reserved_bytes = 0
        self.maximum_accounted_bytes = 0
        self.read_size = max(1, min(8192, combined_limit // 256))
        self.tails = {"stdout": bytearray(), "stderr": bytearray()}
        self.lock = threading.Lock()
        self.overflow = threading.Event()
        self.stop_reading = threading.Event()
        self.reader_failed = threading.Event()
        self.reader_errors: list[str] = []

    def reserve_read(self) -> int:
        with self.lock:
            if self.stop_reading.is_set():
                return 0
            available = (
                self.combined_limit
                - self.total_bytes
                - self.in_flight_reserved_bytes
            )
            if available <= 0:
                self.stop_reading.set()
                self.overflow.set()
                return 0
            reservation = min(self.read_size, available)
            self.in_flight_reserved_bytes += reservation
            self.maximum_accounted_bytes = max(
                self.maximum_accounted_bytes,
                self.total_bytes + self.in_flight_reserved_bytes,
            )
            require(
                self.total_bytes + self.in_flight_reserved_bytes
                <= self.combined_limit,
                "combined pipe reservation exceeded its hard byte limit",
            )
            return reservation

    def complete_read(self, stream_name: str, reservation: int, data: bytes) -> None:
        violation = False
        with self.lock:
            self.in_flight_reserved_bytes -= reservation
            require(
                self.in_flight_reserved_bytes >= 0,
                "combined pipe reservation accounting became negative",
            )
            if len(data) > reservation:
                violation = True
                self.stop_reading.set()
            else:
                self.total_bytes += len(data)
            require(
                self.total_bytes <= self.combined_limit,
                "combined captured pipe bytes exceeded their hard limit",
            )
            tail = self.tails[stream_name]
            tail.extend(data)
            if len(tail) > self.tail_limit:
                del tail[: len(tail) - self.tail_limit]
            if self.total_bytes + self.in_flight_reserved_bytes >= self.combined_limit:
                self.stop_reading.set()
                self.overflow.set()
        require(not violation, "pipe read returned more bytes than its reservation")

    def cancel_reservation(self, reservation: int) -> None:
        with self.lock:
            self.in_flight_reserved_bytes -= reservation
            require(
                self.in_flight_reserved_bytes >= 0,
                "combined pipe reservation cancellation became negative",
            )

    def request_stop(self) -> None:
        self.stop_reading.set()

    def record_reader_error(self, stream_name: str, error: BaseException) -> None:
        with self.lock:
            self.reader_errors.append(f"{stream_name}:{type(error).__name__}")
            self.stop_reading.set()
            self.reader_failed.set()

    def diagnostic(self, stream_name: str) -> str:
        with self.lock:
            data = bytes(self.tails[stream_name])
            total = self.total_bytes
            reserved = self.in_flight_reserved_bytes
            maximum = self.maximum_accounted_bytes
        text = data.decode("utf-8", errors="replace")
        prefix = (
            f"<combined bytes captured={total}; in-flight reserved bytes={reserved}; "
            f"maximum accounted bytes={maximum}; retained tail bytes={len(data)}>\n"
        )
        return prefix + text

    def accounting(self) -> tuple[int, int, int]:
        with self.lock:
            return (
                self.total_bytes,
                self.in_flight_reserved_bytes,
                self.maximum_accounted_bytes,
            )


def _pipe_reader(stream: Any, stream_name: str, capture: BoundedPipeCapture) -> None:
    try:
        while True:
            reservation = capture.reserve_read()
            if reservation == 0:
                return
            try:
                data = stream.read(reservation)
            except BaseException:
                capture.cancel_reservation(reservation)
                raise
            capture.complete_read(stream_name, reservation, data)
            if not data:
                return
    except BaseException as error:
        capture.record_reader_error(stream_name, error)
    finally:
        try:
            stream.close()
        except OSError:
            pass


class LauncherGate:
    def __init__(self, path: Path, descriptor: int, release_token: str) -> None:
        self.path = path
        self.descriptor = descriptor
        self.release_token = release_token
        self.closed = False

    def release(self) -> None:
        require(not self.closed, "launcher gate is closed")
        payload = self.release_token.encode("ascii")
        os.lseek(self.descriptor, 0, os.SEEK_SET)
        os.ftruncate(self.descriptor, 0)
        written = os.write(self.descriptor, payload)
        require(written == len(payload), "launcher gate release write was incomplete")
        os.fsync(self.descriptor)

    def cleanup(self) -> None:
        if not self.closed:
            os.close(self.descriptor)
            self.closed = True
        if self.path.exists():
            self.path.unlink()


def create_launcher_gate(temporary_root: Path) -> LauncherGate:
    gate_path = temporary_root / "viewer_launcher.gate"
    flags = os.O_CREAT | os.O_EXCL | os.O_RDWR
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    descriptor = os.open(gate_path, flags, 0o600)
    release_token = secrets.token_hex(32)
    blocked_value = ("blocked:" + secrets.token_hex(32)).encode("ascii")
    written = os.write(descriptor, blocked_value)
    require(written == len(blocked_value), "launcher gate initialization was incomplete")
    os.fsync(descriptor)
    return LauncherGate(gate_path, descriptor, release_token)


def controlled_environment(config: dict[str, Any]) -> dict[str, str]:
    contract = config["extractor_contract"]
    environment = {
        name: os.environ[name]
        for name in contract["subprocess_environment_passthrough"]
        if name in os.environ
    }
    environment.update(contract["subprocess_environment_overrides"])
    return environment


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("read_operation_count", ctypes.c_ulonglong),
        ("write_operation_count", ctypes.c_ulonglong),
        ("other_operation_count", ctypes.c_ulonglong),
        ("read_transfer_count", ctypes.c_ulonglong),
        ("write_transfer_count", ctypes.c_ulonglong),
        ("other_transfer_count", ctypes.c_ulonglong),
    ]


class _JobBasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("per_process_user_time_limit", ctypes.c_longlong),
        ("per_job_user_time_limit", ctypes.c_longlong),
        ("limit_flags", ctypes.c_uint32),
        ("minimum_working_set_size", ctypes.c_size_t),
        ("maximum_working_set_size", ctypes.c_size_t),
        ("active_process_limit", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority_class", ctypes.c_uint32),
        ("scheduling_class", ctypes.c_uint32),
    ]


class _JobExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("basic_limit_information", _JobBasicLimitInformation),
        ("io_info", _IoCounters),
        ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory_used", ctypes.c_size_t),
        ("peak_job_memory_used", ctypes.c_size_t),
    ]


class _JobBasicAccountingInformation(ctypes.Structure):
    _fields_ = [
        ("total_user_time", ctypes.c_longlong),
        ("total_kernel_time", ctypes.c_longlong),
        ("this_period_total_user_time", ctypes.c_longlong),
        ("this_period_total_kernel_time", ctypes.c_longlong),
        ("total_page_fault_count", ctypes.c_uint32),
        ("total_processes", ctypes.c_uint32),
        ("active_processes", ctypes.c_uint32),
        ("total_terminated_processes", ctypes.c_uint32),
    ]


class WindowsProcessJob:
    def __init__(self, handle: int) -> None:
        self.handle = handle
        self.closed = False

    @classmethod
    def assign_pid(cls, pid: int) -> "WindowsProcessJob | None":
        if os.name != "nt":
            return None
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_job = kernel32.CreateJobObjectW
        create_job.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        create_job.restype = ctypes.c_void_p
        set_information = kernel32.SetInformationJobObject
        set_information.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        set_information.restype = ctypes.c_int
        assign_process = kernel32.AssignProcessToJobObject
        assign_process.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        assign_process.restype = ctypes.c_int
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_int

        handle = create_job(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        information = _JobExtendedLimitInformation()
        information.basic_limit_information.limit_flags = 0x00002000
        if not set_information(
            handle, 9, ctypes.byref(information), ctypes.sizeof(information)
        ):
            error = ctypes.get_last_error()
            close_handle(handle)
            raise OSError(error, "SetInformationJobObject failed")
        try:
            process_handle = _open_windows_process(
                pid, 0x00000100 | 0x00000001 | 0x00001000 | 0x00100000
            )
        except BaseException:
            close_handle(handle)
            raise
        try:
            if not assign_process(handle, ctypes.c_void_p(process_handle)):
                error = ctypes.get_last_error()
                close_handle(handle)
                raise OSError(error, "AssignProcessToJobObject failed")
        finally:
            try:
                _close_windows_handle(process_handle)
            except OSError:
                close_handle(handle)
                raise
        return cls(int(handle))

    def terminate(self) -> None:
        if self.closed:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        terminate_job = kernel32.TerminateJobObject
        terminate_job.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        terminate_job.restype = ctypes.c_int
        if not terminate_job(ctypes.c_void_p(self.handle), 1):
            raise OSError(ctypes.get_last_error(), "TerminateJobObject failed")

    def active_process_count(self) -> int:
        if self.closed:
            return 0
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        query = kernel32.QueryInformationJobObject
        query.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        query.restype = ctypes.c_int
        information = _JobBasicAccountingInformation()
        if not query(
            ctypes.c_void_p(self.handle),
            1,
            ctypes.byref(information),
            ctypes.sizeof(information),
            None,
        ):
            raise OSError(ctypes.get_last_error(), "QueryInformationJobObject failed")
        return int(information.active_processes)

    def close(self) -> None:
        if self.closed:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_int
        if not close_handle(ctypes.c_void_p(self.handle)):
            raise OSError(ctypes.get_last_error(), "CloseHandle(job) failed")
        self.closed = True


def terminate_process_tree(
    process: subprocess.Popen[Any],
    environment: dict[str, str],
    taskkill_path: Path,
    job: WindowsProcessJob | None,
) -> str:
    details: list[str] = []
    if job is not None:
        try:
            job.terminate()
            details.append("job_termination_requested")
        except OSError as error:
            details.append(
                f"job_termination_error={getattr(error, 'winerror', None) or error.errno}"
            )
    if os.name == "nt":
        try:
            killed = subprocess.run(
                [str(taskkill_path), "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(REPO_ROOT),
                env=environment,
                timeout=30,
                check=False,
            )
            details.append(
                f"taskkill_exit={killed.returncode}"
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            details.append(f"taskkill_error={type(error).__name__}")
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
            details.append("process_group_kill_requested")
        except (OSError, ProcessLookupError) as error:
            details.append(f"process_group_kill_error={type(error).__name__}")
    if process.poll() is None:
        try:
            process.kill()
            details.append("direct_kill_requested")
        except OSError as error:
            details.append(f"direct_kill_error={type(error).__name__}")
    try:
        process.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        details.append("wait_after_kill_failed")
    return "; ".join(details) or "process already exited"


def process_tree_containment_description() -> str:
    if os.name == "nt":
        return (
            "canonical Viewer launcher started with -I -S -B, blocked before stdlib-only "
            "gate exec, and assigned by PID-opened public process handle to a kill-on-close "
            "Windows Job Object before release; absolute System32 taskkill fallback"
        )
    return "new session/process group with killpg cleanup"


def run_contained_command(
    target_command: list[str],
    temporary_root: Path,
    contract: dict[str, Any],
    environment: dict[str, str],
    label: str,
) -> dict[str, Any]:
    combined_limit = contract["single_case_combined_log_byte_limit"]
    tail_limit = contract["single_case_log_tail_bytes"]
    timeout_seconds = contract["single_case_subprocess_timeout_seconds"]
    gate_timeout_seconds = contract["single_case_launcher_gate_timeout_seconds"]
    launcher_flags = contract["single_case_launcher_python_flags"]
    taskkill_path = Path(contract["taskkill_path"]).resolve()
    capture = BoundedPipeCapture(combined_limit, tail_limit)
    gate: LauncherGate | None = None
    process: subprocess.Popen[Any] | None = None
    job: WindowsProcessJob | None = None
    readers: list[threading.Thread] = []
    failure_reason: str | None = None
    termination = "not requested"
    gate_released_after_assignment = False

    command = target_command
    creation_flags = 0
    if os.name == "nt":
        canonical_viewer_python = Path(contract["viewer_python_path"]).resolve()
        require(target_command, f"{label}: child target command is empty")
        require_exact_path(
            target_command[0], canonical_viewer_python, f"{label}: gated target Python"
        )
        require(
            launcher_flags == list(VIEWER_LAUNCHER_FLAGS),
            f"{label}: Viewer launcher isolation flags differ",
        )
        gate = create_launcher_gate(temporary_root)
        command = [
            str(canonical_viewer_python),
            *launcher_flags,
            "-c",
            VIEWER_GATE_LAUNCHER,
            str(gate.path),
            gate.release_token,
            str(gate_timeout_seconds),
            *target_command,
        ]
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        process = subprocess.Popen(
            command,
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            env=environment,
            creationflags=creation_flags,
            start_new_session=os.name != "nt",
        )
        require(process.stdout is not None and process.stderr is not None, "child pipes missing")
        for stream_name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
            thread = threading.Thread(
                target=_pipe_reader,
                args=(stream, stream_name, capture),
                name=f"polycamera-{stream_name}-reader",
            )
            thread.start()
            readers.append(thread)
        if os.name == "nt":
            try:
                job = WindowsProcessJob.assign_pid(process.pid)
            except BaseException as error:
                capture.request_stop()
                termination = terminate_process_tree(
                    process, environment, taskkill_path, None
                )
                raise RuntimeError(
                    f"failed to assign blocked launcher to Job Object for {label}; "
                    f"termination={termination}"
                ) from error
            require(gate is not None, "Windows launcher gate is missing")
            gate.release()
            gate_released_after_assignment = True

        deadline = time.monotonic() + timeout_seconds
        while True:
            launcher_returncode = process.poll()
            active_processes = (
                job.active_process_count()
                if job is not None
                else int(launcher_returncode is None)
            )
            if launcher_returncode is not None and active_processes == 0:
                break
            if capture.overflow.is_set():
                capture.request_stop()
                termination = terminate_process_tree(process, environment, taskkill_path, job)
                failure_reason = (
                    f"child reached the hard {combined_limit}-byte combined stdout/stderr limit"
                )
                break
            if capture.reader_failed.is_set():
                capture.request_stop()
                termination = terminate_process_tree(process, environment, taskkill_path, job)
                failure_reason = f"pipe reader failed: {capture.reader_errors}"
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                capture.request_stop()
                termination = terminate_process_tree(process, environment, taskkill_path, job)
                failure_reason = f"child timed out after {timeout_seconds} seconds"
                break
            capture.overflow.wait(timeout=min(0.02, remaining))
    except KeyboardInterrupt:
        capture.request_stop()
        if process is not None:
            terminate_process_tree(process, environment, taskkill_path, job)
        raise
    except BaseException:
        capture.request_stop()
        if process is not None:
            terminate_process_tree(process, environment, taskkill_path, job)
        raise
    finally:
        active_error = sys.exc_info()[0] is not None
        if process is not None and process.poll() is None:
            capture.request_stop()
            terminate_process_tree(process, environment, taskkill_path, job)
        job_error: OSError | None = None
        if job is not None:
            try:
                job.terminate()
            except OSError as error:
                job_error = error
            try:
                job.close()
            except OSError as error:
                if job_error is None:
                    job_error = error
        if gate is not None:
            gate.cleanup()
        for thread in readers:
            thread.join(timeout=10)
        alive_readers = [thread.name for thread in readers if thread.is_alive()]
        if alive_readers and process is not None:
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
            for thread in readers:
                thread.join(timeout=2)
            alive_readers = [thread.name for thread in readers if thread.is_alive()]
        if process is not None:
            for stream in (process.stdout, process.stderr):
                if stream is not None and not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass
        if alive_readers and not active_error:
            raise RuntimeError(f"child pipe readers did not terminate: {alive_readers}")
        if job_error is not None and not active_error:
            raise job_error

    require(process is not None and process.poll() is not None, "child process was not reaped")
    if capture.overflow.is_set() and failure_reason is None:
        failure_reason = f"child reached the hard {combined_limit}-byte combined stdout/stderr limit"
    if capture.reader_failed.is_set() and failure_reason is None:
        failure_reason = f"pipe reader failed: {capture.reader_errors}"
    stdout = capture.diagnostic("stdout")
    stderr = capture.diagnostic("stderr")
    combined_bytes, in_flight_bytes, maximum_accounted_bytes = capture.accounting()
    require(
        combined_bytes <= combined_limit
        and in_flight_bytes == 0
        and maximum_accounted_bytes <= combined_limit,
        "bounded pipe accounting exceeded or retained its hard reservation budget",
    )
    if failure_reason is not None:
        raise RuntimeError(
            f"{failure_reason} for {label}; termination={termination}; "
            f"stdout={stdout!r}; stderr={stderr!r}"
        )
    return {
        "returncode": process.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "combined_bytes": combined_bytes,
        "maximum_accounted_bytes": maximum_accounted_bytes,
        "launcher_python_flags": list(launcher_flags) if os.name == "nt" else [],
        "gate_released_after_assignment": gate_released_after_assignment,
        "containment": process_tree_containment_description(),
    }


def run_single_case_extractor(
    case_index: int,
    input_paths: list[Path],
    input_hashes: list[str],
    extractor: Path,
    viewer_python: Path,
    viewer_directory: Path,
    config: dict[str, Any],
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    contract = config["extractor_contract"]
    canonical_extractor = repository_path(
        config["dependencies"][contract["single_case_extractor_dependency"]],
        "single-case extractor",
    )
    canonical_python = Path(contract["viewer_python_path"]).resolve()
    require_exact_path(extractor, canonical_extractor, "child extractor executable path")
    require_exact_path(viewer_python, canonical_python, "child Python executable path")
    require(
        sha256(canonical_extractor)
        == config["frozen_sha256"][contract["single_case_extractor_dependency"]],
        "child extractor changed before execution",
    )
    require(
        raw_sha256(canonical_python) == contract["viewer_python_sha256"],
        "child Viewer Python changed before execution",
    )
    taskkill_path = Path(contract["taskkill_path"]).resolve()
    if os.name == "nt":
        require_exact_path(taskkill_path, Path(r"C:\Windows\System32\taskkill.exe"), "taskkill")
        require(taskkill_path.is_file(), f"absolute System32 taskkill is missing: {taskkill_path}")

    with tempfile.TemporaryDirectory(prefix=f"polycamera_matrix_{case_index:02d}_") as directory:
        temporary_root = Path(directory)
        npz_path = temporary_root / "single_case_float32.npz"
        summary_path = temporary_root / "single_case_summary.json"
        command = [
            str(canonical_python),
            str(canonical_extractor),
            *(str(path) for path in input_paths),
            "--npz-output",
            str(npz_path),
            "--summary-output",
            str(summary_path),
            "--viewer-directory",
            str(viewer_directory),
        ]
        environment = controlled_environment(config)
        result = run_contained_command(
            command,
            temporary_root,
            contract,
            environment,
            CASE_IDS[case_index],
        )
        if os.name == "nt":
            require(
                result["gate_released_after_assignment"] is True
                and result["launcher_python_flags"] == list(VIEWER_LAUNCHER_FLAGS),
                "isolated Viewer launcher gate binding differs",
            )
        require(
            result["combined_bytes"] <= contract["single_case_combined_log_byte_limit"]
            and result["maximum_accounted_bytes"]
            <= contract["single_case_combined_log_byte_limit"],
            "single-case pipe capture exceeded its hard combined byte budget",
        )
        require(
            result["returncode"] == 0,
            f"single-case extractor failed for {CASE_IDS[case_index]} with exit code "
            f"{result['returncode']}\nstdout:\n{result['stdout']}\nstderr:\n{result['stderr']}",
        )
        child_diagnostic = (
            f"stdout:\n{result['stdout']}\nstderr:\n{result['stderr']}"
        )
        require(
            npz_path.is_file(),
            f"single-case extractor omitted NPZ for {CASE_IDS[case_index]}\n{child_diagnostic}",
        )
        require(
            summary_path.is_file(),
            f"single-case extractor omitted summary for {CASE_IDS[case_index]}\n{child_diagnostic}",
        )
        arrays = load_single_case_npz(npz_path, input_paths)
        validate_single_case_numeric(arrays, CASE_IDS[case_index])
        summary = validate_single_case_summary(
            case_index,
            load_json(summary_path),
            npz_path,
            arrays,
            input_paths,
            input_hashes,
            viewer_directory,
        )
        for path, expected_hash in zip(input_paths, input_hashes, strict=True):
            require(sha256(path) == expected_hash, f"XMP changed during extraction: {path}")
        return arrays, summary


def combine_cases(
    case_arrays: list[dict[str, np.ndarray]], source_paths: list[str]
) -> dict[str, np.ndarray]:
    require(len(source_paths) == 20, "matrix source path count differs")
    source_path_matrix = np.asarray(source_paths, dtype=np.str_).reshape(4, 5)
    arrays = {
        "polarization_case_ids": fixed_unicode_array(CASE_IDS),
        "source_polarizer_angles_deg": np.asarray(SOURCE_POLARIZER_ANGLES_DEG, dtype=np.int16),
        "detector_state_ids": fixed_unicode_array(DETECTOR_STATE_IDS),
        "source_feature_names": fixed_unicode_array(SOURCE_FEATURE_NAMES),
        "native_layer_names": np.stack([record["native_layer_names"] for record in case_arrays]),
        "maps_w_m2": np.stack([record["maps_w_m2"] for record in case_arrays]),
        "bounds_mm": np.stack([record["bounds_mm"] for record in case_arrays]),
        "pixel_size_mm": np.stack([record["pixel_size_mm"] for record in case_arrays]),
        "integrated_flux_w": np.stack([record["integrated_flux_w"] for record in case_arrays]),
        "native_radiometric_flux_w": np.stack(
            [record["native_radiometric_flux_w"] for record in case_arrays]
        ),
        "separation_modes": np.stack([record["separation_modes"] for record in case_arrays]),
        "source_paths": source_path_matrix,
    }
    require(tuple(arrays) == MATRIX_FIELDS, "internal matrix NPZ field order differs")
    return arrays


def validate_matrix_arrays(
    arrays: dict[str, np.ndarray], expected_source_paths: list[str]
) -> dict[str, Any]:
    require(not any(array.dtype.hasobject for array in arrays.values()), "matrix NPZ contract forbids object arrays")
    for name, shape in MATRIX_SHAPES.items():
        require(arrays[name].shape == shape, f"matrix {name} shape differs")
    for name in ("polarization_case_ids", "detector_state_ids", "source_feature_names", "native_layer_names", "separation_modes", "source_paths"):
        require(arrays[name].dtype.kind == "U", f"matrix {name} is not fixed-width Unicode")
    require(arrays["source_polarizer_angles_deg"].dtype == np.dtype("int16"), "matrix source angle dtype differs")
    require(arrays["maps_w_m2"].dtype == np.dtype("float32"), "matrix maps dtype differs")
    for name in ("bounds_mm", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(arrays[name].dtype == np.dtype("float64"), f"matrix {name} dtype differs")
    require(arrays["polarization_case_ids"].tolist() == list(CASE_IDS), "matrix case IDs differ")
    require(arrays["source_polarizer_angles_deg"].tolist() == [list(value) for value in SOURCE_POLARIZER_ANGLES_DEG], "matrix source angles differ")
    require(arrays["detector_state_ids"].tolist() == list(DETECTOR_STATE_IDS), "matrix detector IDs differ")
    require(arrays["source_feature_names"].tolist() == list(SOURCE_FEATURE_NAMES), "matrix source names differ")
    require(
        np.all(arrays["native_layer_names"] == np.asarray(SOURCE_FEATURE_NAMES)[None, None, :]),
        "matrix native layer names differ",
    )
    require(np.all(arrays["separation_modes"] == EXPECTED_SEPARATION_MODE), "matrix separation modes differ")
    require(
        arrays["source_paths"].tolist()
        == np.asarray(expected_source_paths, dtype=np.str_).reshape(4, 5).tolist(),
        "matrix repository-relative source paths differ",
    )
    for value in arrays["source_paths"].reshape(-1).tolist():
        pure = PurePosixPath(value)
        require(
            not pure.is_absolute()
            and "\\" not in value
            and ":" not in pure.parts[0]
            and ".." not in pure.parts,
            f"matrix source path is not repository-relative POSIX: {value}",
        )

    for name in ("source_polarizer_angles_deg", "maps_w_m2", "bounds_mm", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(np.all(np.isfinite(arrays[name])), f"matrix {name} contains non-finite values")
    # Sensor bounds are signed coordinates; every other physical numeric field is nonnegative.
    for name in ("source_polarizer_angles_deg", "maps_w_m2", "pixel_size_mm", "integrated_flux_w", "native_radiometric_flux_w"):
        require(np.all(arrays[name] >= 0.0), f"matrix {name} contains negative values")
    require(np.all(arrays["pixel_size_mm"] > 0.0), "matrix pixel size is not positive")
    bounds = arrays["bounds_mm"]
    require(np.all(bounds[..., 1] > bounds[..., 0]) and np.all(bounds[..., 3] > bounds[..., 2]), "matrix bounds are invalid")
    require(np.all(bounds == bounds[0, 0, 0]), "matrix bounds are not common across all 40 layers")
    require(
        np.all(arrays["pixel_size_mm"] == arrays["pixel_size_mm"][0, 0, 0]),
        "matrix pixel size is not common across all 40 layers",
    )
    require(np.all(arrays["integrated_flux_w"] > 0.0), "not all 40 map-integrated source layers are positive")
    require(np.all(arrays["native_radiometric_flux_w"] > 0.0), "not all 40 native source layers are positive")
    require(
        np.all(np.any(arrays["maps_w_m2"] > 0.0, axis=(-2, -1))),
        "not all 40 source-layer maps contain positive signal",
    )

    pixel_areas_m2 = np.prod(arrays["pixel_size_mm"], axis=-1, dtype=np.float64) * 1e-6
    reintegrated = arrays["maps_w_m2"].sum(axis=(-2, -1), dtype=np.float64) * pixel_areas_m2
    require(
        np.allclose(
            reintegrated,
            arrays["integrated_flux_w"],
            rtol=INTEGRATION_RELATIVE_TOLERANCE,
            atol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
        ),
        "matrix map integration differs from integrated_flux_w",
    )
    require(
        np.allclose(
            arrays["integrated_flux_w"],
            arrays["native_radiometric_flux_w"],
            rtol=INTEGRATION_RELATIVE_TOLERANCE,
            atol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
        ),
        "matrix map-integrated flux differs from native radiometric flux",
    )
    differences = np.abs(arrays["integrated_flux_w"] - arrays["native_radiometric_flux_w"])
    relative = differences / arrays["native_radiometric_flux_w"]
    return {
        "positive_map_integrated_layer_count": int(np.count_nonzero(arrays["integrated_flux_w"] > 0.0)),
        "positive_native_layer_count": int(np.count_nonzero(arrays["native_radiometric_flux_w"] > 0.0)),
        "maximum_map_native_absolute_difference_w": float(differences.max()),
        "maximum_map_native_relative_difference": float(relative.max()),
        "relative_tolerance": INTEGRATION_RELATIVE_TOLERANCE,
        "absolute_tolerance_w": INTEGRATION_ABSOLUTE_TOLERANCE_W,
    }


def descriptor_raw_sha256(descriptor: int) -> str:
    original_offset = os.lseek(descriptor, 0, os.SEEK_CUR)
    os.lseek(descriptor, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    while True:
        chunk = os.read(descriptor, 1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
    os.lseek(descriptor, original_offset, os.SEEK_SET)
    return digest.hexdigest()


def _identity_from_stat(stat: os.stat_result) -> tuple[int, int]:
    identity = (int(stat.st_dev), int(stat.st_ino))
    require(identity != (0, 0), "filesystem did not provide a usable file identity")
    return identity


class StageFile:
    def __init__(self, path: Path, descriptor: int) -> None:
        self.path = path
        self.descriptor = descriptor
        self.identity: tuple[int, int] | None = None
        self.file_size: int | None = None
        self.raw_hash: str | None = None
        self.closed = False


class PublishedDestination:
    def __init__(
        self,
        path: Path,
        identity: tuple[int, int],
        raw_hash: str,
        file_size: int,
    ) -> None:
        self.path = path
        self.identity = identity
        self.raw_hash = raw_hash
        self.file_size = file_size


def reserve_stage_file(
    destination: Path, label: str, lock: "PublicationLock | None" = None
) -> StageFile:
    binding_component = f".{lock.run_binding[:16]}" if lock is not None else ""
    descriptor, name = tempfile.mkstemp(
        prefix=f".{destination.name}.{label}{binding_component}.",
        suffix=".stage",
        dir=str(destination.parent),
    )
    stage = StageFile(Path(name), descriptor)
    stage.identity = _identity_from_stat(os.fstat(descriptor))
    if lock is not None:
        try:
            register_stage_file(lock, stage, label, destination)
        except BaseException:
            cleanup_stage(stage)
            raise
    return stage


def seal_stage(stage: StageFile) -> None:
    require(not stage.closed, f"stage descriptor is closed: {stage.path}")
    os.fsync(stage.descriptor)
    descriptor_stat = os.fstat(stage.descriptor)
    path_stat = stage.path.stat()
    identity = _identity_from_stat(descriptor_stat)
    require(stage.identity == identity, f"stage descriptor identity changed: {stage.path}")
    require(
        _identity_from_stat(path_stat) == identity,
        f"stage pathname no longer names its exclusive descriptor: {stage.path}",
    )
    digest = descriptor_raw_sha256(stage.descriptor)
    require(raw_sha256(stage.path) == digest, f"stage path/descriptor hash differs: {stage.path}")
    stage.file_size = descriptor_stat.st_size
    stage.raw_hash = digest


def recheck_stage(stage: StageFile, label: str) -> None:
    require(not stage.closed, f"{label}: stage descriptor is closed")
    require(
        stage.identity is not None and stage.file_size is not None and stage.raw_hash is not None,
        f"{label}: stage was not sealed",
    )
    descriptor_stat = os.fstat(stage.descriptor)
    require(
        _identity_from_stat(descriptor_stat) == stage.identity,
        f"{label}: stage descriptor identity changed",
    )
    require(descriptor_stat.st_size == stage.file_size, f"{label}: stage size changed")
    require(
        descriptor_raw_sha256(stage.descriptor) == stage.raw_hash,
        f"{label}: stage descriptor hash changed",
    )
    path_stat = stage.path.stat()
    require(
        _identity_from_stat(path_stat) == stage.identity,
        f"{label}: stage pathname identity changed",
    )
    require(path_stat.st_size == stage.file_size, f"{label}: stage pathname size changed")
    require(raw_sha256(stage.path) == stage.raw_hash, f"{label}: stage pathname hash changed")


def close_stage_for_publication(stage: StageFile, label: str) -> None:
    recheck_stage(stage, label)
    os.close(stage.descriptor)
    stage.closed = True
    path_stat = stage.path.stat()
    require(
        _identity_from_stat(path_stat) == stage.identity
        and path_stat.st_size == stage.file_size
        and raw_sha256(stage.path) == stage.raw_hash,
        f"{label}: closed stage changed before publication",
    )


def cleanup_stage(stage: StageFile | None) -> None:
    if stage is None:
        return
    if not stage.closed:
        os.close(stage.descriptor)
        stage.closed = True
    if stage.path.exists():
        if file_identity(stage.path) == stage.identity:
            stage.path.unlink()


def validate_npz_stream(stream: Any, arrays: dict[str, np.ndarray], label: str) -> None:
    stream.seek(0)
    with np.load(stream, allow_pickle=False) as archive:
        require(tuple(archive.files) == MATRIX_FIELDS, f"{label} matrix NPZ field order differs")
        for name, expected in arrays.items():
            observed = archive[name]
            require(observed.dtype == expected.dtype, f"{label} matrix {name} dtype differs")
            require(np.array_equal(observed, expected), f"{label} matrix {name} values differ")


def write_deterministic_npz(stage: StageFile, arrays: dict[str, np.ndarray]) -> None:
    require(not stage.closed, f"exclusive NPZ stage descriptor is closed: {stage.path}")
    with os.fdopen(os.dup(stage.descriptor), "w+b") as stream:
        stream.seek(0)
        stream.truncate(0)
        with zipfile.ZipFile(
            stream,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
            strict_timestamps=True,
        ) as archive:
            for name, array in arrays.items():
                buffer = io.BytesIO()
                np.save(buffer, array, allow_pickle=False)
                info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o600 << 16
                archive.writestr(
                    info,
                    buffer.getvalue(),
                    compress_type=zipfile.ZIP_DEFLATED,
                    compresslevel=9,
                )
        stream.flush()
        os.fsync(stream.fileno())
    seal_stage(stage)
    with os.fdopen(os.dup(stage.descriptor), "rb") as stream:
        validate_npz_stream(stream, arrays, "staged")
    recheck_stage(stage, "after staged NPZ validation")


class _FileTime(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]


def _windows_creation_identity_from_handle(handle: int) -> dict[str, Any]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_times = kernel32.GetProcessTimes
    get_times.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
    ]
    get_times.restype = ctypes.c_int
    creation = _FileTime()
    exit_time = _FileTime()
    kernel_time = _FileTime()
    user_time = _FileTime()
    if not get_times(
        ctypes.c_void_p(handle),
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel_time),
        ctypes.byref(user_time),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    value = (int(creation.high) << 32) | int(creation.low)
    return {"kind": "windows_filetime_100ns", "value": value}


def _open_windows_process(pid: int, access: int) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel32.OpenProcess
    open_process.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    open_process.restype = ctypes.c_void_p
    handle = open_process(access, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return int(handle)


def _close_windows_handle(handle: int) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int
    if not close_handle(ctypes.c_void_p(handle)):
        raise ctypes.WinError(ctypes.get_last_error())


def _posix_process_start_ticks(pid: int) -> int:
    path = Path(f"/proc/{pid}/stat")
    require(path.is_file(), f"cannot verify process creation identity without {path}")
    text = path.read_text(encoding="ascii")
    close_paren = text.rfind(")")
    require(close_paren >= 0, f"malformed process stat for PID {pid}")
    fields = text[close_paren + 2 :].split()
    require(len(fields) > 19, f"incomplete process stat for PID {pid}")
    return int(fields[19])


def process_creation_identity(pid: int) -> dict[str, Any]:
    if os.name == "nt":
        handle = _open_windows_process(pid, 0x00100000 | 0x00001000)
        try:
            return _windows_creation_identity_from_handle(handle)
        finally:
            _close_windows_handle(handle)
    return {"kind": "posix_proc_start_ticks", "value": _posix_process_start_ticks(pid)}


def lock_owner_state(metadata: dict[str, Any]) -> str:
    require(
        metadata["hostname"] == socket.gethostname(),
        "lock hostname differs from this host and cannot be verified safely",
    )
    pid = metadata["pid"]
    expected_identity = metadata["process_creation_identity"]
    if os.name == "nt":
        try:
            handle = _open_windows_process(pid, 0x00100000 | 0x00001000)
        except OSError as error:
            if getattr(error, "winerror", None) == 87:
                return "owner_dead"
            raise RuntimeError(
                f"cannot verify lock owner PID {pid}; Windows error "
                f"{getattr(error, 'winerror', None) or error.errno}"
            ) from error
        try:
            observed_identity = _windows_creation_identity_from_handle(handle)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            wait = kernel32.WaitForSingleObject
            wait.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            wait.restype = ctypes.c_uint32
            wait_result = int(wait(ctypes.c_void_p(handle), 0))
            if wait_result == 0:
                return "owner_dead"
            require(wait_result == 0x00000102, f"cannot query lock owner PID {pid}")
            return "owner_live" if observed_identity == expected_identity else "pid_reused"
        finally:
            _close_windows_handle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "owner_dead"
    except PermissionError as error:
        raise RuntimeError(f"cannot verify lock owner PID {pid}: access denied") from error
    observed_identity = {
        "kind": "posix_proc_start_ticks",
        "value": _posix_process_start_ticks(pid),
    }
    return "owner_live" if observed_identity == expected_identity else "pid_reused"


def fsync_parent_directory(path: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(path.parent, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def durable_unlink(path: Path) -> None:
    path.unlink()
    fsync_parent_directory(path)


class PublicationGuard:
    def __init__(
        self,
        path: Path,
        descriptor: int,
        identity: tuple[int, int],
        backend: str,
    ) -> None:
        self.path = path
        self.descriptor = descriptor
        self.identity = identity
        self.backend = backend
        self.closed = False


def publication_guard_path(npz_output: Path, summary_output: Path) -> Path:
    key = "\n".join(
        (
            "polycamera-publication-advisory-guard-v1",
            normalized_path(REPO_ROOT),
            normalized_path(npz_output),
            normalized_path(summary_output),
        )
    ).encode("utf-8")
    guard_root = Path(tempfile.gettempdir()).resolve() / "polycamera-publication-guards-v1"
    artifact_root = npz_output.parent.resolve()
    try:
        guard_root.relative_to(artifact_root)
    except ValueError:
        pass
    else:
        raise RuntimeError("external publication guard directory is inside the artifact root")
    return guard_root / f"{hashlib.sha256(key).hexdigest()}.guard"


def publication_guard_backend_description() -> str:
    if os.name == "nt":
        return "msvcrt.locking(LK_NBLCK, one byte)"
    if os.name == "posix":
        return "fcntl.flock(LOCK_EX|LOCK_NB)"
    raise RuntimeError(f"advisory publication locking is unavailable on platform {os.name!r}")


def _lock_publication_guard(descriptor: int) -> str:
    os.lseek(descriptor, 0, os.SEEK_SET)
    if os.name == "nt":
        try:
            import msvcrt
        except ImportError as error:
            raise RuntimeError("Windows msvcrt advisory locking is unavailable") from error
        try:
            mode = msvcrt.LK_NBLCK
            msvcrt.locking(descriptor, mode, 1)
        except (AttributeError, OSError) as error:
            raise RuntimeError(
                "external publication advisory guard is held or Windows msvcrt locking "
                "is unavailable"
            ) from error
        return publication_guard_backend_description()
    if os.name == "posix":
        try:
            import fcntl
        except ImportError as error:
            raise RuntimeError("POSIX fcntl advisory locking is unavailable") from error
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (AttributeError, OSError) as error:
            raise RuntimeError(
                "external publication advisory guard is held or POSIX flock is unavailable"
            ) from error
        return publication_guard_backend_description()
    raise RuntimeError(f"advisory publication locking is unavailable on platform {os.name!r}")


def acquire_publication_guard(
    npz_output: Path, summary_output: Path
) -> PublicationGuard:
    guard_path = publication_guard_path(npz_output, summary_output)
    guard_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        guard_path.parent.is_dir() and not guard_path.parent.is_symlink(),
        f"external publication guard parent is not a safe directory: {guard_path.parent}",
    )
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(guard_path, flags, 0o600)
    try:
        descriptor_stat = os.fstat(descriptor)
        require(
            stat.S_ISREG(descriptor_stat.st_mode),
            f"external publication guard is not a regular file: {guard_path}",
        )
        identity = _identity_from_stat(descriptor_stat)
        require(
            not guard_path.is_symlink() and file_identity(guard_path) == identity,
            f"external publication guard path/descriptor identity differs: {guard_path}",
        )
        if descriptor_stat.st_size == 0:
            os.lseek(descriptor, 0, os.SEEK_SET)
            require(os.write(descriptor, b"\0") == 1, "guard initialization was incomplete")
            os.fsync(descriptor)
        backend = _lock_publication_guard(descriptor)
        require(
            file_identity(guard_path) == identity,
            f"external publication guard changed during acquisition: {guard_path}",
        )
        return PublicationGuard(guard_path, descriptor, identity, backend)
    except BaseException:
        os.close(descriptor)
        raise


def recheck_publication_guard(guard: PublicationGuard, stage: str) -> None:
    require(not guard.closed, f"{stage}: external publication guard is closed")
    require(
        _identity_from_stat(os.fstat(guard.descriptor)) == guard.identity
        and file_identity(guard.path) == guard.identity,
        f"{stage}: external publication guard identity changed",
    )


def release_publication_guard(guard: PublicationGuard) -> None:
    if guard.closed:
        return
    unlock_error: BaseException | None = None
    try:
        os.lseek(guard.descriptor, 0, os.SEEK_SET)
        if os.name == "nt":
            try:
                import msvcrt

                msvcrt.locking(guard.descriptor, msvcrt.LK_UNLCK, 1)
            except (ImportError, AttributeError, OSError) as error:
                unlock_error = error
        elif os.name == "posix":
            try:
                import fcntl

                fcntl.flock(guard.descriptor, fcntl.LOCK_UN)
            except (ImportError, AttributeError, OSError) as error:
                unlock_error = error
        else:
            unlock_error = RuntimeError(
                f"advisory publication unlock is unavailable on platform {os.name!r}"
            )
    finally:
        os.close(guard.descriptor)
        guard.closed = True
    if unlock_error is not None:
        raise RuntimeError(
            f"failed to release external publication advisory guard: {guard.path}"
        ) from unlock_error


def _identity_record(identity: tuple[int, int]) -> dict[str, int]:
    return {"device": identity[0], "inode": identity[1]}


def _identity_from_record(record: dict[str, Any]) -> tuple[int, int]:
    require(
        type(record) is dict
        and set(record) == {"device", "inode"}
        and type(record["device"]) is int
        and type(record["inode"]) is int,
        "lock stage identity schema differs",
    )
    identity = (record["device"], record["inode"])
    require(identity != (0, 0), "lock stage identity is unusable")
    return identity


def _expected_stage_pattern(destination: Path, role: str, run_binding: str) -> re.Pattern[str]:
    return re.compile(
        rf"^\.{re.escape(destination.name)}\.{re.escape(role)}\."
        rf"{re.escape(run_binding[:16])}\.[A-Za-z0-9_-]+\.stage$"
    )


def validate_publication_lock_metadata(
    metadata: Any, npz_output: Path, summary_output: Path
) -> dict[str, Any]:
    require(type(metadata) is dict, "lock metadata root is not an object")
    require(
        set(metadata)
        == {
            "schema_id",
            "pid",
            "hostname",
            "process_creation_identity",
            "run_binding",
            "run_binding_sha256",
            "stage_files",
        },
        "lock metadata key set differs",
    )
    require(metadata["schema_id"] == PUBLICATION_LOCK_SCHEMA_ID, "lock schema ID differs")
    require(type(metadata["pid"]) is int and metadata["pid"] > 0, "lock PID is invalid")
    require(
        type(metadata["hostname"]) is str
        and 0 < len(metadata["hostname"]) <= 255,
        "lock hostname is invalid",
    )
    creation = metadata["process_creation_identity"]
    expected_kind = "windows_filetime_100ns" if os.name == "nt" else "posix_proc_start_ticks"
    require(
        type(creation) is dict
        and set(creation) == {"kind", "value"}
        and creation["kind"] == expected_kind
        and type(creation["value"]) is int
        and creation["value"] > 0,
        "lock process creation identity is invalid",
    )
    binding = metadata["run_binding"]
    require(
        type(binding) is str and re.fullmatch(r"[0-9a-f]{64}", binding) is not None,
        "lock random binding is invalid",
    )
    binding_hash = hashlib.sha256(bytes.fromhex(binding)).hexdigest()
    require(
        metadata["run_binding_sha256"] == binding_hash,
        "lock random binding hash differs",
    )
    records = metadata["stage_files"]
    require(type(records) is list and len(records) <= 2, "lock stage list is invalid")
    destinations = {"npz": npz_output, "summary": summary_output}
    observed_roles: set[str] = set()
    for record in records:
        require(
            type(record) is dict and set(record) == {"role", "name", "identity"},
            "lock stage record schema differs",
        )
        role = record["role"]
        name = record["name"]
        require(type(role) is str and role in destinations, "lock stage role differs")
        require(role not in observed_roles, "lock stage role is duplicated")
        observed_roles.add(role)
        require(
            type(name) is str
            and Path(name).name == name
            and _expected_stage_pattern(destinations[role], role, binding).fullmatch(name)
            is not None,
            "lock stage basename is not a known safe stage name",
        )
        _identity_from_record(record["identity"])
    return metadata


def _read_existing_lock(
    lock_path: Path, npz_output: Path, summary_output: Path
) -> tuple[dict[str, Any], tuple[int, int], str]:
    require(lock_path.is_file() and not lock_path.is_symlink(), "lock is not a regular file")
    before = lock_path.stat()
    require(before.st_size <= 65536, "lock metadata exceeds 65536 bytes")
    identity = _identity_from_stat(before)
    data = lock_path.read_bytes()
    after = lock_path.stat()
    require(
        _identity_from_stat(after) == identity and after.st_size == len(data),
        "lock changed while metadata was read",
    )
    try:
        metadata = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_strict_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError(f"lock metadata is malformed: {error}") from error
    validate_publication_lock_metadata(metadata, npz_output, summary_output)
    return metadata, identity, hashlib.sha256(data).hexdigest()


def _recover_stale_publication_lock(
    lock_path: Path,
    npz_output: Path,
    summary_output: Path,
    guard: PublicationGuard,
) -> dict[str, Any]:
    recheck_publication_guard(guard, "before stale metadata inspection")
    try:
        metadata, lock_identity, lock_hash = _read_existing_lock(
            lock_path, npz_output, summary_output
        )
        owner_state = lock_owner_state(metadata)
    except (OSError, RuntimeError, ValueError) as error:
        raise RuntimeError(
            f"publication lock exists but is malformed or unverifiable; no file was deleted. "
            f"Inspect {lock_path} and its owner before manual recovery: {error}"
        ) from error
    if owner_state == "owner_live":
        raise RuntimeError(
            f"publication lock is held by live PID {metadata['pid']} on "
            f"{metadata['hostname']}: {lock_path}"
        )
    recheck_publication_guard(guard, "after stale owner verification")

    artifact_root = lock_path.parent.resolve()
    destinations = {"npz": npz_output, "summary": summary_output}
    removable: list[tuple[Path, str]] = []
    missing: list[str] = []
    for record in metadata["stage_files"]:
        role = record["role"]
        stage_path = artifact_root / record["name"]
        require(stage_path.parent.resolve() == artifact_root, "stale stage escaped artifact root")
        require(
            _expected_stage_pattern(destinations[role], role, metadata["run_binding"]).fullmatch(
                stage_path.name
            )
            is not None,
            "stale stage name is not safe",
        )
        if not stage_path.exists():
            missing.append(stage_path.name)
            continue
        require(
            stage_path.is_file()
            and not stage_path.is_symlink()
            and file_identity(stage_path) == _identity_from_record(record["identity"]),
            f"listed stale stage identity is unverifiable; no recovery performed: {stage_path}",
        )
        removable.append((stage_path, role))
    require(
        file_identity(lock_path) == lock_identity and raw_sha256(lock_path) == lock_hash,
        "lock changed before stale recovery",
    )
    recheck_publication_guard(guard, "immediately before stale stage recovery")
    removed: list[str] = []
    for stage_path, _role in removable:
        durable_unlink(stage_path)
        removed.append(stage_path.name)
    require(
        file_identity(lock_path) == lock_identity and raw_sha256(lock_path) == lock_hash,
        "lock changed during stale recovery",
    )
    recheck_publication_guard(guard, "immediately before stale metadata removal")
    durable_unlink(lock_path)
    return {
        "performed": True,
        "reason": owner_state,
        "prior_pid": metadata["pid"],
        "prior_hostname": metadata["hostname"],
        "prior_process_creation_identity": metadata["process_creation_identity"],
        "removed_stage_files": removed,
        "already_missing_stage_files": missing,
    }


class PublicationLock:
    def __init__(
        self,
        path: Path,
        descriptor: int,
        identity: tuple[int, int],
        metadata: dict[str, Any],
        stale_recovery: dict[str, Any],
        npz_output: Path,
        summary_output: Path,
        guard: PublicationGuard,
    ) -> None:
        self.path = path
        self.descriptor = descriptor
        self.identity = identity
        self.metadata = metadata
        self.stale_recovery = stale_recovery
        self.npz_output = npz_output
        self.summary_output = summary_output
        self.guard = guard
        self.raw_hash = ""
        self.run_binding = metadata["run_binding"]
        self.run_binding_sha256 = metadata["run_binding_sha256"]
        self.completion_marker: PublishedDestination | None = None
        self.closed = False


def _write_publication_lock_metadata(lock: PublicationLock) -> None:
    validate_publication_lock_metadata(lock.metadata, lock.npz_output, lock.summary_output)
    payload = (
        json.dumps(lock.metadata, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode("utf-8")
    os.lseek(lock.descriptor, 0, os.SEEK_SET)
    os.ftruncate(lock.descriptor, 0)
    view = memoryview(payload)
    while view:
        written = os.write(lock.descriptor, view)
        require(written > 0, "publication lock metadata write made no progress")
        view = view[written:]
    os.fsync(lock.descriptor)
    require(
        _identity_from_stat(os.fstat(lock.descriptor)) == lock.identity,
        "publication lock descriptor identity changed",
    )
    lock.raw_hash = descriptor_raw_sha256(lock.descriptor)
    require(
        file_identity(lock.path) == lock.identity and raw_sha256(lock.path) == lock.raw_hash,
        "publication lock path/descriptor differs after metadata write",
    )


def acquire_publication_lock(
    lock_path: Path, npz_output: Path, summary_output: Path
) -> PublicationLock:
    require(
        lock_path.parent.resolve() == npz_output.parent.resolve() == summary_output.parent.resolve(),
        "publication lock and outputs must share one directory",
    )
    guard = acquire_publication_guard(npz_output, summary_output)
    descriptor: int | None = None
    identity: tuple[int, int] | None = None
    lock: PublicationLock | None = None
    try:
        recheck_publication_guard(guard, "before metadata lock inspection")
        stale_recovery: dict[str, Any] = {
            "performed": False,
            "reason": None,
            "prior_pid": None,
            "prior_hostname": None,
            "prior_process_creation_identity": None,
            "removed_stage_files": [],
            "already_missing_stage_files": [],
        }
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            descriptor = os.open(lock_path, flags, 0o600)
        except FileExistsError:
            stale_recovery = _recover_stale_publication_lock(
                lock_path, npz_output, summary_output, guard
            )
            recheck_publication_guard(guard, "after stale metadata recovery")
            try:
                descriptor = os.open(lock_path, flags, 0o600)
            except FileExistsError as error:
                raise RuntimeError(
                    "publication metadata lock appeared while the exclusive advisory guard "
                    f"was held: {lock_path}"
                ) from error
        identity = _identity_from_stat(os.fstat(descriptor))
        binding = secrets.token_hex(32)
        metadata = {
            "schema_id": PUBLICATION_LOCK_SCHEMA_ID,
            "pid": os.getpid(),
            "hostname": socket.gethostname(),
            "process_creation_identity": process_creation_identity(os.getpid()),
            "run_binding": binding,
            "run_binding_sha256": hashlib.sha256(bytes.fromhex(binding)).hexdigest(),
            "stage_files": [],
        }
        lock = PublicationLock(
            lock_path,
            descriptor,
            identity,
            metadata,
            stale_recovery,
            npz_output,
            summary_output,
            guard,
        )
        _write_publication_lock_metadata(lock)
        return lock
    except BaseException:
        cleanup_error: BaseException | None = None
        if descriptor is not None:
            try:
                os.close(descriptor)
                if lock is not None:
                    lock.closed = True
            except OSError as error:
                cleanup_error = error
        if identity is not None and file_identity(lock_path) == identity:
            try:
                durable_unlink(lock_path)
            except OSError as error:
                if cleanup_error is None:
                    cleanup_error = error
        try:
            release_publication_guard(guard)
        except BaseException as error:
            if cleanup_error is None:
                cleanup_error = error
        if cleanup_error is not None:
            raise RuntimeError(
                "publication lock acquisition failed and guarded cleanup was incomplete"
            ) from cleanup_error
        raise


def register_stage_file(
    lock: PublicationLock, stage: StageFile, role: str, destination: Path
) -> None:
    require(role in {"npz", "summary"}, "stage role is not recognized")
    expected_destination = lock.npz_output if role == "npz" else lock.summary_output
    require_exact_path(destination, expected_destination, f"{role} stage destination")
    require(stage.path.parent.resolve() == lock.path.parent.resolve(), "stage is not lock-local")
    require(
        _expected_stage_pattern(destination, role, lock.run_binding).fullmatch(stage.path.name)
        is not None,
        "stage name does not bind the publication run",
    )
    require(
        all(record["role"] != role for record in lock.metadata["stage_files"]),
        f"stage role is already registered: {role}",
    )
    require(stage.identity is not None, "stage identity was not captured")
    lock.metadata["stage_files"].append(
        {
            "role": role,
            "name": stage.path.name,
            "identity": _identity_record(stage.identity),
        }
    )
    _write_publication_lock_metadata(lock)


def recheck_publication_lock(lock: PublicationLock, stage: str) -> None:
    recheck_publication_guard(lock.guard, stage)
    require(not lock.closed, f"{stage}: publication lock descriptor is closed")
    require(
        _identity_from_stat(os.fstat(lock.descriptor)) == lock.identity,
        f"{stage}: publication lock descriptor identity changed",
    )
    require(
        descriptor_raw_sha256(lock.descriptor) == lock.raw_hash,
        f"{stage}: publication lock descriptor hash changed",
    )
    require(
        file_identity(lock.path) == lock.identity and raw_sha256(lock.path) == lock.raw_hash,
        f"{stage}: publication lock pathname changed",
    )
    validate_publication_lock_metadata(lock.metadata, lock.npz_output, lock.summary_output)


def release_publication_lock(lock: PublicationLock) -> None:
    metadata_error: BaseException | None = None
    guard_error: BaseException | None = None
    try:
        if not lock.closed:
            recheck_publication_lock(lock, "lock cleanup")
            if lock.completion_marker is not None:
                require_owned_published_destination(
                    lock.completion_marker,
                    "lock-cleanup completion-marker verification",
                )
            os.close(lock.descriptor)
            lock.closed = True
            require(
                file_identity(lock.path) == lock.identity
                and raw_sha256(lock.path) == lock.raw_hash,
                f"publication lock ownership was lost before cleanup: {lock.path}",
            )
            durable_unlink(lock.path)
    except BaseException as error:
        metadata_error = error
        if not lock.closed:
            try:
                os.close(lock.descriptor)
                lock.closed = True
            except OSError:
                pass
    finally:
        try:
            release_publication_guard(lock.guard)
        except BaseException as error:
            guard_error = error
    if metadata_error is not None and guard_error is not None:
        raise RuntimeError(
            "publication metadata-lock cleanup and external advisory-guard release both failed"
        ) from guard_error
    if metadata_error is not None:
        raise metadata_error
    if guard_error is not None:
        raise guard_error


@contextmanager
def publication_lock(
    lock_path: Path, npz_output: Path, summary_output: Path
) -> Iterator[PublicationLock]:
    lock = acquire_publication_lock(lock_path, npz_output, summary_output)
    try:
        try:
            yield lock
        except BaseException:
            rollback_completion_marker(lock, "postpublication body-error rollback")
            raise
    finally:
        try:
            release_publication_lock(lock)
        except BaseException:
            rollback_completion_marker(lock, "lock-cleanup completion-marker rollback")
            raise


def validate_extraction_summary(
    summary: dict[str, Any], config: dict[str, Any]
) -> None:
    contract = config["extraction_summary_contract"]
    require(
        list(summary) == contract["required_top_level_fields"],
        "extraction summary top-level field order differs",
    )
    require(summary["schema_version"] == contract["schema_version"], "summary schema differs")
    require(summary["status"] == contract["status"], "summary status differs")
    require(summary["status_scope"] == contract["status_scope"], "summary status scope differs")
    require(
        set(summary["validated_implementations"])
        == {*EXPECTED_IMPLEMENTATION_FILES, "single_case_anchor_extractor"}
        and all(
            record.get("present") is True
            for record in summary["validated_implementations"].values()
        ),
        "summary does not bind every required production implementation",
    )
    runtime_files = summary["runtime_binding"]["viewer_files"]
    require(set(runtime_files) == set(EXPECTED_VIEWER_RUNTIME_FILES), "runtime file set differs")
    for name, expected in EXPECTED_VIEWER_RUNTIME_FILES.items():
        require(
            normalized_path(runtime_files[name]["path"]) == normalized_path(expected["path"])
            and runtime_files[name]["sha256"] == expected["sha256"]
            and runtime_files[name]["hash_convention"] == "raw bytes",
            f"summary Viewer runtime binding differs: {name}",
        )
    runtime_binding = summary["runtime_binding"]
    require(
        runtime_binding["process_tree_containment"]
        == process_tree_containment_description()
        and runtime_binding["launcher_python_flags"]
        == list(VIEWER_LAUNCHER_FLAGS)
        and runtime_binding["log_capture"]
        == "pre-read shared hard-budget reservations with joined bounded-tail pipe readers"
        and runtime_binding["combined_log_byte_limit"]
        == config["extractor_contract"]["single_case_combined_log_byte_limit"]
        and runtime_binding["log_tail_bytes"]
        == config["extractor_contract"]["single_case_log_tail_bytes"],
        "runtime containment/log binding differs",
    )
    publication = summary["publication"]
    recovery = publication["stale_lock_recovery"]
    outputs = config["outputs"]
    artifact_root = repository_path(outputs["artifact_directory"], "artifact directory")
    expected_guard_path = publication_guard_path(
        artifact_root / outputs["extractor_npz"],
        artifact_root / outputs["extractor_summary"],
    )
    guard = publication["advisory_guard"]
    require(
        publication["lock_filename"]
        == config["extractor_contract"]["publication_lock_filename"]
        and publication["lock_schema_id"] == PUBLICATION_LOCK_SCHEMA_ID
        and re.fullmatch(r"[0-9a-f]{64}", publication["run_binding_sha256"]) is not None
        and guard
        == {
            "path": str(expected_guard_path),
            "backend": publication_guard_backend_description(),
            "outside_artifact_root": True,
            "acquired_before_metadata_lock": True,
            "held_through_metadata_lock_cleanup": True,
            "package_artifact": False,
        }
        and publication["stage_identity_and_hash_rechecked"] is True
        and publication["published_destination_identity_and_hash_captured"] is True
        and publication["completion_marker_rechecked_before_metadata_lock_removal"]
        is True
        and publication["rollback_requires_identity_and_hash_match"] is True
        and publication["foreign_replacement_preserved_and_reported"] is True
        and publication["durable_publication_primitive"]
        == publication_primitive(publication["overwrite_requested"])
        and publication["lock_cleanup_required_before_success_output"] is True
        and publication["summary_marker_removed_on_lock_cleanup_failure"] is True
        and publication["summary_published_last"] is True,
        "summary publication binding differs",
    )
    require(
        type(recovery) is dict
        and set(recovery)
        == {
            "performed",
            "reason",
            "prior_pid",
            "prior_hostname",
            "prior_process_creation_identity",
            "removed_stage_files",
            "already_missing_stage_files",
        }
        and type(recovery["performed"]) is bool
        and type(recovery["removed_stage_files"]) is list
        and type(recovery["already_missing_stage_files"]) is list,
        "stale lock recovery summary schema differs",
    )
    if recovery["performed"]:
        require(
            recovery["reason"] in {"owner_dead", "pid_reused"}
            and type(recovery["prior_pid"]) is int
            and type(recovery["prior_hostname"]) is str
            and type(recovery["prior_process_creation_identity"]) is dict,
            "performed stale lock recovery summary differs",
        )
    else:
        require(
            recovery["reason"] is None
            and recovery["prior_pid"] is None
            and recovery["prior_hostname"] is None
            and recovery["prior_process_creation_identity"] is None
            and recovery["removed_stage_files"] == []
            and recovery["already_missing_stage_files"] == [],
            "non-recovery lock summary differs",
        )
    require(
        summary["npz"]["sha256"] == summary["output_sha256"]["npz"],
        "summary NPZ hash bindings differ",
    )
    transient = contract["transient_single_case_summary"]
    require(len(summary["case_summaries"]) == 4, "transient case summary count differs")
    for case_index, record in enumerate(summary["case_summaries"]):
        require(list(record) == transient["required_fields"], "transient summary field order differs")
        require(record["schema_id"] == transient["schema_id"], "transient schema ID differs")
        require(record["status"] == transient["status"], "transient status differs")
        require(record["status_scope"] == transient["status_scope"], "transient status scope differs")
        require(record["case_index"] == case_index, "transient case index differs")
        require(record["temporary_outputs"]["retained"] is False, "transient output retained flag differs")
        require(record["temporary_outputs"]["paths_recorded"] is False, "transient path flag differs")
    require(
        summary["temporary_single_case_outputs"]["retained"] is False
        and summary["temporary_single_case_outputs"]["paths_recorded"] is False,
        "temporary output summary differs",
    )


def write_staged_json(stage: StageFile, payload: dict[str, Any]) -> None:
    require(not stage.closed, f"exclusive JSON stage descriptor is closed: {stage.path}")
    serialized = (json.dumps(payload, indent=2, sort_keys=False, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    with os.fdopen(os.dup(stage.descriptor), "w+b") as stream:
        stream.seek(0)
        stream.truncate(0)
        stream.write(serialized)
        stream.flush()
        os.fsync(stream.fileno())
    seal_stage(stage)
    with os.fdopen(os.dup(stage.descriptor), "rb") as stream:
        stream.seek(0)
        observed = json.loads(
            stream.read().decode("utf-8"),
            object_pairs_hook=_strict_object,
            parse_constant=_reject_json_constant,
        )
    require(observed == payload, "staged extraction summary round-trip differs")
    recheck_stage(stage, "after staged summary validation")


def expected_published_destination(
    stage: StageFile, destination: Path, label: str
) -> PublishedDestination:
    require(
        stage.identity is not None
        and stage.raw_hash is not None
        and stage.file_size is not None,
        f"{label}: stage publication identity is incomplete",
    )
    return PublishedDestination(
        destination, stage.identity, stage.raw_hash, stage.file_size
    )


def verify_published_stage(
    stage: StageFile, destination: Path, label: str
) -> PublishedDestination:
    require(stage.closed, f"{label}: stage descriptor is still open")
    require(
        destination.is_file() and not destination.is_symlink(),
        f"{label}: published destination is missing or not a regular file",
    )
    before = destination.stat()
    identity = _identity_from_stat(before)
    digest = raw_sha256(destination)
    after = destination.stat()
    require(
        _identity_from_stat(after) == identity and after.st_size == before.st_size,
        f"{label}: published destination changed while identity/hash were captured",
    )
    expected = expected_published_destination(stage, destination, label)
    require(identity == expected.identity, f"{label}: published identity differs from stage")
    require(before.st_size == expected.file_size, f"{label}: published size differs")
    require(digest == expected.raw_hash, f"{label}: published hash differs")
    return PublishedDestination(destination, identity, digest, before.st_size)


def verify_closed_stage_path(stage: StageFile, label: str) -> None:
    require(stage.closed, f"{label}: stage descriptor is still open")
    require(stage.path.is_file(), f"{label}: stage pathname is missing")
    require(
        file_identity(stage.path) == stage.identity
        and stage.path.stat().st_size == stage.file_size
        and raw_sha256(stage.path) == stage.raw_hash,
        f"{label}: stage pathname changed immediately before publication",
    )


def _windows_move_file(source: Path, destination: Path, overwrite: bool) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    move_file = kernel32.MoveFileExW
    move_file.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    move_file.restype = ctypes.c_int
    flags = 0x00000008 | (0x00000001 if overwrite else 0)
    if not move_file(str(source), str(destination), flags):
        error_code = ctypes.get_last_error()
        if not overwrite and error_code in {80, 183}:
            raise RuntimeError(
                f"destination appeared during no-clobber write-through move: {destination}"
            )
        raise ctypes.WinError(error_code)


def publication_primitive(overwrite: bool) -> str:
    if os.name == "nt":
        replacement = " with MOVEFILE_REPLACE_EXISTING" if overwrite else " without replacement"
        return f"MoveFileExW MOVEFILE_WRITE_THROUGH{replacement}"
    return "POSIX os.replace plus parent fsync" if overwrite else "POSIX hard-link plus parent fsync"


def publish_stage_file(
    stage: StageFile, destination: Path, overwrite: bool, label: str
) -> PublishedDestination:
    verify_closed_stage_path(stage, label)
    expected = expected_published_destination(stage, destination, label)
    published = False
    try:
        if os.name == "nt":
            _windows_move_file(stage.path, destination, overwrite)
        elif overwrite:
            os.replace(stage.path, destination)
            fsync_parent_directory(destination)
        else:
            try:
                os.link(stage.path, destination)
            except FileExistsError as error:
                raise RuntimeError(
                    f"{label}: destination appeared during no-clobber publication: {destination}"
                ) from error
            fsync_parent_directory(destination)
        published = True
        observed = verify_published_stage(stage, destination, label)
    except BaseException:
        if published:
            remove_owned_published_destination(expected, f"{label} rollback")
        raise
    if stage.path.exists():
        require(
            file_identity(stage.path) == stage.identity,
            f"{label}: stage pathname changed after no-clobber link",
        )
        durable_unlink(stage.path)
    return observed


def observe_published_destination(
    path: Path,
) -> tuple[str, tuple[int, int] | None, str | None, int | None]:
    if not path.exists() and not path.is_symlink():
        return "absent", None, None, None
    observed_identity: tuple[int, int] | None = None
    observed_hash: str | None = None
    observed_size: int | None = None
    observed_kind = "unverifiable"
    try:
        if path.is_symlink() or not path.is_file():
            observed_kind = "non_regular_or_symlink"
        else:
            before = path.stat()
            observed_identity = _identity_from_stat(before)
            observed_size = before.st_size
            observed_hash = raw_sha256(path)
            after = path.stat()
            if (
                _identity_from_stat(after) == observed_identity
                and after.st_size == observed_size
            ):
                observed_kind = "regular_file"
            else:
                observed_kind = "changed_during_verification"
    except OSError as error:
        observed_kind = f"unverifiable_{type(error).__name__}"
    return observed_kind, observed_identity, observed_hash, observed_size


def require_owned_published_destination(
    expected: PublishedDestination, label: str
) -> None:
    observed_kind, observed_identity, observed_hash, observed_size = (
        observe_published_destination(expected.path)
    )
    if not (
        observed_kind == "regular_file"
        and observed_identity == expected.identity
        and observed_size == expected.file_size
        and observed_hash == expected.raw_hash
    ):
        marker_state = (
            "owned_completion_marker_missing"
            if observed_kind == "absent"
            else "foreign_replacement_preserved"
        )
        raise RuntimeError(
            f"{label}: marker_state={marker_state}; path={expected.path}; "
            f"expected_identity={expected.identity}; observed_identity={observed_identity}; "
            f"expected_sha256={expected.raw_hash}; observed_sha256={observed_hash}; "
            f"observed_kind={observed_kind}"
        )


def remove_owned_published_destination(
    expected: PublishedDestination, label: str
) -> str:
    if not expected.path.exists() and not expected.path.is_symlink():
        return "already_absent"
    require_owned_published_destination(expected, label)
    durable_unlink(expected.path)
    return "removed_owned_identity_and_hash_match"


def rollback_completion_marker(lock: PublicationLock, label: str) -> str:
    marker = lock.completion_marker
    if marker is None:
        return "not_published"
    lock.completion_marker = None
    return remove_owned_published_destination(marker, label)


def publish_outputs(
    npz_stage: StageFile,
    summary_stage: StageFile,
    npz_output: Path,
    summary_output: Path,
    overwrite: bool,
    arrays: dict[str, np.ndarray],
    summary: dict[str, Any],
    lock: PublicationLock,
) -> None:
    recheck_publication_lock(lock, "immediately before stage publication")
    recheck_stage(npz_stage, "immediately before NPZ publication")
    recheck_stage(summary_stage, "immediately before summary publication")
    close_stage_for_publication(npz_stage, "NPZ stage")
    close_stage_for_publication(summary_stage, "summary stage")
    recheck_publication_lock(lock, "after closing stage descriptors")
    require_output_policy([npz_output, summary_output], overwrite, "publication")
    if overwrite and summary_output.exists():
        durable_unlink(summary_output)
    try:
        npz_publication = publish_stage_file(
            npz_stage, npz_output, overwrite, "NPZ publication"
        )
        require(
            npz_publication.raw_hash == summary["output_sha256"]["npz"],
            "captured NPZ publication hash differs from summary binding",
        )
        with npz_output.open("rb") as stream:
            validate_npz_stream(stream, arrays, "published")
        require(
            raw_sha256(npz_output) == summary["output_sha256"]["npz"],
            "published NPZ differs from summary binding",
        )
        recheck_publication_lock(lock, "after NPZ publication")

        lock.completion_marker = expected_published_destination(
            summary_stage, summary_output, "summary publication"
        )
        lock.completion_marker = publish_stage_file(
            summary_stage, summary_output, overwrite, "summary publication"
        )
        require(
            load_json(summary_output) == summary,
            "published summary differs from the validated completion marker",
        )
        require(
            summary["publication"]["run_binding_sha256"] == lock.run_binding_sha256,
            "published pair run binding differs from held lock",
        )
        recheck_publication_lock(lock, "final publication verification")
    except BaseException:
        rollback_completion_marker(lock, "completion marker rollback")
        raise


def execute_locked_extraction(
    args: argparse.Namespace,
    config: dict[str, Any],
    config_path: Path,
    dependency_paths: dict[str, Path],
    npz_output: Path,
    summary_output: Path,
    xmp_paths: list[Path],
    source_paths: list[str],
    extractor_path: Path,
    viewer_python: Path,
    viewer_directory: Path,
    runtime_binding: dict[str, Any],
    implementations: dict[str, Path],
    implementation_path: Path,
    protected_paths: dict[str, Path],
    lock: PublicationLock,
) -> dict[str, Any]:
    recheck_publication_lock(lock, "preflight")
    require_output_policy([npz_output, summary_output], args.overwrite, "preflight")
    snapshot_targets = {
        label: path
        for label, path in protected_paths.items()
        if label != "configured_final_npz"
    }
    raw_hash_labels = {
        "viewer_python",
        *{
            f"viewer_runtime:{name}"
            for name in config["extractor_contract"]["viewer_runtime_files"]
        },
    }
    snapshots = snapshot_paths(snapshot_targets, raw_hash_labels)
    config_hash = snapshots["config"]["sha256"]
    implementation_hash = snapshots["implementation:matrix_extractor"]["sha256"]
    extractor_hash = snapshots["dependency:anchor_extractor"]["sha256"]
    require(config_hash == EXPECTED_CONFIG_SHA256, "config changed before snapshot")
    require(
        snapshots["viewer_python"]["sha256"]
        == config["extractor_contract"]["viewer_python_sha256"],
        "Viewer Python changed before snapshot",
    )
    for name, expected in EXPECTED_VIEWER_RUNTIME_FILES.items():
        record = snapshots[f"viewer_runtime:{name}"]
        require(record["sha256"] == expected["sha256"], f"Viewer runtime changed: {name}")
        runtime_binding["viewer_files"][name] = {
            "path": str(record["path"]),
            "file_size": record["file_size"],
            "sha256": record["sha256"],
            "hash_convention": "raw bytes",
        }
    recheck_frozen_dependencies(config, dependency_paths, "snapshot")

    xmp_snapshot_records = [
        snapshots[
            f"xmp:{CASE_IDS[index // len(DETECTOR_STATE_IDS)]}:{DETECTOR_STATE_IDS[index % len(DETECTOR_STATE_IDS)]}"
        ]
        for index in range(len(xmp_paths))
    ]
    input_hashes = [record["sha256"] for record in xmp_snapshot_records]
    input_records: list[dict[str, Any]] = []
    input_hashes_by_case: dict[str, dict[str, str]] = {}
    for solve_index, (path, digest) in enumerate(zip(xmp_paths, input_hashes, strict=True)):
        case_index, state_index = divmod(solve_index, len(DETECTOR_STATE_IDS))
        case_id = CASE_IDS[case_index]
        state_id = DETECTOR_STATE_IDS[state_index]
        input_records.append(
            {
                "solve_ordinal": solve_index + 1,
                "case_index": case_index,
                "polarization_case_id": case_id,
                "source_polarizer_angles_deg": list(SOURCE_POLARIZER_ANGLES_DEG[case_index]),
                "detector_state_index": state_index,
                "detector_state_id": state_id,
                "path": source_paths[solve_index],
                "file_size": xmp_snapshot_records[solve_index]["file_size"],
                "sha256": digest,
            }
        )
        input_hashes_by_case.setdefault(case_id, {})[state_id] = digest

    case_arrays: list[dict[str, np.ndarray]] = []
    case_summaries: list[dict[str, Any]] = []
    for case_index, case_id in enumerate(CASE_IDS):
        start = case_index * len(DETECTOR_STATE_IDS)
        stop = start + len(DETECTOR_STATE_IDS)
        arrays, single_summary = run_single_case_extractor(
            case_index,
            xmp_paths[start:stop],
            input_hashes[start:stop],
            extractor_path,
            viewer_python,
            viewer_directory,
            config,
        )
        case_arrays.append(arrays)
        case_summaries.append(single_summary)

    arrays = combine_cases(case_arrays, source_paths)
    integration_validation = validate_matrix_arrays(arrays, source_paths)
    npz_schema = {
        name: {
            "dtype": str(array.dtype),
            "shape": list(array.shape),
            "axes": MATRIX_AXES[name],
        }
        for name, array in arrays.items()
    }
    validated_implementations: dict[str, Any] = {}
    for name, path in implementations.items():
        record = snapshots[f"implementation:{name}"]
        require(record["exists"], f"implementation disappeared after preflight: {name}")
        validated_implementations[name] = {
            "path": repository_relative(path, f"implementation {name}"),
            "present": True,
            "file_size": record["file_size"],
            "sha256": record["sha256"],
        }
    validated_implementations["single_case_anchor_extractor"] = {
        "path": repository_relative(extractor_path, "single-case extractor"),
        "present": True,
        "file_size": snapshots["dependency:anchor_extractor"]["file_size"],
        "sha256": extractor_hash,
        "invocation_count": 4,
        "xmp_count_per_invocation": 5,
    }

    npz_stage: StageFile | None = None
    summary_stage: StageFile | None = None
    try:
        npz_stage = reserve_stage_file(npz_output, "npz", lock)
        summary_stage = reserve_stage_file(summary_output, "summary", lock)
        write_deterministic_npz(npz_stage, arrays)
        require(npz_stage.raw_hash is not None, "sealed NPZ stage omitted hash")
        npz_hash = npz_stage.raw_hash
        summary_contract = config["extraction_summary_contract"]
        summary: dict[str, Any] = {
            "schema_version": summary_contract["schema_version"],
            "status": summary_contract["status"],
            "status_scope": summary_contract["status_scope"],
            "manifest_id": MANIFEST_ID,
            "quantity": "camera sensor-plane irradiance by polarization case, detector state and source feature",
            "units": "W/m^2",
            "array_layout": "maps_w_m2[polarization_case, detector_state, source_feature, pixel_y, pixel_x]",
            "native_xmp_to_camera_raster_transform": "horizontal_flip",
            "hash_convention": HASH_CONVENTION,
            "deterministic_npz_scope": config["extractor_contract"]["deterministic_npz_scope"],
            "frozen_order": {
                "flattening": "case-major/state-major",
                "polarization_case_ids": list(CASE_IDS),
                "source_polarizer_angles_deg": [
                    list(value) for value in SOURCE_POLARIZER_ANGLES_DEG
                ],
                "detector_state_ids": list(DETECTOR_STATE_IDS),
                "source_feature_names": list(SOURCE_FEATURE_NAMES),
            },
            "config": {
                "path": repository_relative(config_path, "config"),
                "file_size": snapshots["config"]["file_size"],
                "sha256": config_hash,
                "structure_sha256": EXPECTED_CONFIG_STRUCTURE_SHA256,
                "structure_record_count": EXPECTED_CONFIG_STRUCTURE_RECORD_COUNT,
                "manifest_id": config["manifest_id"],
                "validated_frozen_dependency_sha256": config["frozen_sha256"],
            },
            "implementation": {
                "path": repository_relative(implementation_path, "matrix extractor"),
                "file_size": snapshots["implementation:matrix_extractor"]["file_size"],
                "sha256": implementation_hash,
            },
            "validated_implementations": validated_implementations,
            "runtime_binding": {
                **runtime_binding,
                "subprocess_timeout_seconds": config["extractor_contract"][
                    "single_case_subprocess_timeout_seconds"
                ],
                "launcher_gate_timeout_seconds": config["extractor_contract"][
                    "single_case_launcher_gate_timeout_seconds"
                ],
                "launcher_python_flags": config["extractor_contract"][
                    "single_case_launcher_python_flags"
                ],
                "combined_log_byte_limit": config["extractor_contract"][
                    "single_case_combined_log_byte_limit"
                ],
                "log_tail_bytes": config["extractor_contract"]["single_case_log_tail_bytes"],
                "log_capture": "pre-read shared hard-budget reservations with joined bounded-tail pipe readers",
                "taskkill_path": config["extractor_contract"]["taskkill_path"],
                "process_tree_containment": process_tree_containment_description(),
                "subprocess_cwd": repository_relative(REPO_ROOT, "repository root") or ".",
                "environment_passthrough_names": config["extractor_contract"][
                    "subprocess_environment_passthrough"
                ],
                "environment_overrides": config["extractor_contract"][
                    "subprocess_environment_overrides"
                ],
            },
            "inputs": input_records,
            "input_sha256_by_case_and_detector_state": input_hashes_by_case,
            "case_summaries": case_summaries,
            "integration_validation": integration_validation,
            "temporary_single_case_outputs": {
                "retained": False,
                "paths_recorded": False,
                "package_artifacts": False,
                "temporary_directory_count": 4,
            },
            "software": {
                "python": platform.python_version(),
                "python_executable": str(viewer_python),
                "python_implementation": platform.python_implementation(),
                "architecture_bits": 64 if sys.maxsize > 2**32 else 32,
                "numpy": np.__version__,
                "zlib_compile_version": zlib.ZLIB_VERSION,
                "zlib_runtime_version": zlib.ZLIB_RUNTIME_VERSION,
                "viewer_directory": str(viewer_directory),
            },
            "npz": {
                "path": repository_relative(npz_output, "matrix NPZ output"),
                "file_size": npz_stage.file_size,
                "sha256": npz_hash,
                "field_names": list(MATRIX_FIELDS),
                "allow_pickle_required": False,
                "object_arrays_present": False,
                "source_path_representation": "repository-relative POSIX",
                "compression": "ZIP_DEFLATED level 9 with fixed 1980-01-01 entry timestamps",
                "schema": npz_schema,
            },
            "publication": {
                "overwrite_requested": args.overwrite,
                "lock_filename": lock.path.name,
                "lock_schema_id": PUBLICATION_LOCK_SCHEMA_ID,
                "run_binding_sha256": lock.run_binding_sha256,
                "stale_lock_recovery": lock.stale_recovery,
                "advisory_guard": {
                    "path": str(lock.guard.path),
                    "backend": lock.guard.backend,
                    "outside_artifact_root": True,
                    "acquired_before_metadata_lock": True,
                    "held_through_metadata_lock_cleanup": True,
                    "package_artifact": False,
                },
                "staging": "lock-registered descriptor-backed random exclusive same-directory files",
                "stage_identity_and_hash_rechecked": True,
                "published_destination_identity_and_hash_captured": True,
                "completion_marker_rechecked_before_metadata_lock_removal": True,
                "rollback_requires_identity_and_hash_match": True,
                "foreign_replacement_preserved_and_reported": True,
                "durable_publication_primitive": publication_primitive(args.overwrite),
                "lock_cleanup_required_before_success_output": True,
                "summary_marker_removed_on_lock_cleanup_failure": True,
                "publication_order": [
                    config["outputs"]["extractor_npz"],
                    config["outputs"]["extractor_summary"],
                ],
                "completion_marker": config["outputs"]["publication_completion_marker"],
                "summary_published_last": True,
            },
            "output_sha256": {"npz": npz_hash},
        }
        validate_extraction_summary(summary, config)
        write_staged_json(summary_stage, summary)
        recheck_publication_lock(lock, "immediately before frozen-input recheck")
        recheck_snapshots(snapshots, "immediately before publication")
        recheck_frozen_dependencies(
            config, dependency_paths, "immediately before publication"
        )
        protect_output_paths([npz_output, summary_output], protected_paths)
        publish_outputs(
            npz_stage,
            summary_stage,
            npz_output,
            summary_output,
            args.overwrite,
            arrays,
            summary,
            lock,
        )
    finally:
        cleanup_stage(npz_stage)
        cleanup_stage(summary_stage)

    return {
        "status": EXTRACTION_STATUS,
        "shape": list(arrays["maps_w_m2"].shape),
        "npz": repository_relative(npz_output, "matrix NPZ output"),
        "summary": repository_relative(summary_output, "matrix summary output"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "xmp",
        type=Path,
        nargs=20,
        metavar="XMP",
        help="20 Irradiance XMPs in frozen case-major/state-major order",
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--single-case-extractor", type=Path, required=True)
    parser.add_argument("--npz-output", type=Path, required=True)
    parser.add_argument("--summary-output", type=Path, required=True)
    parser.add_argument("--viewer-directory", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    config_path = args.config.resolve()
    require(config_path.is_file(), f"config does not exist: {config_path}")
    config = load_json(config_path)
    dependency_paths = validate_config(config, config_path)
    implementation_path = Path(__file__).resolve()
    implementations = require_production_implementations(config, implementation_path)

    canonical_extractor = dependency_paths["anchor_extractor"].resolve()
    require_exact_path(
        args.single_case_extractor,
        canonical_extractor,
        "--single-case-extractor",
    )
    extractor_path = canonical_extractor
    require(
        sha256(extractor_path) == config["frozen_sha256"]["anchor_extractor"],
        "single-case extractor hash differs",
    )

    viewer_directory = args.viewer_directory.resolve()
    require(viewer_directory.is_dir(), f"Viewer directory does not exist: {viewer_directory}")
    artifact_root, npz_output, summary_output = configured_output_paths(
        config, args.npz_output, args.summary_output
    )
    require(artifact_root.is_dir(), f"configured artifact directory is missing: {artifact_root}")
    xmp_paths = [path.resolve() for path in args.xmp]
    source_paths = validate_xmp_paths(xmp_paths, artifact_root)
    runtime_binding = validate_runtime(config, dependency_paths, viewer_directory)
    viewer_python = Path(runtime_binding["python_executable"]).resolve()

    protected_paths = {
        "config": config_path,
        **{f"dependency:{name}": path for name, path in dependency_paths.items()},
        **{f"implementation:{name}": path for name, path in implementations.items()},
        **{
            f"xmp:{CASE_IDS[index // len(DETECTOR_STATE_IDS)]}:{DETECTOR_STATE_IDS[index % len(DETECTOR_STATE_IDS)]}": path
            for index, path in enumerate(xmp_paths)
        },
        "viewer_python": viewer_python,
        **{
            f"viewer_runtime:{name}": Path(record["path"])
            for name, record in runtime_binding["viewer_files"].items()
        },
        "configured_final_npz": artifact_root / config["outputs"]["final_npz"],
    }
    protect_output_paths([npz_output, summary_output], protected_paths)
    lock_path = artifact_root / config["extractor_contract"]["publication_lock_filename"]
    with publication_lock(lock_path, npz_output, summary_output) as lock:
        success_record = execute_locked_extraction(
            args,
            config,
            config_path,
            dependency_paths,
            npz_output,
            summary_output,
            xmp_paths,
            source_paths,
            extractor_path,
            viewer_python,
            viewer_directory,
            runtime_binding,
            implementations,
            implementation_path,
            protected_paths,
            lock,
        )
    print(json.dumps(success_record, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
