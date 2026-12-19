#!/usr/bin/env python3
"""Generate camera-aligned visible-surface geometry GT for the TT03 glass bridge."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import platform
import struct
import time
from typing import Any

import numpy as np

from run_pyspeos_v7_l0_matrix import (
    TriangleBVH,
    artifact_metadata,
    load_json,
    repository_relative,
    sha256,
    target_geometry,
    target_records,
    write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt03_camera_geometry_gt_config_v1.json"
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


def repository_path(value: str, label: str) -> Path:
    path = (REPO_ROOT / value).resolve()
    try:
        path.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise ValueError(f"{label} escapes the repository: {value}") from exc
    return path


def close_vector(actual: Any, expected: Any, tolerance: float, label: str) -> None:
    actual_array = np.asarray(actual, dtype=float)
    expected_array = np.asarray(expected, dtype=float)
    require(actual_array.shape == expected_array.shape, f"{label} shape differs")
    maximum = float(np.max(np.abs(actual_array - expected_array)))
    require(maximum <= tolerance, f"{label} differs by {maximum}, limit {tolerance}")


def gltf_node_matrix(node: dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=float).reshape((4, 4), order="F")
    translation = np.asarray(node.get("translation", [0.0, 0.0, 0.0]), dtype=float)
    scale = np.asarray(node.get("scale", [1.0, 1.0, 1.0]), dtype=float)
    x, y, z, w = np.asarray(node.get("rotation", [0.0, 0.0, 0.0, 1.0]), dtype=float)
    rotation = np.asarray(
        [
            [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
            [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
            [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
        ],
        dtype=float,
    )
    transform = np.eye(4)
    transform[:3, :3] = rotation @ np.diag(scale)
    transform[:3, 3] = translation
    return transform


def glb_triangles_world_mm(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    data = path.read_bytes()
    require(len(data) >= 28, "GLB is too short")
    magic, version, declared_length = struct.unpack_from("<4sII", data, 0)
    require(magic == b"glTF" and version == 2 and declared_length == len(data), "invalid GLB header")
    chunks: list[tuple[int, bytes]] = []
    offset = 12
    while offset < len(data):
        require(offset + 8 <= len(data), "truncated GLB chunk header")
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        end = offset + chunk_length
        require(end <= len(data), "truncated GLB chunk payload")
        chunks.append((chunk_type, data[offset:end]))
        offset = end
    require(chunks and chunks[0][0] == 0x4E4F534A, "GLB first chunk is not JSON")
    binary_chunks = [payload for kind, payload in chunks if kind == 0x004E4942]
    require(len(binary_chunks) == 1, "GLB must contain exactly one BIN chunk")
    binary_payload = binary_chunks[0]
    document = json.loads(chunks[0][1].decode("utf-8").rstrip(" \t\r\n\x00"))
    buffers = document.get("buffers", [])
    require(len(buffers) == 1 and "uri" not in buffers[0], "GLB must use one embedded buffer")
    declared_buffer_length = int(buffers[0]["byteLength"])
    require(
        declared_buffer_length <= len(binary_payload) <= declared_buffer_length + 3,
        "GLB embedded buffer length differs",
    )
    accessors = document.get("accessors", [])
    views = document.get("bufferViews", [])
    meshes = document.get("meshes", [])
    nodes = document.get("nodes", [])
    component_types = {5121: np.dtype("<u1"), 5123: np.dtype("<u2"), 5125: np.dtype("<u4"), 5126: np.dtype("<f4")}
    component_counts = {"SCALAR": 1, "VEC3": 3}

    def accessor_values(index: int) -> np.ndarray:
        accessor = accessors[index]
        require("sparse" not in accessor, "sparse GLB accessors are unsupported")
        require(not accessor.get("normalized", False), "normalized GLB accessors are unsupported")
        component_type = int(accessor["componentType"])
        value_type = accessor["type"]
        require(component_type in component_types, f"unsupported GLB component type: {component_type}")
        require(value_type in component_counts, f"unsupported GLB accessor type: {value_type}")
        view = views[accessor["bufferView"]]
        require(int(view.get("buffer", 0)) == 0, "GLB accessor references a non-embedded buffer")
        dtype = component_types[component_type]
        columns = component_counts[value_type]
        packed_size = dtype.itemsize * columns
        stride = int(view.get("byteStride", packed_size))
        require(stride >= packed_size, "GLB accessor stride is too short")
        byte_offset = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
        count = int(accessor["count"])
        required_end = byte_offset + (count - 1) * stride + packed_size if count else byte_offset
        require(required_end <= declared_buffer_length, "GLB accessor exceeds its embedded buffer")
        values = np.ndarray(
            shape=(count, columns),
            dtype=dtype,
            buffer=binary_payload,
            offset=byte_offset,
            strides=(stride, dtype.itemsize),
        )
        return values[:, 0] if columns == 1 else values

    triangle_blocks: list[np.ndarray] = []
    primitive_count = 0

    def visit(node_index: int, parent_transform: np.ndarray) -> None:
        nonlocal primitive_count
        node = nodes[node_index]
        transform = parent_transform @ gltf_node_matrix(node)
        if "mesh" in node:
            for primitive in meshes[int(node["mesh"])].get("primitives", []):
                require(int(primitive.get("mode", 4)) == 4, "GLB contains a non-triangle primitive")
                primitive_count += 1
                position_accessor = int(primitive["attributes"]["POSITION"])
                position_record = accessors[position_accessor]
                require(
                    int(position_record["componentType"]) == 5126 and position_record["type"] == "VEC3",
                    "GLB positions must be FLOAT VEC3",
                )
                positions_m = accessor_values(position_accessor).astype(np.float64)
                world_m = positions_m @ transform[:3, :3].T + transform[:3, 3]
                if "indices" in primitive:
                    indices = accessor_values(int(primitive["indices"])).astype(np.int64, copy=False)
                else:
                    indices = np.arange(len(world_m), dtype=np.int64)
                require(len(indices) % 3 == 0, "GLB triangle index count is not divisible by three")
                require(
                    len(indices) == 0 or (int(indices.min()) >= 0 and int(indices.max()) < len(world_m)),
                    "GLB triangle index is outside its POSITION accessor",
                )
                triangle_blocks.append((world_m[indices].reshape((-1, 3, 3)) * 1000.0))
        for child in node.get("children", []):
            visit(int(child), transform)

    scene_index = int(document.get("scene", 0))
    scenes = document.get("scenes", [])
    require(0 <= scene_index < len(scenes), "GLB default scene is invalid")
    for root in scenes[scene_index].get("nodes", []):
        visit(int(root), np.eye(4))
    require(triangle_blocks, "GLB contains no instantiated triangle geometry")
    triangles = np.concatenate(triangle_blocks, axis=0)
    require(np.all(np.isfinite(triangles)), "GLB triangles contain non-finite coordinates")
    flat = triangles.reshape((-1, 3))
    return triangles, {
        "sha256": sha256(path),
        "file_size": path.stat().st_size,
        "node_count": len(nodes),
        "mesh_count": len(meshes),
        "primitive_count": primitive_count,
        "triangle_count": len(triangles),
        "bounds_mm": [*flat.min(axis=0).tolist(), *flat.max(axis=0).tolist()],
    }


def target_camera_mesh(
    records: np.ndarray,
    target_id: str,
    origin_world_mm: np.ndarray,
    axes_world: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    geometry = target_geometry(records, target_id)
    triangle_blocks: list[np.ndarray] = []
    normal_blocks: list[np.ndarray] = []
    for face in geometry["faces"]:
        vertices_camera = (face["vertices"] - origin_world_mm) @ axes_world.T
        normals_camera = face["normals"] @ axes_world.T
        triangle_blocks.append(vertices_camera[face["facets"]])
        normal_blocks.append(normals_camera[face["facets"]])
    return np.concatenate(triangle_blocks), np.concatenate(normal_blocks), geometry


def rasterize_target(
    triangles_camera_mm: np.ndarray,
    triangle_normals_camera: np.ndarray,
    intrinsics: np.ndarray,
    width: int,
    height: int,
) -> dict[str, np.ndarray]:
    require(np.all(triangles_camera_mm[:, :, 2] > 0.0), "target has vertices behind the camera")
    fx, fy = float(intrinsics[0, 0]), float(intrinsics[1, 1])
    cx, cy = float(intrinsics[0, 2]), float(intrinsics[1, 2])
    depth = np.full((height, width), np.inf, dtype=np.float64)
    normals = np.zeros((height, width, 3), dtype=np.float64)
    triangle_index = np.full((height, width), -1, dtype=np.int32)
    tolerance = 1e-10

    for index, (triangle, vertex_normals) in enumerate(
        zip(triangles_camera_mm, triangle_normals_camera, strict=True)
    ):
        z = triangle[:, 2]
        projected = np.column_stack((cx + fx * triangle[:, 0] / z, cy + fy * triangle[:, 1] / z))
        x0 = max(0, int(math.ceil(float(projected[:, 0].min()) - tolerance)))
        x1 = min(width - 1, int(math.floor(float(projected[:, 0].max()) + tolerance)))
        y0 = max(0, int(math.ceil(float(projected[:, 1].min()) - tolerance)))
        y1 = min(height - 1, int(math.floor(float(projected[:, 1].max()) + tolerance)))
        if x0 > x1 or y0 > y1:
            continue
        x_grid, y_grid = np.meshgrid(
            np.arange(x0, x1 + 1, dtype=np.float64),
            np.arange(y0, y1 + 1, dtype=np.float64),
        )
        x_a, y_a = projected[0]
        x_b, y_b = projected[1]
        x_c, y_c = projected[2]
        denominator = (y_b - y_c) * (x_a - x_c) + (x_c - x_b) * (y_a - y_c)
        if abs(float(denominator)) <= 1e-15:
            continue
        weight_a = ((y_b - y_c) * (x_grid - x_c) + (x_c - x_b) * (y_grid - y_c)) / denominator
        weight_b = ((y_c - y_a) * (x_grid - x_c) + (x_a - x_c) * (y_grid - y_c)) / denominator
        weight_c = 1.0 - weight_a - weight_b
        inside = (
            (weight_a >= -tolerance)
            & (weight_b >= -tolerance)
            & (weight_c >= -tolerance)
        )
        if not np.any(inside):
            continue
        inverse_depth = weight_a / z[0] + weight_b / z[1] + weight_c / z[2]
        candidate_depth = np.divide(
            1.0,
            inverse_depth,
            out=np.full_like(inverse_depth, np.inf),
            where=inverse_depth > 0.0,
        )
        depth_region = depth[y0 : y1 + 1, x0 : x1 + 1]
        update = inside & (candidate_depth < depth_region - 1e-9)
        if not np.any(update):
            continue
        perspective_weights = np.stack(
            (weight_a / z[0], weight_b / z[1], weight_c / z[2]), axis=-1
        ) / inverse_depth[:, :, None]
        candidate_normals = np.einsum("...i,ij->...j", perspective_weights, vertex_normals)
        depth_region[update] = candidate_depth[update]
        normals_region = normals[y0 : y1 + 1, x0 : x1 + 1]
        normals_region[update] = candidate_normals[update]
        index_region = triangle_index[y0 : y1 + 1, x0 : x1 + 1]
        index_region[update] = index

    mask = np.isfinite(depth)
    require(np.any(mask), "target rasterization produced an empty mask")
    normal_lengths = np.linalg.norm(normals[mask], axis=1)
    require(np.all(normal_lengths > 1e-12), "rasterized target contains zero normals")
    normals[mask] /= normal_lengths[:, None]
    rows, columns = np.indices((height, width), dtype=np.float64)
    position = np.zeros((height, width, 3), dtype=np.float64)
    position[:, :, 0] = depth * (columns - cx) / fx
    position[:, :, 1] = depth * (rows - cy) / fy
    position[:, :, 2] = depth
    position[~mask] = 0.0
    depth[~mask] = 0.0
    return {
        "mask": mask,
        "depth_mm": depth,
        "position_camera_mm": position,
        "normal_camera": normals,
        "triangle_index": triangle_index,
    }


def boundary_mask(
    mask: np.ndarray,
    depth_m: np.ndarray,
    normals: np.ndarray,
    depth_jump_m: float,
    normal_jump_deg: float,
) -> np.ndarray:
    boundary = np.zeros_like(mask)
    cosine_limit = math.cos(math.radians(normal_jump_deg))
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        shifted_mask = np.roll(mask, shift=(dy, dx), axis=(0, 1))
        shifted_depth = np.roll(depth_m, shift=(dy, dx), axis=(0, 1))
        shifted_normals = np.roll(normals, shift=(dy, dx), axis=(0, 1))
        if dy == -1:
            shifted_mask[-1, :] = False
        elif dy == 1:
            shifted_mask[0, :] = False
        elif dx == -1:
            shifted_mask[:, -1] = False
        else:
            shifted_mask[:, 0] = False
        boundary |= mask & ~shifted_mask
        joint = mask & shifted_mask
        normal_dot = np.einsum("ijk,ijk->ij", normals, shifted_normals)
        boundary |= joint & (
            (np.abs(depth_m - shifted_depth) > depth_jump_m) | (normal_dot < cosine_limit)
        )
    return boundary & mask


def projected_bounds(vertices_world_mm: np.ndarray, camera: dict[str, Any]) -> list[float]:
    origin = np.asarray(camera["origin_world_mm"], dtype=float)
    axes = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=float,
    )
    points = (vertices_world_mm - origin) @ axes.T
    require(np.all(points[:, 2] > 0.0), "target projection includes points behind the camera")
    intrinsics = np.asarray(camera["intrinsics_render_px"], dtype=float)
    u = intrinsics[0, 2] + intrinsics[0, 0] * points[:, 0] / points[:, 2]
    v = intrinsics[1, 2] + intrinsics[1, 1] * points[:, 1] / points[:, 2]
    return [float(u.min()), float(v.min()), float(u.max()), float(v.max())]


def package_files(package: Path) -> set[Path]:
    return {path.resolve() for path in package.rglob("*") if path.is_file()}


def generate(config_path: Path) -> dict[str, Any]:
    started = time.perf_counter()
    config = load_json(config_path)
    require(config["manifest_id"] == "polycamera-v7-tt03-camera-geometry-gt-config-v1", "config ID differs")
    dependencies = {
        name: repository_path(value, f"dependency {name}")
        for name, value in config["dependencies"].items()
    }
    for name, path in dependencies.items():
        require(path.is_file(), f"dependency is missing: {name}: {path}")
    for name, expected_hash in config["frozen_sha256"].items():
        require(sha256(dependencies[name]) == expected_hash, f"frozen dependency hash differs: {name}")

    bridge_validation = load_json(dependencies["glass_bridge_validation"])
    bridge_audit = load_json(dependencies["glass_bridge_audit"])
    require(bridge_validation.get("status") == "passed", "glass bridge validation did not pass")
    require(bridge_audit.get("execution_status") == "passed", "glass bridge audit did not pass")
    require(
        bridge_validation["inputs"]["config"]
        == {
            "path": repository_relative(dependencies["glass_bridge_config"], "glass bridge config"),
            "sha256": sha256(dependencies["glass_bridge_config"]),
        },
        "glass bridge validation config identity is stale",
    )
    require(
        bridge_validation["inputs"]["audit"]
        == {
            "path": repository_relative(dependencies["glass_bridge_audit"], "glass bridge audit"),
            "sha256": sha256(dependencies["glass_bridge_audit"]),
        },
        "glass bridge validation audit identity is stale",
    )
    require(
        bridge_audit["input_sha256"]["config"] == sha256(dependencies["glass_bridge_config"]),
        "glass bridge audit config identity is stale",
    )
    scene = config["scene"]
    bridge_case = bridge_audit["bridge_case"]
    require(bridge_case["turntable_station_id"] == scene["turntable_station_id"], "bridge station differs")
    require(bridge_case["target_geometry_id"] == scene["target_geometry_id"], "bridge target differs")
    require(bridge_case["material_id"] == scene["target_material_id"], "bridge material differs")
    require(bridge_case["polarization_case_id"] == scene["source_bridge_case_id"], "bridge source case differs")
    require(float(bridge_case["commanded_angle_deg"]) == float(scene["commanded_angle_deg"]), "bridge angle differs")

    l0 = load_json(dependencies["l0_config"])
    camera_config = load_json(dependencies["camera_smoke_config"])
    camera = camera_config["camera"]
    require(bridge_audit["camera"] == camera, "bridge camera differs from the camera contract")
    width, height = [int(value) for value in camera["render_resolution_px"]]
    acceptance = config["acceptance"]
    require(width == acceptance["expected_render_width_px"], "camera render width differs")
    require(height == acceptance["expected_render_height_px"], "camera render height differs")
    origin_world_mm = np.asarray(camera["origin_world_mm"], dtype=np.float64)
    axes_world = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=np.float64,
    )
    require(np.allclose(axes_world @ axes_world.T, np.eye(3), rtol=0.0, atol=1e-12), "camera axes are not orthonormal")
    require(float(np.linalg.det(axes_world)) > 0.0, "camera axes are not right-handed")
    intrinsics = np.asarray(camera["intrinsics_render_px"], dtype=np.float64)

    records = target_records(scene["target_geometry_id"], l0["target_mesh"], float(scene["commanded_angle_deg"]))
    triangles_camera, triangle_normals_camera, geometry = target_camera_mesh(
        records, scene["target_geometry_id"], origin_world_mm, axes_world
    )
    require(len(records) == acceptance["expected_target_triangle_count"], "target triangle count differs")
    require(len(geometry["vertices"]) == acceptance["expected_target_vertex_count"], "target vertex count differs")
    raster = rasterize_target(triangles_camera, triangle_normals_camera, intrinsics, width, height)
    pre_context_mask = raster["mask"].copy()

    context_triangles, context_metrics = glb_triangles_world_mm(dependencies["tt03_context_glb"])
    require(
        len(context_triangles) == acceptance["expected_context_triangle_count"],
        "context triangle count differs",
    )
    context_bvh = TriangleBVH(context_triangles)
    visible_locations = np.argwhere(pre_context_mask)
    context_occluded = np.zeros(len(visible_locations), dtype=bool)
    for item_index, (row, column) in enumerate(visible_locations):
        point_camera = raster["position_camera_mm"][row, column]
        point_world = origin_world_mm + point_camera @ axes_world
        context_occluded[item_index] = context_bvh.blocked(origin_world_mm, point_world)
    if np.any(context_occluded):
        blocked_locations = visible_locations[context_occluded]
        raster["mask"][blocked_locations[:, 0], blocked_locations[:, 1]] = False

    mask = raster["mask"]
    depth_m = raster["depth_mm"] / 1000.0
    position_camera_m = raster["position_camera_mm"] / 1000.0
    normal_camera = raster["normal_camera"]
    depth_m[~mask] = 0.0
    position_camera_m[~mask] = 0.0
    normal_camera[~mask] = 0.0
    geometry_boundary = boundary_mask(
        mask,
        depth_m,
        normal_camera,
        float(config["geometry_contract"]["boundary_depth_jump_m"]),
        float(config["geometry_contract"]["boundary_normal_jump_deg"]),
    )
    depth_output_m = depth_m.astype(np.float32)
    position_output_m = position_camera_m.astype(np.float32)
    normal_output_camera = normal_camera.astype(np.float32)

    visible_count = int(np.count_nonzero(mask))
    boundary_count = int(np.count_nonzero(geometry_boundary))
    occluded_count = int(np.count_nonzero(context_occluded))
    require(
        acceptance["minimum_visible_target_pixel_count"] <= visible_count <= acceptance["maximum_visible_target_pixel_count"],
        f"visible target pixel count is outside acceptance: {visible_count}",
    )
    require(boundary_count >= acceptance["minimum_boundary_pixel_count"], "boundary pixel count is too small")
    require(occluded_count <= acceptance["maximum_context_occluded_target_pixel_count"], "context occlusion count is too large")
    valid_depth = depth_output_m[mask].astype(np.float64)
    require(float(valid_depth.min()) >= acceptance["minimum_valid_depth_m"], "minimum depth is too small")
    require(float(valid_depth.max()) <= acceptance["maximum_valid_depth_m"], "maximum depth is too large")
    normal_lengths = np.linalg.norm(normal_output_camera[mask].astype(np.float64), axis=1)
    normal_unit_error = float(np.max(np.abs(normal_lengths - 1.0)))
    require(normal_unit_error <= acceptance["maximum_normal_unit_length_error"], "normal unit error is too large")
    ray_dot = np.einsum(
        "ijk,ijk->ij",
        normal_output_camera.astype(np.float64),
        position_output_m.astype(np.float64),
    )
    interior_mask = mask & ~geometry_boundary
    require(np.any(interior_mask), "geometry boundary consumes the complete target mask")
    maximum_interior_normal_ray_dot = float(ray_dot[interior_mask].max())
    require(
        maximum_interior_normal_ray_dot <= acceptance["maximum_interior_normal_ray_dot"],
        "interior visible normals are not outward-facing front-surface normals",
    )
    boundary_non_front_facing_count = int(np.count_nonzero(geometry_boundary & (ray_dot >= 0.0)))

    rows, columns = np.indices((height, width), dtype=np.float64)
    reconstructed = np.zeros_like(position_output_m, dtype=np.float64)
    reconstructed[:, :, 0] = depth_output_m * (columns - intrinsics[0, 2]) / intrinsics[0, 0]
    reconstructed[:, :, 1] = depth_output_m * (rows - intrinsics[1, 2]) / intrinsics[1, 1]
    reconstructed[:, :, 2] = depth_output_m
    backprojection_error = float(
        np.max(np.abs(reconstructed[mask] - position_output_m[mask].astype(np.float64)))
    )
    require(
        backprojection_error <= acceptance["maximum_position_backprojection_error_m"],
        "position backprojection error is too large",
    )

    point_world_mm = origin_world_mm + (
        position_output_m[mask].astype(np.float64) * 1000.0
    ) @ axes_world
    sphere_center = np.asarray([0.0, 0.0, float(l0["target_mesh"]["numerical_contact_offset_mm"])])
    radial = point_world_mm - sphere_center
    radial_length = np.linalg.norm(radial, axis=1)
    sphere_surface_residual = float(np.max(np.abs(radial_length - 40.0)))
    require(
        sphere_surface_residual <= acceptance["maximum_analytic_sphere_surface_residual_mm"],
        "analytic sphere surface residual is too large",
    )
    normal_world = normal_output_camera[mask].astype(np.float64) @ axes_world
    radial_unit = radial / radial_length[:, None]
    radial_cosine = np.clip(np.einsum("ij,ij->i", normal_world, radial_unit), -1.0, 1.0)
    sphere_normal_error_deg = float(np.degrees(np.arccos(radial_cosine)).max())
    require(
        sphere_normal_error_deg <= acceptance["maximum_analytic_sphere_normal_error_deg"],
        "analytic sphere normal error is too large",
    )

    analytic_bounds = projected_bounds(records["vertices"].reshape((-1, 3)), camera)
    close_vector(
        analytic_bounds,
        acceptance["expected_analytic_projection_bounds_px"],
        float(acceptance["maximum_analytic_projection_bounds_error_px"]),
        "analytic target projection bounds",
    )
    mask_rows, mask_columns = np.nonzero(mask)
    raster_bounds = [
        int(mask_columns.min()),
        int(mask_rows.min()),
        int(mask_columns.max()),
        int(mask_rows.max()),
    ]

    transform_camera_world_m = np.eye(4, dtype=np.float64)
    transform_camera_world_m[:3, :3] = axes_world
    transform_camera_world_m[:3, 3] = -axes_world @ (origin_world_mm / 1000.0)

    outputs = config["outputs"]
    package = repository_path(outputs["artifact_directory"], "artifact directory")
    package.mkdir(parents=True, exist_ok=True)
    npz_path = (package / outputs["geometry_npz"]).resolve()
    metadata_path = (package / outputs["geometry_metadata"]).resolve()
    require(npz_path.parent == package and metadata_path.parent == package, "output file escapes package")
    temporary_npz = npz_path.with_name(npz_path.name + ".tmp.npz")
    np.savez_compressed(
        temporary_npz,
        target_visibility_mask=mask.astype(np.bool_),
        geometry_boundary_mask=geometry_boundary.astype(np.bool_),
        depth_camera_z_m=depth_output_m,
        position_camera_m=position_output_m,
        normal_camera_outward_smooth=normal_output_camera,
        intrinsics_render_px=intrinsics,
        T_camera_world_m=transform_camera_world_m,
    )
    temporary_npz.replace(npz_path)
    with np.load(npz_path, allow_pickle=False) as payload:
        require(set(payload.files) == NPZ_FIELDS, "written NPZ field set differs")

    metadata = {
        "metadata_id": "polycamera-v7-tt03-camera-geometry-gt-metadata-v1",
        "schema_version": 1,
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "scene": scene,
        "geometry_contract": config["geometry_contract"],
        "frames": {
            "world": "W",
            "camera": f"C_{camera['camera_id']}",
        },
        "transforms": {
            "T_camera_world_m": {
                "from_frame": "world",
                "to_frame": "camera",
                "length_unit": "m",
                "vector_convention": "column_vector_left_multiply",
            }
        },
        "array_shapes": {
            "target_visibility_mask": [height, width],
            "geometry_boundary_mask": [height, width],
            "depth_camera_z_m": [height, width],
            "position_camera_m": [height, width, 3],
            "normal_camera_outward_smooth": [height, width, 3],
            "intrinsics_render_px": [3, 3],
            "T_camera_world_m": [4, 4],
        },
        "array_dtypes": {
            "target_visibility_mask": "bool",
            "geometry_boundary_mask": "bool",
            "depth_camera_z_m": "float32",
            "position_camera_m": "float32",
            "normal_camera_outward_smooth": "float32",
            "intrinsics_render_px": "float64",
            "T_camera_world_m": "float64",
        },
        "npz_path": repository_relative(npz_path, "geometry NPZ"),
        "npz_sha256": sha256(npz_path),
    }
    write_json(metadata_path, metadata)
    expected_files = {npz_path, metadata_path}
    require(package_files(package) == expected_files, "geometry package contains unexpected files")

    metrics = {
        "visible_target_pixel_count": visible_count,
        "pre_context_target_pixel_count": int(np.count_nonzero(pre_context_mask)),
        "context_occluded_target_pixel_count": occluded_count,
        "geometry_boundary_pixel_count": boundary_count,
        "visible_target_fraction_of_raster": visible_count / float(width * height),
        "analytic_projection_bounds_px": analytic_bounds,
        "visible_raster_bounds_px": raster_bounds,
        "minimum_depth_camera_z_m": float(valid_depth.min()),
        "maximum_depth_camera_z_m": float(valid_depth.max()),
        "maximum_normal_unit_length_error": normal_unit_error,
        "maximum_interior_normal_ray_dot_m": maximum_interior_normal_ray_dot,
        "boundary_non_front_facing_shading_normal_pixel_count": boundary_non_front_facing_count,
        "maximum_position_backprojection_error_m": backprojection_error,
        "maximum_analytic_sphere_surface_residual_mm": sphere_surface_residual,
        "maximum_analytic_sphere_normal_error_deg": sphere_normal_error_deg,
    }
    audit = {
        "audit_id": "polycamera-v7-tt03-camera-geometry-gt-results-v1",
        "schema_version": 1,
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "execution_status": "passed",
        "last_completed_stage": "tt03_camera_geometry_ground_truth_generated",
        "config_path": repository_relative(config_path, "config"),
        "input_sha256": {
            "config": sha256(config_path),
            "generator": sha256(Path(__file__).resolve()),
            **{name: sha256(path) for name, path in dependencies.items()},
        },
        "scene": scene,
        "camera": camera,
        "geometry_contract": config["geometry_contract"],
        "acceptance": acceptance,
        "target": {
            "triangle_count": len(records),
            "speos_vertex_count": len(geometry["vertices"]),
            "world_bounds_mm": [
                *records["vertices"].reshape((-1, 3)).min(axis=0).astype(float).tolist(),
                *records["vertices"].reshape((-1, 3)).max(axis=0).astype(float).tolist(),
            ],
            "closed_mesh_topology": geometry["closed_mesh_topology"],
        },
        "context": context_metrics,
        "metrics": metrics,
        "artifacts": [
            artifact_metadata(npz_path, "tt03_camera_geometry_gt_npz"),
            artifact_metadata(metadata_path, "tt03_camera_geometry_gt_metadata"),
        ],
        "runtime": {
            "elapsed_seconds": time.perf_counter() - started,
            "python_version": platform.python_version(),
            "numpy_version": np.__version__,
        },
    }
    audit_path = repository_path(outputs["audit"], "audit")
    write_json(audit_path, audit)
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    arguments = parser.parse_args()
    config_path = arguments.config.resolve()
    audit = generate(config_path)
    print(json.dumps({"execution_status": audit["execution_status"], "metrics": audit["metrics"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
