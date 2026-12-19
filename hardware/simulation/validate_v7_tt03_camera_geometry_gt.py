#!/usr/bin/env python3
"""Independently validate the TT03 camera-aligned visible-surface geometry GT."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from run_pyspeos_v7_l0_matrix import (
    TriangleBVH,
    binary_stl_records,
    sha256,
    target_geometry,
    target_records,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt03_camera_geometry_gt_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_tt03_camera_geometry_gt_results_v1.json"
DEFAULT_OUTPUT = SPEOS_ROOT / "v7_tt03_camera_geometry_gt_validation_v1.json"
GENERATOR = SIMULATION_ROOT / "generate_v7_tt03_camera_geometry_gt.py"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
HASH_CONVENTION = "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
NPZ_FIELDS = {
    "target_visibility_mask",
    "geometry_boundary_mask",
    "depth_camera_z_m",
    "position_camera_m",
    "normal_camera_outward_smooth",
    "intrinsics_render_px",
    "T_camera_world_m",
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


def repository_path(value: str, label: str) -> Path:
    path = (REPO_ROOT / value).resolve()
    try:
        path.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise RuntimeError(f"{label} escapes the repository: {value}") from exc
    return path


def repository_relative(path: Path) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT)
    except ValueError as exc:
        raise RuntimeError(f"path is outside the repository: {path}") from exc
    return str(relative).replace("\\", "/")


def finite_tree(value: Any, label: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            finite_tree(child, f"{label}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            finite_tree(child, f"{label}[{index}]")
    elif isinstance(value, float):
        require(math.isfinite(value), f"{label} is non-finite")


def close_float(actual: Any, expected: Any, tolerance: float, label: str) -> None:
    difference = abs(float(actual) - float(expected))
    require(difference <= tolerance, f"{label} differs by {difference}, limit {tolerance}")


def validate_artifacts(records: list[dict[str, Any]], package: Path) -> dict[str, Path]:
    artifacts: dict[str, Path] = {}
    seen_paths: set[str] = set()
    for record in records:
        require(set(record) == {"role", "path", "file_size", "sha256"}, "artifact metadata fields differ")
        role = record["role"]
        require(role not in artifacts, f"duplicate artifact role: {role}")
        path = repository_path(record["path"], role)
        try:
            path.relative_to(package)
        except ValueError as exc:
            raise RuntimeError(f"artifact is outside its package: {record['path']}") from exc
        identity = str(path).casefold()
        require(identity not in seen_paths, f"duplicate case-insensitive artifact path: {path}")
        seen_paths.add(identity)
        require(path.is_file(), f"artifact is missing: {path}")
        require(path.stat().st_size == record["file_size"], f"artifact size is stale: {path}")
        require(sha256(path) == record["sha256"], f"artifact hash is stale: {path}")
        artifacts[role] = path
    package_files = {path.resolve() for path in package.rglob("*") if path.is_file()}
    require(package_files == set(artifacts.values()), "package inventory differs from the audit")
    return artifacts


def shifted_boundary_mask(
    mask: np.ndarray,
    depth_m: np.ndarray,
    normals: np.ndarray,
    depth_jump_m: float,
    normal_jump_deg: float,
) -> np.ndarray:
    boundary = np.zeros_like(mask)
    cosine_limit = math.cos(math.radians(normal_jump_deg))
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        neighbor_mask = np.roll(mask, shift=(dy, dx), axis=(0, 1))
        neighbor_depth = np.roll(depth_m, shift=(dy, dx), axis=(0, 1))
        neighbor_normal = np.roll(normals, shift=(dy, dx), axis=(0, 1))
        if dy == -1:
            neighbor_mask[-1, :] = False
        elif dy == 1:
            neighbor_mask[0, :] = False
        elif dx == -1:
            neighbor_mask[:, -1] = False
        else:
            neighbor_mask[:, 0] = False
        boundary |= mask & ~neighbor_mask
        joint = mask & neighbor_mask
        normal_dot = np.einsum("ijk,ijk->ij", normals, neighbor_normal)
        boundary |= joint & (
            (np.abs(depth_m - neighbor_depth) > depth_jump_m) | (normal_dot < cosine_limit)
        )
    return boundary & mask


def independent_convex_first_hits(
    records: np.ndarray,
    camera: dict[str, Any],
    width: int,
    height: int,
    projected_bounds_px: list[float],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    normals_world = records["normal"].astype(np.float64)
    normal_lengths = np.linalg.norm(normals_world, axis=1)
    require(np.all(normal_lengths > 1e-12), "target has invalid geometric normals")
    normals_world /= normal_lengths[:, None]
    vertices_world = records["vertices"].astype(np.float64)
    plane_offsets = np.einsum("ij,ij->i", normals_world, vertices_world[:, 0])
    origin_world = np.asarray(camera["origin_world_mm"], dtype=np.float64)
    axes_world = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=np.float64,
    )
    intrinsics = np.asarray(camera["intrinsics_render_px"], dtype=np.float64)
    fx, fy = float(intrinsics[0, 0]), float(intrinsics[1, 1])
    cx, cy = float(intrinsics[0, 2]), float(intrinsics[1, 2])
    x0 = max(0, int(math.floor(projected_bounds_px[0])) - 1)
    y0 = max(0, int(math.floor(projected_bounds_px[1])) - 1)
    x1 = min(width - 1, int(math.ceil(projected_bounds_px[2])) + 1)
    y1 = min(height - 1, int(math.ceil(projected_bounds_px[3])) + 1)
    columns, rows = np.meshgrid(
        np.arange(x0, x1 + 1, dtype=np.float64),
        np.arange(y0, y1 + 1, dtype=np.float64),
    )
    flat_rows = rows.ravel().astype(np.int64)
    flat_columns = columns.ravel().astype(np.int64)
    rays_camera = np.column_stack(
        ((flat_columns - cx) / fx, (flat_rows - cy) / fy, np.ones(len(flat_rows)))
    )
    rays_world = rays_camera @ axes_world
    numerator = plane_offsets - normals_world @ origin_world
    result_depth = np.zeros(len(flat_rows), dtype=np.float64)
    result_face = np.full(len(flat_rows), -1, dtype=np.int32)
    result_mask = np.zeros(len(flat_rows), dtype=bool)
    denominator_epsilon = 1e-12
    plane_epsilon_mm = 1e-7
    block_size = 1024
    for start in range(0, len(flat_rows), block_size):
        stop = min(start + block_size, len(flat_rows))
        denominator = normals_world @ rays_world[start:stop].T
        ratios = np.divide(
            numerator[:, None],
            denominator,
            out=np.zeros_like(denominator),
            where=np.abs(denominator) > denominator_epsilon,
        )
        lower = np.where(denominator < -denominator_epsilon, ratios, -np.inf)
        upper = np.where(denominator > denominator_epsilon, ratios, np.inf)
        entry_face = np.argmax(lower, axis=0)
        entry = lower[entry_face, np.arange(stop - start)]
        exit_distance = np.min(upper, axis=0)
        parallel_violation = np.any(
            (np.abs(denominator) <= denominator_epsilon)
            & (numerator[:, None] < -plane_epsilon_mm),
            axis=0,
        )
        valid = (
            ~parallel_violation
            & np.isfinite(entry)
            & np.isfinite(exit_distance)
            & (entry > 0.0)
            & (entry <= exit_distance + plane_epsilon_mm)
        )
        result_mask[start:stop] = valid
        result_depth[start:stop][valid] = entry[valid]
        result_face[start:stop][valid] = entry_face[valid].astype(np.int32)

    mask = np.zeros((height, width), dtype=bool)
    depth_mm = np.zeros((height, width), dtype=np.float64)
    face_index = np.full((height, width), -1, dtype=np.int32)
    mask[flat_rows, flat_columns] = result_mask
    depth_mm[flat_rows, flat_columns] = result_depth
    face_index[flat_rows, flat_columns] = result_face
    return mask, depth_mm, face_index


def independent_shading_normal_raster(
    geometry: dict[str, Any], camera: dict[str, Any], width: int, height: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    require(len(geometry["faces"]) == 1, "independent shading-normal check expects one Speos face")
    face = geometry["faces"][0]
    axes_world = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=np.float64,
    )
    origin_world_mm = np.asarray(camera["origin_world_mm"], dtype=np.float64)
    vertices_camera = (face["vertices"] - origin_world_mm) @ axes_world.T
    normals_camera = face["normals"] @ axes_world.T
    triangles = vertices_camera[face["facets"]]
    triangle_normals = normals_camera[face["facets"]]
    intrinsics = np.asarray(camera["intrinsics_render_px"], dtype=np.float64)
    fx, fy = float(intrinsics[0, 0]), float(intrinsics[1, 1])
    cx, cy = float(intrinsics[0, 2]), float(intrinsics[1, 2])
    depth = np.full((height, width), np.inf, dtype=np.float64)
    output_normals = np.zeros((height, width, 3), dtype=np.float64)
    tolerance = 1e-10
    for triangle, vertex_normals in zip(triangles, triangle_normals, strict=True):
        require(np.all(triangle[:, 2] > 0.0), "target shading triangle is behind the camera")
        projected_x = cx + fx * triangle[:, 0] / triangle[:, 2]
        projected_y = cy + fy * triangle[:, 1] / triangle[:, 2]
        x0 = max(0, int(math.ceil(float(projected_x.min()) - tolerance)))
        x1 = min(width - 1, int(math.floor(float(projected_x.max()) + tolerance)))
        y0 = max(0, int(math.ceil(float(projected_y.min()) - tolerance)))
        y1 = min(height - 1, int(math.floor(float(projected_y.max()) + tolerance)))
        if x0 > x1 or y0 > y1:
            continue
        columns, rows = np.meshgrid(
            np.arange(x0, x1 + 1, dtype=np.float64),
            np.arange(y0, y1 + 1, dtype=np.float64),
        )
        rays = np.stack(
            ((columns - cx) / fx, (rows - cy) / fy, np.ones_like(columns)), axis=-1
        )
        edge_a = triangle[1] - triangle[0]
        edge_b = triangle[2] - triangle[0]
        plane_normal = np.cross(edge_a, edge_b)
        ray_denominator = np.einsum("ijk,k->ij", rays, plane_normal)
        candidate_depth = np.divide(
            float(np.dot(triangle[0], plane_normal)),
            ray_denominator,
            out=np.full_like(ray_denominator, np.inf),
            where=np.abs(ray_denominator) > 1e-15,
        )
        hit_points = rays * candidate_depth[:, :, None]
        relative = hit_points - triangle[0]
        dot_aa = float(np.dot(edge_a, edge_a))
        dot_ab = float(np.dot(edge_a, edge_b))
        dot_bb = float(np.dot(edge_b, edge_b))
        denominator = dot_aa * dot_bb - dot_ab * dot_ab
        require(abs(denominator) > 1e-18, "target contains a degenerate shading triangle")
        dot_pa = np.einsum("ijk,k->ij", relative, edge_a)
        dot_pb = np.einsum("ijk,k->ij", relative, edge_b)
        weight_b = (dot_bb * dot_pa - dot_ab * dot_pb) / denominator
        weight_c = (dot_aa * dot_pb - dot_ab * dot_pa) / denominator
        weight_a = 1.0 - weight_b - weight_c
        inside = (
            (candidate_depth > 0.0)
            & (weight_a >= -tolerance)
            & (weight_b >= -tolerance)
            & (weight_c >= -tolerance)
        )
        depth_region = depth[y0 : y1 + 1, x0 : x1 + 1]
        update = inside & (candidate_depth < depth_region - 1e-9)
        if not np.any(update):
            continue
        weights = np.stack((weight_a, weight_b, weight_c), axis=-1)
        candidate_normals = np.einsum("ijk,kl->ijl", weights, vertex_normals)
        depth_region[update] = candidate_depth[update]
        normal_region = output_normals[y0 : y1 + 1, x0 : x1 + 1]
        normal_region[update] = candidate_normals[update]
    mask = np.isfinite(depth)
    lengths = np.linalg.norm(output_normals[mask], axis=1)
    require(np.all(lengths > 1e-12), "independent shading normal is zero")
    output_normals[mask] /= lengths[:, None]
    depth[~mask] = 0.0
    return mask, depth, output_normals


def brute_force_segment_blocked(
    triangles: np.ndarray, origin: np.ndarray, destination: np.ndarray
) -> bool:
    vector = destination - origin
    distance = float(np.linalg.norm(vector))
    if distance <= 0.1:
        return False
    direction = vector / distance
    edge_a = triangles[:, 1] - triangles[:, 0]
    edge_b = triangles[:, 2] - triangles[:, 0]
    p_vector = np.cross(np.broadcast_to(direction, edge_b.shape), edge_b)
    determinant = np.einsum("ij,ij->i", edge_a, p_vector)
    valid = np.abs(determinant) > 1e-12
    inverse_det = np.zeros_like(determinant)
    inverse_det[valid] = 1.0 / determinant[valid]
    t_vector = origin - triangles[:, 0]
    u = np.einsum("ij,ij->i", t_vector, p_vector) * inverse_det
    q_vector = np.cross(t_vector, edge_a)
    v = np.einsum("j,ij->i", direction, q_vector) * inverse_det
    ray_distance = np.einsum("ij,ij->i", edge_b, q_vector) * inverse_det
    return bool(
        np.any(
            valid
            & (u >= -1e-10)
            & (v >= -1e-10)
            & (u + v <= 1.0 + 1e-10)
            & (ray_distance >= 0.05)
            & (ray_distance < distance - 0.02)
        )
    )


def validate(config_path: Path, audit_path: Path) -> dict[str, Any]:
    config = load_json(config_path)
    audit = load_json(audit_path)
    finite_tree(config, "config")
    finite_tree(audit, "audit")
    require(audit.get("execution_status") == "passed", "geometry audit did not pass")
    require(
        audit.get("last_completed_stage") == "tt03_camera_geometry_ground_truth_generated",
        "geometry audit did not reach its terminal stage",
    )
    require(audit["config_path"] == repository_relative(config_path), "audit config path differs")
    require(audit["input_sha256"]["config"] == sha256(config_path), "config hash is stale")
    require(audit["input_sha256"]["generator"] == sha256(GENERATOR), "generator hash is stale")
    require(audit["scene"] == config["scene"], "audit scene differs")
    require(audit["geometry_contract"] == config["geometry_contract"], "audit geometry contract differs")
    require(audit["acceptance"] == config["acceptance"], "audit acceptance differs")

    dependencies = {
        name: repository_path(value, f"dependency {name}")
        for name, value in config["dependencies"].items()
    }
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}")
        require(audit["input_sha256"][name] == sha256(path), f"dependency hash is stale: {name}")
    for name, expected_hash in config["frozen_sha256"].items():
        require(sha256(dependencies[name]) == expected_hash, f"frozen dependency hash differs: {name}")

    bridge_validation = load_json(dependencies["glass_bridge_validation"])
    bridge_audit = load_json(dependencies["glass_bridge_audit"])
    require(bridge_validation.get("status") == "passed", "glass bridge validation did not pass")
    require(bridge_audit.get("execution_status") == "passed", "glass bridge audit did not pass")
    require(
        bridge_validation["inputs"]["config"]
        == {
            "path": repository_relative(dependencies["glass_bridge_config"]),
            "sha256": sha256(dependencies["glass_bridge_config"]),
        },
        "glass bridge validation config identity is stale",
    )
    require(
        bridge_validation["inputs"]["audit"]
        == {
            "path": repository_relative(dependencies["glass_bridge_audit"]),
            "sha256": sha256(dependencies["glass_bridge_audit"]),
        },
        "glass bridge validation audit identity is stale",
    )
    scene = config["scene"]
    bridge_case = bridge_audit["bridge_case"]
    require(bridge_case["turntable_station_id"] == scene["turntable_station_id"], "bridge station differs")
    require(bridge_case["target_geometry_id"] == scene["target_geometry_id"], "bridge target differs")
    require(bridge_case["material_id"] == scene["target_material_id"], "bridge material differs")
    require(bridge_case["polarization_case_id"] == scene["source_bridge_case_id"], "bridge source case differs")
    require(float(bridge_case["commanded_angle_deg"]) == float(scene["commanded_angle_deg"]), "bridge angle differs")

    camera = load_json(dependencies["camera_smoke_config"])["camera"]
    require(audit["camera"] == camera, "audit camera differs from the camera contract")
    require(bridge_audit["camera"] == camera, "bridge camera differs from the camera contract")
    width, height = [int(value) for value in camera["render_resolution_px"]]
    acceptance = config["acceptance"]
    require(width == acceptance["expected_render_width_px"], "render width differs")
    require(height == acceptance["expected_render_height_px"], "render height differs")
    shape = (height, width)
    package = repository_path(config["outputs"]["artifact_directory"], "artifact directory")
    require(package.is_dir(), "geometry package is missing")
    artifacts = validate_artifacts(audit["artifacts"], package)
    require(
        set(artifacts) == {"tt03_camera_geometry_gt_npz", "tt03_camera_geometry_gt_metadata"},
        "geometry artifact role set differs",
    )
    npz_path = artifacts["tt03_camera_geometry_gt_npz"]
    metadata_path = artifacts["tt03_camera_geometry_gt_metadata"]
    metadata = load_json(metadata_path)
    finite_tree(metadata, "metadata")
    require(metadata["metadata_id"] == "polycamera-v7-tt03-camera-geometry-gt-metadata-v1", "metadata ID differs")
    require(metadata["schema_version"] == 1, "metadata schema version differs")
    require(metadata["engineering_status"] == config["engineering_status"], "metadata status differs")
    require(metadata["claim_boundary"] == config["claim_boundary"], "metadata claim boundary differs")
    require(metadata["scene"] == config["scene"], "metadata scene differs")
    require(metadata["geometry_contract"] == config["geometry_contract"], "metadata geometry contract differs")
    require(
        metadata["frames"] == {"world": "W", "camera": f"C_{camera['camera_id']}"},
        "metadata frame IDs differ",
    )
    require(
        metadata["transforms"]
        == {
            "T_camera_world_m": {
                "from_frame": "world",
                "to_frame": "camera",
                "length_unit": "m",
                "vector_convention": "column_vector_left_multiply",
            }
        },
        "metadata transform declaration differs",
    )
    require(
        metadata["array_shapes"]
        == {
            "target_visibility_mask": [height, width],
            "geometry_boundary_mask": [height, width],
            "depth_camera_z_m": [height, width],
            "position_camera_m": [height, width, 3],
            "normal_camera_outward_smooth": [height, width, 3],
            "intrinsics_render_px": [3, 3],
            "T_camera_world_m": [4, 4],
        },
        "metadata array shapes differ",
    )
    require(
        metadata["array_dtypes"]
        == {
            "target_visibility_mask": "bool",
            "geometry_boundary_mask": "bool",
            "depth_camera_z_m": "float32",
            "position_camera_m": "float32",
            "normal_camera_outward_smooth": "float32",
            "intrinsics_render_px": "float64",
            "T_camera_world_m": "float64",
        },
        "metadata array dtypes differ",
    )
    require(metadata["npz_path"] == repository_relative(npz_path), "metadata NPZ path differs")
    require(metadata["npz_sha256"] == sha256(npz_path), "metadata NPZ hash differs")

    with np.load(npz_path, allow_pickle=False) as payload:
        require(set(payload.files) == NPZ_FIELDS, "NPZ field set differs")
        mask = payload["target_visibility_mask"].copy()
        boundary = payload["geometry_boundary_mask"].copy()
        depth_m = payload["depth_camera_z_m"].copy()
        position_m = payload["position_camera_m"].copy()
        normals = payload["normal_camera_outward_smooth"].copy()
        intrinsics = payload["intrinsics_render_px"].copy()
        transform_camera_world = payload["T_camera_world_m"].copy()

    require(mask.shape == shape and mask.dtype == np.bool_, "target mask shape or dtype differs")
    require(boundary.shape == shape and boundary.dtype == np.bool_, "boundary mask shape or dtype differs")
    require(depth_m.shape == shape and depth_m.dtype == np.float32, "depth shape or dtype differs")
    require(position_m.shape == (*shape, 3) and position_m.dtype == np.float32, "position shape or dtype differs")
    require(normals.shape == (*shape, 3) and normals.dtype == np.float32, "normal shape or dtype differs")
    require(intrinsics.shape == (3, 3) and intrinsics.dtype == np.float64, "intrinsics shape or dtype differs")
    require(
        transform_camera_world.shape == (4, 4) and transform_camera_world.dtype == np.float64,
        "camera transform shape or dtype differs",
    )
    for name, values in (("depth", depth_m), ("position", position_m), ("normal", normals), ("intrinsics", intrinsics), ("transform", transform_camera_world)):
        require(np.all(np.isfinite(values)), f"{name} contains non-finite values")
    require(np.all(boundary <= mask), "boundary mask extends outside the target mask")
    require(np.count_nonzero(depth_m[~mask]) == 0, "depth outside the target mask is nonzero")
    require(np.count_nonzero(position_m[~mask]) == 0, "position outside the target mask is nonzero")
    require(np.count_nonzero(normals[~mask]) == 0, "normal outside the target mask is nonzero")
    require(np.all(depth_m[mask] > 0.0), "valid depth is not strictly positive")

    expected_intrinsics = np.asarray(camera["intrinsics_render_px"], dtype=np.float64)
    require(np.array_equal(intrinsics, expected_intrinsics), "NPZ intrinsics differ from camera contract")
    axes_world = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=np.float64,
    )
    origin_world_m = np.asarray(camera["origin_world_mm"], dtype=np.float64) / 1000.0
    expected_transform = np.eye(4)
    expected_transform[:3, :3] = axes_world
    expected_transform[:3, 3] = -axes_world @ origin_world_m
    require(np.array_equal(transform_camera_world, expected_transform), "NPZ camera transform differs")

    rows, columns = np.indices(shape, dtype=np.float64)
    reconstructed_position = np.zeros_like(position_m, dtype=np.float64)
    reconstructed_position[:, :, 0] = depth_m * (columns - intrinsics[0, 2]) / intrinsics[0, 0]
    reconstructed_position[:, :, 1] = depth_m * (rows - intrinsics[1, 2]) / intrinsics[1, 1]
    reconstructed_position[:, :, 2] = depth_m
    backprojection_error = float(np.max(np.abs(reconstructed_position[mask] - position_m[mask])))
    require(
        backprojection_error <= acceptance["maximum_position_backprojection_error_m"],
        "position backprojection gate failed",
    )
    normal_lengths = np.linalg.norm(normals[mask].astype(np.float64), axis=1)
    normal_unit_error = float(np.max(np.abs(normal_lengths - 1.0)))
    require(normal_unit_error <= acceptance["maximum_normal_unit_length_error"], "normal unit gate failed")

    recomputed_boundary = shifted_boundary_mask(
        mask,
        depth_m.astype(np.float64),
        normals.astype(np.float64),
        float(config["geometry_contract"]["boundary_depth_jump_m"]),
        float(config["geometry_contract"]["boundary_normal_jump_deg"]),
    )
    boundary_difference_count = int(np.count_nonzero(recomputed_boundary ^ boundary))
    require(boundary_difference_count == 0, "boundary mask does not reproduce from its declared rule")
    ray_dot = np.einsum("ijk,ijk->ij", normals.astype(np.float64), position_m.astype(np.float64))
    interior = mask & ~boundary
    maximum_interior_ray_dot = float(ray_dot[interior].max())
    require(
        maximum_interior_ray_dot <= acceptance["maximum_interior_normal_ray_dot"],
        "interior normal orientation gate failed",
    )
    boundary_non_front_count = int(np.count_nonzero(boundary & (ray_dot >= 0.0)))

    l0 = load_json(dependencies["l0_config"])
    records = target_records(
        scene["target_geometry_id"], l0["target_mesh"], float(scene["commanded_angle_deg"])
    )
    geometry = target_geometry(records, scene["target_geometry_id"])
    require(len(records) == acceptance["expected_target_triangle_count"], "independent target triangle count differs")
    require(len(geometry["vertices"]) == acceptance["expected_target_vertex_count"], "independent target vertex count differs")
    reference_mask, reference_depth_mm, _ = independent_convex_first_hits(
        records,
        camera,
        width,
        height,
        acceptance["expected_analytic_projection_bounds_px"],
    )
    mask_difference_count = int(np.count_nonzero(reference_mask ^ mask))
    require(
        mask_difference_count <= acceptance["maximum_independent_mask_difference_pixel_count"],
        f"independent target mask differs at {mask_difference_count} pixels",
    )
    common_mask = reference_mask & mask
    require(np.any(common_mask), "generated and independent target masks do not overlap")
    independent_depth_error_m = float(
        np.max(np.abs(reference_depth_mm[common_mask] / 1000.0 - depth_m[common_mask]))
    )
    require(
        independent_depth_error_m <= acceptance["maximum_independent_depth_error_m"],
        "independent target depth gate failed",
    )
    shading_mask, shading_depth_mm, shading_normals = independent_shading_normal_raster(
        geometry, camera, width, height
    )
    shading_mask_difference_count = int(np.count_nonzero(shading_mask ^ mask))
    require(
        shading_mask_difference_count <= acceptance["maximum_independent_mask_difference_pixel_count"],
        "independent shading raster mask gate failed",
    )
    shading_common_mask = shading_mask & mask
    shading_depth_error_m = float(
        np.max(np.abs(shading_depth_mm[shading_common_mask] / 1000.0 - depth_m[shading_common_mask]))
    )
    require(
        shading_depth_error_m <= acceptance["maximum_independent_depth_error_m"],
        "independent shading raster depth gate failed",
    )
    shading_normal_component_error = float(
        np.max(
            np.abs(
                shading_normals[shading_common_mask]
                - normals[shading_common_mask].astype(np.float64)
            )
        )
    )
    require(
        shading_normal_component_error
        <= acceptance["maximum_independent_shading_normal_component_error"],
        "independent Speos shading-normal gate failed",
    )

    point_world_mm = (
        np.asarray(camera["origin_world_mm"], dtype=np.float64)
        + position_m[mask].astype(np.float64) * 1000.0 @ axes_world
    )
    center_world_mm = np.asarray(
        [0.0, 0.0, float(l0["target_mesh"]["numerical_contact_offset_mm"])], dtype=np.float64
    )
    radial = point_world_mm - center_world_mm
    radial_length = np.linalg.norm(radial, axis=1)
    sphere_surface_residual_mm = float(np.max(np.abs(radial_length - 40.0)))
    require(
        sphere_surface_residual_mm <= acceptance["maximum_analytic_sphere_surface_residual_mm"],
        "analytic sphere surface gate failed",
    )
    normal_world = normals[mask].astype(np.float64) @ axes_world
    radial_cosine = np.clip(
        np.einsum("ij,ij->i", normal_world, radial / radial_length[:, None]), -1.0, 1.0
    )
    sphere_normal_error_deg = float(np.degrees(np.arccos(radial_cosine)).max())
    require(
        sphere_normal_error_deg <= acceptance["maximum_analytic_sphere_normal_error_deg"],
        "analytic sphere normal gate failed",
    )

    fixed_records = binary_stl_records(dependencies["fixed_context_stl"])
    rotating_records = binary_stl_records(dependencies["rotating_context_stl"])
    require(len(fixed_records) == acceptance["expected_fixed_context_triangle_count"], "fixed context count differs")
    require(len(rotating_records) == acceptance["expected_rotating_context_triangle_count"], "rotating context count differs")
    context_triangles = np.concatenate(
        (
            fixed_records["vertices"].astype(np.float64),
            rotating_records["vertices"].astype(np.float64)
            @ np.asarray(
                [
                    [math.cos(math.radians(float(scene["commanded_angle_deg"]))), -math.sin(math.radians(float(scene["commanded_angle_deg"]))), 0.0],
                    [math.sin(math.radians(float(scene["commanded_angle_deg"]))), math.cos(math.radians(float(scene["commanded_angle_deg"]))), 0.0],
                    [0.0, 0.0, 1.0],
                ]
            ).T,
        ),
        axis=0,
    )
    require(len(context_triangles) == acceptance["expected_context_triangle_count"], "reconstructed context count differs")
    context_bounds = [
        *context_triangles.reshape((-1, 3)).min(axis=0).tolist(),
        *context_triangles.reshape((-1, 3)).max(axis=0).tolist(),
    ]
    require(
        float(np.max(np.abs(np.asarray(context_bounds) - np.asarray(audit["context"]["bounds_mm"])))) <= 0.0001,
        "STL-reconstructed context bounds differ from the audited GLB",
    )
    context_bvh = TriangleBVH(context_triangles)
    origin_world_mm = np.asarray(camera["origin_world_mm"], dtype=np.float64)
    blocked_flags = np.asarray(
        [context_bvh.blocked(origin_world_mm, point) for point in point_world_mm], dtype=bool
    )
    blocked_count = int(np.count_nonzero(blocked_flags))
    require(
        blocked_count <= acceptance["maximum_context_occluded_target_pixel_count"],
        "independent context occlusion gate failed",
    )
    sample_indices = np.unique(np.linspace(0, len(point_world_mm) - 1, 17, dtype=np.int64))
    brute_force_mismatch_count = 0
    for index in sample_indices:
        brute_blocked = brute_force_segment_blocked(
            context_triangles, origin_world_mm, point_world_mm[index]
        )
        if brute_blocked != bool(blocked_flags[index]):
            brute_force_mismatch_count += 1
    require(brute_force_mismatch_count == 0, "BVH context result differs from brute-force samples")

    visible_count = int(np.count_nonzero(mask))
    boundary_count = int(np.count_nonzero(boundary))
    require(
        acceptance["minimum_visible_target_pixel_count"] <= visible_count <= acceptance["maximum_visible_target_pixel_count"],
        "visible target count gate failed",
    )
    require(boundary_count >= acceptance["minimum_boundary_pixel_count"], "boundary count gate failed")
    valid_depth = depth_m[mask].astype(np.float64)
    require(float(valid_depth.min()) >= acceptance["minimum_valid_depth_m"], "minimum depth gate failed")
    require(float(valid_depth.max()) <= acceptance["maximum_valid_depth_m"], "maximum depth gate failed")

    metrics = audit["metrics"]
    require(metrics["visible_target_pixel_count"] == visible_count, "audit visible count differs")
    require(metrics["geometry_boundary_pixel_count"] == boundary_count, "audit boundary count differs")
    require(metrics["context_occluded_target_pixel_count"] == blocked_count, "audit context count differs")
    require(
        metrics["boundary_non_front_facing_shading_normal_pixel_count"] == boundary_non_front_count,
        "audit boundary normal diagnostic differs",
    )
    close_float(metrics["minimum_depth_camera_z_m"], float(valid_depth.min()), 1e-7, "audit minimum depth")
    close_float(metrics["maximum_depth_camera_z_m"], float(valid_depth.max()), 1e-7, "audit maximum depth")
    close_float(
        metrics["maximum_normal_unit_length_error"],
        normal_unit_error,
        1e-12,
        "audit normal unit error",
    )
    close_float(
        metrics["maximum_position_backprojection_error_m"],
        backprojection_error,
        1e-12,
        "audit backprojection error",
    )
    close_float(
        metrics["maximum_interior_normal_ray_dot_m"],
        maximum_interior_ray_dot,
        1e-12,
        "audit interior normal-ray dot",
    )
    close_float(
        metrics["maximum_analytic_sphere_surface_residual_mm"],
        sphere_surface_residual_mm,
        1e-5,
        "audit sphere surface residual",
    )
    close_float(
        metrics["maximum_analytic_sphere_normal_error_deg"],
        sphere_normal_error_deg,
        1e-4,
        "audit sphere normal error",
    )

    return {
        "inputs": {
            "config": {"path": repository_relative(config_path), "sha256": sha256(config_path)},
            "audit": {"path": repository_relative(audit_path), "sha256": sha256(audit_path)},
            "generator": {"path": repository_relative(GENERATOR), "sha256": sha256(GENERATOR)},
        },
        "package": {
            "path": repository_relative(package),
            "artifact_count": len(artifacts),
            "npz_field_count": len(NPZ_FIELDS),
        },
        "independent_geometry_validation": {
            "visible_target_pixel_count": visible_count,
            "geometry_boundary_pixel_count": boundary_count,
            "boundary_rule_difference_pixel_count": boundary_difference_count,
            "independent_convex_mask_difference_pixel_count": mask_difference_count,
            "independent_convex_depth_max_abs_error_m": independent_depth_error_m,
            "independent_shading_raster_mask_difference_pixel_count": shading_mask_difference_count,
            "independent_shading_raster_depth_max_abs_error_m": shading_depth_error_m,
            "independent_shading_normal_component_max_abs_error": shading_normal_component_error,
            "independent_context_occluded_pixel_count": blocked_count,
            "brute_force_context_sample_count": int(len(sample_indices)),
            "brute_force_context_bvh_mismatch_count": brute_force_mismatch_count,
            "maximum_position_backprojection_error_m": backprojection_error,
            "maximum_normal_unit_length_error": normal_unit_error,
            "maximum_interior_normal_ray_dot_m": maximum_interior_ray_dot,
            "boundary_non_front_facing_shading_normal_pixel_count": boundary_non_front_count,
            "maximum_analytic_sphere_surface_residual_mm": sphere_surface_residual_mm,
            "maximum_analytic_sphere_normal_error_deg": sphere_normal_error_deg,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    arguments = parser.parse_args()
    validator_path = Path(__file__).resolve()
    report: dict[str, Any] = {
        "validation_id": "polycamera-v7-tt03-camera-geometry-gt-validation-v1",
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
        report.update(validate(arguments.config.resolve(), arguments.audit.resolve()))
        report["status"] = "passed"
    except Exception as error:
        report["failures"].append(f"{type(error).__name__}: {error}")
    output_path = arguments.output.resolve()
    try:
        output_path.relative_to(SPEOS_ROOT.resolve())
    except ValueError as exc:
        raise RuntimeError(f"validation output must remain under {SPEOS_ROOT}: {output_path}") from exc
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
