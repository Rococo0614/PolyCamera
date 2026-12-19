#!/usr/bin/env python3
"""Build and verify fixed/rotating v7 context meshes for the L0 matrix."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
from typing import Any

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path(__file__).parent / "speos" / "v7_l0_matrix_run_config_v1.json"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
STL_DTYPE = np.dtype(
    [("normal", "<f4", (3,)), ("vertices", "<f4", (3, 3)), ("attribute", "<u2")]
)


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


def repository_relative(path: Path, label: str) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT)
    except ValueError as exc:
        raise ValueError(f"{label} must be inside the repository: {path}") from exc
    return str(relative).replace("\\", "/")


def binary_stl_records(path: Path) -> np.ndarray:
    data = path.read_bytes()
    if len(data) < 84:
        raise ValueError(f"binary STL is too short: {path}")
    triangle_count = struct.unpack_from("<I", data, 80)[0]
    if len(data) != 84 + 50 * triangle_count:
        raise ValueError(f"binary STL length mismatch: {path}")
    return np.frombuffer(data, dtype=STL_DTYPE, count=triangle_count, offset=84).copy()


def write_binary_stl(path: Path, records: np.ndarray, label: str) -> None:
    header = label.encode("ascii", errors="strict")[:80].ljust(80, b"\x00")
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(header)
        stream.write(struct.pack("<I", len(records)))
        stream.write(records.astype(STL_DTYPE, copy=False).tobytes())
    temporary.replace(path)


def transformed_records(records: np.ndarray, transform: np.ndarray) -> np.ndarray:
    result = records.copy()
    vertices = records["vertices"].astype(np.float64)
    result["vertices"] = (
        vertices @ transform[:3, :3].T + transform[:3, 3]
    ).astype("<f4")
    edges_a = result["vertices"][:, 1] - result["vertices"][:, 0]
    edges_b = result["vertices"][:, 2] - result["vertices"][:, 0]
    normals = np.cross(edges_a, edges_b).astype(np.float64)
    lengths = np.linalg.norm(normals, axis=1)
    if np.any(lengths <= 1e-12):
        raise ValueError("transformed STL contains degenerate triangles")
    result["normal"] = (normals / lengths[:, None]).astype("<f4")
    result["attribute"] = 0
    return result


def mesh_metrics(records: np.ndarray) -> dict[str, Any]:
    vertices = records["vertices"].astype(np.float64)
    flat = vertices.reshape((-1, 3))
    cross = np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0])
    twice_areas = np.linalg.norm(cross, axis=1)
    signed_volume = np.einsum("ij,ij->i", vertices[:, 0], np.cross(vertices[:, 1], vertices[:, 2])).sum() / 6.0
    return {
        "triangle_count": int(len(records)),
        "bounds_mm": [*flat.min(axis=0).tolist(), *flat.max(axis=0).tolist()],
        "surface_area_mm2": float(twice_areas.sum() / 2.0),
        "enclosed_volume_mm3": float(abs(signed_volume)),
        "degenerate_triangle_count": int(np.count_nonzero(twice_areas <= 1e-12)),
    }


def canonical_triangle_keys(records: np.ndarray, quantum_mm: float) -> list[bytes]:
    quantized = np.rint(records["vertices"].astype(np.float64) / quantum_mm).astype("<i8")
    order = np.lexsort(
        (quantized[:, :, 2], quantized[:, :, 1], quantized[:, :, 0]), axis=1
    )
    canonical = np.take_along_axis(quantized, order[:, :, None], axis=1)
    return [row.tobytes() for row in canonical]


def exact_triangle_matches(
    full_key_indices: dict[bytes, list[int]],
    candidate: np.ndarray,
    quantum_mm: float,
    *,
    require_all: bool,
) -> tuple[set[int], int]:
    matches: set[int] = set()
    missing = 0
    use_count: dict[bytes, int] = defaultdict(int)
    for key in canonical_triangle_keys(candidate, quantum_mm):
        choices = full_key_indices.get(key, [])
        offset = use_count[key]
        if offset >= len(choices):
            missing += 1
            continue
        matches.add(choices[offset])
        use_count[key] += 1
    if require_all and missing:
        raise RuntimeError(f"{missing} declared rotating-component triangles are absent from the authoritative STL")
    return matches, missing


class UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = np.arange(size, dtype=np.int64)
        self.rank = np.zeros(size, dtype=np.uint8)

    def find(self, value: int) -> int:
        parent = self.parent
        root = value
        while parent[root] != root:
            root = int(parent[root])
        while parent[value] != value:
            next_value = int(parent[value])
            parent[value] = root
            value = next_value
        return root

    def union(self, first: int, second: int) -> None:
        root_a = self.find(first)
        root_b = self.find(second)
        if root_a == root_b:
            return
        if self.rank[root_a] < self.rank[root_b]:
            root_a, root_b = root_b, root_a
        self.parent[root_b] = root_a
        if self.rank[root_a] == self.rank[root_b]:
            self.rank[root_a] += 1


def connected_components(records: np.ndarray, quantum_mm: float = 0.00001) -> list[np.ndarray]:
    vertices = np.rint(records["vertices"].astype(np.float64) / quantum_mm).astype(np.int64)
    union_find = UnionFind(len(records))
    edge_owner: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}
    for triangle_index, triangle in enumerate(vertices):
        points = [tuple(int(value) for value in point) for point in triangle]
        for first_index, second_index in ((0, 1), (1, 2), (2, 0)):
            first = points[first_index]
            second = points[second_index]
            edge = (first, second) if first <= second else (second, first)
            owner = edge_owner.setdefault(edge, triangle_index)
            if owner != triangle_index:
                union_find.union(owner, triangle_index)
    groups: dict[int, list[int]] = defaultdict(list)
    for triangle_index in range(len(records)):
        groups[union_find.find(triangle_index)].append(triangle_index)
    return [np.asarray(indices, dtype=np.int64) for indices in groups.values()]


def relative_error(actual: float, expected: float) -> float:
    scale = max(abs(expected), 1e-12)
    return abs(actual - expected) / scale


def component_signature(records: np.ndarray, indices: np.ndarray) -> dict[str, Any]:
    return {"indices": indices, **mesh_metrics(records[indices])}


def match_vendor_components(
    authoritative: np.ndarray,
    vendor_world: np.ndarray,
    config: dict[str, Any],
    seed_indices: set[int],
) -> tuple[set[int], dict[str, Any]]:
    expected_bounds = np.asarray(config["expected_world_bounds_mm"], dtype=float)
    tolerance = float(config["vendor_bounds_tolerance_mm"])
    vertices = authoritative["vertices"].astype(np.float64)
    minimum = expected_bounds[:3] - tolerance
    maximum = expected_bounds[3:] + tolerance
    region_mask = np.all((vertices >= minimum) & (vertices <= maximum), axis=(1, 2))
    region_indices = np.flatnonzero(region_mask)
    if not len(region_indices):
        raise RuntimeError("authoritative STL has no triangles in the declared Zaber-top bounds")

    candidate_components = [
        component_signature(vendor_world, indices)
        for indices in connected_components(vendor_world)
    ]
    region_records = authoritative[region_indices]
    authoritative_components = [
        component_signature(authoritative, region_indices[indices])
        for indices in connected_components(region_records)
    ]
    expected_count = int(config["rotating_solid_body_count"])
    if len(candidate_components) != expected_count:
        raise RuntimeError(
            f"Zaber rotating-top STL has {len(candidate_components)} connected solids, expected {expected_count}"
        )

    selected: set[int] = set()
    used_components: set[int] = set()
    matches: list[dict[str, Any]] = []
    area_tolerance = float(config["vendor_surface_area_relative_tolerance"])
    volume_tolerance = float(config["vendor_volume_relative_tolerance"])
    for candidate_index, candidate in enumerate(candidate_components):
        choices: list[tuple[float, int, dict[str, Any]]] = []
        candidate_bounds = np.asarray(candidate["bounds_mm"], dtype=float)
        for full_index, full in enumerate(authoritative_components):
            if full_index in used_components:
                continue
            bounds_delta = float(
                np.max(np.abs(np.asarray(full["bounds_mm"], dtype=float) - candidate_bounds))
            )
            area_error = relative_error(full["surface_area_mm2"], candidate["surface_area_mm2"])
            volume_error = relative_error(full["enclosed_volume_mm3"], candidate["enclosed_volume_mm3"])
            if (
                bounds_delta <= tolerance
                and area_error <= area_tolerance
                and volume_error <= volume_tolerance
            ):
                score = bounds_delta / tolerance + area_error / area_tolerance + volume_error / volume_tolerance
                choices.append((score, full_index, full))
        if not choices:
            raise RuntimeError(
                "could not match Zaber rotating solid "
                f"{candidate_index + 1} with bounds {candidate['bounds_mm']} into the authoritative STL"
            )
        _, full_index, full = min(choices, key=lambda item: item[0])
        used_components.add(full_index)
        full_indices = set(int(value) for value in full["indices"])
        seed_count = len(full_indices.intersection(seed_indices))
        if seed_count == 0:
            raise RuntimeError(
                f"matched Zaber rotating solid {candidate_index + 1} has no exact source-mesh seed triangle"
            )
        selected.update(full_indices)
        matches.append(
            {
                "candidate_component": candidate_index + 1,
                "triangle_count": full["triangle_count"],
                "bounds_mm": full["bounds_mm"],
                "surface_area_relative_error": relative_error(
                    full["surface_area_mm2"], candidate["surface_area_mm2"]
                ),
                "volume_relative_error": relative_error(
                    full["enclosed_volume_mm3"], candidate["enclosed_volume_mm3"]
                ),
                "exact_seed_triangle_count": seed_count,
            }
        )

    selected_metrics = mesh_metrics(authoritative[sorted(selected)])
    candidate_metrics = mesh_metrics(vendor_world)
    if (
        np.max(
            np.abs(
                np.asarray(selected_metrics["bounds_mm"], dtype=float)
                - np.asarray(candidate_metrics["bounds_mm"], dtype=float)
            )
        )
        > tolerance
        or relative_error(
            selected_metrics["surface_area_mm2"], candidate_metrics["surface_area_mm2"]
        )
        > area_tolerance
        or relative_error(
            selected_metrics["enclosed_volume_mm3"], candidate_metrics["enclosed_volume_mm3"]
        )
        > volume_tolerance
    ):
        raise RuntimeError("aggregate Zaber rotating-top geometry differs from the source partition")
    return selected, {
        "candidate_connected_solid_count": len(candidate_components),
        "authoritative_region_connected_component_count": len(authoritative_components),
        "exact_seed_triangle_count": len(seed_indices),
        "matched_authoritative_triangle_count": len(selected),
        "candidate_metrics": candidate_metrics,
        "authoritative_metrics": selected_metrics,
        "component_matches": matches,
    }


def convert_records_to_glb(records: np.ndarray, output_path: Path, station_id: str) -> None:
    positions = (records["vertices"].reshape((-1, 3)) / 1000.0).astype("<f4")
    face_normals = np.cross(
        records["vertices"][:, 1] - records["vertices"][:, 0],
        records["vertices"][:, 2] - records["vertices"][:, 0],
    ).astype(np.float64)
    lengths = np.linalg.norm(face_normals, axis=1)
    if np.any(lengths <= 1e-12):
        raise RuntimeError(f"{station_id} context contains degenerate triangles")
    face_normals /= lengths[:, None]
    normals = np.repeat(face_normals.astype("<f4"), 3, axis=0)
    indices = np.arange(len(positions), dtype="<u4")
    binary_payload = positions.tobytes() + normals.tobytes() + indices.tobytes()
    position_length = positions.nbytes
    normal_offset = position_length
    index_offset = normal_offset + normals.nbytes
    document = {
        "asset": {"version": "2.0", "generator": "PolyCamera v7 L0 partition bridge v1"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": f"V7_CONTEXT_{station_id}", "mesh": 0}],
        "meshes": [
            {
                "name": f"V7_FIXED_PLUS_ROTATING_CONTEXT_{station_id}",
                "primitives": [
                    {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "mode": 4}
                ],
            }
        ],
        "buffers": [{"byteLength": len(binary_payload)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": position_length, "target": 34962},
            {
                "buffer": 0,
                "byteOffset": normal_offset,
                "byteLength": normals.nbytes,
                "target": 34962,
            },
            {
                "buffer": 0,
                "byteOffset": index_offset,
                "byteLength": indices.nbytes,
                "target": 34963,
            },
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(positions),
                "type": "VEC3",
                "min": positions.min(axis=0).astype(float).tolist(),
                "max": positions.max(axis=0).astype(float).tolist(),
            },
            {"bufferView": 1, "componentType": 5126, "count": len(normals), "type": "VEC3"},
            {
                "bufferView": 2,
                "componentType": 5125,
                "count": len(indices),
                "type": "SCALAR",
                "min": [0],
                "max": [len(indices) - 1],
            },
        ],
    }
    json_payload = json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    json_payload += b" " * ((-len(json_payload)) % 4)
    binary_payload += b"\x00" * ((-len(binary_payload)) % 4)
    total_length = 12 + 8 + len(json_payload) + 8 + len(binary_payload)
    temporary = output_path.with_name(output_path.name + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(struct.pack("<4sII", b"glTF", 2, total_length))
        stream.write(struct.pack("<II", len(json_payload), 0x4E4F534A))
        stream.write(json_payload)
        stream.write(struct.pack("<II", len(binary_payload), 0x004E4942))
        stream.write(binary_payload)
    temporary.replace(output_path)


def powershell_export(script: Path, arguments: list[str]) -> dict[str, str]:
    result = subprocess.run(
        ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script), *arguments],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    fields = dict(
        line.split("=", 1) for line in result.stdout.strip().splitlines() if "=" in line
    )
    if not fields:
        raise RuntimeError(f"exporter returned no audit fields: {script}")
    return fields


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--reuse-exports", action="store_true")
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    partition = config["geometry_partition"]
    dependency_paths = {
        key: (REPO_ROOT / relative).resolve()
        for key, relative in config["dependencies"].items()
    }
    for key, path in dependency_paths.items():
        repository_relative(path, key)
        if not path.is_file():
            parser.error(f"missing dependency {key}: {path}")

    cache_dir = (REPO_ROOT / partition["cache_directory"]).resolve()
    full_stl = (REPO_ROOT / partition["authoritative_full_stl"]).resolve()
    fixed_stl = (REPO_ROOT / partition["fixed_stl"]).resolve()
    rotating_stl = (REPO_ROOT / partition["rotating_stl"]).resolve()
    manifest_path = (REPO_ROOT / partition["partition_manifest"]).resolve()
    for path, label in (
        (cache_dir, "partition cache"),
        (full_stl, "authoritative STL"),
        (fixed_stl, "fixed STL"),
        (rotating_stl, "rotating STL"),
        (manifest_path, "partition manifest"),
    ):
        repository_relative(path, label)
    cache_dir.mkdir(parents=True, exist_ok=True)
    current_input_hashes = {
        "config": sha256(config_path),
        "partition_script": sha256(Path(__file__).resolve()),
        **{key: sha256(path) for key, path in dependency_paths.items()},
    }
    if args.reuse_exports:
        if not manifest_path.is_file():
            parser.error("--reuse-exports requires an existing partition manifest")
        previous = load_json(manifest_path)
        if previous.get("input_sha256") != current_input_hashes:
            parser.error("cached exports are stale for the current partition inputs")
        cached_artifacts = [previous["authoritative_context"]]
        cached_artifacts.extend(previous["custom_rotating_components"])
        cached_artifacts.append(previous["vendor_rotating_top"])
        for artifact in cached_artifacts:
            path_key = next(
                key for key in ("path", "stl_path", "local_stl_path") if key in artifact
            )
            hash_key = next(
                key for key in ("sha256", "stl_sha256", "local_stl_sha256") if key in artifact
            )
            artifact_path = (REPO_ROOT / artifact[path_key]).resolve()
            if not artifact_path.is_file() or sha256(artifact_path) != artifact[hash_key]:
                parser.error(f"cached export is missing or stale: {artifact_path}")

    export_records: dict[str, Any] = {}
    if not args.reuse_exports or not full_stl.is_file():
        export_records["authoritative_full_context"] = powershell_export(
            dependency_paths["full_context_exporter"],
            [
                "-SourcePath",
                str(dependency_paths["v7_authoritative_step"]),
                "-OutputPath",
                str(full_stl),
            ],
        )

    custom_candidate_records: list[np.ndarray] = []
    custom_records: list[dict[str, Any]] = []
    for component in partition["custom_rotating_components"]:
        output_path = cache_dir / component["stl_cache_name"]
        source_path = (REPO_ROOT / component["source_step"]).resolve()
        if not args.reuse_exports or not output_path.is_file():
            export_records[component["component_id"]] = powershell_export(
                dependency_paths["component_step_exporter"],
                [
                    "-SourcePath",
                    str(source_path),
                    "-OutputPath",
                    str(output_path),
                    "-ExpectedSolidBodyCount",
                    str(component["solid_body_count"]),
                ],
            )
        records = binary_stl_records(output_path)
        custom_candidate_records.append(records)
        custom_records.append(
            {
                "component_id": component["component_id"],
                "source_step": repository_relative(source_path, "rotating component STEP"),
                "source_step_sha256": sha256(source_path),
                "stl_path": repository_relative(output_path, "rotating component STL"),
                "stl_sha256": sha256(output_path),
                **mesh_metrics(records),
            }
        )

    vendor = partition["vendor_rotating_top"]
    vendor_stl = cache_dir / vendor["stl_cache_name"]
    if not args.reuse_exports or not vendor_stl.is_file():
        export_records["ZABER_ROTATING_TOP"] = powershell_export(
            dependency_paths["zaber_top_exporter"],
            ["-SourcePath", str(REPO_ROOT / vendor["source_part"]), "-OutputPath", str(vendor_stl)],
        )
    vendor_local = binary_stl_records(vendor_stl)
    vendor_world = transformed_records(vendor_local, np.asarray(vendor["local_to_world"], dtype=float))

    authoritative = binary_stl_records(full_stl)
    authoritative_metrics = mesh_metrics(authoritative)
    if authoritative_metrics["triangle_count"] != partition["authoritative_triangle_count"]:
        raise RuntimeError("authoritative STL triangle count differs from the run config")
    if authoritative_metrics["degenerate_triangle_count"] != 0:
        raise RuntimeError("authoritative STL contains degenerate triangles")
    if not np.allclose(
        authoritative_metrics["bounds_mm"], partition["authoritative_bounds_mm"], atol=0.05
    ):
        raise RuntimeError("authoritative STL bounds differ from the run config")

    quantum = float(partition["triangle_match_quantization_mm"])
    full_key_indices: dict[bytes, list[int]] = defaultdict(list)
    for index, key in enumerate(canonical_triangle_keys(authoritative, quantum)):
        full_key_indices[key].append(index)

    custom_candidate = np.concatenate(custom_candidate_records)
    custom_indices, _ = exact_triangle_matches(
        full_key_indices, custom_candidate, quantum, require_all=True
    )
    vendor_seed_indices, vendor_missing_seed_count = exact_triangle_matches(
        full_key_indices, vendor_world, quantum, require_all=False
    )
    if not vendor_seed_indices:
        raise RuntimeError("Zaber rotating-top candidate has no exact seed triangles in the authoritative STL")
    vendor_indices, vendor_match = match_vendor_components(
        authoritative, vendor_world, {**partition, **vendor}, vendor_seed_indices
    )
    if custom_indices.intersection(vendor_indices):
        raise RuntimeError("custom rotating hardware overlaps the Zaber rotating-top partition")

    moving_indices = custom_indices.union(vendor_indices)
    all_indices = set(range(len(authoritative)))
    fixed_indices = all_indices - moving_indices
    if moving_indices.union(fixed_indices) != all_indices or moving_indices.intersection(fixed_indices):
        raise RuntimeError("fixed and rotating triangle sets do not exactly partition the authoritative STL")
    fixed_records = authoritative[sorted(fixed_indices)]
    moving_records = authoritative[sorted(moving_indices)]
    write_binary_stl(fixed_stl, fixed_records, "PolyCamera v7 fixed authoritative context")
    write_binary_stl(rotating_stl, moving_records, "PolyCamera v7 rotating authoritative context TT00")

    matrix = load_json(dependency_paths["matrix_v2"])
    pose_artifacts: list[dict[str, Any]] = []
    for pose in matrix["turntable_poses"]:
        angle = math.radians(float(pose["commanded_angle_deg"]))
        cosine = math.cos(angle)
        sine = math.sin(angle)
        transform = np.asarray(
            [
                [cosine, -sine, 0.0, 0.0],
                [sine, cosine, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ],
            dtype=float,
        )
        posed_moving = transformed_records(moving_records, transform)
        posed_context = np.concatenate((fixed_records, posed_moving))
        if len(posed_context) != len(authoritative):
            raise RuntimeError("posed context triangle count changed")
        output_name = partition["pose_glb_pattern"].format(
            station_id=pose["turntable_station_id"]
        )
        glb_path = cache_dir / output_name
        convert_records_to_glb(posed_context, glb_path, pose["turntable_station_id"])
        pose_artifacts.append(
            {
                "turntable_station_id": pose["turntable_station_id"],
                "commanded_angle_deg": pose["commanded_angle_deg"],
                "path": repository_relative(glb_path, "pose GLB"),
                "file_size": glb_path.stat().st_size,
                "sha256": sha256(glb_path),
                "triangle_count": len(posed_context),
                "bounds_mm": mesh_metrics(posed_context)["bounds_mm"],
            }
        )

    report = {
        "manifest_id": "polycamera-v7-l0-fixed-rotating-partition-v1",
        "schema_version": 1,
        "date": config["date"],
        "status": "passed_triangle_complete_provisional_partition",
        "claim_boundary": [
            "The partition is derived from source component identity and verified against every triangle of the authoritative v7 STEP STL.",
            "The rotating set contains the official Zaber 19-solid top, load plate, locators, and load-plate fasteners.",
            "Fixture, specimen, and cable geometry are not part of this hardware partition; procedural targets are added by the matrix runner.",
            "This partition supports unfixtured L0 screening only and is not a manufacturing or cable-sweep release."
        ],
        "config_path": repository_relative(config_path, "run config"),
        "input_sha256": current_input_hashes,
        "export_records": export_records,
        "authoritative_context": {
            "path": repository_relative(full_stl, "authoritative STL"),
            "sha256": sha256(full_stl),
            **authoritative_metrics,
        },
        "source_partition_counts": {
            "fixed_solid_count": 319,
            "rotating_solid_count": 31,
            "total_source_solid_count": 350,
            "neutral_step_solid_count": 354,
            "neutral_step_extra_solid_count": 4,
        },
        "custom_rotating_components": custom_records,
        "vendor_rotating_top": {
            "source_part": vendor["source_part"],
            "source_part_sha256": sha256((REPO_ROOT / vendor["source_part"]).resolve()),
            "local_stl_path": repository_relative(vendor_stl, "Zaber local STL"),
            "local_stl_sha256": sha256(vendor_stl),
            "candidate_triangle_count": len(vendor_world),
            "unmatched_candidate_seed_triangle_count": vendor_missing_seed_count,
            **vendor_match,
        },
        "triangle_partition": {
            "fixed_triangle_count": len(fixed_records),
            "rotating_triangle_count": len(moving_records),
            "total_triangle_count": len(fixed_records) + len(moving_records),
            "authoritative_triangle_count": len(authoritative),
            "complete": True,
            "disjoint": True,
            "fixed_stl": repository_relative(fixed_stl, "fixed STL"),
            "fixed_stl_sha256": sha256(fixed_stl),
            "rotating_stl": repository_relative(rotating_stl, "rotating STL"),
            "rotating_stl_sha256": sha256(rotating_stl),
        },
        "pose_contexts": pose_artifacts,
    }
    write_json(manifest_path, report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
