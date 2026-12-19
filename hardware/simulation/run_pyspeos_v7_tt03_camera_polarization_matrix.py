#!/usr/bin/env python3
"""Run the frozen four-case, five-state TT03 camera polarization matrix."""

from __future__ import annotations

import sys

# Read-only preflight and self-test modes must not create local import caches.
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
import shutil
import stat
import struct
import subprocess
import tempfile
import time
from typing import Any, Iterator, NamedTuple
import zipfile
import zlib

import numpy as np

import extract_speos_camera_source_layer_matrix as matrix_extractor
import run_pyspeos_v7_camera_source_layer_anchor as anchor
from validate_v7_tt03_camera_polarization_matrix_results import (
    EXPECTED_CONFIG_SHA256,
    EXPECTED_EXTRACTOR_SHA256,
    EXPECTED_RUNNER_SHA256,
)
import validate_v7_tt03_camera_polarization_matrix_results as independent_validator


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt03_camera_polarization_matrix_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_tt03_camera_polarization_matrix_results_v1.json"
DEFAULT_VALIDATION = SPEOS_ROOT / "v7_tt03_camera_polarization_matrix_validation_v1.json"
DEFAULT_ARTIFACT_DIRECTORY = RESULTS_ROOT / "v7_tt03_camera_polarization_matrix_v1"
MATRIX_EXTRACTOR = SIMULATION_ROOT / "extract_speos_camera_source_layer_matrix.py"
TERMINAL_STAGE = "camera_polarization_matrix_validated_and_packaged"
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
TREE_HASH_CONVENTION = (
    "SHA-256 over sorted UTF-8 records relative_path NUL file_size NUL "
    "repository-normalized-file-sha256 LF"
)
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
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
    "solver_report",
    "material_provenance",
    "camera_xmp",
    "duration_seconds",
}
CONTEXT_MATERIAL_BYTES = anchor.CONTEXT_MATERIAL_BYTES
XMP_SIGNATURE = b"YYZOPTIS - newXMP file v"
WHOLE_RUN_LOCK_SCHEMA = "polycamera-v7-tt03-camera-polarization-matrix-whole-run-lock-v1"
RESUME_GLOBAL_EXACT_FIELDS = (
    "audit_id",
    "schema_version",
    "config_path",
    "hash_convention",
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
    "residual_provenance_limitations",
    "resolved_inputs",
)


class PolarizerBinding(NamedTuple):
    owner_id: str
    angle_deg: int
    parameter_file_key: str
    parameter_path: Path
    parameter_sha256: str
    mapping_rotation_deg: int
    geometry_stem: str


def require(condition: Any, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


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


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def raw_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized_path(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path.resolve())))


def whole_run_lock_record() -> tuple[Path, dict[str, Any]]:
    protected = [
        DEFAULT_AUDIT.with_name(DEFAULT_AUDIT.name + ".tmp"),
        DEFAULT_AUDIT,
        DEFAULT_VALIDATION.with_name(DEFAULT_VALIDATION.name + ".tmp"),
        DEFAULT_VALIDATION,
        DEFAULT_ARTIFACT_DIRECTORY,
    ]
    canonical = [normalized_path(path) for path in protected]
    binding = hashlib.sha256(
        (WHOLE_RUN_LOCK_SCHEMA + "\n" + "\n".join(canonical)).encode("utf-8")
    ).hexdigest()
    lock_path = Path(tempfile.gettempdir()).resolve() / f"{binding}.polycamera-whole-run.lock"
    try:
        lock_path.relative_to(DEFAULT_ARTIFACT_DIRECTORY.resolve())
    except ValueError:
        pass
    else:
        raise RuntimeError("whole-run lock must be outside the artifact root")
    if os.name == "nt":
        backend = "msvcrt.locking(LK_NBLCK, one byte)"
    elif os.name == "posix":
        backend = "fcntl.flock(LOCK_EX|LOCK_NB)"
    else:
        raise RuntimeError(f"whole-run advisory locking is unavailable on {os.name!r}")
    return lock_path, {
        "schema_id": WHOLE_RUN_LOCK_SCHEMA,
        "path": str(lock_path),
        "backend": backend,
        "binding_sha256": binding,
        "protected_paths": [str(path.resolve()) for path in protected],
        "acquired_before_state_inspection": True,
        "held_through_final_audit_write": True,
    }


@contextmanager
def whole_run_lock() -> Iterator[dict[str, Any]]:
    lock_path, record = whole_run_lock_record()
    require(not lock_path.is_symlink(), f"whole-run lock path is symbolic: {lock_path}")
    if os.name == "nt":
        try:
            import msvcrt
        except ImportError as error:
            raise RuntimeError("msvcrt whole-run lock backend is unavailable") from error
        lock_backend = msvcrt
    elif os.name == "posix":
        try:
            import fcntl
        except ImportError as error:
            raise RuntimeError("fcntl whole-run lock backend is unavailable") from error
        lock_backend = fcntl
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
                lock_backend.locking(descriptor, lock_backend.LK_NBLCK, 1)
            else:
                lock_backend.flock(descriptor, lock_backend.LOCK_EX | lock_backend.LOCK_NB)
        except (OSError, PermissionError) as error:
            raise RuntimeError(f"matrix whole-run lock is already held: {lock_path}") from error
        locked = True
        yield record
    finally:
        if locked:
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                if os.name == "nt":
                    lock_backend.locking(descriptor, lock_backend.LK_UNLCK, 1)
                else:
                    lock_backend.flock(descriptor, lock_backend.LOCK_UN)
            finally:
                os.close(descriptor)
        else:
            os.close(descriptor)


def exception_text(error: BaseException) -> str:
    notes = getattr(error, "__notes__", ())
    suffix = "" if not notes else "; " + "; ".join(str(note) for note in notes)
    return f"{type(error).__name__}: {error}{suffix}"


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


def snapshot_assets(paths: dict[str, Path]) -> dict[str, dict[str, Any]]:
    return {label: snapshot_file(path) for label, path in paths.items()}


def add_asset_snapshot(
    report: dict[str, Any], label: str, path: Path
) -> dict[str, Any]:
    snapshots = report["asset_integrity"]["snapshots"]
    require(type(label) is str and label and label not in snapshots, f"asset label is duplicated: {label}")
    snapshot = snapshot_file(path)
    snapshots[label] = snapshot
    return snapshot


def recheck_assets(report: dict[str, Any], checkpoint: str) -> None:
    snapshots = report["asset_integrity"]["snapshots"]
    check: dict[str, Any] = {
        "checkpoint": checkpoint,
        "asset_count": len(snapshots),
        "status": "failed",
    }
    try:
        for label, expected in snapshots.items():
            require(snapshot_file(Path(expected["path"])) == expected, f"solve-consumed asset changed: {label}")
    except BaseException as error:
        check["failure"] = exception_text(error)
        report["asset_integrity"]["checks"].append(check)
        raise
    check["status"] = "passed"
    report["asset_integrity"]["checks"].append(check)


@contextmanager
def checked_asset_phase(report: dict[str, Any], phase: str) -> Iterator[None]:
    recheck_assets(report, f"before_{phase}")
    primary_error: BaseException | None = None
    try:
        yield
    except BaseException as error:
        primary_error = error
        raise
    finally:
        try:
            recheck_assets(report, f"after_{phase}")
        except BaseException as integrity_error:
            if primary_error is None:
                raise
            if hasattr(primary_error, "add_note"):
                primary_error.add_note(
                    f"asset recheck after {phase} also failed: {exception_text(integrity_error)}"
                )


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


def require_no_symbolic_components(path: Path, root: Path, label: str) -> None:
    relative = path.relative_to(root)
    cursor = root
    for part in relative.parts:
        cursor /= part
        if cursor.exists() or cursor.is_symlink():
            require(not cursor.is_symlink(), f"{label} has a symbolic path component: {cursor}")


def load_json(path: Path) -> dict[str, Any]:
    return matrix_extractor.load_json(path)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    require(not path.is_symlink() and not path.is_dir(), f"JSON output is symbolic or a directory: {path}")
    if temporary.exists() or temporary.is_symlink():
        require(
            temporary.is_file() and not temporary.is_symlink(),
            f"JSON temporary path is not a real file: {temporary}",
        )
        temporary.unlink()
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def artifact_metadata(path: Path, role: str) -> dict[str, Any]:
    require(path.is_file(), f"artifact is missing: {path}")
    return {
        "path": repository_relative(path),
        "role": role,
        "file_size": path.stat().st_size,
        "sha256": sha256(path),
    }


def package_tree_hash(package: Path, inventory: list[str]) -> str:
    tree = hashlib.sha256()
    for relative in sorted(inventory):
        path = package / relative
        tree.update(relative.encode("utf-8"))
        tree.update(b"\0")
        tree.update(str(path.stat().st_size).encode("ascii"))
        tree.update(b"\0")
        tree.update(sha256(path).encode("ascii"))
        tree.update(b"\n")
    return tree.hexdigest()


def load_npz(path: Path, expected_fields: tuple[str, ...], label: str) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as payload:
        require(tuple(payload.files) == expected_fields, f"{label} field order differs")
        arrays = {name: payload[name].copy() for name in payload.files}
    require(all(not value.dtype.hasobject for value in arrays.values()), f"{label} contains object arrays")
    return arrays


def final_npz_stage_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.stage")


