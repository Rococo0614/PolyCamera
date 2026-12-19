#!/usr/bin/env python3
"""Run the 80-case unfixtured v7 Mode A L0 Speos screening matrix."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import time
import uuid
from typing import Any

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_l0_matrix_run_config_v1.json"
PARTITION_SCRIPT = Path(__file__).parent / "prepare_v7_l0_matrix_partition.py"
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


def artifact_metadata(path: Path, role: str) -> dict[str, Any]:
    return {
        "role": role,
        "path": repository_relative(path, role),
        "file_size": path.stat().st_size,
        "sha256": sha256(path),
    }


def normalized(vector: list[float] | np.ndarray) -> np.ndarray:
    values = np.asarray(vector, dtype=float)
    length = np.linalg.norm(values)
    if length == 0.0:
        raise ValueError("zero-length vector")
    return values / length


def binary_stl_records(path: Path) -> np.ndarray:
    data = path.read_bytes()
    if len(data) < 84:
        raise ValueError(f"binary STL is too short: {path}")
    count = struct.unpack_from("<I", data, 80)[0]
    if len(data) != 84 + 50 * count:
        raise ValueError(f"binary STL length mismatch: {path}")
    return np.frombuffer(data, dtype=STL_DTYPE, count=count, offset=84).copy()


def records_from_triangles(triangles: np.ndarray) -> np.ndarray:
    triangles = np.asarray(triangles, dtype=np.float64)
    records = np.zeros(len(triangles), dtype=STL_DTYPE)
    records["vertices"] = triangles.astype("<f4")
    cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(cross, axis=1)
    if np.any(lengths <= 1e-12):
        raise ValueError("procedural target contains a degenerate triangle")
    records["normal"] = (cross / lengths[:, None]).astype("<f4")
    return records


def transform_records(records: np.ndarray, angle_deg: float) -> np.ndarray:
    angle = math.radians(angle_deg)
    cosine = math.cos(angle)
    sine = math.sin(angle)
    rotation = np.asarray(
        [[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]], dtype=float
    )
    result = records.copy()
    result["vertices"] = (records["vertices"].astype(float) @ rotation.T).astype("<f4")
    result["normal"] = (records["normal"].astype(float) @ rotation.T).astype("<f4")
    return result


def sphere_target(config: dict[str, Any]) -> np.ndarray:
    longitude_count = int(config["sphere_longitude_segments"])
    latitude_count = int(config["sphere_latitude_segments"])
    radius = 40.0
    center = np.asarray([0.0, 0.0, float(config["numerical_contact_offset_mm"])])
    south = center + np.asarray([0.0, 0.0, -radius])
    north = center + np.asarray([0.0, 0.0, radius])
    rings = []
    for latitude_index in range(1, latitude_count):
        latitude = -math.pi / 2.0 + math.pi * latitude_index / latitude_count
        rings.append(
            np.asarray(
                [
                    center
                    +
                    radius
                    * np.asarray(
                        [
                            math.cos(latitude) * math.cos(2.0 * math.pi * index / longitude_count),
                            math.cos(latitude) * math.sin(2.0 * math.pi * index / longitude_count),
                            math.sin(latitude),
                        ]
                    )
                    for index in range(longitude_count)
                ]
            )
        )
    triangles: list[np.ndarray] = []
    for longitude_index in range(longitude_count):
        following = (longitude_index + 1) % longitude_count
        triangles.append(np.asarray([south, rings[0][following], rings[0][longitude_index]]))
        for ring_index in range(len(rings) - 1):
            lower = rings[ring_index]
            upper = rings[ring_index + 1]
            triangles.extend(
                [
                    np.asarray([lower[longitude_index], lower[following], upper[following]]),
                    np.asarray([lower[longitude_index], upper[following], upper[longitude_index]]),
                ]
            )
        triangles.append(np.asarray([rings[-1][longitude_index], rings[-1][following], north]))
    for triangle in triangles:
        normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
        if np.dot(normal, triangle.mean(axis=0) - center) < 0.0:
            triangle[[1, 2]] = triangle[[2, 1]]
    return records_from_triangles(np.asarray(triangles))


def stair_target(config: dict[str, Any]) -> np.ndarray:
    x_edges = [-45.0, -22.5, 0.0, 22.5, 45.0]
    offset = float(config["numerical_contact_offset_mm"])
    top_z = [-30.0 + offset, -20.0 + offset, -10.0 + offset, offset]
    y_min, y_max, z_bottom = -25.0, 25.0, -40.0 + offset
    triangles: list[np.ndarray] = []

    def add_quad(points: list[list[float]], outward: list[float]) -> None:
        first = np.asarray([points[0], points[1], points[2]], dtype=float)
        second = np.asarray([points[0], points[2], points[3]], dtype=float)
        if np.dot(np.cross(first[1] - first[0], first[2] - first[0]), outward) < 0.0:
            first[[1, 2]] = first[[2, 1]]
            second = np.asarray([points[0], points[3], points[2]], dtype=float)
        triangles.extend([first, second])

    for x_index in range(4):
        x0, x1, z_top = x_edges[x_index], x_edges[x_index + 1], top_z[x_index]
        add_quad(
            [[x0, y_min, z_bottom], [x0, y_max, z_bottom], [x1, y_max, z_bottom], [x1, y_min, z_bottom]],
            [0, 0, -1],
        )
        add_quad(
            [[x0, y_min, z_top], [x1, y_min, z_top], [x1, y_max, z_top], [x0, y_max, z_top]],
            [0, 0, 1],
        )
        for z_index in range(x_index + 1):
            z0 = z_bottom + 10.0 * z_index
            z1 = z0 + 10.0
            add_quad(
                [[x0, y_min, z0], [x1, y_min, z0], [x1, y_min, z1], [x0, y_min, z1]],
                [0, -1, 0],
            )
            add_quad(
                [[x0, y_max, z0], [x0, y_max, z1], [x1, y_max, z1], [x1, y_max, z0]],
                [0, 1, 0],
            )
    add_quad(
        [[-45, y_min, z_bottom], [-45, y_min, top_z[0]], [-45, y_max, top_z[0]], [-45, y_max, z_bottom]],
        [-1, 0, 0],
    )
    for z_index in range(4):
        z0 = z_bottom + 10.0 * z_index
        z1 = z0 + 10.0
        add_quad(
            [[45, y_min, z0], [45, y_max, z0], [45, y_max, z1], [45, y_min, z1]],
            [1, 0, 0],
        )
    for boundary_index in range(1, 4):
        x = x_edges[boundary_index]
        lower = top_z[boundary_index - 1]
        upper = top_z[boundary_index]
        add_quad(
            [[x, y_min, lower], [x, y_min, upper], [x, y_max, upper], [x, y_max, lower]],
            [-1, 0, 0],
        )
    return records_from_triangles(np.asarray(triangles))


def target_records(target_id: str, mesh_config: dict[str, Any], angle_deg: float) -> np.ndarray:
    if target_id == "near_sphere_80":
        records = sphere_target(mesh_config)
    elif target_id == "near_stair_90x50x40":
        records = stair_target(mesh_config)
    else:
        raise ValueError(f"unsupported target: {target_id}")
    records = transform_records(records, angle_deg)
    closed_mesh_topology(records)
    return records


def closed_mesh_topology(records: np.ndarray) -> dict[str, int]:
    vertices, inverse = np.unique(
        records["vertices"].reshape((-1, 3)).astype(np.float64), axis=0, return_inverse=True
    )
    facets = inverse.reshape((-1, 3))
    directed_edges = np.concatenate(
        (facets[:, [0, 1]], facets[:, [1, 2]], facets[:, [2, 0]]), axis=0
    )
    undirected_edges = np.sort(directed_edges, axis=1)
    unique_edges, edge_inverse, counts = np.unique(
        undirected_edges, axis=0, return_inverse=True, return_counts=True
    )
    boundary_count = int(np.count_nonzero(counts == 1))
    nonmanifold_count = int(np.count_nonzero(counts > 2))
    edge_directions = np.where(directed_edges[:, 0] < directed_edges[:, 1], 1, -1)
    direction_balance = np.bincount(edge_inverse, weights=edge_directions)
    orientation_error_count = int(np.count_nonzero((counts == 2) & (direction_balance != 0)))
    if boundary_count or nonmanifold_count or orientation_error_count:
        raise RuntimeError(
            "procedural target is not a closed consistently oriented 2-manifold: "
            f"boundary={boundary_count}, nonmanifold={nonmanifold_count}, "
            f"orientation={orientation_error_count}"
        )
    return {
        "vertex_count": len(vertices),
        "edge_count": len(unique_edges),
        "boundary_edge_count": boundary_count,
        "nonmanifold_edge_count": nonmanifold_count,
        "orientation_error_count": orientation_error_count,
    }


def indexed_mesh(records: np.ndarray) -> dict[str, np.ndarray]:
    triangle_vertices = records["vertices"].reshape((-1, 3)).astype(np.float64)
    vertices, inverse = np.unique(triangle_vertices, axis=0, return_inverse=True)
    facets = inverse.reshape((-1, 3))
    accumulated_normals = np.zeros_like(vertices)
    face_normals = records["normal"].astype(np.float64)
    for corner in range(3):
        np.add.at(accumulated_normals, facets[:, corner], face_normals)
    lengths = np.linalg.norm(accumulated_normals, axis=1)
    if np.any(lengths <= 1e-12):
        raise RuntimeError("target mesh contains a vertex without a valid normal")
    normals = accumulated_normals / lengths[:, None]
    return {"vertices": vertices, "facets": facets, "normals": normals}


def target_geometry(records: np.ndarray, target_id: str) -> dict[str, Any]:
    if target_id == "near_sphere_80":
        faces = [indexed_mesh(records)]
    elif target_id == "near_stair_90x50x40":
        coplanar_groups: dict[tuple[float, ...], list[np.void]] = {}
        for record in records:
            normal = normalized(record["normal"])
            plane_offset = float(np.dot(normal, record["vertices"][0]))
            key = (*np.round(normal, 6).tolist(), round(plane_offset, 4))
            coplanar_groups.setdefault(key, []).append(record)
        faces = [indexed_mesh(np.asarray(group, dtype=STL_DTYPE)) for group in coplanar_groups.values()]
    else:
        raise ValueError(f"unsupported target: {target_id}")
    vertices: list[np.ndarray] = []
    facets: list[np.ndarray] = []
    vertex_offset = 0
    for face in faces:
        vertices.append(face["vertices"])
        facets.append(face["facets"] + vertex_offset)
        vertex_offset += len(face["vertices"])
    return {
        "faces": faces,
        "vertices": np.concatenate(vertices),
        "facets": np.concatenate(facets),
        "closed_mesh_topology": closed_mesh_topology(records),
    }


def add_mesh_body(root: Any, name: str, geometry: dict[str, Any]) -> Any:
    body = root.create_body(name=name)
    for index, mesh in enumerate(geometry["faces"], start=1):
        face = body.create_face(name=f"{name}_FACE_{index:03d}")
        face.vertices = mesh["vertices"].astype(float).ravel().tolist()
        face.facets = mesh["facets"].astype(int).ravel().tolist()
        face.normals = mesh["normals"].astype(float).ravel().tolist()
    return body


def orthogonal_face_axes(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    reference = np.asarray([0.0, 0.0, 1.0])
    if abs(float(np.dot(normal, reference))) > 0.95:
        reference = np.asarray([0.0, 1.0, 0.0])
    x_axis = normalized(np.cross(reference, normal))
    y_axis = normalized(np.cross(normal, x_axis))
    return x_axis, y_axis


def add_rectangle_source_face(
    root: Any,
    name: str,
    center: np.ndarray,
    normal: np.ndarray,
    size: list[float],
) -> Any:
    x_axis, y_axis = orthogonal_face_axes(normal)
    half_x, half_y = size[0] / 2.0, size[1] / 2.0
    points = [
        center - half_x * x_axis - half_y * y_axis,
        center + half_x * x_axis - half_y * y_axis,
        center + half_x * x_axis + half_y * y_axis,
        center - half_x * x_axis + half_y * y_axis,
    ]
    body = root.create_body(name=f"{name}_GEOMETRY")
    face = body.create_face(name=f"{name}_FACE")
    face.vertices = [float(value) for point in points for value in point]
    face.facets = [0, 1, 2, 0, 2, 3]
    face.normals = [float(value) for _ in points for value in normal]
    return face


def add_annular_source_face(root: Any, config: dict[str, Any]) -> Any:
    normal = normalized(config["emission_axis_world"])
    center = np.asarray(config["center_world_mm"], dtype=float) + float(
        config["numerical_launch_offset_mm"]
    ) * normal
    x_axis, y_axis = orthogonal_face_axes(normal)
    outer = float(config["outer_diameter_mm"]) / 2.0
    inner = float(config["inner_diameter_mm"]) / 2.0
    segments = int(config["angular_segments"])
    vertices: list[float] = []
    normals: list[float] = []
    facets: list[int] = []
    for index in range(segments):
        angles = [2.0 * math.pi * index / segments, 2.0 * math.pi * (index + 1) / segments]
        outside = [center + outer * (math.cos(a) * x_axis + math.sin(a) * y_axis) for a in angles]
        inside = [center + inner * (math.cos(a) * x_axis + math.sin(a) * y_axis) for a in angles]
        quad = [outside[0], outside[1], inside[1], inside[0]]
        base = len(vertices) // 3
        vertices.extend(float(value) for point in quad for value in point)
        normals.extend(float(value) for _ in quad for value in normal)
        facets.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    body = root.create_body(name="SOURCE_RING_NORMALIZED_GEOMETRY")
    face = body.create_face(name="SOURCE_RING_NORMALIZED_FACE")
    face.vertices = vertices
    face.facets = facets
    face.normals = normals
    return face


def part_axis_matrix(axis_system: list[float]) -> np.ndarray:
    axis = np.asarray(axis_system, dtype=float)
    transform = np.eye(4)
    transform[:3, :3] = axis[3:].reshape(3, 3).T
    transform[:3, 3] = axis[:3]
    return transform


def imported_context(root: Any) -> tuple[list[Any], dict[str, Any]]:
    bodies: list[Any] = []
    face_count = 0
    triangle_count = 0
    bounds_min = np.full(3, np.inf)
    bounds_max = np.full(3, -np.inf)

    def visit(part: Any, transform: np.ndarray) -> None:
        nonlocal face_count, triangle_count, bounds_min, bounds_max
        for body in part.bodies:
            bodies.append(body)
            for face in body.faces:
                face_count += 1
                vertices = np.asarray(face.vertices, dtype=float).reshape((-1, 3))
                triangle_count += len(face.facets) // 3
                world = vertices @ transform[:3, :3].T + transform[:3, 3]
                bounds_min = np.minimum(bounds_min, world.min(axis=0))
                bounds_max = np.maximum(bounds_max, world.max(axis=0))
        for subpart in part.subparts:
            visit(subpart, transform @ part_axis_matrix(subpart.axis_system))

    visit(root, np.eye(4))
    return bodies, {
        "body_count": len(bodies),
        "face_count": face_count,
        "triangle_count": triangle_count,
        "bounds_mm": [*bounds_min.tolist(), *bounds_max.tolist()],
    }


class TriangleBVH:
    def __init__(self, triangles: np.ndarray, leaf_size: int = 24) -> None:
        self.triangles = np.asarray(triangles, dtype=np.float64)
        self.minimum = self.triangles.min(axis=1)
        self.maximum = self.triangles.max(axis=1)
        self.centers = self.triangles.mean(axis=1)
        self.leaf_size = leaf_size
        self.nodes: list[tuple[np.ndarray, np.ndarray, int | None, int | None, np.ndarray | None]] = []
        self.root = self._build(np.arange(len(self.triangles), dtype=np.int64))

    def _build(self, indices: np.ndarray) -> int:
        minimum = self.minimum[indices].min(axis=0)
        maximum = self.maximum[indices].max(axis=0)
        node_index = len(self.nodes)
        self.nodes.append((minimum, maximum, None, None, None))
        if len(indices) <= self.leaf_size:
            self.nodes[node_index] = (minimum, maximum, None, None, indices)
            return node_index
        spread = np.ptp(self.centers[indices], axis=0)
        axis = int(np.argmax(spread))
        order = indices[np.argsort(self.centers[indices, axis], kind="mergesort")]
        middle = len(order) // 2
        left = self._build(order[:middle])
        right = self._build(order[middle:])
        self.nodes[node_index] = (minimum, maximum, left, right, None)
        return node_index

    @staticmethod
    def _box_hit(
        minimum: np.ndarray,
        maximum: np.ndarray,
        origin: np.ndarray,
        inverse_direction: np.ndarray,
        max_distance: float,
    ) -> bool:
        near = (minimum - origin) * inverse_direction
        far = (maximum - origin) * inverse_direction
        lower = float(np.max(np.minimum(near, far)))
        upper = float(np.min(np.maximum(near, far)))
        return upper >= max(lower, 0.05) and lower < max_distance

    def blocked(self, origin: np.ndarray, destination: np.ndarray) -> bool:
        vector = destination - origin
        distance = float(np.linalg.norm(vector))
        if distance <= 0.1:
            return False
        direction = vector / distance
        inverse_direction = np.divide(
            1.0,
            direction,
            out=np.full(3, np.inf),
            where=np.abs(direction) > 1e-15,
        )
        maximum_distance = distance - 0.02
        stack = [self.root]
        while stack:
            node_index = stack.pop()
            minimum, maximum, left, right, indices = self.nodes[node_index]
            if not self._box_hit(minimum, maximum, origin, inverse_direction, maximum_distance):
                continue
            if indices is None:
                stack.extend([int(left), int(right)])
                continue
            triangles = self.triangles[indices]
            edge_a = triangles[:, 1] - triangles[:, 0]
            edge_b = triangles[:, 2] - triangles[:, 0]
            p_vector = np.cross(np.broadcast_to(direction, edge_b.shape), edge_b)
            determinant = np.einsum("ij,ij->i", edge_a, p_vector)
            valid = np.abs(determinant) > 1e-12
            if not np.any(valid):
                continue
            inverse_det = np.zeros_like(determinant)
            inverse_det[valid] = 1.0 / determinant[valid]
            t_vector = origin - triangles[:, 0]
            u = np.einsum("ij,ij->i", t_vector, p_vector) * inverse_det
            q_vector = np.cross(t_vector, edge_a)
            v = np.einsum("j,ij->i", direction, q_vector) * inverse_det
            ray_distance = np.einsum("ij,ij->i", edge_b, q_vector) * inverse_det
            hit = (
                valid
                & (u >= -1e-10)
                & (v >= -1e-10)
                & (u + v <= 1.0 + 1e-10)
                & (ray_distance >= 0.05)
                & (ray_distance < maximum_distance)
            )
            if np.any(hit):
                return True
        return False


def project_points(points: np.ndarray, camera: dict[str, Any]) -> np.ndarray:
    origin = np.asarray(camera["origin_world_mm"], dtype=float)
    center = np.asarray(camera["measurement_center_world_mm"], dtype=float)
    normal = normalized(camera["view_axis_world"])
    x_axis = normalized(camera["image_x_axis_world"])
    y_axis = normalized(camera["image_y_axis_world"])
    plane_distance = float(np.dot(center - origin, normal))
    rays = points - origin
    denominators = rays @ normal
    if np.any(denominators <= 0.0):
        raise RuntimeError("target point lies behind the camera proxy")
    projected = origin + rays * (plane_distance / denominators)[:, None]
    relative = projected - center
    return np.column_stack((relative @ x_axis, relative @ y_axis))


def camera_proxy_metrics(
    target: np.ndarray,
    context_bvh: TriangleBVH,
    camera: dict[str, Any],
) -> dict[str, Any]:
    origin = np.asarray(camera["origin_world_mm"], dtype=float)
    triangles = target["vertices"].astype(np.float64)
    projected_vertices = project_points(triangles.reshape((-1, 3)), camera).reshape((-1, 3, 2))
    flat = projected_vertices.reshape((-1, 2))
    field_width, field_height = [float(value) for value in camera["field_size_mm"]]
    bounds = [float(flat[:, 0].min()), float(flat[:, 1].min()), float(flat[:, 0].max()), float(flat[:, 1].max())]
    margins = {
        "left": 100.0 * (bounds[0] + field_width / 2.0) / field_width,
        "right": 100.0 * (field_width / 2.0 - bounds[2]) / field_width,
        "bottom": 100.0 * (bounds[1] + field_height / 2.0) / field_height,
        "top": 100.0 * (field_height / 2.0 - bounds[3]) / field_height,
    }
    fill_fraction = (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]) / (
        field_width * field_height
    )
    normals = target["normal"].astype(np.float64)
    centers = triangles.mean(axis=1)
    front_facing = np.einsum("ij,ij->i", normals, origin - centers) > 0.0
    edge_a_2d = projected_vertices[:, 1] - projected_vertices[:, 0]
    edge_b_2d = projected_vertices[:, 2] - projected_vertices[:, 0]
    cross_2d = edge_a_2d[:, 0] * edge_b_2d[:, 1] - edge_a_2d[:, 1] * edge_b_2d[:, 0]
    projected_areas = np.abs(cross_2d) / 2.0
    target_bvh = TriangleBVH(triangles)
    considered = np.flatnonzero(front_facing & (projected_areas > 1e-12))
    blocked_weight = 0.0
    total_weight = float(projected_areas[considered].sum())
    blocked_count = 0
    for index in considered:
        destination = centers[index]
        if context_bvh.blocked(origin, destination) or target_bvh.blocked(origin, destination):
            blocked_weight += float(projected_areas[index])
            blocked_count += 1
    return {
        "projection_model": camera["status"],
        "projected_bounds_on_measurement_plane_mm": bounds,
        "field_margin_percent": margins,
        "minimum_field_margin_percent": min(margins.values()),
        "sensor_fill_fraction": float(fill_fraction),
        "occluded_projected_fraction": float(blocked_weight / total_weight) if total_weight else 1.0,
        "front_facing_triangle_count": int(len(considered)),
        "blocked_centroid_ray_count": blocked_count,
        "projected_area_weight_mm2": total_weight,
    }


def expand_cases(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    key_order = matrix["case_identity"]["key_order"]
    separator = matrix["case_identity"]["separator"]
    catalog_by_axis = {
        "turntable_station_id": [pose["turntable_station_id"] for pose in matrix["turntable_poses"]],
        "target_geometry_id": matrix["axis_catalogs"]["target_geometry_ids"],
        "material_id": matrix["axis_catalogs"]["material_ids"],
        "light_state_id": matrix["axis_catalogs"]["light_state_ids"],
        "camera_profile_id": matrix["axis_catalogs"]["camera_profile_ids"],
    }
    cases: list[dict[str, Any]] = []
    for matrix_definition in matrix["matrices"]:
        axes = matrix_definition["axes"]
        fixed = matrix_definition["fixed_assignments"]
        if set(axes).intersection(fixed):
            raise RuntimeError("a matrix axis is also present in fixed assignments")
        if set(axes).union(fixed) != set(key_order) - {"case_matrix_id"}:
            raise RuntimeError("matrix axes and fixed assignments do not cover the case identity")
        for key, values in axes.items():
            if not values or len(values) != len(set(values)) or any(
                value not in catalog_by_axis[key] for value in values
            ):
                raise RuntimeError(f"matrix axis {key} differs from its declared catalog")
        for key, value in fixed.items():
            if value not in catalog_by_axis[key]:
                raise RuntimeError(f"fixed assignment {key} differs from its declared catalog")
        expanded_count = math.prod(len(values) for values in axes.values())
        if expanded_count != matrix_definition["expected_case_count"]:
            raise RuntimeError("matrix expected-case count differs from its Cartesian expansion")
        start_count = len(cases)
        varying_keys = list(axes)
        for values in itertools.product(*(axes[key] for key in varying_keys)):
            case = dict(matrix_definition["fixed_assignments"])
            case.update(dict(zip(varying_keys, values)))
            case["case_matrix_id"] = matrix_definition["case_matrix_id"]
            case_id = separator.join(str(case[key]) for key in key_order)
            case["case_id"] = case_id
            case["case_index"] = len(cases) + 1
            cases.append(case)
        if len(cases) - start_count != matrix_definition["expected_case_count"]:
            raise RuntimeError("matrix expansion count changed")
    if len(cases) != matrix["planned_case_count"] or len({case["case_id"] for case in cases}) != len(cases):
        raise RuntimeError("matrix expansion did not produce 80 unique cases")
    return cases


def validate_matrix_inputs(
    matrix: dict[str, Any], matrix_v1: dict[str, Any], config: dict[str, Any]
) -> None:
    if matrix["source_matrix"]["matrix_id"] != matrix_v1["matrix_id"]:
        raise RuntimeError("v2 source-matrix identity differs from v1")
    if matrix["axis_catalogs"] != matrix_v1["axis_catalogs"]:
        raise RuntimeError("v2 axis catalogs differ from the inherited v1 catalogs")
    if matrix["case_identity"]["key_order"] != matrix_v1["case_identity"]["key_order"]:
        raise RuntimeError("v2 case identity differs from the inherited v1 identity")
    v1_poses = [
        (pose["turntable_station_id"], pose["commanded_angle_deg"])
        for pose in matrix_v1["turntable_poses"]
    ]
    v2_poses = [
        (pose["turntable_station_id"], pose["commanded_angle_deg"])
        for pose in matrix["turntable_poses"]
    ]
    if v2_poses != v1_poses:
        raise RuntimeError("v2 turntable poses differ from the inherited v1 poses")
    v1_matrices = {entry["case_matrix_id"]: entry for entry in matrix_v1["matrices"]}
    for entry in matrix["matrices"]:
        inherited = v1_matrices.get(entry["case_matrix_id"])
        if inherited is None or any(
            entry[key] != inherited[key]
            for key in ("axes", "fixed_assignments", "expected_case_count")
        ):
            raise RuntimeError(f"v2 matrix axes differ from v1: {entry['case_matrix_id']}")
    shared_gate_keys = (
        "stop_condition_rays",
        "maximum_total_errors",
        "maximum_error_fraction",
        "maximum_error_power_w",
        "allowed_propagation_error_classes",
        "maximum_volume_body_not_closed_errors",
        "maximum_stopped_by_max_impacts",
        "maximum_stopped_power_w",
        "generated_power_w",
        "power_balance_absolute_tolerance_w",
    )
    numerical_gates = matrix["numerical_quality_gates"]
    if any(config["solver"][key] != numerical_gates[key] for key in shared_gate_keys):
        raise RuntimeError("matrix numerical gates differ from the run config")
    normalization = matrix["source_normalization"]
    if config["sources"]["wavelength_nm"] != normalization["wavelength_nm"]:
        raise RuntimeError("matrix wavelength differs from the run config")
    if not math.isclose(
        config["sources"]["ring"]["radiant_flux_w"],
        normalization["total_radiant_flux_per_light_state_w"],
    ) or not math.isclose(
        2.0 * config["sources"]["spot_pair"]["radiant_flux_each_w"],
        normalization["total_radiant_flux_per_light_state_w"],
    ):
        raise RuntimeError("source fluxes differ from the matrix normalization")
    if config["target_mesh"]["numerical_contact_offset_mm"] != matrix[
        "target_conventions"
    ]["numerical_contact_offset_mm"]:
        raise RuntimeError("target numerical offset differs from the matrix convention")
    dependency_values = set(config["dependencies"].values())
    geometry_sources = {
        component["source_step"]
        for component in config["geometry_partition"]["custom_rotating_components"]
    }
    geometry_sources.add(config["geometry_partition"]["vendor_rotating_top"]["source_part"])
    if not geometry_sources.issubset(dependency_values):
        raise RuntimeError("a rotating source asset is absent from the hashed dependencies")


def export_xm3_text(xm3_path: Path, text_path: Path) -> None:
    exporter = REPO_ROOT / "hardware/simulation/export_xm3_text.py"
    temporary_dir = REPO_ROOT / "cache/v7_l0_matrix/xm3_text_exports"
    temporary_dir.mkdir(parents=True, exist_ok=True)
    temporary_path = temporary_dir / f"{uuid.uuid4().hex}.txt"
    subprocess.run(
        [sys.executable, str(exporter), str(xm3_path), str(temporary_path)],
        cwd=REPO_ROOT,
        check=True,
    )
    if not temporary_path.is_file():
        raise RuntimeError("XM3 viewer did not export the text result")
    shutil.copyfile(temporary_path, text_path)
    first_hash = sha256(text_path)
    time.sleep(0.1)
    if sha256(text_path) != first_hash:
        raise RuntimeError("XM3 text export changed after the exporter process exited")


def read_exported_text(path: Path) -> list[str]:
    data = path.read_bytes()
    encodings = (
        ("utf-16", "utf-8-sig", "cp1252")
        if data.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in data[:200]
        else ("utf-8-sig", "cp1252", "utf-16")
    )
    for encoding in encodings:
        try:
            return data.decode(encoding).splitlines()
        except UnicodeDecodeError:
            continue
    raise RuntimeError("could not decode XM3 text export")


def xm3_metrics(
    text_path: Path,
    geometry: dict[str, Any],
    source_power_w: float,
) -> dict[str, Any]:
    lines = [line.strip() for line in read_exported_text(text_path) if line.strip()]
    if len(lines) < 2:
        raise RuntimeError("XM3 text export is empty")
    header = lines[0].split("\t")
    expected_header = [
        "x",
        "y",
        "z",
        "Irradiance",
        "Reflection (Radiometric)",
        "Transmission (Radiometric)",
        "Absorption (Radiometric)",
    ]
    if header != expected_header:
        raise RuntimeError(f"XM3 text export schema differs from the expected measures: {header}")
    irradiance_indices = [index for index, value in enumerate(header) if value == "Irradiance"]
    reflection_indices = [index for index, value in enumerate(header) if "Reflection" in value]
    transmission_indices = [index for index, value in enumerate(header) if "Transmission" in value]
    absorption_indices = [index for index, value in enumerate(header) if "Absorption" in value]
    if not irradiance_indices or not reflection_indices:
        raise RuntimeError(f"XM3 text export lacks irradiance/reflection columns: {header}")
    rows: list[list[float]] = []
    for row_index, line in enumerate(lines[1:], start=2):
        fields = line.split("\t")
        if len(fields) != len(header):
            raise RuntimeError(f"XM3 row {row_index} has {len(fields)} fields, expected {len(header)}")
        try:
            rows.append([float(value) for value in fields])
        except ValueError as exc:
            raise RuntimeError(f"XM3 row {row_index} contains a nonnumeric value") from exc
    expected_samples = len(geometry["vertices"])
    if len(rows) != expected_samples:
        raise RuntimeError(
            f"XM3 sample count differs from the target mesh: {len(rows)} != {expected_samples}"
        )
    values = np.asarray(rows, dtype=float)
    exported_points = values[:, :3]
    expected_points = geometry["vertices"].astype(float)
    if not np.allclose(exported_points, expected_points, atol=0.001):
        raise RuntimeError("XM3 sample coordinates differ from the target vertex order")
    if not np.all(np.isfinite(values)):
        raise RuntimeError("XM3 text export contains nonfinite values")
    irradiance_raw = values[:, irradiance_indices].sum(axis=1)
    irradiance = irradiance_raw / source_power_w
    reflection = values[:, reflection_indices].sum(axis=1)
    transmission = (
        values[:, transmission_indices].sum(axis=1)
        if transmission_indices
        else np.zeros(len(values))
    )
    absorption = (
        values[:, absorption_indices].sum(axis=1)
        if absorption_indices
        else np.zeros(len(values))
    )
    measures = np.column_stack((irradiance_raw, reflection, transmission, absorption))
    if np.any(measures < 0.0):
        raise RuntimeError("XM3 target measures contain negative values")
    if not np.allclose(
        irradiance_raw,
        reflection + transmission + absorption,
        rtol=5e-5,
        atol=5e-6,
    ):
        raise RuntimeError("XM3 irradiance does not balance reflection, transmission, and absorption")
    triangles = geometry["vertices"][geometry["facets"]].astype(np.float64)
    areas_m2 = (
        np.linalg.norm(
            np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]),
            axis=1,
        )
        / 2.0e6
    )

    def integrate(samples: np.ndarray) -> float:
        return float(np.sum(samples[geometry["facets"]].mean(axis=1) * areas_m2))

    mean = float(irradiance.mean())
    return {
        "sample_count": len(irradiance),
        "positive_sample_count": int(np.count_nonzero(irradiance > 0.0)),
        "normalized_irradiance_p10_p50_p90_w_m2_per_source_w": [
            float(value) for value in np.percentile(irradiance, [10.0, 50.0, 90.0])
        ],
        "normalized_irradiance_mean_w_m2_per_source_w": mean,
        "normalized_uniformity_cv": float(irradiance.std(ddof=0) / mean) if mean > 0.0 else None,
        "target_reflected_power_w_per_source_w": integrate(reflection) / source_power_w,
        "target_transmitted_power_w_per_source_w": integrate(transmission) / source_power_w,
        "target_absorbed_power_w_per_source_w": integrate(absorption) / source_power_w,
        "text_columns": header,
    }


def solver_report_metrics(path: Path) -> dict[str, Any]:
    report = path.read_text(encoding="utf-8")

    def integer(label: str, optional: bool = False) -> int:
        match = re.search(rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", report, re.I)
        if match is None:
            if optional:
                return 0
            raise RuntimeError(f"Speos HTML is missing integer metric: {label}")
        return int(match.group(1).replace(",", ""))

    def watts(label: str) -> float:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d.eE+-]+) Watt", report, re.I
        )
        if match is None:
            raise RuntimeError(f"Speos HTML is missing power metric: {label}")
        return float(match.group(1))

    seed = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", report)
    if seed is None:
        raise RuntimeError("Speos HTML is missing its main seed")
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


def numerical_gate_results(
    metrics: dict[str, Any], target_metrics: dict[str, Any], solver: dict[str, Any]
) -> tuple[str, list[dict[str, Any]]]:
    power_balance = abs(
        metrics["generated_power_w"]
        - metrics["absorbed_power_w"]
        - metrics["radiated_power_w"]
        - metrics["error_power_w"]
        - metrics["stopped_power_w"]
    )
    error_fraction = metrics["total_errors"] / metrics["emitted_rays"]
    observations = [
        ("emitted_rays", "eq", metrics["emitted_rays"], solver["stop_condition_rays"]),
        ("total_errors", "lte", metrics["total_errors"], solver["maximum_total_errors"]),
        ("error_fraction", "lte", error_fraction, solver["maximum_error_fraction"]),
        ("error_power_w", "lte", metrics["error_power_w"], solver["maximum_error_power_w"]),
        (
            "stopped_by_max_impacts",
            "lte",
            metrics["stopped_by_max_impacts"],
            solver["maximum_stopped_by_max_impacts"],
        ),
        (
            "volume_body_not_closed_errors",
            "lte",
            metrics["volume_body_not_closed_errors"],
            solver["maximum_volume_body_not_closed_errors"],
        ),
        ("stopped_power_w", "lte", metrics["stopped_power_w"], solver["maximum_stopped_power_w"]),
        ("generated_power_w", "close", metrics["generated_power_w"], solver["generated_power_w"]),
        (
            "source_emitted_power_w",
            "close",
            metrics["source_emitted_power_w"],
            solver["generated_power_w"],
        ),
        (
            "power_balance_absolute_error_w",
            "lte",
            power_balance,
            solver["power_balance_absolute_tolerance_w"],
        ),
        (
            "target_sample_count",
            "gte",
            target_metrics["sample_count"],
            solver["minimum_target_irradiance_sample_count"],
        ),
        (
            "positive_target_sample_count",
            "gte",
            target_metrics["positive_sample_count"],
            solver["minimum_positive_target_irradiance_sample_count"],
        ),
    ]
    gates: list[dict[str, Any]] = []
    for name, comparator, observed, threshold in observations:
        if comparator == "eq":
            passed = observed == threshold
        elif comparator == "lte":
            passed = observed <= threshold
        elif comparator == "gte":
            passed = observed >= threshold
        elif comparator == "close":
            passed = abs(observed - threshold) <= solver["power_balance_absolute_tolerance_w"]
        else:
            raise AssertionError(comparator)
        gates.append(
            {
                "gate": name,
                "comparator": comparator,
                "observed": observed,
                "threshold": threshold,
                "status": "passed" if passed else "failed",
            }
        )
    error_class_counts = {
        "2D tangency": metrics["two_d_tangency_errors"],
        "Volume body not closed": metrics["volume_body_not_closed_errors"],
    }
    known_error_class = metrics["total_errors"] == sum(
        error_class_counts[name] for name in solver["allowed_propagation_error_classes"]
    )
    gates.append(
        {
            "gate": "all_errors_are_predeclared_classes",
            "comparator": "eq",
            "observed": known_error_class,
            "threshold": True,
            "status": "passed" if known_error_class else "failed",
        }
    )
    return (
        "passed" if all(gate["status"] == "passed" for gate in gates) else "failed",
        gates,
    )


def case_directory_name(case: dict[str, Any]) -> str:
    target = "sphere" if case["target_geometry_id"] == "near_sphere_80" else "stair"
    material = "plastic" if case["material_id"] == "MAT_PLASTIC_MATTE_20" else "glass"
    light = "ring" if case["light_state_id"] == "RING_BASELINE" else "spots"
    matrix = "fov" if case["case_matrix_id"] == "V7_L0_FOV_OCCLUSION" else "light"
    return f"{case['case_index']:03d}_{matrix}_{case['turntable_station_id']}_{target}_{material}_{light}"


def result_artifacts(
    results: list[Any], case_dir: Path, simulation_name: str
) -> tuple[Path, Path, Path]:
    raw_xm3_path = case_dir / "TARGET_3D.rawxm3"
    xm3_path = case_dir / "TARGET_3D.xm3"
    html_path = case_dir / "solver_report.html"
    found: dict[str, Path] = {}
    for result in results:
        if not result.HasField("path"):
            raise RuntimeError("matrix solve returned a non-local result")
        source = Path(result.path)
        suffix = source.suffix.lower()
        if suffix not in {".rawxm3", ".xm3", ".html"} or suffix in found:
            raise RuntimeError(f"unexpected or duplicate matrix result: {source.name}")
        expected_name = f"TARGET_3D{suffix}" if suffix != ".html" else f"{simulation_name}.html"
        if source.name.lower() != expected_name.lower():
            raise RuntimeError(f"matrix result has an unexpected filename: {source.name}")
        found[suffix] = source
    if set(found) != {".rawxm3", ".xm3", ".html"}:
        raise RuntimeError(f"matrix solve returned unexpected artifact types: {sorted(found)}")
    shutil.copyfile(found[".rawxm3"], raw_xm3_path)
    shutil.copyfile(found[".xm3"], xm3_path)
    shutil.copyfile(found[".html"], html_path)
    return raw_xm3_path, xm3_path, html_path


def write_summary_csv(path: Path, reports: list[dict[str, Any]]) -> None:
    fieldnames = [
        "case_index",
        "case_id",
        "case_matrix_id",
        "turntable_station_id",
        "target_geometry_id",
        "material_id",
        "light_state_id",
        "execution_status",
        "numerical_quality_status",
        "screening_gate_status",
        "total_errors",
        "two_d_tangency_errors",
        "volume_body_not_closed_errors",
        "stopped_by_max_impacts",
        "target_reflected_power_w_per_source_w",
        "irradiance_p10",
        "irradiance_p50",
        "irradiance_p90",
        "uniformity_cv",
        "minimum_field_margin_percent",
        "occluded_projected_fraction",
        "relative_material_reference_case_id",
        "relative_material_pairing_status",
        "relative_material_response",
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for report in reports:
            solver = report.get("solver_report", {})
            target = report.get("target_irradiance", {})
            camera = report.get("camera_proxy_metrics", {})
            percentiles = target.get("normalized_irradiance_p10_p50_p90_w_m2_per_source_w", [None] * 3)
            writer.writerow(
                {
                    "case_index": report["case_index"],
                    "case_id": report["case_id"],
                    "case_matrix_id": report["axes"]["case_matrix_id"],
                    "turntable_station_id": report["axes"]["turntable_station_id"],
                    "target_geometry_id": report["axes"]["target_geometry_id"],
                    "material_id": report["axes"]["material_id"],
                    "light_state_id": report["axes"]["light_state_id"],
                    "execution_status": report["execution_status"],
                    "numerical_quality_status": report.get("numerical_quality_status"),
                    "screening_gate_status": report.get("screening_gate_status"),
                    "total_errors": solver.get("total_errors"),
                    "two_d_tangency_errors": solver.get("two_d_tangency_errors"),
                    "volume_body_not_closed_errors": solver.get(
                        "volume_body_not_closed_errors"
                    ),
                    "stopped_by_max_impacts": solver.get("stopped_by_max_impacts"),
                    "target_reflected_power_w_per_source_w": target.get(
                        "target_reflected_power_w_per_source_w"
                    ),
                    "irradiance_p10": percentiles[0],
                    "irradiance_p50": percentiles[1],
                    "irradiance_p90": percentiles[2],
                    "uniformity_cv": target.get("normalized_uniformity_cv"),
                    "minimum_field_margin_percent": camera.get("minimum_field_margin_percent"),
                    "occluded_projected_fraction": camera.get("occluded_projected_fraction"),
                    "relative_material_reference_case_id": report.get(
                        "relative_material_reference_case_id"
                    ),
                    "relative_material_pairing_status": report.get(
                        "relative_material_pairing_status"
                    ),
                    "relative_material_response": report.get("relative_material_response"),
                }
            )


def validate_package_paths(manifest: dict[str, Any]) -> None:
    def validate_artifact(record: dict[str, Any]) -> Path:
        path = (REPO_ROOT / record["path"]).resolve()
        repository_relative(path, record["role"])
        if not path.is_file():
            raise RuntimeError(f"published artifact is missing: {record['path']}")
        if path.stat().st_size != record["file_size"] or sha256(path) != record["sha256"]:
            raise RuntimeError(f"published artifact metadata is stale: {record['path']}")
        return path

    for artifact in manifest["artifacts"]:
        validate_artifact(artifact)
    for case_record in manifest["case_result_index"]:
        audit_path = (REPO_ROOT / case_record["audit_path"]).resolve()
        repository_relative(audit_path, "case audit")
        if not audit_path.is_file() or sha256(audit_path) != case_record["audit_sha256"]:
            raise RuntimeError(f"published case audit is missing or stale: {case_record['case_id']}")
        audit = load_json(audit_path)
        if audit["case_id"] != case_record["case_id"]:
            raise RuntimeError("published case audit identity differs from the manifest")
        for artifact in audit["artifacts"]:
            validate_artifact(artifact)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--case-index", type=int, action="append")
    parser.add_argument("--reuse-partition", action="store_true")
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    dependencies = {
        key: (REPO_ROOT / relative).resolve()
        for key, relative in config["dependencies"].items()
    }
    for key, path in dependencies.items():
        repository_relative(path, key)
        if not path.is_file():
            parser.error(f"missing dependency {key}: {path}")
    if not args.reuse_partition:
        subprocess.run(
            [
                sys.executable,
                str(PARTITION_SCRIPT),
                "--config",
                str(config_path),
            ],
            cwd=REPO_ROOT,
            check=True,
        )

    partition_manifest_path = (
        REPO_ROOT / config["geometry_partition"]["partition_manifest"]
    ).resolve()
    partition_manifest = load_json(partition_manifest_path)
    if partition_manifest["status"] != "passed_triangle_complete_provisional_partition":
        raise RuntimeError("fixed/rotating partition is not verified")
    expected_partition_hashes = {
        "config": sha256(config_path),
        "partition_script": sha256(PARTITION_SCRIPT),
        **{key: sha256(path) for key, path in dependencies.items()},
    }
    if partition_manifest["input_sha256"] != expected_partition_hashes:
        raise RuntimeError("partition manifest is stale relative to the run inputs")

    matrix = load_json(dependencies["matrix_v2"])
    matrix_v1 = load_json(dependencies["matrix_v1"])
    if matrix["execution_status"] != "not_run" or matrix_v1["execution"]["execution_status"] != "not_run":
        raise RuntimeError("pre-registered matrix definitions must remain immutable not-run inputs")
    validate_matrix_inputs(matrix, matrix_v1, config)
    if config["solver"]["allowed_propagation_error_classes"] != matrix[
        "numerical_quality_gates"
    ]["allowed_propagation_error_classes"] or config["solver"][
        "allowed_propagation_error_classes"
    ] != ["2D tangency", "Volume body not closed"]:
        raise RuntimeError("matrix propagation-error allowlist differs from the run config")
    cases = expand_cases(matrix)
    numerical_gate_config = {**config["solver"], **matrix["numerical_quality_gates"]}
    if args.case_index:
        selected = set(args.case_index)
        cases = [case for case in cases if case["case_index"] in selected]
        if len(cases) != len(selected):
            parser.error("a requested case index is outside 1..80")
    if args.preflight and not args.case_index:
        cases = [cases[0], cases[-1]]
    if not args.preflight and len(cases) != 80:
        parser.error("partial case selection requires --preflight")

    output = config["outputs"]
    final_artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    if args.preflight:
        work_dir = (REPO_ROOT / config["geometry_partition"]["cache_directory"] / "preflight").resolve()
        if work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(parents=True)
        publish_dir = work_dir
        backup_dir = None
    else:
        final_artifact_dir.parent.mkdir(parents=True, exist_ok=True)
        publish_dir = final_artifact_dir.with_name(f".{final_artifact_dir.name}.publish")
        backup_dir = final_artifact_dir.with_name(f".{final_artifact_dir.name}.backup")
        if backup_dir.exists():
            if final_artifact_dir.exists():
                shutil.rmtree(backup_dir)
            else:
                backup_dir.rename(final_artifact_dir)
        if publish_dir.exists():
            shutil.rmtree(publish_dir)
        publish_dir.mkdir()
    cases_dir = publish_dir / output["cases_directory_name"]
    cases_dir.mkdir()

    def published_path(path: Path) -> Path:
        if args.preflight:
            return path
        return final_artifact_dir / path.relative_to(publish_dir)

    def published_artifact(path: Path, role: str) -> dict[str, Any]:
        metadata = artifact_metadata(path, role)
        metadata["path"] = repository_relative(published_path(path), role)
        return metadata

    input_hashes = {
        "config": sha256(config_path),
        "runner": sha256(Path(__file__).resolve()),
        "partition_script": sha256(PARTITION_SCRIPT),
        "partition_manifest": sha256(partition_manifest_path),
        **{key: sha256(path) for key, path in dependencies.items()},
    }
    package_material_dir = publish_dir / "materials"
    package_material_dir.mkdir()
    context_material_path = package_material_dir / "context_black_absorber.simplescattering"
    plastic_material_path = package_material_dir / "matte_plastic_20.simplescattering"

    from ansys.speos.core import Project, launcher
    import ansys.speos.core as core
    from ansys.speos.core.input_files.simple_scattering_surface import (
        SimpleScatteringMode,
        SimpleScatteringSurfaceFile,
    )
    from ansys.speos.core.kernel.job import ProtoJob
    from ansys.speos.core.sensor import Sensor3DIrradiance
    from ansys.speos.core.source import SourceSurface

    SimpleScatteringSurfaceFile(
        description="PolyCamera v7 L0 context black absorber",
        mode=SimpleScatteringMode.reflection,
        absorption=100.0,
        lambertian=0.0,
        gaussian=0.0,
    ).save(context_material_path)
    plastic = config["materials"]["MAT_PLASTIC_MATTE_20"]
    SimpleScatteringSurfaceFile(
        description="PolyCamera v7 L0 matte plastic 20 percent Lambertian",
        mode=SimpleScatteringMode.reflection,
        absorption=plastic["absorption_percent"],
        lambertian=plastic["lambertian_percent"],
        gaussian=plastic["gaussian_percent"],
    ).save(plastic_material_path)

    triangle_partition = partition_manifest["triangle_partition"]
    fixed_path = (REPO_ROOT / triangle_partition["fixed_stl"]).resolve()
    moving_path = (REPO_ROOT / triangle_partition["rotating_stl"]).resolve()
    for path, hash_key in (
        (fixed_path, "fixed_stl_sha256"),
        (moving_path, "rotating_stl_sha256"),
    ):
        repository_relative(path, "partition STL")
        if not path.is_file() or sha256(path) != triangle_partition[hash_key]:
            raise RuntimeError(f"partition STL is missing or stale: {path}")
    fixed_records = binary_stl_records(fixed_path)
    moving_records = binary_stl_records(moving_path)
    if len(fixed_records) != triangle_partition["fixed_triangle_count"] or len(
        moving_records
    ) != triangle_partition["rotating_triangle_count"]:
        raise RuntimeError("partition STL triangle counts differ from the manifest")
    pose_by_station = {
        pose["turntable_station_id"]: pose for pose in matrix["turntable_poses"]
    }
    glb_by_station = {
        pose["turntable_station_id"]: (REPO_ROOT / pose["path"]).resolve()
        for pose in partition_manifest["pose_contexts"]
    }
    for pose in partition_manifest["pose_contexts"]:
        pose_path = (REPO_ROOT / pose["path"]).resolve()
        if (
            not pose_path.is_file()
            or pose_path.stat().st_size != pose["file_size"]
            or sha256(pose_path) != pose["sha256"]
        ):
            raise RuntimeError(f"partition pose GLB is missing or stale: {pose['turntable_station_id']}")

    geometry_metrics: dict[tuple[str, str], dict[str, Any]] = {}
    for station_id in sorted({case["turntable_station_id"] for case in cases}):
        angle_deg = float(pose_by_station[station_id]["commanded_angle_deg"])
        posed_context = np.concatenate((fixed_records, transform_records(moving_records, angle_deg)))
        context_bvh = TriangleBVH(posed_context["vertices"])
        for target_id in sorted({case["target_geometry_id"] for case in cases if case["turntable_station_id"] == station_id}):
            target = target_records(target_id, config["target_mesh"], angle_deg)
            geometry_metrics[(station_id, target_id)] = camera_proxy_metrics(
                target, context_bvh, config["camera_proxy"]
            )

    reports: list[dict[str, Any]] = []
    speos = launcher.launch_local_speos_rpc_server(version="261")
    try:
        for sequence, case in enumerate(cases, start=1):
            started = time.time()
            case_dir = cases_dir / case_directory_name(case)
            case_dir.mkdir()
            audit_path = case_dir / "audit.json"
            report: dict[str, Any] = {
                "case_index": case["case_index"],
                "case_id": case["case_id"],
                "run_id": f"v7-l0-matrix-v1-attempt-1-case-{case['case_index']:03d}",
                "attempt": 1,
                "date": config["date"],
                "execution_status": "not_run",
                "numerical_quality_status": "not_evaluated",
                "screening_gate_status": "not_evaluated",
                "axes": {key: value for key, value in case.items() if key not in {"case_id", "case_index"}},
                "input_sha256": input_hashes,
                "claim_boundary": matrix["claim_boundary"],
                "artifacts": [],
            }
            project = None
            try:
                station_id = case["turntable_station_id"]
                pose = pose_by_station[station_id]
                target = target_records(
                    case["target_geometry_id"],
                    config["target_mesh"],
                    float(pose["commanded_angle_deg"]),
                )
                target_speos_geometry = target_geometry(target, case["target_geometry_id"])
                project = Project(speos=speos, path=glb_by_station[station_id])
                if project.root_part is None:
                    raise RuntimeError("pose GLB import produced no root part")
                context_bodies, context_summary = imported_context(project.root_part)
                if context_summary["body_count"] != 1 or context_summary["triangle_count"] != 412722:
                    raise RuntimeError("pose GLB import topology differs from the partition manifest")
                context_property = project.create_optical_property(name="OP_CONTEXT_BLACK")
                context_property.set_volume_none()
                context_property.set_surface_library().file_uri = context_material_path
                context_property.geometries = context_bodies
                context_property.commit()

                target_body = add_mesh_body(
                    project.root_part, "TARGET_PROCEDURAL", target_speos_geometry
                )
                source_faces: list[tuple[str, Any, float, float, float]] = []
                if case["light_state_id"] == "RING_BASELINE":
                    ring = config["sources"]["ring"]
                    source_faces.append(
                        (
                            "SOURCE_RING_NORMALIZED",
                            add_annular_source_face(project.root_part, ring),
                            float(ring["radiant_flux_w"]),
                            float(ring["cosine_exponent"]),
                            float(ring["total_angle_deg"]),
                        )
                    )
                else:
                    spots = config["sources"]["spot_pair"]
                    exponent = math.log(0.5) / math.log(
                        math.cos(math.radians(float(spots["half_power_half_angle_deg"])))
                    )
                    for spot_index, (center, axis) in enumerate(
                        zip(spots["centers_world_mm"], spots["emission_axes_world"])
                    ):
                        normal = normalized(axis)
                        launch_center = np.asarray(center, dtype=float) + float(
                            spots["numerical_launch_offset_mm"]
                        ) * normal
                        name = f"SOURCE_SPOT_{spot_index}_NORMALIZED"
                        source_faces.append(
                            (
                                name,
                                add_rectangle_source_face(
                                    project.root_part,
                                    name,
                                    launch_center,
                                    normal,
                                    spots["emitting_face_mm"],
                                ),
                                float(spots["radiant_flux_each_w"]),
                                exponent,
                                float(spots["total_angle_deg"]),
                            )
                        )
                project.root_part.commit()

                material_id = case["material_id"]
                target_property = project.create_optical_property(name=f"OP_{material_id}")
                if material_id == "MAT_PLASTIC_MATTE_20":
                    target_property.set_volume_none()
                    target_property.set_surface_library().file_uri = plastic_material_path
                else:
                    target_property.set_surface_opticalpolished()
                    volume = target_property.set_volume_optic()
                    volume.index = config["materials"][material_id]["refractive_index_550nm"]
                    volume.absorption = config["materials"][material_id]["bulk_absorption_per_mm"]
                target_property.geometries = [target_body]
                target_property.commit()

                sources = []
                for source_name, source_face, flux, exponent, total_angle in source_faces:
                    source = project.create_source(name=source_name, feature_type=SourceSurface)
                    source.set_exitance_constant().geometries = [(source_face, False)]
                    source.flux.set_radiant()
                    source.flux.value = flux
                    source.spectrum.set_monochromatic().wavelength = config["sources"][
                        "wavelength_nm"
                    ]
                    intensity = source.intensity.set_cos()
                    intensity.n = exponent
                    intensity.total_angle = total_angle
                    source.commit()
                    sources.append(source)

                sensor = project.create_sensor(
                    name="SENSOR_TARGET_3D",
                    feature_type=Sensor3DIrradiance,
                )
                measures = sensor.set_type_radiometric().set_integration_planar()
                measures.reflection = True
                measures.transmission = True
                measures.absorption = True
                sensor.geometries = [target_body]
                sensor.set_layer_type_none()
                sensor.set_ray_file_type_none()
                sensor.result_file_name = "TARGET_3D"
                sensor.commit()

                simulation_name = f"V7L0_{case['case_index']:03d}_{station_id}"
                simulation = project.create_simulation(name=simulation_name)
                simulation.source_paths = sources
                simulation.sensor_paths = [sensor]
                simulation.stop_condition_rays_number = config["solver"]["stop_condition_rays"]
                simulation.max_impact = config["solver"]["max_impacts"]
                simulation.commit()
                results = simulation.compute_CPU(threads_number=config["solver"]["threads"])
                if simulation.job_link is None:
                    raise RuntimeError("Speos compute returned without a job link")
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                report["solver_job_state"] = state
                if state != "FINISHED":
                    raise RuntimeError(f"Speos case job ended in state {state}")
                raw_xm3_path, xm3_path, html_path = result_artifacts(
                    results, case_dir, simulation_name
                )
                text_path = case_dir / "TARGET_3D.txt"
                export_xm3_text(xm3_path, text_path)
                html_metrics = solver_report_metrics(html_path)
                html_text = html_path.read_text(encoding="utf-8")
                required_html_tokens = ["TARGET_PROCEDURAL", "SENSOR_TARGET_3D"] + [
                    source_name for source_name, *_ in source_faces
                ]
                if any(token not in html_text for token in required_html_tokens):
                    raise RuntimeError("Speos HTML is missing an active target, sensor, or source token")
                expected_source_count = 1 if case["light_state_id"] == "RING_BASELINE" else 2
                if html_metrics["source_count"] != expected_source_count:
                    raise RuntimeError("Speos source count differs from the matrix case")
                expected_source_power = sum(source[2] for source in source_faces)
                if not math.isclose(
                    expected_source_power,
                    matrix["source_normalization"]["total_radiant_flux_per_light_state_w"],
                ):
                    raise RuntimeError("case source power differs from the matrix normalization")
                source_triangle_count = (
                    2 * int(config["sources"]["ring"]["angular_segments"])
                    if case["light_state_id"] == "RING_BASELINE"
                    else 2 * expected_source_count
                )
                expected_scene_counts = {
                    "geometry_body_count": context_summary["body_count"] + 1 + expected_source_count,
                    "geometry_face_count": context_summary["face_count"]
                    + len(target_speos_geometry["faces"])
                    + expected_source_count,
                    "geometry_triangle_count": context_summary["triangle_count"]
                    + len(target)
                    + source_triangle_count,
                }
                if any(html_metrics[key] != value for key, value in expected_scene_counts.items()):
                    raise RuntimeError(
                        f"Speos HTML scene counts differ from the committed scene: {expected_scene_counts}"
                    )
                wavelength_token = f">{config['sources']['wavelength_nm']:g} nm</td>"
                if html_text.count(wavelength_token) != expected_source_count:
                    raise RuntimeError("Speos HTML source wavelengths differ from the run config")
                for _, _, flux, _, _ in source_faces:
                    flux_token = f">{flux:g} W;"
                    expected_flux_count = sum(
                        math.isclose(other_flux, flux) for _, _, other_flux, _, _ in source_faces
                    )
                    if html_text.count(flux_token) != expected_flux_count:
                        raise RuntimeError("Speos HTML source fluxes differ from the run config")
                if "context_black_absorber" not in html_text:
                    raise RuntimeError("Speos HTML does not prove the context absorber binding")
                if material_id == "MAT_PLASTIC_MATTE_20":
                    if "matte_plastic_20" not in html_text:
                        raise RuntimeError("Speos HTML does not prove the plastic target binding")
                elif "VOP: Optic" not in html_text or "SOP: Optical Polished" not in html_text:
                    raise RuntimeError("Speos HTML does not prove the polished dielectric target binding")
                target_metrics = xm3_metrics(
                    text_path, target_speos_geometry, html_metrics["source_emitted_power_w"]
                )
                report["pose"] = pose
                report["context_import"] = context_summary
                report["target_mesh"] = {
                    "triangle_count": len(target),
                    "vertex_count": len(target_speos_geometry["vertices"]),
                    "face_count": len(target_speos_geometry["faces"]),
                    "closed_mesh_topology": target_speos_geometry["closed_mesh_topology"],
                    "bounds_mm": [
                        *target["vertices"].reshape((-1, 3)).min(axis=0).astype(float).tolist(),
                        *target["vertices"].reshape((-1, 3)).max(axis=0).astype(float).tolist(),
                    ],
                }
                report["camera_proxy_metrics"] = geometry_metrics[
                    (station_id, case["target_geometry_id"])
                ]
                report["solver_report"] = html_metrics
                report["target_irradiance"] = target_metrics
                numerical_status, gates = numerical_gate_results(
                    html_metrics, target_metrics, numerical_gate_config
                )
                report["numerical_quality_status"] = numerical_status
                report["numerical_gates"] = gates
                if case["case_matrix_id"] == "V7_L0_FOV_OCCLUSION":
                    threshold = matrix["screening_gates"][
                        "minimum_linear_field_margin_each_side_percent"
                    ]
                    observed = report["camera_proxy_metrics"]["minimum_field_margin_percent"]
                    report["screening_gate_status"] = "passed" if observed >= threshold else "failed"
                    report["screening_gates"] = [
                        {
                            "gate": "minimum_linear_field_margin_each_side_percent",
                            "comparator": "gte",
                            "observed": observed,
                            "threshold": threshold,
                            "status": report["screening_gate_status"],
                        },
                        {
                            "gate": "maximum_occluded_projected_fraction",
                            "status": "not_evaluated",
                            "threshold": None,
                            "observed": report["camera_proxy_metrics"][
                                "occluded_projected_fraction"
                            ],
                        },
                    ]
                else:
                    report["screening_gate_status"] = "not_evaluated"
                    report["screening_gates"] = [
                        {"gate": key, "threshold": value, "status": "not_evaluated"}
                        for key, value in matrix["screening_gates"].items()
                        if value is None
                    ]
                report["artifacts"] = [
                    published_artifact(raw_xm3_path, "target_3d_irradiance_raw_hdf5"),
                    published_artifact(xm3_path, "target_3d_irradiance_raw"),
                    published_artifact(text_path, "target_3d_irradiance_text_export"),
                    published_artifact(html_path, "solver_html_report"),
                ]
                report["execution_status"] = "completed"
            except Exception as exc:
                report["execution_status"] = "failed"
                report["failure_type"] = type(exc).__name__
                report["failure"] = str(exc)
            finally:
                report["duration_seconds"] = round(time.time() - started, 3)
                if project is not None:
                    try:
                        project.delete()
                    except Exception as exc:
                        report["project_cleanup_error"] = str(exc)
                reports.append(report)
                print(
                    f"[{sequence}/{len(cases)}] {case['case_id']}: "
                    f"{report['execution_status']} / {report['numerical_quality_status']}",
                    flush=True,
                )
                if args.preflight and (
                    report["execution_status"] != "completed"
                    or report["numerical_quality_status"] != "passed"
                ):
                    write_json(audit_path, report)
                    detail = report.get("failure", "numerical quality gates failed")
                    raise RuntimeError(f"preflight case failed: {detail}")
    finally:
        speos.close()

    paired_plastic: dict[tuple[str, str, str, str, str], tuple[float, str]] = {}
    for report in reports:
        axes = report["axes"]
        if (
            axes["case_matrix_id"] == "V7_L0_RELATIVE_LIGHTING"
            and axes["material_id"] == "MAT_PLASTIC_MATTE_20"
            and report["execution_status"] == "completed"
            and report["numerical_quality_status"] == "passed"
        ):
            key = (
                axes["turntable_station_id"],
                axes["target_geometry_id"],
                axes["light_state_id"],
                axes["camera_profile_id"],
                axes["case_matrix_id"],
            )
            if key in paired_plastic:
                raise RuntimeError("duplicate plastic material reference case")
            paired_plastic[key] = (
                report["target_irradiance"]["target_reflected_power_w_per_source_w"],
                report["case_id"],
            )
    for report in reports:
        axes = report["axes"]
        if (
            axes["case_matrix_id"] == "V7_L0_RELATIVE_LIGHTING"
            and report["execution_status"] == "completed"
            and report["numerical_quality_status"] == "passed"
        ):
            key = (
                axes["turntable_station_id"],
                axes["target_geometry_id"],
                axes["light_state_id"],
                axes["camera_profile_id"],
                axes["case_matrix_id"],
            )
            reference_record = paired_plastic.get(key)
            observed = report["target_irradiance"]["target_reflected_power_w_per_source_w"]
            if reference_record is not None and reference_record[0] > 0.0:
                report["relative_material_reference_case_id"] = reference_record[1]
                report["relative_material_pairing_status"] = "passed"
                report["relative_material_response"] = observed / reference_record[0]
            else:
                report["relative_material_reference_case_id"] = None
                report["relative_material_pairing_status"] = (
                    "not_evaluated_missing_preflight_reference" if args.preflight else "failed"
                )
                report["relative_material_response"] = None
        else:
            report["relative_material_reference_case_id"] = None
            report["relative_material_pairing_status"] = "not_applicable"
            report["relative_material_response"] = None

    case_index: list[dict[str, Any]] = []
    for report in reports:
        case = next(case for case in cases if case["case_index"] == report["case_index"])
        audit_path = cases_dir / case_directory_name(case) / "audit.json"
        write_json(audit_path, report)
        case_index.append(
            {
                "case_index": report["case_index"],
                "case_id": report["case_id"],
                "execution_status": report["execution_status"],
                "numerical_quality_status": report["numerical_quality_status"],
                "screening_gate_status": report["screening_gate_status"],
                "audit_path": repository_relative(published_path(audit_path), "case audit"),
                "audit_sha256": sha256(audit_path),
            }
        )

    summary_csv = publish_dir / output["summary_csv_name"]
    write_summary_csv(summary_csv, reports)
    completed_count = sum(report["execution_status"] == "completed" for report in reports)
    numerical_pass_count = sum(
        report["numerical_quality_status"] == "passed" for report in reports
    )
    fov_reports = [
        report for report in reports if report["axes"]["case_matrix_id"] == "V7_L0_FOV_OCCLUSION"
    ]
    relative_reports = [
        report
        for report in reports
        if report["axes"]["case_matrix_id"] == "V7_L0_RELATIVE_LIGHTING"
    ]
    relative_pairing_passed = (
        len(paired_plastic) == 32
        and len(relative_reports) == 64
        and all(
            report["relative_material_pairing_status"] == "passed"
            for report in relative_reports
        )
    )
    aggregate = {
        "result_id": "polycamera-v7-mode-a-l0-matrix-results-v1",
        "schema_version": 1,
        "date": config["date"],
        "evidence_class": "unfixtured_procedural_target_L0_screening",
        "claim_boundary": matrix["claim_boundary"],
        "config_path": repository_relative(config_path, "run config"),
        "input_sha256": input_hashes,
        "software": {
            "ansys_release": "261",
            "ansys_speos_core_version": core.__version__,
            "python": platform.python_version(),
        },
        "expected_case_count": 80 if not args.preflight else len(cases),
        "attempted_case_count": len(reports),
        "completed_case_count": completed_count,
        "numerical_pass_case_count": numerical_pass_count,
        "case_result_index": case_index,
        "aggregate_status": {
            "case_coverage": (
                "complete" if not args.preflight and len(reports) == 80 else "preflight_only"
            ),
            "execution": "completed" if completed_count == len(reports) else "failed",
            "numerical_quality": (
                "passed" if numerical_pass_count == len(reports) else "failed"
            ),
            "field_margin_screening": (
                "passed"
                if fov_reports
                and all(report["screening_gate_status"] == "passed" for report in fov_reports)
                else "failed"
                if fov_reports
                else "not_evaluated"
            ),
            "occlusion_screening": "not_evaluated_no_released_threshold",
            "relative_lighting_screening": "not_evaluated_no_released_thresholds",
            "relative_material_pairing": (
                "passed"
                if relative_pairing_passed
                else "not_evaluated_preflight"
                if args.preflight
                else "failed"
            ),
            "acceptance": "blocked_missing_fixture_cable_and_released_thresholds",
        },
        "L1_status": "blocked",
        "L2_status": "blocked",
        "artifacts": [
            published_artifact(context_material_path, "context_material"),
            published_artifact(plastic_material_path, "plastic_material"),
            published_artifact(summary_csv, "case_summary_csv"),
        ],
    }
    manifest_path = publish_dir / output["aggregate_manifest_name"]
    write_json(manifest_path, aggregate)

    if not args.preflight:
        if backup_dir is None:
            raise AssertionError("missing backup directory")
        if final_artifact_dir.exists():
            final_artifact_dir.rename(backup_dir)
        try:
            publish_dir.rename(final_artifact_dir)
            validate_package_paths(load_json(final_artifact_dir / output["aggregate_manifest_name"]))
        except Exception:
            if final_artifact_dir.exists() and not publish_dir.exists():
                final_artifact_dir.rename(publish_dir)
            if backup_dir.exists():
                backup_dir.rename(final_artifact_dir)
            raise
        if backup_dir.exists():
            shutil.rmtree(backup_dir)
        manifest_path = final_artifact_dir / output["aggregate_manifest_name"]
    else:
        validate_package_paths(aggregate)
    print(json.dumps(load_json(manifest_path), indent=2, sort_keys=True))
    process_passed = completed_count == len(reports) and numerical_pass_count == len(reports)
    if not args.preflight:
        process_passed = process_passed and relative_pairing_passed
    return 0 if process_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