def write_deterministic_npz(path: Path, arrays: dict[str, np.ndarray]) -> None:
    require(tuple(arrays) == FINAL_FIELDS, "final NPZ field order differs before publication")
    temporary = final_npz_stage_path(path)
    require(
        not temporary.exists() and not temporary.is_symlink(),
        f"deterministic final NPZ stage already exists: {temporary}",
    )
    descriptor = os.open(
        temporary,
        os.O_CREAT
        | os.O_EXCL
        | os.O_RDWR
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    identity: tuple[int, int] | None = None
    try:
        opened = os.fstat(descriptor)
        identity = (int(opened.st_dev), int(opened.st_ino))
        require(identity != (0, 0), f"deterministic final NPZ stage identity is unusable: {temporary}")
        with os.fdopen(descriptor, "w+b") as stream:
            descriptor = -1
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
        observed = load_npz(temporary, FINAL_FIELDS, "staged final NPZ")
        for name, expected in arrays.items():
            require(
                observed[name].dtype == expected.dtype
                and np.array_equal(observed[name], expected),
                f"staged final NPZ differs: {name}",
            )
        os.replace(temporary, path)
        reopened = load_npz(path, FINAL_FIELDS, "published final NPZ")
        for name, expected in arrays.items():
            require(
                reopened[name].dtype == expected.dtype
                and np.array_equal(reopened[name], expected),
                f"published final NPZ differs: {name}",
            )
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if identity is not None and temporary.exists() and not temporary.is_symlink():
            current = temporary.stat()
            if stat.S_ISREG(current.st_mode) and (
                int(current.st_dev), int(current.st_ino)
            ) == identity:
                temporary.unlink()


def controlled_environment(config: dict[str, Any]) -> dict[str, str]:
    contract = config["extractor_contract"]
    environment = {
        name: os.environ[name]
        for name in contract["subprocess_environment_passthrough"]
        if name in os.environ
    }
    environment.update(contract["subprocess_environment_overrides"])
    return environment


def validate_xmp_payload(
    payload: bytes, kind: str, label: str, expected_filename: str | None = None
) -> dict[str, Any]:
    require(kind in {"camera", "irradiance"}, f"unsupported XMP kind: {kind}")
    require(len(payload) >= 64 and payload.startswith(XMP_SIGNATURE), f"{kind} XMP header differs: {label}")
    version = struct.unpack_from("<f", payload, 24)[0]
    payload_size = struct.unpack_from("<I", payload, 28)[0]
    section_count = struct.unpack_from("<I", payload, 36)[0]
    record_type = struct.unpack_from("<I", payload, 40)[0]
    expected_type = 13 if kind == "camera" else 16
    cmf, flg = payload[56], payload[57]
    require(math.isclose(version, 10.3, rel_tol=0.0, abs_tol=1e-6), f"{kind} XMP version differs: {label}")
    require(0 < payload_size < len(payload) and section_count == 1 and record_type == expected_type, f"{kind} XMP structure differs: {label}")
    require(payload[44:48] == b"\0\0\0\0" and cmf == 0x78 and ((cmf << 8) | flg) % 31 == 0, f"{kind} XMP compressed header differs: {label}")
    offset = 56
    stream_count = 0
    decompressed_size = 0

    def consume_stream(expected_size: int | None, retain: bool = False) -> tuple[int, int, bytes | None]:
        limit = 16 * 1024 * 1024 if expected_size is None else expected_size
        require(0 <= limit <= 128 * 1024 * 1024, f"{kind} XMP member is too large: {label}")
        inflater = zlib.decompressobj()
        position = offset
        produced = 0
        retained = bytearray() if retain else None
        while not inflater.eof:
            require(position < len(payload), f"{kind} XMP member is truncated: {label}")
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
            require(consumed_chunk > 0, f"{kind} XMP member made no progress: {label}")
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
    require(produced > 0 and metadata_member is not None, f"{kind} XMP metadata member is empty: {label}")
    require(len(metadata_member) >= 9, f"{kind} XMP metadata structure differs: {label}")
    metadata_size, reserved = struct.unpack_from("<II", metadata_member)
    require(
        reserved == 0
        and 0 < metadata_size <= len(metadata_member) - 8
        and metadata_member[8 + metadata_size - 1] == 0,
        f"{kind} XMP metadata structure differs: {label}",
    )
    metadata_bytes = metadata_member[8 : 8 + metadata_size - 1]
    require(b"\0" not in metadata_bytes, f"{kind} XMP metadata contains an embedded NUL: {label}")
    try:
        metadata_text = metadata_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RuntimeError(f"{kind} XMP metadata is not UTF-8: {label}") from error
    filename_lines = re.findall(r"(?m)^Filename:[^\r\n]*", metadata_text)
    require(len(filename_lines) == 1, f"{kind} XMP metadata must contain exactly one Filename line: {label}")
    filename_match = re.fullmatch(
        r"Filename:\t\t([A-Za-z0-9][A-Za-z0-9_.-]*\.xmp)", filename_lines[0]
    )
    require(filename_match is not None, f"{kind} XMP embedded Filename is malformed: {label}")
    embedded_filename = filename_match.group(1)
    if expected_filename is not None:
        require(type(expected_filename) is str, f"{kind} XMP expected Filename is not a string: {label}")
        require(
            embedded_filename == expected_filename,
            f"{kind} XMP embedded Filename differs: {label}",
        )
    offset += consumed
    stream_count += 1
    decompressed_size += produced
    while offset < len(payload):
        require(offset + 8 <= len(payload), f"{kind} XMP member header is truncated: {label}")
        member_type, expected_size = struct.unpack_from("<II", payload, offset)
        require(member_type > 0, f"{kind} XMP member type differs: {label}")
        offset += 8
        consumed, produced, _retained = consume_stream(expected_size)
        offset += consumed
        stream_count += 1
        decompressed_size += produced
    require(offset == len(payload) and stream_count > 1, f"{kind} XMP member layout differs: {label}")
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
    require(inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail and len(raw) == expected_size, f"PNG compressed stream differs: {path}")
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
    return pixels, {
        "width_px": width,
        "height_px": height,
        "bit_depth": depth,
        "color_type": color,
        "compression_method": compression,
        "filter_method": filtering,
        "interlace_method": interlace,
    }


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
    require(np.all(np.isfinite(rgb)) and math.isfinite(integrated) and integrated > 0.0, f"Radiance HDR signal is not positive and finite: {path}")
    return rgb


def canonical_seed(seed: str) -> tuple[str, int]:
    require(type(seed) is str, "solver seed is not a string")
    match = re.fullmatch(r"0x([0-9a-f]+)", seed)
    require(match is not None, f"solver seed is not canonical lowercase hexadecimal: {seed!r}")
    digits = match.group(1)
    require(digits == "0" or not digits.startswith("0"), f"solver seed has a leading-zero alias: {seed!r}")
    value = int(digits, 16)
    require(0 <= value < 2**64 and seed == f"0x{value:x}", f"solver seed is not canonical uint64: {seed!r}")
    return seed, value


def canonical_seed_from_html(report: str) -> tuple[str, int]:
    labels = re.findall(r"Main\s+Seed\s*:", report, re.I)
    require(len(labels) == 1, "solver HTML must contain exactly one Main Seed label")
    matches = re.findall(r"Main\s+Seed\s*:\s*(0x[0-9a-f]+)LL", report)
    require(len(matches) == 1, "solver HTML must contain exactly one canonical Main Seed")
    return canonical_seed(matches[0])


def polarizer_binding(static: dict[str, Any], owner_id: str, angle_deg: int, geometry_prefix: str) -> PolarizerBinding:
    definition = static["dual_config"]["polarizer_definitions"][str(angle_deg)]
    rotation = float(definition["mapping_rotation_deg"])
    require(rotation.is_integer() and 0.0 <= rotation < 360.0, f"polarizer rotation differs for {owner_id}")
    parameter_key = definition["parameter_file_key"]
    parameter_path = static["installed_paths"][f"parameter_{parameter_key}"]
    rotation_deg = int(rotation)
    stem = f"{geometry_prefix}_A{angle_deg:03d}_R{rotation_deg:03d}"
    return PolarizerBinding(
        owner_id=owner_id,
        angle_deg=angle_deg,
        parameter_file_key=parameter_key,
        parameter_path=parameter_path,
        parameter_sha256=sha256(parameter_path),
        mapping_rotation_deg=rotation_deg,
        geometry_stem=stem,
    )


def provenance_record(binding: PolarizerBinding, plugin_path: Path, owner_kind: str, extra: dict[str, Any]) -> dict[str, Any]:
    return {
        "owner_kind": owner_kind,
        "owner_id": binding.owner_id,
        **extra,
        "material_angle_deg": binding.angle_deg,
        "geometry_stem": binding.geometry_stem,
        "body_name": binding.geometry_stem + "_GEOMETRY",
        "face_name": binding.geometry_stem + "_FACE",
        "parameter_file_key": binding.parameter_file_key,
        "parameter_file": binding.parameter_path.name,
        "parameter_path": str(binding.parameter_path.resolve()),
        "parameter_sha256": binding.parameter_sha256,
        "mapping_rotation_deg": binding.mapping_rotation_deg,
        "plugin_file": plugin_path.name,
        "plugin_path": str(plugin_path.resolve()),
        "plugin_sha256": sha256(plugin_path),
    }


def material_provenance(static: dict[str, Any], case_index: int, detector_state: dict[str, Any]) -> tuple[tuple[PolarizerBinding, ...], PolarizerBinding | None, dict[str, Any]]:
    source_bindings = tuple(
        polarizer_binding(
            static,
            frame["feature_name"],
            angle,
            f"POLARIZER_{frame['base_source_id']}",
        )
        for frame, angle in zip(static["source_frames"], SOURCE_POLARIZER_ANGLES_DEG[case_index], strict=True)
    )
    plugin_path = static["installed_paths"]["plugin_sop"]
    source_records = [
        provenance_record(
            binding,
            plugin_path,
            "source_polarizer",
            {"source_feature_name": binding.owner_id, "base_source_id": BASE_SOURCE_IDS[index]},
        )
        for index, binding in enumerate(source_bindings)
    ]
    state_id = detector_state["state_id"]
    detector_binding: PolarizerBinding | None = None
    detector_record: dict[str, Any] | None = None
    if state_id != "NONE":
        angle = int(state_id.removeprefix("DA"))
        calibrated_angle = int(
            static["config"]["expected_detector_state_to_camera_angle_deg"][state_id]
        )
        detector_binding = polarizer_binding(
            static,
            state_id,
            angle,
            f"DETECTOR_ANALYZER_{state_id}_C{calibrated_angle:03d}",
        )
        require(
            detector_binding.parameter_file_key == detector_state["parameter_file_key"]
            and detector_binding.mapping_rotation_deg == int(detector_state["mapping_rotation_deg"]),
            f"detector immutable material definition differs for {state_id}",
        )
        detector_record = provenance_record(
            detector_binding,
            plugin_path,
            "detector_analyzer",
            {
                "detector_state_id": state_id,
                "calibrated_camera_angle_deg": calibrated_angle,
            },
        )
    return source_bindings, detector_binding, {
        "source_polarizers": source_records,
        "detector_analyzer": detector_record,
    }


def _plain_html(fragment: str) -> str:
    return " ".join(html_module.unescape(re.sub(r"<[^>]*>", "", fragment)).split())


def validate_html_provenance(
    report: str,
    simulation_name: str,
    result_name: str,
    provenance: dict[str, Any],
    metrics: dict[str, Any],
) -> None:
    titles = [_plain_html(value) for value in re.findall(r"<title>(.*?)</title>", report, re.I | re.S)]
    require(titles == [simulation_name], "solver HTML title differs")
    information_names = [_plain_html(value) for value in re.findall(r"<li>\s*<b>(.*?)</b>\s*</li>", report, re.I | re.S)]
    require(information_names == [simulation_name], "solver HTML simulation identity differs")
    result_headers = [_plain_html(value) for value in re.findall(r"<h2>(.*?)</h2>", report, re.I | re.S) if _plain_html(value) == result_name]
    require(result_headers == [result_name], "solver HTML result identity differs")
    file_pattern = rf"<li>\s*File:\s*<a\b[^>]*href=[\"']{re.escape(result_name)}\.png[\"'][^>]*>\s*{re.escape(result_name)}\.png\s*</a>\s*</li>"
    require(len(re.findall(file_pattern, report, re.I | re.S)) == 1, "solver HTML result file binding differs")
    source_names = [_plain_html(value) for value in re.findall(r"<th\b[^>]*>\s*Surface source\s*</th>\s*<th\b[^>]*>(.*?)</th>", report, re.I | re.S)]
    require(source_names == list(SOURCE_FEATURE_NAMES), "solver HTML ordered source list differs")
    body_tables = re.findall(r"<h2>\s*Body List\s*</h2>\s*<table>(.*?)</table>", report, re.I | re.S)
    require(len(body_tables) == 1, "solver HTML Body List differs")
    rows: list[list[str]] = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", body_tables[0], re.I | re.S):
        cells = [_plain_html(value) for value in re.findall(r"<(?:th|td)\b[^>]*>(.*?)</(?:th|td)>", row, re.I | re.S)]
        require(len(cells) == 2, "solver HTML Body List row schema differs")
        rows.append(cells)
    expected_rows = [
        ["TARGET_PROCEDURAL_NBK7", "Context: TARGET_PROCEDURAL_NBK7"],
        ["", "VOP: Optic (Index 1.52141, Absorption 0)"],
        ["TARGET_PROCEDURAL_NBK7_FACE_001", "SOP: Optical Polished"],
    ]
    for source_name, material in zip(SOURCE_FEATURE_NAMES, provenance["source_polarizers"], strict=True):
        source_body = source_name + "_GEOMETRY"
        expected_rows.extend(
            [
                [source_body, f"Context: {source_body} (Surface body)"],
                [source_name + "_FACE", f"Source: {source_name}"],
                [material["body_name"], f"Context: {material['body_name']} (Surface body)"],
                [material["face_name"], f"FOP: Multi layered 1) Plugin {Path(material['plugin_file']).stem} with {material['parameter_file']} : Diffraction Grating Surface Plugin"],
            ]
        )
    detector = provenance["detector_analyzer"]
    if detector is not None:
        expected_rows.extend(
            [
                [detector["body_name"], f"Context: {detector['body_name']} (Surface body)"],
                [detector["face_name"], f"FOP: Multi layered 1) Plugin {Path(detector['plugin_file']).stem} with {detector['parameter_file']} : Diffraction Grating Surface Plugin"],
            ]
        )
    require(rows[: len(expected_rows)] == expected_rows and len(rows) == len(expected_rows) + 2, "solver HTML ordered material associations differ")
    context_header, context_face = rows[-2:]
    require(
        context_header
        == [
            "V7_FIXED_PLUS_ROTATING_CONTEXT_TT03",
            "Context: V7_CONTEXT_TT03/V7_FIXED_PLUS_ROTATING_CONTEXT_TT03 (Surface body)",
        ],
        "solver HTML context body association differs",
    )
    require(re.fullmatch(r"face_[0-9a-f]{4}(?:-[0-9a-f]{4}){3}", context_face[0]) is not None, "solver HTML context face identity differs")
    require(re.fullmatch(r"FOP: context_black_absorber_[0-9a-f]{4}(?:-[0-9a-f]{4}){3}\.\.simplescattering", context_face[1]) is not None, "solver HTML context material differs")
    expected_pixel_keys = (
        {"TARGET_PROCEDURAL_NBK7", "V7_FIXED_PLUS_ROTATING_CONTEXT_TT03"}
        if detector is None
        else {detector["body_name"]}
    )
    pixels = metrics["pixels_per_body"]
    require(set(pixels) == expected_pixel_keys, "solver HTML pixels-per-body keys differ")
    require(all(type(value) is float and math.isfinite(value) and value > 0.0 for value in pixels.values()), "solver HTML pixels-per-body counts are not positive finite floats")


def _stokes_from_state_maps(state_maps: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    require(state_maps.dtype == np.float32 and state_maps.shape[0] == 5, "state-map input differs")
    i0, i45, i90, i135 = state_maps[3], state_maps[2], state_maps[1], state_maps[4]
    pair_0_90 = np.add(i0, i90, dtype=np.float32)
    pair_45_135 = np.add(i45, i135, dtype=np.float32)
    pair_sum = np.add(pair_0_90, pair_45_135, dtype=np.float32)
    return (
        np.multiply(np.float32(0.5), pair_sum, dtype=np.float32),
        np.subtract(i0, i90, dtype=np.float32),
        np.subtract(i45, i135, dtype=np.float32),
    )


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
        np.sum(np.abs(left), dtype=np.float64)
        + np.sum(np.abs(right), dtype=np.float64)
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


def load_anchor_arrays(
    dependencies: dict[str, Path], config: dict[str, Any]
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
    with np.load(dependencies["anchor_final_npz_v1"], allow_pickle=False) as payload:
        require(required.issubset(payload.files), "anchor final NPZ omits required fields")
        final = {name: payload[name].copy() for name in required}
    require(all(not value.dtype.hasobject for value in final.values()), "anchor final NPZ contains object arrays")
    return stack, final


def validate_final_schema(arrays: dict[str, np.ndarray], config: dict[str, Any]) -> None:
    require(tuple(arrays) == FINAL_FIELDS, "derived final field order differs")
    schema = {record["name"]: record for record in config["final_npz_contract"]["fields"]}
    for name, array in arrays.items():
        record = schema[name]
        require(str(array.dtype) == record["dtype"], f"final {name} dtype differs: {array.dtype}")
        require(list(array.shape) == record["shape"], f"final {name} shape differs: {array.shape}")
        require(not array.dtype.hasobject, f"final {name} is an object array")
        if array.dtype.kind == "f":
            require(np.all(np.isfinite(array)), f"final {name} is non-finite")


def derive_final_arrays(
    raw: dict[str, np.ndarray],
    anchor_stack: dict[str, np.ndarray],
    anchor_final: dict[str, np.ndarray],
    config: dict[str, Any],
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    require(tuple(raw) == RAW_FIELDS, "raw matrix field order differs")
    expected_sources = raw["source_paths"].reshape(-1).tolist()
    integration = matrix_extractor.validate_matrix_arrays(raw, expected_sources)
    require(np.all(raw["bounds_mm"] == anchor_stack["bounds_mm"][0, 0]), "matrix and anchor bounds differ")
    require(np.all(raw["pixel_size_mm"] == anchor_stack["pixel_size_mm"][0, 0]), "matrix and anchor pixel size differ")
    pixel_area_m2 = np.prod(raw["pixel_size_mm"][0, 0, 0], dtype=np.float64) * np.float64(1e-6)
    maps = raw["maps_w_m2"]
    i0, i45, i90, i135 = maps[:, 3], maps[:, 2], maps[:, 1], maps[:, 4]
    pair_0_90 = np.add(i0, i90, dtype=np.float32)
    pair_45_135 = np.add(i45, i135, dtype=np.float32)
    per_s0 = np.multiply(
        np.float32(0.5),
        np.add(pair_0_90, pair_45_135, dtype=np.float32),
        dtype=np.float32,
    )
    per_s1 = np.subtract(i0, i90, dtype=np.float32)
    per_s2 = np.subtract(i45, i135, dtype=np.float32)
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
            summed_s0[case_index],
            summed_s1[case_index],
            summed_s2[case_index],
            pixel_area_m2,
        )
        summed_integrated[case_index] = values[0]
        summed_dolp[case_index] = values[1]
        summed_positive[case_index] = values[2]
        summed_violations[case_index] = values[3]
        summed_fraction[case_index] = values[4]
    require(np.all(per_positive > 0) and np.all(summed_positive > 0), "derived Stokes S0 support is empty")

    reference_maps = np.sum(anchor_stack["maps_w_m2"], axis=1, dtype=np.float64).astype(np.float32)
    reference_flux = np.sum(anchor_stack["integrated_flux_w"], axis=1, dtype=np.float64)
    reference_s0, reference_s1, reference_s2 = _stokes_from_state_maps(reference_maps)
    reference_metrics = _integrated_metrics(
        reference_s0, reference_s1, reference_s2, pixel_area_m2
    )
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
        require(
            anchor_final[name].dtype == expected.dtype
            and np.array_equal(anchor_final[name], expected),
            f"anchor final recomputation differs: {name}",
        )
    candidate_maps = np.sum(maps[3], axis=1, dtype=np.float64).astype(np.float32)
    candidate_flux = np.sum(raw["integrated_flux_w"][3], axis=1, dtype=np.float64)
    relative_flux = np.abs(candidate_flux - reference_flux) / np.maximum(
        np.abs(reference_flux), np.finfo(np.float64).tiny
    )
    l1 = np.asarray(
        [
            _symmetric_l1(candidate, reference)
            for candidate, reference in zip(candidate_maps, reference_maps, strict=True)
        ],
        dtype=np.float64,
    )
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
    dolp_passed = bool(
        dolp_difference <= repeat["maximum_integrated_dolp_absolute_difference"]
    )
    physicality_passed = bool(
        physicality_difference
        <= repeat["maximum_physicality_violation_fraction_absolute_difference"]
    )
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
        "anchor_repeat_all_quantitative_gates_passed": np.asarray(
            strong_passed and weak_passed and dolp_passed and physicality_passed,
            dtype=np.bool_,
        ),
    }
    validate_final_schema(arrays, config)
    raw_area = np.prod(raw["pixel_size_mm"][0, 0, 0], dtype=np.float64) * np.float64(1e-6)
    reintegrated = np.sum(raw["maps_w_m2"], axis=(-2, -1), dtype=np.float64) * raw_area
    raw_validation = {
        **integration,
        "reintegrated_flux_w": reintegrated,
        "maximum_map_native_absolute_difference_w": float(
            np.max(np.abs(reintegrated - raw["native_radiometric_flux_w"]))
        ),
        "maximum_map_native_relative_difference": float(
            np.max(
                np.abs(reintegrated - raw["native_radiometric_flux_w"])
                / np.maximum(
                    np.abs(raw["native_radiometric_flux_w"]),
                    np.finfo(np.float64).tiny,
                )
            )
        ),
    }
    return arrays, raw_validation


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


def static_preflight(config_path: Path) -> dict[str, Any]:
    require(config_path == DEFAULT_CONFIG.resolve(), "runner accepts only the dedicated matrix config")
    require(config_path.is_file(), f"config is missing: {config_path}")
    config = load_json(config_path)
    dependencies = matrix_extractor.validate_config(config, config_path)
    implementations = {
        name: repository_path(relative, f"implementation {name}")
        for name, relative in config["implementation_files"].items()
    }
    require(implementations["runner"] == Path(__file__).resolve(), "configured runner path differs")
    require(implementations["matrix_extractor"] == MATRIX_EXTRACTOR.resolve(), "configured extractor path differs")
    require(implementations["validator"] == Path(independent_validator.__file__).resolve(), "configured validator path differs")
    require(sha256(config_path) == EXPECTED_CONFIG_SHA256, "config hash differs from validator binding")
    require(sha256(Path(__file__).resolve()) == EXPECTED_RUNNER_SHA256, "runner hash differs from validator binding")
    require(sha256(MATRIX_EXTRACTOR) == EXPECTED_EXTRACTOR_SHA256, "extractor hash differs from validator binding")
    require(matrix_extractor.EXPECTED_CONFIG_SHA256 == EXPECTED_CONFIG_SHA256, "extractor config binding differs")
    require(matrix_extractor.__file__ is not None and Path(matrix_extractor.__file__).resolve() == MATRIX_EXTRACTOR.resolve(), "imported extractor path differs")

    dependency_hashes = {name: sha256(path) for name, path in dependencies.items()}
    implementation_hashes = {name: sha256(path) for name, path in implementations.items()}
    anchor_config = load_json(dependencies["anchor_config_v1"])
    anchor.validate_preregistered_config(anchor_config)
    matrix_detector_states = [
        {key: value for key, value in record.items() if key != "state_index"}
        for record in config["detector_states"]
    ]
    require(matrix_detector_states == anchor_config["detector_states"], "matrix detector analyzers differ from the anchor")
    require(config["expected_detector_state_to_camera_angle_deg"] == anchor_config["expected_detector_state_to_camera_angle_deg"], "matrix detector mapping differs from the anchor")
    require(config["camera_frame_dofp_tile_deg"] == anchor_config["camera_frame_dofp_tile_deg"], "matrix DoFP tile differs from the anchor")
    require(config["layer_mode"] == anchor_config["layer_mode"], "matrix source-layer mode differs from the anchor")
    require(config["solver"] == anchor_config["solver"], "matrix solver differs from the anchor")
    for key in (
        "turntable_station_id",
        "commanded_angle_deg",
        "target_geometry_id",
        "material_id",
        "target_surface_finish",
        "wavelength_nm",
    ):
        require(config["scene"][key] == anchor_config["scene"][key], f"matrix anchor scene differs: {key}")
    anchor_dependencies = {
        name: repository_path(relative, f"anchor dependency {name}")
        for name, relative in anchor_config["dependencies"].items()
    }
    anchor_evidence = anchor.validate_bound_evidence(anchor_config, anchor_dependencies)
    anchor_audit = load_json(dependencies["anchor_audit_v1"])
    anchor_validation = load_json(dependencies["anchor_validation_v1"])
    require(anchor_audit.get("execution_status") == "passed", "anchor audit is not passed")
    require(anchor_validation.get("status") == "passed", "anchor validation is not passed")
    require(anchor_validation["inputs"]["audit"]["sha256"] == dependency_hashes["anchor_audit_v1"], "anchor validation audit binding differs")
    require(anchor_validation["inputs"]["config"]["sha256"] == dependency_hashes["anchor_config_v1"], "anchor validation config binding differs")
    require(anchor_validation["inputs"]["runner"]["sha256"] == dependency_hashes["anchor_runner"], "anchor validation runner binding differs")
    require(anchor_validation["inputs"]["extractor"]["sha256"] == dependency_hashes["anchor_extractor"], "anchor validation extractor binding differs")
    require(anchor_validation["validator"]["sha256"] == dependency_hashes["anchor_validator"], "anchor validation validator binding differs")
    anchor_seeds = set(anchor_validation["solver_validation"]["new_seed_by_detector_state"].values())
    v8_seeds = set(anchor_validation["solver_validation"]["v8_seed_by_detector_state"].values())
    require(len(anchor_seeds) == len(v8_seeds) == 5 and anchor_seeds.isdisjoint(v8_seeds), "reference seed sets differ")
    anchor_seed_values = {canonical_seed(seed)[1] for seed in anchor_seeds}
    v8_seed_values = {canonical_seed(seed)[1] for seed in v8_seeds}
    require(len(anchor_seed_values) == len(v8_seed_values) == 5 and anchor_seed_values.isdisjoint(v8_seed_values), "numeric reference seed sets differ")
    anchor_stack, anchor_final = load_anchor_arrays(dependencies, config)

    dual_config = load_json(dependencies["dual_spot_polarization_config_v1"])
    evidence_installed = anchor_evidence["installed_paths"]
    require(Path(config["extractor_contract"]["viewer_python_path"]).resolve() == evidence_installed["viewer_python"], "Viewer Python path differs")
    require(raw_sha256(evidence_installed["viewer_python"]) == config["extractor_contract"]["viewer_python_sha256"], "Viewer Python raw hash differs")
    viewer_directory = Path(config["extractor_contract"]["viewer_directory"]).resolve()
    require(viewer_directory == anchor_evidence["viewer_directory"] and viewer_directory.is_dir(), "Viewer directory differs")
    for name, record in config["extractor_contract"]["viewer_runtime_files"].items():
        path = Path(record["path"]).resolve()
        require(path.is_file() and raw_sha256(path) == record["sha256"], f"Viewer runtime file differs: {name}")
    direct_installed = dual_config["installed_assets"]
    require(Path(direct_installed["plugin_sop"]).resolve() == evidence_installed["plugin_sop"], "polarizer plugin path differs")
    for key, relative in direct_installed["parameter_files"].items():
        require(Path(relative).resolve() == evidence_installed[f"parameter_{key}"], f"polarizer parameter path differs: {key}")

    glass_config = anchor_evidence["glass_config"]
    glass_dependencies = anchor_evidence["glass_scene_dependencies"]
    bridge = glass_config["bridge_case"]
    partition = load_json(glass_dependencies["partition_manifest"])
    pose = next(
        item
        for item in partition["pose_contexts"]
        if item["turntable_station_id"] == bridge["turntable_station_id"]
    )
    context_glb = glass_dependencies["tt03_context_glb"]
    require(context_glb.stat().st_size == pose["file_size"] and sha256(context_glb) == pose["sha256"], "TT03 context GLB differs")
    l0_config = anchor_evidence["l0_config"]
    target = anchor.target_records(
        bridge["target_geometry_id"],
        l0_config["target_mesh"],
        float(bridge["commanded_angle_deg"]),
    )
    target_geometry = anchor.target_geometry(target, bridge["target_geometry_id"])
    camera_config = anchor_evidence["camera_config"]
    expected_bounds = np.asarray(
        anchor.target_projection_bounds_px(target_geometry["vertices"], camera_config),
        dtype=np.float64,
    )
    spots = l0_config["sources"]["spot_pair"]
    source_frames: list[dict[str, Any]] = []
    for base_source_id, feature_name, center_values, axis_values in zip(
        BASE_SOURCE_IDS,
        SOURCE_FEATURE_NAMES,
        spots["centers_world_mm"],
        spots["emission_axes_world"],
        strict=True,
    ):
        normal = anchor.normalized(axis_values)
        x_axis, y_axis = anchor.orthogonal_face_axes(normal)
        source_frames.append(
            {
                "base_source_id": base_source_id,
                "feature_name": feature_name,
                "center": np.asarray(center_values, dtype=float),
                "normal": normal,
                "x_axis": x_axis,
                "y_axis": y_axis,
            }
        )
    source_exponent = math.log(0.5) / math.log(
        math.cos(math.radians(float(spots["half_power_half_angle_deg"])))
    )
    require(
        not any(
            name == "ansys.speos" or name.startswith("ansys.speos.")
            for name in sys.modules
        ),
        "static preflight imported ansys.speos",
    )
    asset_paths = {
        "matrix:config": config_path,
        "scene:config:glass_bridge_v8": repository_path(
            anchor_config["dependencies"]["glass_bridge_config_v8"],
            "glass bridge v8 config",
        ),
        **{f"matrix:dependency:{name}": path for name, path in sorted(dependencies.items())},
        **{f"matrix:implementation:{name}": path for name, path in sorted(implementations.items())},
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
        "installed:plugin_sop": evidence_installed["plugin_sop"],
        "installed:viewer_python": evidence_installed["viewer_python"],
        **{
            f"installed:parameter:{name.removeprefix('parameter_')}": path
            for name, path in sorted(evidence_installed.items())
            if name.startswith("parameter_")
        },
        **{
            f"installed:viewer_runtime:{name}": Path(record["path"]).resolve()
            for name, record in sorted(
                config["extractor_contract"]["viewer_runtime_files"].items()
            )
        },
    }
    unique_asset_paths: dict[str, Path] = {}
    seen_asset_paths: set[Path] = set()
    for label, path in asset_paths.items():
        resolved = path.resolve()
        if resolved not in seen_asset_paths:
            unique_asset_paths[label] = resolved
            seen_asset_paths.add(resolved)
    asset_paths = unique_asset_paths
    asset_snapshots = snapshot_assets(asset_paths)
    return {
        "config": config,
        "config_path": config_path,
        "dependencies": dependencies,
        "dependency_hashes": dependency_hashes,
        "implementations": implementations,
        "implementation_hashes": implementation_hashes,
        "anchor_config": anchor_config,
        "anchor_audit": anchor_audit,
        "anchor_validation": anchor_validation,
        "anchor_stack": anchor_stack,
        "anchor_final": anchor_final,
        "anchor_seeds": anchor_seeds,
        "v8_seeds": v8_seeds,
        "anchor_seed_values": anchor_seed_values,
        "v8_seed_values": v8_seed_values,
        "anchor_evidence": anchor_evidence,
        "glass_config": glass_config,
        "glass_dependencies": glass_dependencies,
        "context_glb": context_glb,
        "pose": pose,
        "target_records": target,
        "target_geometry": target_geometry,
        "camera_config": camera_config,
        "dual_config": dual_config,
        "source_frames": source_frames,
        "source_exponent": source_exponent,
        "spots": spots,
        "expected_bounds": expected_bounds,
        "viewer_python": evidence_installed["viewer_python"],
        "viewer_directory": viewer_directory,
        "installed_paths": evidence_installed,
        "asset_paths": asset_paths,
        "asset_snapshots": asset_snapshots,
    }


def initial_report(static: dict[str, Any], lock_record: dict[str, Any]) -> dict[str, Any]:
    config = static["config"]
    anchor_audit = static["anchor_audit"]
    final_stage = final_npz_stage_path(
        DEFAULT_ARTIFACT_DIRECTORY / config["outputs"]["final_npz"]
    )
    return {
        "audit_id": config["audit_id"],
        "schema_version": 1,
        "config_path": repository_relative(static["config_path"]),
        "hash_convention": HASH_CONVENTION,
        "execution_status": "not_run",
        "last_completed_stage": "static_preflight_passed",
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "scene": config["scene"],
        "polarization_cases": config["polarization_cases"],
        "detector_states": config["detector_states"],
        "solve_order": config["solve_order"],
        "expected_detector_state_to_camera_angle_deg": config["expected_detector_state_to_camera_angle_deg"],
        "detector_state_to_camera_angle_deg": config["expected_detector_state_to_camera_angle_deg"],
        "camera_frame_dofp_tile_deg": config["camera_frame_dofp_tile_deg"],
        "layer_mode": config["layer_mode"],
        "solver": config["solver"],
        "acceptance": config["acceptance"],
        "extractor_contract": config["extractor_contract"],
        "final_npz_contract": config["final_npz_contract"],
        "camera": static["camera_config"],
        "input_sha256": {
            "config": EXPECTED_CONFIG_SHA256,
            "dependencies": static["dependency_hashes"],
            "implementation_files": static["implementation_hashes"],
            "anchor_transitive_scene_dependencies": anchor_audit["input_sha256"]["merged_v8_scene_dependencies"],
            "installed_assets": anchor_audit["input_sha256"]["installed_assets"],
        },
        "bound_evidence": {
            "anchor_audit_status": anchor_audit["execution_status"],
            "anchor_validation_status": static["anchor_validation"]["status"],
            "anchor_package_file_count": static["anchor_validation"]["package"]["file_count"],
            "anchor_repeat_case_id": CASE_IDS[3],
        },
        "preflight": {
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
        "whole_run_lock": lock_record,
        "whole_run_cleanup": {
            "configured_paths": [
                str(DEFAULT_AUDIT.with_name(DEFAULT_AUDIT.name + ".tmp").resolve()),
                str(DEFAULT_VALIDATION.with_name(DEFAULT_VALIDATION.name + ".tmp").resolve()),
                str(DEFAULT_VALIDATION.resolve()),
                str(DEFAULT_ARTIFACT_DIRECTORY.resolve()),
                str(Path(os.path.abspath(final_stage))),
                *[
                    str((DEFAULT_ARTIFACT_DIRECTORY / "cases" / case_id / state_id).resolve())
                    for case_id in CASE_IDS
                    for state_id in DETECTOR_STATE_IDS
                ],
            ],
            "removed_paths": [],
            "policy": "only exact fixed outputs, the deterministic final-NPZ stage, and the twenty configured solve directories may be removed",
        },
        "asset_integrity": {
            "snapshots": dict(static["asset_snapshots"]),
            "checks": [],
            "final_status": "not_run",
            "policy": "exact path identity, size and hash rechecked immediately before and after every new solve and around extractor/final publication",
        },
        "residual_provenance_limitations": [
            "Positive finite PNG/HDR parsing establishes preview integrity but does not establish pixelwise support equivalence with native XMP source layers."
        ],
        "resolved_inputs": {
            "context_glb": static["pose"],
            "target_geometry": {
                "triangle_count": len(static["target_records"]),
                "vertex_count": len(static["target_geometry"]["vertices"]),
                "face_count": len(static["target_geometry"]["faces"]),
                "closed_mesh_topology": static["target_geometry"]["closed_mesh_topology"],
            },
            "source_feature_names": list(SOURCE_FEATURE_NAMES),
            "source_frames": [
                {
                    "base_source_id": frame["base_source_id"],
                    "source_feature_name": frame["feature_name"],
                    "center_world_mm": frame["center"].tolist(),
                    "axis_x_world": frame["x_axis"].tolist(),
                    "axis_y_world": frame["y_axis"].tolist(),
                    "emission_axis_world": frame["normal"].tolist(),
                }
                for frame in static["source_frames"]
            ],
            "source_cosine_exponent": static["source_exponent"],
            "analytic_target_bounds_px": static["expected_bounds"].tolist(),
        },
        "case_results": [],
        "artifacts": [],
        "failures": [],
    }


def remove_configured_path(report: dict[str, Any], path: Path, directory: bool = False) -> None:
    resolved_text = str(Path(os.path.abspath(path)))
    require(resolved_text in report["whole_run_cleanup"]["configured_paths"], f"cleanup path is not configured: {path}")
    if not path.exists() and not path.is_symlink():
        return
    mode = os.lstat(path).st_mode
    if directory:
        require(stat.S_ISDIR(mode) and not path.is_symlink(), f"configured package is not a real directory: {path}")
        shutil.rmtree(path)
    else:
        require(stat.S_ISREG(mode) and not path.is_symlink(), f"configured cleanup path is not a real file: {path}")
        path.unlink()
    report["whole_run_cleanup"]["removed_paths"].append(resolved_text)


def verify_resume_global_binding(prior: dict[str, Any], current: dict[str, Any]) -> None:
    require(
        prior.get("execution_status") in {"not_run", "running", "failed"},
        "only an incomplete matrix audit can be resumed",
    )
    for key in RESUME_GLOBAL_EXACT_FIELDS:
        require_exact_tree(prior.get(key), current.get(key), f"resume audit {key}")

    prior_cleanup = prior.get("whole_run_cleanup")
    current_cleanup = current["whole_run_cleanup"]
    require(
        type(prior_cleanup) is dict
        and set(prior_cleanup) == {"configured_paths", "removed_paths", "policy"},
        "resume audit whole_run_cleanup schema differs",
    )
    require_exact_tree(
        prior_cleanup["configured_paths"],
        current_cleanup["configured_paths"],
        "resume audit cleanup allowlist",
    )
    require_exact_tree(
        prior_cleanup["policy"], current_cleanup["policy"], "resume audit cleanup policy"
    )
    require(
        type(prior_cleanup["removed_paths"]) is list
        and all(type(path) is str for path in prior_cleanup["removed_paths"]),
        "resume audit cleanup history differs",
    )

    prior_software = prior.get("software")
    current_software = current["software"]
    require(
        type(prior_software) is dict and set(prior_software) == set(current_software),
        "resume audit software schema differs",
    )
    for key, expected in current_software.items():
        if key != "ansys_speos_core_version":
            require_exact_tree(prior_software.get(key), expected, f"resume audit software {key}")
    prior_core = prior_software["ansys_speos_core_version"]
    require(
        prior_core is None or (type(prior_core) is str and bool(prior_core)),
        "resume audit Speos Core version differs",
    )
    require(type(prior.get("case_results")) is list, "resume audit case_results is not an array")
    require(
        type(prior.get("last_completed_stage")) is str,
        "resume audit last_completed_stage is not a string",
    )
    require(type(prior.get("failures")) is list, "resume audit failures is not an array")
    require(
        prior_core is not None or not prior["case_results"],
        "resume audit has checkpoints without a Speos Core version",
    )


def load_verified_resume_audit(
    audit_path: Path, current: dict[str, Any]
) -> tuple[dict[str, Any], str, str]:
    raw_hash = raw_sha256(audit_path)
    prior = load_json(audit_path)
    require(raw_sha256(audit_path) == raw_hash, "resume audit changed while loading")
    verify_resume_global_binding(prior, current)
    normalized_hash = sha256(audit_path)
    require(raw_sha256(audit_path) == raw_hash, "resume audit changed during global verification")
    return prior, normalized_hash, raw_hash


def verify_resume_runtime_binding(prior: dict[str, Any], current: dict[str, Any]) -> None:
    current_core = current["software"]["ansys_speos_core_version"]
    require(
        type(current_core) is str and bool(current_core),
        "current Speos Core version is unavailable",
    )
    prior_core = prior["software"]["ansys_speos_core_version"]
    if prior_core is not None:
        require_exact_tree(prior_core, current_core, "resume audit Speos Core version")


def verify_case_checkpoint(
    record: dict[str, Any], solve_index: int, static: dict[str, Any], artifact_dir: Path
) -> tuple[Path, str]:
    config = static["config"]
    case_index, state_index = divmod(solve_index, 5)
    case_id, state_id = CASE_IDS[case_index], DETECTOR_STATE_IDS[state_index]
    require(type(record) is dict and set(record) == COMPLETED_CASE_FIELDS, "checkpoint field set differs")
    require_exact_tree(record.get("solve_ordinal"), solve_index + 1, "solve ordinal")
    require_exact_tree(record.get("case_index"), case_index, "case index")
    require_exact_tree(record.get("polarization_case_id"), case_id, "case identity")
    require_exact_tree(record.get("source_polarizer_angles_deg"), list(SOURCE_POLARIZER_ANGLES_DEG[case_index]), "source angles")
    require_exact_tree(record.get("detector_state_index"), state_index, "detector state index")
    require_exact_tree(record.get("detector_state_id"), state_id, "detector identity")
    require_exact_tree(record.get("execution_status"), "completed", "solve execution status")
    require_exact_tree(record.get("solver_job_state"), "FINISHED", "solver job state")
    require("error" not in record and "project_cleanup_error" not in record, "checkpoint contains an error")
    require(type(record.get("duration_seconds")) is float and record["duration_seconds"] > 0.0, "solve duration is not a positive float")
    require_exact_tree(record.get("source_feature_names"), list(SOURCE_FEATURE_NAMES), "source names")
    require_exact_tree(record.get("camera_layer_configuration"), {"mode_id": "BY_SOURCE", "sensor_api_method": "set_layer_type_source"}, "layer mode")
    require_exact_tree(record.get("camera_angle_deg"), config["expected_detector_state_to_camera_angle_deg"].get(state_id), "camera angle")
    require_exact_tree(record.get("context_import"), static["anchor_audit"]["case_results"][0]["context_import"], "context import")
    _source_bindings, _detector_binding, expected_provenance = material_provenance(
        static, case_index, config["detector_states"][state_index]
    )
    require_exact_tree(record.get("material_provenance"), expected_provenance, "checkpoint material provenance")
    case_dir = artifact_dir / "cases" / case_id / state_id
    require_no_symbolic_components(case_dir, artifact_dir, "checkpoint case directory")
    filenames = (
        ("camera.Irradiance.xmp", "irradiance_xmp"),
        ("camera.xmp", "camera_xmp"),
        ("camera.hdr", "hdr"),
        ("camera.png", "png"),
        ("solver_report.html", "solver_html"),
    )
    expected_files = {name for name, _ in filenames}
    require(case_dir.is_dir() and not case_dir.is_symlink(), "checkpoint case directory differs")
    observed_files = {path.name for path in case_dir.iterdir() if path.is_file()}
    require(observed_files == expected_files, "checkpoint case inventory differs")
    expected_artifacts = [
        artifact_metadata(
            case_dir / filename,
            f"matrix_{case_index:02d}_{state_id.lower()}_{suffix}",
        )
        for filename, suffix in filenames
    ]
    require_exact_tree(record.get("artifacts"), expected_artifacts, "checkpoint artifact binding")
    metrics = anchor.inverse_solver_report_metrics(case_dir / "solver_report.html")
    html = (case_dir / "solver_report.html").read_text(encoding="utf-8")
    seed, _seed_value = canonical_seed_from_html(html)
    require(metrics["main_seed_hex"] == seed, "checkpoint solver seed differs")
    require_exact_tree(record.get("solver_report"), metrics, "checkpoint solver report")
    topology = "baseline" if state_id == "NONE" else "analyzer"
    acceptance, solver = config["acceptance"], config["solver"]
    require(metrics["compute_backend"] == "cpu" and metrics["passes"] == solver["stop_condition_passes"], "checkpoint backend or passes differ")
    require(metrics["gathering_rays_per_source"] == solver["number_of_gathering_rays_per_source"] and metrics["simulation_threads"] == solver["threads"], "checkpoint rays or threads differ")
    require(metrics["splitting"] is False and metrics["maximum_surface_interactions"] == solver["max_impacts"] and metrics["ray_tracer_precision"] == "Double", "checkpoint ray-tracer settings differ")
    require(metrics["source_count"] == 2 and metrics["geometry_body_count"] == acceptance[f"expected_{topology}_scene_body_count"] and metrics["geometry_face_count"] == acceptance[f"expected_{topology}_scene_face_count"] and metrics["geometry_triangle_count"] == acceptance[f"expected_{topology}_scene_triangle_count"], "checkpoint topology differs")
    require(metrics["total_errors"] <= acceptance["maximum_solver_errors"] and metrics["total_error_fraction"] <= acceptance["maximum_solver_error_fraction"], "checkpoint solver errors exceed the gate")
    simulation_name = f"V7_CAMERA_MATRIX_{case_id}_{state_id}"
    result_name = f"CAMERA_MATRIX_{case_id}_{state_id}"
    validate_html_provenance(html, simulation_name, result_name, expected_provenance, metrics)
    png_path = case_dir / "camera.png"
    png_pixels, png_header = png_rgb16(png_path)
    expected_png = {
        "path": repository_relative(png_path),
        "nonzero_pixel_count": int(np.count_nonzero(np.max(png_pixels, axis=2) > 0)),
        **png_header,
    }
    require(png_header == {"width_px": 612, "height_px": 512, "bit_depth": 16, "color_type": 2, "compression_method": 0, "filter_method": 0, "interlace_method": 0} and expected_png["nonzero_pixel_count"] > 0, "checkpoint PNG differs")
    require_exact_tree(record.get("png"), expected_png, "checkpoint PNG audit")
    hdr_path = case_dir / "camera.hdr"
    hdr = radiance_hdr_rgb(hdr_path)
    channel_delta = float(np.ptp(hdr.astype(np.float64), axis=2).max())
    expected_hdr = {"path": repository_relative(hdr_path), "integrated_signal": float(np.sum(hdr[:, :, 0], dtype=np.float64)), "maximum_channel_delta": channel_delta}
    require(hdr.shape == (512, 612, 3) and np.all(np.isfinite(hdr)) and channel_delta <= acceptance["maximum_monochromatic_hdr_channel_delta"], "checkpoint HDR differs")
    require_exact_tree(record.get("hdr_preview"), expected_hdr, "checkpoint HDR audit")
    xmp_path = case_dir / "camera.Irradiance.xmp"
    camera_xmp = case_dir / "camera.xmp"
    require_exact_tree(
        record.get("irradiance_xmp"),
        validate_xmp_file(xmp_path, "irradiance", f"{result_name}.Irradiance.xmp"),
        "checkpoint Irradiance XMP",
    )
    require_exact_tree(
        record.get("camera_xmp"),
        validate_xmp_file(camera_xmp, "camera", f"{result_name}.Irradiance.xmp"),
        "checkpoint camera XMP",
    )
    return xmp_path, metrics["main_seed_hex"]


def load_resume_prefix(
    audit_path: Path,
    artifact_dir: Path,
    prior: dict[str, Any],
    prior_hash: str,
    prior_raw_hash: str,
    static: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[Path], list[str], dict[str, Any]]:
    require(raw_sha256(audit_path) == prior_raw_hash, "resume audit changed before prefix verification")
    require_exact_tree(load_json(audit_path), prior, "resume audit after global verification")
    require(raw_sha256(audit_path) == prior_raw_hash, "resume audit changed during prefix verification")
    prior_cases = prior.get("case_results")
    if type(prior_cases) is not list:
        prior_cases = []
        invalid_reason = "case_results is not an array"
    else:
        invalid_reason = None
    completed: list[dict[str, Any]] = []
    xmp_paths: list[Path] = []
    seeds: list[str] = []
    seed_values: list[int] = []
    for solve_index, record in enumerate(prior_cases[:20]):
        try:
            xmp_path, seed = verify_case_checkpoint(record, solve_index, static, artifact_dir)
            _seed, seed_value = canonical_seed(seed)
            require(seed_value not in seed_values and seed_value not in static["anchor_seed_values"] and seed_value not in static["v8_seed_values"], "checkpoint seed is not numerically independent")
        except Exception as error:
            invalid_reason = f"solve {solve_index + 1}: {type(error).__name__}: {error}"
            break
        completed.append(record)
        xmp_paths.append(xmp_path)
        seeds.append(seed)
        seed_values.append(seed_value)
    discarded_count = max(0, len(prior_cases) - len(completed))
    return (
        completed,
        xmp_paths,
        seeds,
        {
            "prior_audit_sha256": prior_hash,
            "prior_execution_status": prior.get("execution_status"),
            "reused_completed_solve_count": len(completed),
            "discarded_suffix_record_count": discarded_count,
            "first_invalid_record_reason": invalid_reason,
            "policy": "exact verified contiguous prefix; first invalid record and all later records discarded",
        },
    )


def solve_case(
    static: dict[str, Any],
    case_index: int,
    detector_state: dict[str, Any],
    speos: Any,
    api: dict[str, Any],
    context_material_path: Path,
    case_dir: Path,
) -> dict[str, Any]:
    config = static["config"]
    case_id = CASE_IDS[case_index]
    state_id = detector_state["state_id"]
    source_bindings, detector_binding, provenance = material_provenance(
        static, case_index, detector_state
    )
    Project = api["Project"]
    SourceSurface = api["SourceSurface"]
    SensorCamera = api["SensorCamera"]
    SimulationInverse = api["SimulationInverse"]
    ProtoJob = api["ProtoJob"]
    MessageToDict = api["MessageToDict"]
    project = None
    primary_error: BaseException | None = None
    try:
        project = Project(speos=speos, path=static["context_glb"])
        require(project.root_part is not None, "TT03 context GLB import produced no root part")
        context_bodies, context_summary = anchor.imported_context(project.root_part)
        require_exact_tree(
            context_summary,
            static["anchor_audit"]["case_results"][0]["context_import"],
            f"{case_id}/{state_id} imported context",
        )
        context_property = project.create_optical_property(name="OP_CONTEXT_BLACK")
        context_property.set_volume_none()
        context_property.set_surface_library().file_uri = context_material_path
        context_property.geometries = context_bodies
        context_property.commit()
        target_body = anchor.add_mesh_body(
            project.root_part,
            "TARGET_PROCEDURAL_NBK7",
            static["target_geometry"],
        )
        source_faces = []
        source_polarizer_faces = []
        source_polarizer_centers = []
        experiment = static["anchor_evidence"]["polarization_config"]["experiment"]
        for frame, binding in zip(static["source_frames"], source_bindings, strict=True):
            launch_center = frame["center"] + float(static["spots"]["numerical_launch_offset_mm"]) * frame["normal"]
            source_faces.append(
                anchor.add_rectangle_source_face(
                    project.root_part,
                    frame["feature_name"],
                    launch_center,
                    frame["normal"],
                    static["spots"]["emitting_face_mm"],
                )
            )
            polarizer_center = frame["center"] + float(experiment["polarizer_center_offset_from_source_datum_mm"]) * frame["normal"]
            source_polarizer_centers.append(polarizer_center)
            source_polarizer_faces.append(
                anchor.add_oriented_rectangle(
                    project.root_part,
                    binding.geometry_stem,
                    polarizer_center,
                    frame["x_axis"],
                    frame["y_axis"],
                    frame["normal"],
                    experiment["polarizer_size_mm"],
                )
            )
        camera_config = static["camera_config"]
        camera_origin = np.asarray(camera_config["origin_world_mm"], dtype=float)
        camera_x = anchor.normalized(camera_config["axis_x_world"])
        camera_y = anchor.normalized(camera_config["axis_y_world"])
        camera_z = anchor.normalized(camera_config["axis_z_world"])
        analyzer_center = camera_origin + float(static["glass_config"]["detector_analyzer"]["plane_center_offset_scene_side_mm"]) * camera_z
        detector_face = None
        if state_id != "NONE":
            require(detector_binding is not None, f"{state_id} detector binding is missing")
            detector_face = anchor.add_oriented_rectangle(
                project.root_part,
                detector_binding.geometry_stem,
                analyzer_center,
                camera_x,
                camera_y,
                camera_z,
                static["glass_config"]["detector_analyzer"]["plane_size_mm"],
            )
        project.root_part.commit()
        target_property = project.create_optical_property(name="OP_MAT_GLASS_NBK7_500NM")
        target_property.set_surface_opticalpolished()
        target_volume = target_property.set_volume_optic()
        target_volume.index = float(experiment["nbk7_refractive_index"])
        target_volume.absorption = float(experiment["nbk7_bulk_absorption_per_mm"])
        target_property.geometries = [target_body]
        target_property.commit()
        for frame, face, center, binding in zip(
            static["source_frames"],
            source_polarizer_faces,
            source_polarizer_centers,
            source_bindings,
            strict=True,
        ):
            anchor.configure_polarizer(
                project=project,
                face=face,
                name=f"OP_{binding.geometry_stem}",
                center=center,
                x_axis=frame["x_axis"],
                y_axis=frame["y_axis"],
                normal=frame["normal"],
                size_mm=experiment["polarizer_size_mm"],
                plugin_path=static["installed_paths"]["plugin_sop"],
                parameter_path=binding.parameter_path,
                mapping_rotation_deg=float(binding.mapping_rotation_deg),
            )
        if detector_face is not None:
            require(detector_binding is not None, f"{state_id} detector binding is missing")
            anchor.configure_polarizer(
                project=project,
                face=detector_face,
                name=f"OP_{detector_binding.geometry_stem}",
                center=analyzer_center,
                x_axis=camera_x,
                y_axis=camera_y,
                normal=camera_z,
                size_mm=static["glass_config"]["detector_analyzer"]["plane_size_mm"],
                plugin_path=static["installed_paths"]["plugin_sop"],
                parameter_path=detector_binding.parameter_path,
                mapping_rotation_deg=float(detector_binding.mapping_rotation_deg),
            )
        sources = []
        for frame, source_face in zip(static["source_frames"], source_faces, strict=True):
            source = project.create_source(name=frame["feature_name"], feature_type=SourceSurface)
            source.set_exitance_constant().geometries = [(source_face, False)]
            source.flux.set_radiant()
            source.flux.value = float(experiment["source_radiant_flux_each_w"])
            source.spectrum.set_library().file_uri = static["glass_dependencies"]["source_spectrum"]
            intensity = source.intensity.set_cos()
            intensity.n = static["source_exponent"]
            intensity.total_angle = float(static["spots"]["total_angle_deg"])
            source.commit()
            sources.append(source)
        result_name = f"CAMERA_MATRIX_{case_id}_{state_id}"
        camera = project.create_sensor(name=result_name, feature_type=SensorCamera)
        camera.distortion_file_uri = static["glass_dependencies"]["camera_distortion"]
        camera.focal_length = float(camera_config["field_matched_focal_length_mm"])
        camera.imager_distance = float(camera_config["field_matched_focal_length_mm"])
        camera.f_number = float(camera_config["f_number"])
        camera.horz_pixel = int(camera_config["render_resolution_px"][0])
        camera.vert_pixel = int(camera_config["render_resolution_px"][1])
        camera.width = float(camera_config["active_raster_mm"][0])
        camera.height = float(camera_config["active_raster_mm"][1])
        camera.axis_system = [
            *camera_origin.tolist(),
            *camera_x.tolist(),
            *(-camera_y).tolist(),
            *(-camera_z).tolist(),
        ]
        photometric = camera.set_mode_photometric()
        photometric.acquisition_integration = float(camera_config["acquisition_integration_s"])
        photometric.gamma_correction = float(camera_config["gamma"])
        photometric.set_png_bits_16()
        photometric.set_layer_type_source()
        photometric.set_mode_monochromatic(static["glass_dependencies"]["camera_sensitivity"])
        wavelength_range = photometric.set_wavelengths_range()
        wavelength_range.start = 499.0
        wavelength_range.end = 501.0
        wavelength_range.sampling = 3
        camera.result_file_name = result_name
        camera.commit()
        simulation = project.create_simulation(
            name=f"V7_CAMERA_MATRIX_{case_id}_{state_id}",
            feature_type=SimulationInverse,
        )
        simulation.source_paths = sources
        simulation.sensor_paths = [camera]
        simulation.stop_condition_passes_number = int(config["solver"]["stop_condition_passes"])
        simulation.number_of_gathering_rays_per_source = int(config["solver"]["number_of_gathering_rays_per_source"])
        simulation.splitting = bool(config["solver"]["splitting"])
        simulation.max_impact = int(config["solver"]["max_impacts"])
        simulation.commit()
        results = simulation.compute_CPU(threads_number=int(config["solver"]["threads"]))
        require(simulation.job_link is not None, f"{case_id}/{state_id} returned without a job link")
        job_state = ProtoJob.State.Name(simulation.job_link.get_state().state)
        if job_state != "FINISHED":
            job_error = MessageToDict(simulation.job_link.get_error(), preserving_proto_field_name=True)
            raise RuntimeError(f"{case_id}/{state_id} ended in state {job_state}: {job_error}")
        paths = anchor.copy_case_results(results, case_dir)
        metrics = anchor.inverse_solver_report_metrics(paths["html"])
        html = paths["html"].read_text(encoding="utf-8")
        seed, _seed_value = canonical_seed_from_html(html)
        require(metrics["main_seed_hex"] == seed, f"{case_id}/{state_id} solver seed parser differs")
        topology = "baseline" if state_id == "NONE" else "analyzer"
        acceptance, solver = config["acceptance"], config["solver"]
        require(metrics["compute_backend"] == "cpu" and metrics["passes"] == solver["stop_condition_passes"], f"{case_id}/{state_id} backend or passes differ")
        require(metrics["gathering_rays_per_source"] == solver["number_of_gathering_rays_per_source"] and metrics["simulation_threads"] == solver["threads"], f"{case_id}/{state_id} rays or threads differ")
        require(metrics["splitting"] is False and metrics["maximum_surface_interactions"] == solver["max_impacts"] and metrics["ray_tracer_precision"] == "Double", f"{case_id}/{state_id} ray-tracer settings differ")
        require(metrics["source_count"] == 2 and metrics["geometry_body_count"] == acceptance[f"expected_{topology}_scene_body_count"] and metrics["geometry_face_count"] == acceptance[f"expected_{topology}_scene_face_count"] and metrics["geometry_triangle_count"] == acceptance[f"expected_{topology}_scene_triangle_count"], f"{case_id}/{state_id} topology differs")
        require(metrics["total_errors"] <= acceptance["maximum_solver_errors"] and metrics["total_error_fraction"] <= acceptance["maximum_solver_error_fraction"], f"{case_id}/{state_id} solver errors exceed the gate")
        png_pixels, png_header = png_rgb16(paths["png"])
        require(png_header == {"width_px": 612, "height_px": 512, "bit_depth": 16, "color_type": 2, "compression_method": 0, "filter_method": 0, "interlace_method": 0}, f"{case_id}/{state_id} PNG differs")
        hdr = radiance_hdr_rgb(paths["hdr"])
        channel_delta = float(np.ptp(hdr.astype(np.float64), axis=2).max())
        require(hdr.shape == (512, 612, 3) and np.all(np.isfinite(hdr)) and channel_delta <= acceptance["maximum_monochromatic_hdr_channel_delta"], f"{case_id}/{state_id} HDR differs")
        validate_html_provenance(
            html,
            f"V7_CAMERA_MATRIX_{case_id}_{state_id}",
            result_name,
            provenance,
            metrics,
        )
        camera_xmp = validate_xmp_file(
            paths["camera_xmp"], "camera", f"{result_name}.Irradiance.xmp"
        )
        irradiance_xmp = validate_xmp_file(
            paths["irradiance_xmp"],
            "irradiance",
            f"{result_name}.Irradiance.xmp",
        )
        kinds = ("irradiance_xmp", "camera_xmp", "hdr", "png", "html")
        suffixes = {"irradiance_xmp": "irradiance_xmp", "camera_xmp": "camera_xmp", "hdr": "hdr", "png": "png", "html": "solver_html"}
        artifacts = [
            artifact_metadata(paths[kind], f"matrix_{case_index:02d}_{state_id.lower()}_{suffixes[kind]}")
            for kind in kinds
        ]
        return {
            "solver_job_state": job_state,
            "context_import": context_summary,
            "png": {
                "path": repository_relative(paths["png"]),
                "nonzero_pixel_count": int(np.count_nonzero(np.max(png_pixels, axis=2) > 0)),
                **png_header,
            },
            "hdr_preview": {
                "path": repository_relative(paths["hdr"]),
                "integrated_signal": float(np.sum(hdr[:, :, 0], dtype=np.float64)),
                "maximum_channel_delta": channel_delta,
            },
            "irradiance_xmp": {
                **irradiance_xmp,
            },
            "camera_xmp": camera_xmp,
            "solver_report": metrics,
            "material_provenance": provenance,
            "artifacts": artifacts,
            "xmp_path": paths["irradiance_xmp"],
        }
    except BaseException as error:
        primary_error = error
        raise
    finally:
        if project is not None:
            try:
                project.delete()
            except BaseException as cleanup_error:
                if primary_error is None:
                    raise
                if hasattr(primary_error, "add_note"):
                    primary_error.add_note(
                        "project cleanup also failed: " + exception_text(cleanup_error)
                    )


def run_production(
    static: dict[str, Any], args: argparse.Namespace, lock_record: dict[str, Any]
) -> int:
    config = static["config"]
    output = config["outputs"]
    audit_path = repository_path(output["audit"], "audit")
    validation_path = repository_path(output["validation"], "validation")
    artifact_dir = repository_path(output["artifact_directory"], "artifact directory")
    require(audit_path == DEFAULT_AUDIT.resolve(), "configured audit path differs")
    require(validation_path == DEFAULT_VALIDATION.resolve(), "configured validation path differs")
    require(artifact_dir == DEFAULT_ARTIFACT_DIRECTORY.resolve(), "configured artifact path differs")
    report = initial_report(static, lock_record)
    report["software"] = {
        "ansys_release": config["ansys_release"],
        "ansys_speos_core_version": None,
        "solver_python": platform.python_version(),
        "solver_python_executable": sys.executable,
        "python_implementation": platform.python_implementation(),
        "architecture_bits": struct.calcsize("P") * 8,
        "numpy": np.__version__,
        "zlib_compile_version": zlib.ZLIB_VERSION,
        "zlib_runtime_version": zlib.ZLIB_RUNTIME_VERSION,
        "viewer_python": str(static["viewer_python"]),
        "final_npz_serializer": {
            "container": "ZIP_DEFLATED",
            "compresslevel": 9,
            "member_timestamp": [1980, 1, 1, 0, 0, 0],
            "member_create_system": 3,
            "member_mode_octal": "0600",
            "numpy_save_allow_pickle": False,
        },
    }
    started = time.time()
    speos = None
    caught: BaseException | None = None
    audit_writable = False
    xmp_paths: list[Path] = []
    seeds: list[str] = []
    try:
        existing_audit: dict[str, Any] | None = None
        prior_audit_hash: str | None = None
        prior_audit_raw_hash: str | None = None
        if audit_path.exists() or audit_path.is_symlink():
            require(audit_path.is_file() and not audit_path.is_symlink(), "existing matrix audit is not a real file")
            if args.resume:
                existing_audit, prior_audit_hash, prior_audit_raw_hash = (
                    load_verified_resume_audit(audit_path, report)
                )
            else:
                existing_audit = load_json(audit_path)
                require(existing_audit.get("execution_status") != "passed", "passed matrix evidence exists and cannot be overwritten")
        if args.resume:
            require(existing_audit is not None, "--resume requires an incomplete audit")
        else:
            require(
                args.overwrite
                or (existing_audit is None and not artifact_dir.exists() and not artifact_dir.is_symlink()),
                "an incomplete matrix attempt exists; use --resume or --overwrite",
            )
            audit_writable = True

        # Resume bindings are verified before imports; incompatible audits remain untouched.
        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.simple_scattering_surface import (
            SimpleScatteringMode,
            SimpleScatteringSurfaceFile,
        )
        from ansys.speos.core.kernel.job import ProtoJob
        from ansys.speos.core.sensor import SensorCamera
        from ansys.speos.core.simulation import SimulationInverse
        from ansys.speos.core.source import SourceSurface
        from google.protobuf.json_format import MessageToDict

        report["software"]["ansys_speos_core_version"] = core.__version__
        if args.resume:
            require(
                existing_audit is not None
                and prior_audit_hash is not None
                and prior_audit_raw_hash is not None,
                "verified resume audit binding is unavailable",
            )
            verify_resume_runtime_binding(existing_audit, report)
            require(
                artifact_dir.is_dir() and not artifact_dir.is_symlink(),
                "--resume requires a real artifact directory",
            )
            completed, xmp_paths, seeds, resume_record = load_resume_prefix(
                audit_path,
                artifact_dir,
                existing_audit,
                prior_audit_hash,
                prior_audit_raw_hash,
                static,
            )
            report["case_results"] = completed
            report["last_completed_stage"] = existing_audit["last_completed_stage"]
            report["resume"] = resume_record
            audit_writable = True

        remove_configured_path(
            report, audit_path.with_name(audit_path.name + ".tmp")
        )
        remove_configured_path(
            report, validation_path.with_name(validation_path.name + ".tmp")
        )
        remove_configured_path(report, validation_path)
        if not args.resume:
            if (
                args.overwrite
                and artifact_dir.is_dir()
                and not artifact_dir.is_symlink()
            ):
                remove_configured_path(
                    report,
                    final_npz_stage_path(
                        artifact_dir / output["final_npz"]
                    ),
                )
            remove_configured_path(report, artifact_dir, directory=True)

        artifact_dir.mkdir(parents=True, exist_ok=True)
        materials_dir = artifact_dir / "materials"
        materials_dir.mkdir(exist_ok=True)
        cases_dir = artifact_dir / "cases"
        cases_dir.mkdir(exist_ok=True)
        require(
            not materials_dir.is_symlink() and not cases_dir.is_symlink(),
            "package subdirectories must not be symbolic links",
        )
        context_material_path = artifact_dir / output["context_material"]
        if args.resume:
            require(
                context_material_path.is_file()
                and not context_material_path.is_symlink()
                and context_material_path.read_bytes() == CONTEXT_MATERIAL_BYTES,
                "resume context material differs",
            )
        else:
            SimpleScatteringSurfaceFile(
                description="PolyCamera source-layer anchor context black absorber",
                mode=SimpleScatteringMode.reflection,
                absorption=100.0,
                lambertian=0.0,
                gaussian=0.0,
            ).save(context_material_path)
        require(context_material_path.read_bytes() == CONTEXT_MATERIAL_BYTES, "context material bytes differ")
        context_snapshot = add_asset_snapshot(
            report, "package:context_material", context_material_path
        )
        require(
            context_snapshot["file_size"] == len(CONTEXT_MATERIAL_BYTES)
            and context_snapshot["sha256"]
            == hashlib.sha256(CONTEXT_MATERIAL_BYTES).hexdigest(),
            "snapshotted context material bytes differ",
        )
        seed_values = [canonical_seed(seed)[1] for seed in seeds]
        report["execution_status"] = "running"
        report["last_completed_stage"] = "resume_prefix_validated" if args.resume else "context_material_written"
        write_json(audit_path, report)
        pending_start = len(report["case_results"])
        if pending_start < 20:
            speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
            report["last_completed_stage"] = "rpc_launched"
            write_json(audit_path, report)
        api = {
            "Project": Project,
            "SourceSurface": SourceSurface,
            "SensorCamera": SensorCamera,
            "SimulationInverse": SimulationInverse,
            "ProtoJob": ProtoJob,
            "MessageToDict": MessageToDict,
        }
        for solve_index in range(pending_start, 20):
            case_index, state_index = divmod(solve_index, 5)
            case_id, state_id = CASE_IDS[case_index], DETECTOR_STATE_IDS[state_index]
            detector_state = config["detector_states"][state_index]
            case_dir = cases_dir / case_id / state_id
            require_no_symbolic_components(case_dir, artifact_dir, "solve case directory")
            if case_dir.exists() or case_dir.is_symlink():
                remove_configured_path(report, case_dir, directory=True)
            case_dir.mkdir(parents=True)
            case_started = time.time()
            case_error: BaseException | None = None
            case_record: dict[str, Any] = {
                "solve_ordinal": solve_index + 1,
                "case_index": case_index,
                "polarization_case_id": case_id,
                "source_polarizer_angles_deg": list(SOURCE_POLARIZER_ANGLES_DEG[case_index]),
                "detector_state_index": state_index,
                "detector_state_id": state_id,
                "camera_angle_deg": config["expected_detector_state_to_camera_angle_deg"].get(state_id),
                "execution_status": "not_run",
                "source_feature_names": list(SOURCE_FEATURE_NAMES),
                "camera_layer_configuration": {
                    "mode_id": "BY_SOURCE",
                    "sensor_api_method": "set_layer_type_source",
                },
                "artifacts": [],
            }
            try:
                with checked_asset_phase(report, f"solve_{solve_index + 1:02d}"):
                    result = solve_case(
                        static,
                        case_index,
                        detector_state,
                        speos,
                        api,
                        context_material_path,
                        case_dir,
                    )
                xmp_path = result.pop("xmp_path")
                seed = result["solver_report"]["main_seed_hex"]
                canonical, seed_value = canonical_seed(seed)
                require(canonical == seed, f"{case_id}/{state_id} seed is not canonical")
                require(seed_value not in seed_values, f"{case_id}/{state_id} reused a matrix seed")
                require(seed_value not in static["anchor_seed_values"], f"{case_id}/{state_id} overlaps an anchor seed")
                require(seed_value not in static["v8_seed_values"], f"{case_id}/{state_id} overlaps a v8 seed")
                case_record.update(result)
                case_record["execution_status"] = "completed"
                xmp_paths.append(xmp_path)
                seeds.append(seed)
                seed_values.append(seed_value)
            except BaseException as error:
                case_error = error
                case_record["execution_status"] = "failed"
                case_record["error"] = exception_text(error)
                raise
            finally:
                case_record["duration_seconds"] = max(
                    0.001, round(time.time() - case_started, 3)
                )
                report["case_results"].append(case_record)
                report["last_completed_stage"] = f"solve_{solve_index + 1:02d}_checkpointed"
                try:
                    write_json(audit_path, report)
                except BaseException as checkpoint_error:
                    if case_error is None:
                        raise
                    if hasattr(case_error, "add_note"):
                        case_error.add_note(
                            "case checkpoint write also failed: "
                            + exception_text(checkpoint_error)
                        )
            print(f"[{solve_index + 1:02d}/20 {case_id}/{state_id}] completed", flush=True)
        require(len(report["case_results"]) == len(xmp_paths) == len(seeds) == len(seed_values) == 20, "exactly 20 solves did not complete")
        require(len(set(seed_values)) == 20 and set(seed_values).isdisjoint(static["anchor_seed_values"]) and set(seed_values).isdisjoint(static["v8_seed_values"]), "matrix numeric seed independence differs")
        report["solver_seed_validation"] = {
            "new_seed_by_case_and_detector_state": {
                case_id: dict(zip(DETECTOR_STATE_IDS, seeds[index * 5 : index * 5 + 5], strict=True))
                for index, case_id in enumerate(CASE_IDS)
            },
            "anchor_reference_seeds": sorted(static["anchor_seeds"]),
            "v8_reference_seeds": sorted(static["v8_seeds"]),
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
            "anchor_reference_seed_uint64": sorted(static["anchor_seed_values"]),
            "v8_reference_seed_uint64": sorted(static["v8_seed_values"]),
            "canonical_lowercase_hex": True,
            "single_main_seed_occurrence_per_report": True,
            "new_seeds_unique": True,
            "new_seeds_disjoint_from_anchor": True,
            "new_seeds_disjoint_from_v8": True,
        }
        report["last_completed_stage"] = "twenty_unique_solves_completed"
        write_json(audit_path, report)
        if speos is not None:
            speos.close()
            speos = None

        raw_path = artifact_dir / output["extractor_npz"]
        summary_path = artifact_dir / output["extractor_summary"]
        extraction_overwrite = bool(args.resume or args.overwrite)
        command = [
            str(static["viewer_python"]),
            str(static["implementations"]["matrix_extractor"]),
            *[str(path) for path in xmp_paths],
            "--config",
            str(static["config_path"]),
            "--single-case-extractor",
            str(static["dependencies"]["anchor_extractor"]),
            "--npz-output",
            str(raw_path),
            "--summary-output",
            str(summary_path),
            "--viewer-directory",
            str(static["viewer_directory"]),
        ]
        if extraction_overwrite:
            command.append("--overwrite")
        with checked_asset_phase(report, "matrix_extractor_publication"):
            extraction = subprocess.run(
                command,
                cwd=REPO_ROOT,
                env=controlled_environment(config),
                capture_output=True,
                text=True,
                timeout=5400,
                check=False,
            )
        report["matrix_extraction"] = {
            "invocation_count": 1,
            "command": command,
            "timeout_seconds": 5400,
            "overwrite_requested": extraction_overwrite,
            "environment_passthrough_names": config["extractor_contract"]["subprocess_environment_passthrough"],
            "environment_overrides": config["extractor_contract"]["subprocess_environment_overrides"],
            "return_code": extraction.returncode,
            "stdout": extraction.stdout.strip(),
            "stderr": extraction.stderr.strip(),
            "raw_npz_sha256": sha256(raw_path) if raw_path.is_file() else None,
            "summary_sha256": sha256(summary_path) if summary_path.is_file() else None,
        }
        require(extraction.returncode == 0 and raw_path.is_file() and summary_path.is_file(), "matrix extraction failed: " + (extraction.stderr.strip() or extraction.stdout.strip()))
        summary = load_json(summary_path)
        matrix_extractor.validate_extraction_summary(summary, config)
        require(summary["implementation"]["sha256"] == EXPECTED_EXTRACTOR_SHA256, "extraction summary implementation differs")
        require(summary["validated_implementations"]["runner"]["sha256"] == EXPECTED_RUNNER_SHA256, "extraction summary runner binding differs")
        require(summary["validated_implementations"]["validator"]["sha256"] == static["implementation_hashes"]["validator"], "extraction summary validator binding differs")
        require(summary["inputs"] and [record["path"] for record in summary["inputs"]] == [repository_relative(path) for path in xmp_paths], "extraction summary input order differs")
        raw = load_npz(raw_path, RAW_FIELDS, "raw matrix NPZ")
        matrix_extractor.validate_matrix_arrays(raw, [repository_relative(path) for path in xmp_paths])
        final_arrays, raw_validation = derive_final_arrays(
            raw, static["anchor_stack"], static["anchor_final"], config
        )
        quantitative = quantitative_report(final_arrays, raw, raw_validation)
        require(all(quantitative["acceptance_gates"].values()), "one or more matrix acceptance gates failed")
        final_path = artifact_dir / output["final_npz"]
        if args.resume or args.overwrite:
            remove_configured_path(report, final_npz_stage_path(final_path))
        with checked_asset_phase(report, "final_npz_publication"):
            write_deterministic_npz(final_path, final_arrays)
        report["quantitative_validation"] = quantitative
        report["final_npz"] = {
            "path": repository_relative(final_path),
            "sha256": sha256(final_path),
            "field_names": list(FINAL_FIELDS),
            "field_count": 39,
            "raw_source_maps_duplicated": False,
        }
        expected_inventory = [record["path"] for record in output["package_inventory"]]
        observed_inventory = sorted(
            path.relative_to(artifact_dir).as_posix()
            for path in artifact_dir.rglob("*")
            if path.is_file()
        )
        require(observed_inventory == sorted(expected_inventory) and len(observed_inventory) == 104, "exact 104-file package inventory differs")
        report["artifacts"] = [
            artifact_metadata(artifact_dir / record["path"], record["role"])
            for record in output["package_inventory"]
        ]
        tree_hash = package_tree_hash(artifact_dir, observed_inventory)
        report["package"] = {
            "path": repository_relative(artifact_dir),
            "file_count": 104,
            "inventory": observed_inventory,
            "tree_sha256": tree_hash,
            "tree_hash_convention": TREE_HASH_CONVENTION,
        }
        report["execution_status"] = "passed"
        report["last_completed_stage"] = TERMINAL_STAGE
    except BaseException as error:
        caught = error
        report["execution_status"] = "failed"
        report["failures"].append(exception_text(error))
    finally:
        if speos is not None:
            try:
                speos.close()
            except BaseException as cleanup_error:
                report["rpc_cleanup_error"] = exception_text(cleanup_error)
                report["execution_status"] = "failed"
                if caught is None:
                    caught = cleanup_error
                    report["failures"].append(exception_text(cleanup_error))
                elif hasattr(caught, "add_note"):
                    caught.add_note(
                        "RPC cleanup also failed: " + exception_text(cleanup_error)
                    )
        report["duration_seconds"] = max(0.001, round(time.time() - started, 3))
        if audit_writable:
            try:
                recheck_assets(report, "before_final_audit_publication")
            except BaseException as integrity_error:
                report["asset_integrity"]["final_status"] = "failed"
                report["execution_status"] = "failed"
                report["last_completed_stage"] = "final_audit_asset_recheck_failed"
                report["failures"].append(exception_text(integrity_error))
                if caught is None:
                    caught = integrity_error
                elif hasattr(caught, "add_note"):
                    caught.add_note(
                        "final asset recheck also failed: "
                        + exception_text(integrity_error)
                    )
            else:
                report["asset_integrity"]["final_status"] = (
                    "passed"
                    if all(
                        record.get("status") == "passed"
                        for record in report["asset_integrity"]["checks"]
                    )
                    else "failed"
                )
            try:
                write_json(audit_path, report)
            except BaseException as write_error:
                if caught is None:
                    caught = write_error
                elif hasattr(caught, "add_note"):
                    caught.add_note(
                        "final audit write also failed: " + exception_text(write_error)
                    )
    if caught is not None:
        raise caught
    print(json.dumps({"status": report["execution_status"], "audit": str(audit_path)}, sort_keys=True))
    return 0


def self_test() -> None:
    def expect_failure(action: Any, text: str) -> None:
        try:
            action()
        except (RuntimeError, ValueError) as error:
            require(text in str(error), f"self-test failure text differs: {error}")
        else:
            raise RuntimeError(f"self-test mutation unexpectedly passed: {text}")

    states = np.zeros((5, 2, 3), dtype=np.float32)
    states[3] = np.float32(4.0)
    states[2] = np.float32(3.0)
    states[1] = np.float32(2.0)
    states[4] = np.float32(1.0)
    s0, s1, s2 = _stokes_from_state_maps(states)
    require(np.array_equal(s0, np.full((2, 3), 5.0, dtype=np.float32)), "self-test S0 differs")
    require(np.array_equal(s1, np.full((2, 3), 2.0, dtype=np.float32)), "self-test S1 differs")
    require(np.array_equal(s2, np.full((2, 3), 2.0, dtype=np.float32)), "self-test S2 differs")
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
    require(canonical_seed("0xff") == ("0xff", 255), "self-test canonical seed differs")
    for invalid in ("0x00ff", "0xFF", "ff"):
        try:
            canonical_seed(invalid)
        except RuntimeError:
            pass
        else:
            raise RuntimeError(f"self-test invalid seed passed: {invalid}")
    require(
        not exact_tree_equal({"angle": False}, {"angle": 0})
        and not exact_tree_equal({"index": 0.0}, {"index": 0}),
        "self-test exact checkpoint typing differs",
    )
    with tempfile.TemporaryDirectory(prefix="polycamera-matrix-selftest-") as temporary_root:
        temporary = Path(temporary_root)
        current_binding = {
            key: {"binding": key} for key in RESUME_GLOBAL_EXACT_FIELDS
        }
        current_binding["input_sha256"] = {
            "implementation_files": {
                "runner": "current-runner",
                "validator": "current-validator",
            }
        }
        current_binding["whole_run_cleanup"] = {
            "configured_paths": ["configured-output"],
            "removed_paths": [],
            "policy": "fixed cleanup policy",
        }
        current_binding["software"] = {
            "ansys_speos_core_version": None,
            "solver_python": "3.10.0",
            "final_npz_serializer": {"compresslevel": 9},
        }
        incompatible = json.loads(json.dumps(current_binding))
        incompatible.update(
            {
                "execution_status": "failed",
                "last_completed_stage": "solve_01_checkpointed",
                "case_results": [{"solve_ordinal": 1}],
                "failures": ["old failure"],
            }
        )
        incompatible["software"]["ansys_speos_core_version"] = "2026.1.0"
        incompatible["input_sha256"]["implementation_files"] = {
            "runner": "old-runner",
            "validator": "old-validator",
        }
        incompatible_path = temporary / "incompatible-audit.json"
        incompatible_bytes = (
            json.dumps(incompatible, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        incompatible_path.write_bytes(incompatible_bytes)
        for _attempt in range(2):
            expect_failure(
                lambda: load_verified_resume_audit(
                    incompatible_path, current_binding
                ),
                "resume audit input_sha256 differs",
            )
            require(
                incompatible_path.read_bytes() == incompatible_bytes,
                "self-test incompatible resume audit was rewritten",
            )
        require(
            load_json(incompatible_path)["input_sha256"]["implementation_files"]
            == {"runner": "old-runner", "validator": "old-validator"},
            "self-test incompatible resume audit became resumable",
        )

        compatible = json.loads(json.dumps(incompatible))
        compatible["input_sha256"] = current_binding["input_sha256"]
        compatible_path = temporary / "compatible-audit.json"
        compatible_path.write_text(
            json.dumps(compatible, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        verified, _normalized_hash, _raw_hash = load_verified_resume_audit(
            compatible_path, current_binding
        )
        current_runtime = json.loads(json.dumps(current_binding))
        current_runtime["software"]["ansys_speos_core_version"] = "2026.1.0"
        verify_resume_runtime_binding(verified, current_runtime)
        resumed_report = {
            "case_results": verified["case_results"],
            "last_completed_stage": verified["last_completed_stage"],
        }
        require_exact_tree(
            resumed_report,
            {
                "case_results": [{"solve_ordinal": 1}],
                "last_completed_stage": "solve_01_checkpointed",
            },
            "self-test preserved verified resume checkpoint",
        )

        final_path = temporary / "matrix.npz"
        stage_path = final_npz_stage_path(final_path)
        cleanup_report = {
            "whole_run_cleanup": {
                "configured_paths": [str(stage_path.resolve())],
                "removed_paths": [],
            }
        }
        stage_path.write_bytes(b"stale-stage")
        remove_configured_path(cleanup_report, stage_path)
        require(
            not stage_path.exists()
            and cleanup_report["whole_run_cleanup"]["removed_paths"]
            == [str(stage_path.resolve())],
            "self-test deterministic stale-stage recovery differs",
        )
        synthetic_final = {
            name: np.asarray([index], dtype=np.int16)
            for index, name in enumerate(FINAL_FIELDS)
        }
        write_deterministic_npz(final_path, synthetic_final)
        first_publication = final_path.read_bytes()
        write_deterministic_npz(final_path, synthetic_final)
        require(
            first_publication == final_path.read_bytes()
            and not stage_path.exists()
            and tuple(load_npz(final_path, FINAL_FIELDS, "self-test final NPZ"))
            == FINAL_FIELDS,
            "self-test deterministic final-NPZ publication differs",
        )
        stage_path.mkdir()
        expect_failure(
            lambda: remove_configured_path(cleanup_report, stage_path),
            "not a real file",
        )

        context_path = temporary / "context.simplescattering"
        context_path.write_bytes(CONTEXT_MATERIAL_BYTES)
        integrity_report = {
            "asset_integrity": {"snapshots": {}, "checks": []}
        }
        add_asset_snapshot(
            integrity_report, "package:context_material", context_path
        )
        recheck_assets(integrity_report, "self_test_context_before_mutation")
        context_path.write_bytes(CONTEXT_MATERIAL_BYTES + b"mutation")
        expect_failure(
            lambda: recheck_assets(
                integrity_report, "self_test_context_after_mutation"
            ),
            "solve-consumed asset changed: package:context_material",
        )
    lock_path, lock_record = whole_run_lock_record()
    require(
        lock_path == independent_validator.whole_run_lock_path()
        and lock_record["binding_sha256"] in lock_path.name
        and DEFAULT_ARTIFACT_DIRECTORY.resolve()
        not in (lock_path, *lock_path.parents),
        "self-test cooperative whole-run lock differs",
    )
    fixture_root = (
        RESULTS_ROOT / "v7_camera_source_layer_anchor_v1" / "cases"
    )
    fixture = (
        fixture_root / "NONE"
    )
    fixture_png, fixture_header = png_rgb16(fixture / "camera.png")
    fixture_hdr = radiance_hdr_rgb(fixture / "camera.hdr")
    require(
        fixture_png.shape == fixture_hdr.shape == (512, 612, 3)
        and fixture_header["bit_depth"] == 16,
        "self-test frozen native artifact fixtures differ",
    )
    fixture_directories = sorted(path for path in fixture_root.iterdir() if path.is_dir())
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
            fixture / "camera.xmp",
            "camera",
            "CAMERA_SOURCE_LAYER_ANCHOR_DA000.Irradiance.xmp",
        ),
        "embedded Filename differs",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--overwrite", action="store_true", help="replace an incomplete matrix attempt")
    mode.add_argument("--resume", action="store_true", help="reuse only the exact verified contiguous solve prefix")
    mode.add_argument("--preflight-only", action="store_true", help="run read-only static checks without importing Speos")
    mode.add_argument("--self-test", action="store_true", help="run artifact-free pure-function tests")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        print(json.dumps({"status": "self_test_passed"}, sort_keys=True))
        return 0
    config_path = args.config.resolve()
    if config_path != DEFAULT_CONFIG.resolve():
        parser.error("this preregistered runner accepts only its dedicated v1 config")
    if args.preflight_only:
        static_preflight(config_path)
        print(
            json.dumps(
                {
                    "status": "preflight_passed",
                    "mode": "read_only_static",
                    "ansys_speos_imported": False,
                    "rpc_or_license_contacted": False,
                },
                sort_keys=True,
            )
        )
        return 0
    with whole_run_lock() as lock_record:
        static = static_preflight(config_path)
        return run_production(static, args, lock_record)


if __name__ == "__main__":
    raise SystemExit(main())
