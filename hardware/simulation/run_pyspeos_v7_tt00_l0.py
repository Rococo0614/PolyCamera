#!/usr/bin/env python3
"""Export, import, and CPU-trace the v7 TT00 normalized L0 Speos smoke scene."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
from typing import Any

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_tt00_l0_import_config_v1.json"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + ".tmp")
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
    temporary_path.replace(path)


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


def require_descendant(path: Path, parent: Path, label: str) -> None:
    try:
        relative = path.resolve().relative_to(parent.resolve())
    except ValueError as exc:
        raise ValueError(f"{label} must be under {parent}: {path}") from exc
    if relative == Path("."):
        raise ValueError(f"{label} must not replace its parent directory: {path}")


def safe_child(parent: Path, file_name: str, label: str) -> Path:
    candidate_name = Path(file_name)
    if candidate_name.is_absolute() or candidate_name.name != file_name or file_name in {".", ".."}:
        raise ValueError(f"{label} must be a plain file name: {file_name}")
    candidate = (parent / file_name).resolve()
    if candidate.parent != parent.resolve():
        raise ValueError(f"{label} escapes its declared directory: {file_name}")
    return candidate


def safe_feature_name(value: str, label: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_]+", value) is None:
        raise ValueError(f"{label} must contain only letters, digits, and underscores: {value}")
    return value


def artifact_metadata(path: Path, role: str, transport: str = "versioned_path") -> dict[str, Any]:
    return {
        "role": role,
        "path": repository_relative(path, role),
        "file_size": path.stat().st_size,
        "sha256": sha256(path),
        "transport": transport,
    }


def artifact_metadata_for_destination(
    source_path: Path,
    destination_path: Path,
    role: str,
    transport: str = "versioned_path",
) -> dict[str, Any]:
    return {
        "role": role,
        "path": repository_relative(destination_path, role),
        "file_size": source_path.stat().st_size,
        "sha256": sha256(source_path),
        "transport": transport,
    }


def close(actual: float, expected: float, tolerance: float, label: str) -> None:
    if abs(actual - expected) > tolerance:
        raise ValueError(f"{label}: expected {expected}, got {actual}")


def close_vector(
    actual: list[float], expected: list[float], tolerance: float, label: str
) -> None:
    if len(actual) != len(expected):
        raise ValueError(f"{label}: expected {len(expected)} values, got {len(actual)}")
    for index, (actual_value, expected_value) in enumerate(zip(actual, expected)):
        close(float(actual_value), float(expected_value), tolerance, f"{label}[{index}]")


def normalized(vector: list[float]) -> np.ndarray:
    values = np.asarray(vector, dtype=float)
    norm = np.linalg.norm(values)
    if norm == 0.0:
        raise ValueError("zero-length direction vector")
    return values / norm


def binary_stl_records(path: Path) -> tuple[np.ndarray, bytes]:
    data = path.read_bytes()
    if len(data) < 84:
        raise ValueError("binary STL is too short")
    triangle_count = struct.unpack_from("<I", data, 80)[0]
    expected_length = 84 + 50 * triangle_count
    if len(data) != expected_length:
        raise ValueError(
            f"binary STL length mismatch: expected {expected_length}, got {len(data)}"
        )
    record_type = np.dtype(
        [
            ("normal", "<f4", (3,)),
            ("vertices", "<f4", (3, 3)),
            ("attribute", "<u2"),
        ]
    )
    records = np.frombuffer(data, dtype=record_type, count=triangle_count, offset=84)
    return records, data


def stl_summary(path: Path) -> dict[str, Any]:
    records, _ = binary_stl_records(path)
    vertices = records["vertices"].reshape((-1, 3))
    if not len(vertices) or not np.all(np.isfinite(vertices)):
        raise ValueError("STL contains no finite vertices")
    edges_a = records["vertices"][:, 1] - records["vertices"][:, 0]
    edges_b = records["vertices"][:, 2] - records["vertices"][:, 0]
    cross_products = np.cross(edges_a, edges_b)
    degenerate_count = int(np.count_nonzero(np.linalg.norm(cross_products, axis=1) <= 1e-12))
    bounds_min = vertices.min(axis=0).astype(float)
    bounds_max = vertices.max(axis=0).astype(float)
    return {
        "path": repository_relative(path, "STL cache"),
        "sha256": sha256(path),
        "file_size": path.stat().st_size,
        "triangle_count": len(records),
        "degenerate_triangle_count": degenerate_count,
        "bounds_mm": [*bounds_min.tolist(), *bounds_max.tolist()],
    }


def convert_binary_stl_to_glb(stl_path: Path, glb_path: Path) -> None:
    records, _ = binary_stl_records(stl_path)
    positions = (records["vertices"].reshape((-1, 3)) / 1000.0).astype("<f4")
    face_normals = np.cross(
        records["vertices"][:, 1] - records["vertices"][:, 0],
        records["vertices"][:, 2] - records["vertices"][:, 0],
    ).astype(np.float64)
    normal_lengths = np.linalg.norm(face_normals, axis=1)
    if np.any(normal_lengths <= 1e-12):
        raise ValueError("STL contains degenerate triangles")
    face_normals /= normal_lengths[:, None]
    normals = np.repeat(face_normals.astype("<f4"), 3, axis=0)
    indices = np.arange(len(positions), dtype="<u4")
    binary_payload = positions.tobytes() + normals.tobytes() + indices.tobytes()
    position_byte_length = positions.nbytes
    normal_byte_offset = position_byte_length
    index_byte_offset = normal_byte_offset + normals.nbytes
    document = {
        "asset": {
            "version": "2.0",
            "generator": "PolyCamera binary-STL to GLB bridge v1",
        },
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "V7_AUTHORITATIVE_STEP_CONTEXT_354_SOLIDS", "mesh": 0}],
        "meshes": [
            {
                "name": "V7_AUTHORITATIVE_STEP_CONTEXT_MERGED_MESH",
                "primitives": [
                    {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "mode": 4}
                ],
            }
        ],
        "buffers": [{"byteLength": len(binary_payload)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": position_byte_length, "target": 34962},
            {
                "buffer": 0,
                "byteOffset": normal_byte_offset,
                "byteLength": normals.nbytes,
                "target": 34962,
            },
            {
                "buffer": 0,
                "byteOffset": index_byte_offset,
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
            {
                "bufferView": 1,
                "componentType": 5126,
                "count": len(normals),
                "type": "VEC3",
            },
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
    temporary_path = glb_path.with_name(glb_path.name + ".tmp")
    with temporary_path.open("wb") as stream:
        stream.write(struct.pack("<4sII", b"glTF", 2, total_length))
        stream.write(struct.pack("<II", len(json_payload), 0x4E4F534A))
        stream.write(json_payload)
        stream.write(struct.pack("<II", len(binary_payload), 0x004E4942))
        stream.write(binary_payload)
    temporary_path.replace(glb_path)


def gltf_node_matrix(node: dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=float).reshape((4, 4), order="F")

    translation = np.asarray(node.get("translation", [0.0, 0.0, 0.0]), dtype=float)
    scale = np.asarray(node.get("scale", [1.0, 1.0, 1.0]), dtype=float)
    x, y, z, w = np.asarray(node.get("rotation", [0.0, 0.0, 0.0, 1.0]), dtype=float)
    rotation = np.array(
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


def glb_summary(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    if len(data) < 28:
        raise ValueError("GLB is too short")
    magic, version, declared_length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2 or declared_length != len(data):
        raise ValueError("invalid GLB header")
    chunks: list[tuple[int, bytes]] = []
    offset = 12
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError("truncated GLB chunk header")
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk_end = offset + chunk_length
        if chunk_end > len(data):
            raise ValueError("truncated GLB chunk payload")
        chunks.append((chunk_type, data[offset:chunk_end]))
        offset = chunk_end
    if not chunks or chunks[0][0] != 0x4E4F534A:
        raise ValueError("GLB first chunk is not JSON")
    binary_chunks = [payload for chunk_type, payload in chunks if chunk_type == 0x004E4942]
    if len(binary_chunks) != 1:
        raise ValueError("GLB must contain exactly one BIN chunk")
    binary_payload = binary_chunks[0]
    document = json.loads(chunks[0][1].decode("utf-8").rstrip(" \t\r\n\x00"))
    buffers = document.get("buffers", [])
    if len(buffers) != 1 or "uri" in buffers[0]:
        raise ValueError("GLB must contain one embedded binary buffer")
    declared_buffer_length = int(buffers[0]["byteLength"])
    if not declared_buffer_length <= len(binary_payload) <= declared_buffer_length + 3:
        raise ValueError("GLB BIN chunk length differs from its declared buffer length")
    accessors = document.get("accessors", [])
    buffer_views = document.get("bufferViews", [])
    meshes = document.get("meshes", [])
    nodes = document.get("nodes", [])
    primitive_count = 0
    triangle_count = 0
    nonempty_mesh_count = 0
    for mesh in meshes:
        primitives = mesh.get("primitives", [])
        if primitives:
            nonempty_mesh_count += 1
        primitive_count += len(primitives)
        for primitive in primitives:
            if int(primitive.get("mode", 4)) != 4:
                raise ValueError("GLB context contains a non-triangle primitive")
            position_accessor = accessors[primitive["attributes"]["POSITION"]]
            if "indices" in primitive:
                triangle_count += int(accessors[primitive["indices"]]["count"]) // 3
            else:
                if int(position_accessor["count"]) % 3:
                    raise ValueError("non-indexed GLB triangle vertex count is not divisible by three")
                triangle_count += int(position_accessor["count"]) // 3

    bounds_min = np.full(3, np.inf)
    bounds_max = np.full(3, -np.inf)

    def position_values(accessor_index: int) -> np.ndarray:
        accessor = accessors[accessor_index]
        if (
            accessor.get("componentType") != 5126
            or accessor.get("type") != "VEC3"
            or "sparse" in accessor
        ):
            raise ValueError("GLB position accessor must be non-sparse FLOAT VEC3")
        view = buffer_views[accessor["bufferView"]]
        if int(view.get("buffer", 0)) != 0:
            raise ValueError("GLB position accessor references a non-embedded buffer")
        stride = int(view.get("byteStride", 12))
        if stride < 12:
            raise ValueError("GLB position accessor byte stride is too short")
        byte_offset = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
        count = int(accessor["count"])
        required_end = byte_offset + (count - 1) * stride + 12 if count else byte_offset
        if required_end > declared_buffer_length:
            raise ValueError("GLB position accessor exceeds its binary buffer")
        return np.ndarray(
            shape=(count, 3),
            dtype="<f4",
            buffer=binary_payload,
            offset=byte_offset,
            strides=(stride, 4),
        )

    def visit(node_index: int, parent_transform: np.ndarray) -> None:
        nonlocal bounds_min, bounds_max
        node = nodes[node_index]
        transform = parent_transform @ gltf_node_matrix(node)
        if "mesh" in node:
            for primitive in meshes[node["mesh"]].get("primitives", []):
                positions = position_values(primitive["attributes"]["POSITION"])
                for start in range(0, len(positions), 100000):
                    block = positions[start : start + 100000].astype(float)
                    world = block @ transform[:3, :3].T + transform[:3, 3]
                    bounds_min = np.minimum(bounds_min, world.min(axis=0))
                    bounds_max = np.maximum(bounds_max, world.max(axis=0))
        for child_index in node.get("children", []):
            visit(int(child_index), transform)

    scene_index = int(document.get("scene", 0))
    for root_node in document["scenes"][scene_index].get("nodes", []):
        visit(int(root_node), np.eye(4))
    if not np.all(np.isfinite(bounds_min)):
        raise ValueError("GLB contains no bounded mesh geometry")

    return {
        "path": repository_relative(path, "GLB cache"),
        "sha256": sha256(path),
        "file_size": path.stat().st_size,
        "version": version,
        "node_count": len(nodes),
        "mesh_count": len(meshes),
        "nonempty_mesh_count": nonempty_mesh_count,
        "primitive_count": primitive_count,
        "triangle_count": triangle_count,
        "embedded_buffer_byte_length": declared_buffer_length,
        "bounds_m": [*bounds_min.tolist(), *bounds_max.tolist()],
    }


def validate_glb(summary: dict[str, Any], export_config: dict[str, Any]) -> None:
    expected_fields = {
        "node_count": "expected_glb_node_count",
        "mesh_count": "expected_glb_mesh_count",
        "nonempty_mesh_count": "expected_nonempty_mesh_count",
        "primitive_count": "expected_primitive_count",
        "triangle_count": "expected_triangle_count",
    }
    for actual_field, expected_field in expected_fields.items():
        if summary[actual_field] != export_config[expected_field]:
            raise ValueError(
                f"GLB {actual_field}: expected {export_config[expected_field]}, "
                f"got {summary[actual_field]}"
            )
    close_vector(
        summary["bounds_m"],
        export_config["expected_bounds_m"],
        export_config["bounds_tolerance_m"],
        "GLB bounds",
    )


def part_axis_matrix(axis_system: list[float]) -> np.ndarray:
    axis = np.asarray(axis_system, dtype=float)
    transform = np.eye(4)
    transform[:3, :3] = axis[3:].reshape(3, 3).T
    transform[:3, 3] = axis[:3]
    return transform


def imported_geometry_summary(root: Any) -> tuple[dict[str, Any], list[Any]]:
    stats: dict[str, Any] = {
        "subpart_count": 0,
        "body_count": 0,
        "face_count": 0,
        "vertex_count": 0,
        "triangle_count": 0,
    }
    bodies: list[Any] = []
    body_names: list[str] = []
    bounds_min = np.full(3, np.inf)
    bounds_max = np.full(3, -np.inf)

    def visit(part: Any, part_to_world: np.ndarray) -> None:
        nonlocal bounds_min, bounds_max
        for body in part.bodies:
            bodies.append(body)
            body_names.append(getattr(body, "_name", str(body)).split(":", 1)[0])
            stats["body_count"] += 1
            for face in body.faces:
                stats["face_count"] += 1
                vertices = np.asarray(face.vertices, dtype=float).reshape((-1, 3))
                stats["vertex_count"] += len(vertices)
                stats["triangle_count"] += len(face.facets) // 3
                if not len(vertices):
                    continue
                homogeneous = np.column_stack((vertices, np.ones(len(vertices))))
                world = (part_to_world @ homogeneous.T).T[:, :3]
                bounds_min = np.minimum(bounds_min, world.min(axis=0))
                bounds_max = np.maximum(bounds_max, world.max(axis=0))
        for subpart in part.subparts:
            stats["subpart_count"] += 1
            visit(subpart, part_to_world @ part_axis_matrix(subpart.axis_system))

    visit(root, np.eye(4))
    if not bodies or not np.all(np.isfinite(bounds_min)):
        raise RuntimeError("PySpeos imported no bounded bodies from the GLB")
    stats["body_names"] = sorted(body_names)
    stats["bounds_mm"] = [*bounds_min.tolist(), *bounds_max.tolist()]
    return stats, bodies


def add_annular_source_face(root: Any, source_config: dict[str, Any]) -> Any:
    normal = normalized(source_config["emission_axis_world"])
    center = (
        np.asarray(source_config["center_world_mm"], dtype=float)
        + source_config["numerical_launch_offset_mm"] * normal
    )
    reference = np.array([0.0, 0.0, 1.0])
    if abs(float(np.dot(normal, reference))) > 0.95:
        reference = np.array([0.0, 1.0, 0.0])
    x_axis = normalized(np.cross(reference, normal))
    y_axis = normalized(np.cross(normal, x_axis))
    outer_radius = source_config["outer_diameter_mm"] / 2.0
    inner_radius = source_config["inner_diameter_mm"] / 2.0
    segments = int(source_config["angular_segments"])
    vertices: list[float] = []
    facets: list[int] = []
    normals: list[float] = []
    for index in range(segments):
        angles = [2.0 * math.pi * index / segments, 2.0 * math.pi * (index + 1) / segments]
        outer = [
            center + outer_radius * (math.cos(angle) * x_axis + math.sin(angle) * y_axis)
            for angle in angles
        ]
        inner = [
            center + inner_radius * (math.cos(angle) * x_axis + math.sin(angle) * y_axis)
            for angle in angles
        ]
        quad = [outer[0], outer[1], inner[1], inner[0]]
        base_index = len(vertices) // 3
        vertices.extend(float(value) for point in quad for value in point)
        normals.extend(float(value) for _ in quad for value in normal)
        facets.extend(
            [base_index, base_index + 1, base_index + 2, base_index, base_index + 2, base_index + 3]
        )
    body = root.create_body(name="SOURCE_RING_L0_NORMALIZED_GEOMETRY")
    face = body.create_face(name="SOURCE_RING_L0_NORMALIZED_FACE")
    face.vertices = vertices
    face.facets = facets
    face.normals = normals
    return face


def configure_sensor(project: Any, sensor_config: dict[str, Any]) -> Any:
    from ansys.speos.core.sensor import SensorIrradiance

    sensor = project.create_sensor(
        name=sensor_config["sensor_id"], feature_type=SensorIrradiance
    )
    sensor.set_type_radiometric()
    sensor.set_illuminance_type_planar()
    sensor.axis_system = [
        *sensor_config["center_world_mm"],
        *sensor_config["x_axis_world"],
        *sensor_config["y_axis_world"],
        *sensor_config["z_axis_world"],
    ]
    sensor.integration_direction = sensor_config["integration_direction_world"]
    sensor.dimensions.x_start = -sensor_config["size_mm"][0] / 2.0
    sensor.dimensions.x_end = sensor_config["size_mm"][0] / 2.0
    sensor.dimensions.x_sampling = sensor_config["samples"][0]
    sensor.dimensions.y_start = -sensor_config["size_mm"][1] / 2.0
    sensor.dimensions.y_end = sensor_config["size_mm"][1] / 2.0
    sensor.dimensions.y_sampling = sensor_config["samples"][1]
    sensor.set_layer_type_none()
    sensor.commit()
    return sensor


def result_metadata(result: Any, artifact_dir: Path) -> dict[str, Any]:
    if not result.HasField("path"):
        raise RuntimeError("TT00 smoke requires local result paths")
    source_path = Path(result.path)
    artifact_path = safe_child(artifact_dir, source_path.name, "solver result")
    if source_path.resolve() != artifact_path.resolve():
        shutil.copyfile(source_path, artifact_path)
    return artifact_metadata(artifact_path, "solver_result", "local_path")


def solver_report_metrics(
    path: Path,
    context_body_names: list[str],
    context_material_stem: str,
) -> dict[str, Any]:
    report = path.read_text(encoding="utf-8")

    def integer_value(label: str) -> int:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", report, flags=re.IGNORECASE
        )
        if match is None:
            raise RuntimeError(f"Speos HTML report is missing metric: {label}")
        return int(match.group(1).replace(",", ""))

    def optional_integer_value(label: str) -> int:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", report, flags=re.IGNORECASE
        )
        return int(match.group(1).replace(",", "")) if match is not None else 0

    def watt_value(label: str) -> float:
        match = re.search(
            rf"<th>{re.escape(label)}</th>\s*<td>([\d.eE+-]+) Watt",
            report,
            flags=re.IGNORECASE,
        )
        if match is None:
            raise RuntimeError(f"Speos HTML report is missing radiometric metric: {label}")
        return float(match.group(1))

    required_tokens = (
        "SOURCE_RING_L0_NORMALIZED",
        "SENSOR_MEASUREMENT_CENTER_PLANE",
    )
    missing_tokens = [token for token in required_tokens if token not in report]
    if missing_tokens:
        raise RuntimeError("Speos HTML report is missing tokens: " + ", ".join(missing_tokens))
    missing_context_bodies = [name for name in context_body_names if name not in report]
    if missing_context_bodies:
        raise RuntimeError(
            "Speos HTML report is missing imported context bodies: "
            + ", ".join(missing_context_bodies)
        )
    fop_values = re.findall(r"<td>FOP:\s*([^<]+)</td>", report, flags=re.IGNORECASE)
    context_fops = [value for value in fop_values if context_material_stem in value]
    if len(context_fops) != len(context_body_names):
        raise RuntimeError(
            "Speos HTML report does not assign the absorber FOP to every context body"
        )
    sensor_fluxes = [
        float(value)
        for value in re.findall(r"<li>Flux:\s*([\d.eE+-]+)\s*W</li>", report, flags=re.IGNORECASE)
    ]
    resolution_match = re.search(r"<li>Resolution:\s*(\d+)\s*x\s*(\d+)</li>", report)
    size_match = re.search(
        r"<li>Size:\s*([\d.eE+-]+)\s*mm\s*x\s*([\d.eE+-]+)\s*mm</li>", report
    )
    wavelength_match = re.search(
        r"Wavelength</td><td class=\"col3\">([\d.eE+-]+)\s*nm", report
    )
    seed_match = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", report)
    if None in (resolution_match, size_match, wavelength_match, seed_match):
        raise RuntimeError("Speos HTML report is missing sensor, wavelength, or seed metadata")
    metrics = {
        "emitted_rays": integer_value("Number of emitted rays"),
        "stopped_by_max_impacts": integer_value("Stopped by max impacts"),
        "total_errors": integer_value("Total number of errors"),
        "two_d_tangency_errors": optional_integer_value("2D tangency"),
        "sensor_count": len(sensor_fluxes),
        "source_count": integer_value("Number of sources"),
        "geometry_body_count": integer_value("Number of bodies"),
        "geometry_face_count": integer_value("Number of faces"),
        "geometry_triangle_count": integer_value("Number of triangles"),
        "sensor_resolution": [int(resolution_match.group(1)), int(resolution_match.group(2))],
        "sensor_size_mm": [float(size_match.group(1)), float(size_match.group(2))],
        "source_wavelength_nm": float(wavelength_match.group(1)),
        "main_seed_hex": seed_match.group(1).lower(),
        "absorbed_power_w": watt_value("Absorbed power"),
        "error_power_w": watt_value("Error power"),
        "generated_power_w": watt_value("Generated power"),
        "source_emitted_power_w": watt_value("Power emitted by the sources"),
        "stopped_power_w": watt_value("Power of stopped rays"),
        "radiated_power_w": watt_value("Radiated power"),
        "sensor_fluxes_w": sensor_fluxes,
        "context_absorber_fop_assignment_count": len(context_fops),
        "context_absorber_fop_names": sorted(set(context_fops)),
        "active_model_tokens_verified": True,
    }
    return metrics


def validate_config(
    config: dict[str, Any],
    baseline: dict[str, Any],
    matrix: dict[str, Any],
    contract: dict[str, Any],
    generation: dict[str, Any],
    step_verification: dict[str, Any],
    v1: dict[str, Any],
) -> None:
    if config["manifest_id"] != "polycamera-v7-tt00-l0-import-config-v1":
        raise ValueError("unexpected TT00 L0 config manifest_id")
    if baseline["solver"]["v7_execution_status"] not in {
        "not_run",
        "tt00_import_smoke_passed_full_matrix_not_run",
    }:
        raise ValueError("v2 status must preserve the full-matrix not-run boundary")
    if matrix["execution"]["execution_status"] != "not_run":
        raise ValueError("the full 80-case matrix must remain not_run")
    safe_feature_name(config["scene_id"], "scene_id")
    station_id = config["coordinates"]["turntable_station_id"]
    if station_id != "TT00":
        raise ValueError("TT00 construction proof must use turntable station TT00")
    pose = next(
        item for item in contract["turntable_poses"] if item["turntable_station_id"] == station_id
    )
    close(config["coordinates"]["commanded_angle_deg"], pose["commanded_angle_deg"], 1e-12, "TT00 angle")
    close_vector(
        config["coordinates"]["measurement_center_world_mm"],
        baseline["coordinate_contract"]["measurement_center_world_mm"],
        1e-12,
        "measurement center",
    )
    close_vector(
        config["coordinates"]["camera_view_axis_world"],
        baseline["optical_datums"]["camera_view_axis_world"],
        1e-9,
        "camera view axis",
    )
    polar_angle = math.radians(baseline["coordinate_contract"]["camera_polar_angle_deg"])
    azimuth = math.radians(baseline["coordinate_contract"]["camera_azimuth_deg"])
    expected_view_axis = [
        -math.sin(polar_angle) * math.cos(azimuth),
        -math.sin(polar_angle) * math.sin(azimuth),
        -math.cos(polar_angle),
    ]
    expected_image_x = [math.sin(azimuth), -math.cos(azimuth), 0.0]
    expected_image_y = np.cross(expected_view_axis, expected_image_x).tolist()
    close_vector(
        config["coordinates"]["camera_view_axis_world"],
        expected_view_axis,
        1e-8,
        "camera view axis from station angles",
    )
    close_vector(
        config["coordinates"]["image_x_axis_world"],
        expected_image_x,
        1e-8,
        "image x axis from station azimuth",
    )
    close_vector(
        config["coordinates"]["image_y_axis_world"],
        expected_image_y,
        1e-8,
        "image y axis from station angles",
    )
    binding = baseline["light_state_bindings"][config["source"]["light_state_id"]]
    if binding["source_ids"] != [config["source"]["hardware_reference"]]:
        raise ValueError("TT00 source binding differs from v2")
    close_vector(
        config["source"]["center_world_mm"],
        baseline["optical_datums"]["ring_front_target_world_mm"],
        1e-9,
        "ring source center",
    )
    close_vector(
        config["source"]["emission_axis_world"],
        baseline["optical_datums"]["ring_emission_axis_world"],
        1e-9,
        "ring emission axis",
    )
    if not 0.0 < config["source"]["numerical_launch_offset_mm"] <= 0.1:
        raise ValueError("ring numerical launch offset must be within (0, 0.1] mm")
    close(
        config["source"]["outer_diameter_mm"],
        v1["lights"]["ring"]["outer_diameter_mm"],
        1e-9,
        "ring outer diameter",
    )
    close(
        config["source"]["inner_diameter_mm"],
        v1["lights"]["ring"]["inner_diameter_mm"],
        1e-9,
        "ring inner diameter",
    )
    close_vector(
        config["sensor"]["size_mm"],
        v1["scenes"]["NEARFIELD_POLAR_3D"]["field_mm"],
        1e-5,
        "virtual sensor field",
    )
    close_vector(
        config["sensor"]["center_world_mm"],
        config["coordinates"]["measurement_center_world_mm"],
        1e-12,
        "virtual sensor center",
    )
    close_vector(
        config["sensor"]["x_axis_world"],
        config["coordinates"]["image_x_axis_world"],
        1e-9,
        "virtual sensor x axis",
    )
    close_vector(
        config["sensor"]["y_axis_world"],
        config["coordinates"]["image_y_axis_world"],
        1e-9,
        "virtual sensor y axis",
    )
    close_vector(
        config["sensor"]["z_axis_world"],
        config["coordinates"]["camera_view_axis_world"],
        1e-9,
        "virtual sensor z axis",
    )
    close_vector(
        config["sensor"]["integration_direction_world"],
        [-value for value in config["sensor"]["z_axis_world"]],
        1e-9,
        "virtual sensor integration direction",
    )
    basis = np.column_stack(
        [
            normalized(config["coordinates"]["image_x_axis_world"]),
            normalized(config["coordinates"]["image_y_axis_world"]),
            normalized(config["coordinates"]["camera_view_axis_world"]),
        ]
    )
    if not np.allclose(basis.T @ basis, np.eye(3), atol=1e-8) or np.linalg.det(basis) < 0.999999:
        raise ValueError("camera image basis is not right-handed orthonormal")
    close_vector(
        config["geometry_export"]["expected_bounds_m"],
        [value / 1000.0 for value in step_verification["expected_bounds_mm"]],
        1e-9,
        "GLB expected bounds",
    )
    if config["geometry_export"]["authoritative_step_sha256"] != step_verification["step_sha256"]:
        raise ValueError("TT00 config STEP hash differs from verification")
    if config["geometry_export"]["source_step"] != config["dependencies"]["v7_authoritative_step"]:
        raise ValueError("SolidWorks bridge source must be the authoritative v7 STEP")
    if config["geometry_export"]["expected_step_solid_body_count"] != step_verification[
        "solid_body_count"
    ]:
        raise ValueError("TT00 config STEP solid-body count differs from verification")
    if generation["status"] != "complete" or not generation["checks"]["eight_equal_index_stations"]:
        raise ValueError("v7 generation evidence is incomplete")
    if config["solver"]["maximum_total_errors"] != int(
        config["solver"]["stop_condition_rays"]
        * config["solver"]["maximum_error_fraction"]
    ):
        raise ValueError("TT00 error-count and error-fraction gates are inconsistent")
    if not 0.0 < config["solver"]["minimum_absorbed_power_w"] < config["source"][
        "radiant_flux_w"
    ]:
        raise ValueError("TT00 absorbed-power gate must be within the normalized source power")
    if not 0.0 < config["solver"]["minimum_sensor_flux_w"] < config["source"][
        "radiant_flux_w"
    ]:
        raise ValueError("TT00 sensor-flux gate must be within the normalized source power")
    if (
        config["solver"]["random_seed_policy"]
        != "speos_generated_recorded_from_html_gate_based_acceptance"
    ):
        raise ValueError("TT00 random-seed policy must preserve gate-based acceptance")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    arguments = parser.parse_args()

    config_path = arguments.config.resolve()
    config = load_json(config_path)
    dependency_paths = {
        key: (REPO_ROOT / relative_path).resolve()
        for key, relative_path in config["dependencies"].items()
    }
    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    model_cache_dir = (REPO_ROOT / output["model_cache_directory"]).resolve()
    stl_path = (REPO_ROOT / config["geometry_export"]["stl_cache_path"]).resolve()
    glb_path = (REPO_ROOT / config["geometry_export"]["glb_cache_path"]).resolve()
    source_step_path = (REPO_ROOT / config["geometry_export"]["source_step"]).resolve()
    if audit_path.parent != artifact_dir:
        parser.error("TT00 audit must be published inside its artifact directory")
    audit_path = safe_child(artifact_dir, audit_path.name, "audit file")
    managed_artifact_names = [
        audit_path.name,
        output["context_material_file_name"],
        output["sensor_result_file_name"],
        output["solver_report_file_name"],
    ]
    if len({name.casefold() for name in managed_artifact_names}) != len(managed_artifact_names):
        parser.error("TT00 audit, material, sensor, and report file names must be unique")
    model_path = safe_child(model_cache_dir, output["model_file_name"], "model file")
    material_path = safe_child(
        artifact_dir, output["context_material_file_name"], "context material file"
    )
    for path, label in (
        (config_path, "config"),
        (audit_path, "audit"),
        (artifact_dir, "artifact directory"),
        (model_cache_dir, "model cache directory"),
        (stl_path, "STL cache"),
        (glb_path, "GLB cache"),
        (source_step_path, "STEP bridge source"),
    ):
        repository_relative(path, label)
    require_descendant(audit_path, SPEOS_ROOT, "audit")
    require_descendant(artifact_dir, SPEOS_ROOT / "results", "artifact directory")
    require_descendant(model_cache_dir, REPO_ROOT / "cache", "model cache directory")
    require_descendant(stl_path, REPO_ROOT / "cache", "STL cache")
    require_descendant(glb_path, REPO_ROOT / "cache", "GLB cache")
    require_descendant(source_step_path, REPO_ROOT / "hardware" / "cad", "STEP bridge source")
    for dependency_id, dependency_path in dependency_paths.items():
        repository_relative(dependency_path, f"dependency {dependency_id}")
        if not dependency_path.is_file():
            parser.error(f"missing dependency {dependency_id}: {dependency_path}")

    baseline = load_json(dependency_paths["optical_baseline_v2"])
    matrix = load_json(dependency_paths["scene_matrix"])
    contract = load_json(dependency_paths["acquisition_contract"])
    generation = load_json(dependency_paths["v7_generation_report"])
    step_verification = load_json(dependency_paths["v7_step_verification"])
    v1_path = (REPO_ROOT / baseline["base_evidence"]["path"]).resolve()
    repository_relative(v1_path, "v1 base evidence")
    if not v1_path.is_file() or sha256(v1_path) != baseline["base_evidence"]["sha256"]:
        parser.error("v1 base-evidence file is missing or stale")
    v1 = load_json(v1_path)
    validate_config(config, baseline, matrix, contract, generation, step_verification, v1)
    if sha256(dependency_paths["v7_authoritative_step"]) != config["geometry_export"][
        "authoritative_step_sha256"
    ]:
        parser.error("authoritative v7 STEP hash mismatch")

    input_hashes = {
        "config": sha256(config_path),
        "script": sha256(Path(__file__).resolve()),
        "base_evidence_v1": sha256(v1_path),
    }
    input_hashes.update(
        {dependency_id: sha256(path) for dependency_id, path in dependency_paths.items()}
    )
    report: dict[str, Any] = {
        "audit_id": "polycamera-v7-tt00-l0-import-v1",
        "date": config["date"],
        "scene_id": config["scene_id"],
        "execution_status": "not_run",
        "evidence_class": "full_v7_context_import_and_normalized_cpu_trace_proof",
        "claim_boundary": config["claim_boundary"],
        "config_path": repository_relative(config_path, "config"),
        "input_sha256": input_hashes,
        "hash_convention": "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions",
        "full_matrix_status": "all_80_cases_not_run",
        "L1_status": "blocked",
        "L2_status": "blocked",
        "artifacts": [],
        "local_cache_artifacts": [],
        "last_completed_stage": "inputs_validated",
    }

    def complete_stage(name: str) -> None:
        report["last_completed_stage"] = name
        print(f"Completed stage: {name}", flush=True)

    speos = None
    audit_published = False
    artifact_staging_dir = model_cache_dir / "evidence_staging"
    artifact_publish_dir = artifact_dir.with_name(f".{artifact_dir.name}.publish")
    artifact_backup_dir = artifact_dir.with_name(f".{artifact_dir.name}.backup")
    require_descendant(
        artifact_publish_dir, SPEOS_ROOT / "results", "artifact publish directory"
    )
    require_descendant(
        artifact_backup_dir, SPEOS_ROOT / "results", "artifact backup directory"
    )
    material_work_path = safe_child(
        artifact_staging_dir,
        output["context_material_file_name"],
        "staged context material file",
    )
    expected_staging_result_paths = {
        safe_child(
            artifact_staging_dir, output["sensor_result_file_name"], "staged sensor result file"
        ),
        safe_child(
            artifact_staging_dir, output["solver_report_file_name"], "staged solver report file"
        ),
    }
    try:
        artifact_dir.parent.mkdir(parents=True, exist_ok=True)
        if artifact_dir.is_symlink() or artifact_publish_dir.is_symlink() or artifact_backup_dir.is_symlink():
            raise RuntimeError("TT00 artifact transaction directories must not be symbolic links")
        if artifact_backup_dir.exists():
            if artifact_dir.exists():
                shutil.rmtree(artifact_backup_dir)
            else:
                artifact_backup_dir.rename(artifact_dir)
        if artifact_publish_dir.exists():
            shutil.rmtree(artifact_publish_dir)
        model_cache_dir.mkdir(parents=True, exist_ok=True)
        if model_path.is_file():
            model_path.unlink()
        elif model_path.is_dir():
            shutil.rmtree(model_path)
        if artifact_staging_dir.exists():
            shutil.rmtree(artifact_staging_dir)
        artifact_staging_dir.mkdir()

        exporter = dependency_paths["solidworks_context_exporter"]
        export_result = subprocess.run(
            [
                "powershell",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(exporter),
                "-SourcePath",
                str(source_step_path),
                "-OutputPath",
                str(stl_path),
            ],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        export_fields = dict(
            line.split("=", 1)
            for line in export_result.stdout.strip().splitlines()
            if "=" in line
        )
        required_export_fields = {
            "source",
            "output",
            "bytes",
            "load_errors",
            "document_type",
            "solid_bodies",
            "visible_solid_bodies",
            "native_save_warnings",
            "native_open_warnings",
            "save_warnings",
        }
        if not required_export_fields.issubset(export_fields):
            raise RuntimeError("SolidWorks exporter output is incomplete")
        if Path(export_fields["source"]).resolve() != source_step_path:
            raise RuntimeError("SolidWorks imported an unexpected STEP path")
        if Path(export_fields["output"]).resolve() != stl_path:
            raise RuntimeError("SolidWorks exporter wrote an unexpected STL path")
        export_metrics = {
            key: int(export_fields[key])
            for key in required_export_fields - {"source", "output"}
        }
        expected_solid_bodies = config["geometry_export"]["expected_step_solid_body_count"]
        if (
            export_metrics["load_errors"] != 0
            or export_metrics["document_type"] != 1
            or export_metrics["solid_bodies"] != expected_solid_bodies
            or export_metrics["visible_solid_bodies"] != expected_solid_bodies
            or export_metrics["native_save_warnings"] != 0
            or export_metrics["native_open_warnings"] != 0
            or export_metrics["save_warnings"] != 0
        ):
            raise RuntimeError("SolidWorks STEP-to-STL bridge did not pass its zero-error gates")
        report["solidworks_export"] = {
            "source": repository_relative(source_step_path, "STEP bridge source"),
            "output": repository_relative(stl_path, "STL cache"),
            **export_metrics,
        }
        stl_record = stl_summary(stl_path)
        if stl_record["file_size"] != export_metrics["bytes"]:
            raise RuntimeError("SolidWorks reported an incorrect STL file size")
        if stl_record["triangle_count"] != config["geometry_export"][
            "expected_stl_triangle_count"
        ]:
            raise RuntimeError("SolidWorks STL triangle count differs from the config")
        if stl_record["degenerate_triangle_count"] != 0:
            raise RuntimeError("SolidWorks STL contains degenerate triangles")
        close_vector(
            stl_record["bounds_mm"],
            [1000.0 * value for value in config["geometry_export"]["expected_bounds_m"]],
            0.05,
            "STL bounds",
        )
        report["stl_geometry"] = stl_record
        convert_binary_stl_to_glb(stl_path, glb_path)
        if not glb_path.is_file():
            raise RuntimeError(f"v7 GLB cache is missing: {glb_path}")
        glb_record = glb_summary(glb_path)
        validate_glb(glb_record, config["geometry_export"])
        report["glb_geometry"] = glb_record
        complete_stage("step_stl_glb_bridge_and_bounds_verified")

        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.simple_scattering_surface import (
            SimpleScatteringMode,
            SimpleScatteringSurfaceFile,
        )
        from ansys.speos.core.kernel.job import ProtoJob
        from ansys.speos.core.source import SourceSurface

        report["software"] = {
            "ansys_release": "261",
            "ansys_speos_core_version": core.__version__,
            "python": platform.python_version(),
        }
        speos = launcher.launch_local_speos_rpc_server(version="261")
        complete_stage("rpc_launched")
        project = Project(speos=speos, path=glb_path)
        if project.root_part is None:
            raise RuntimeError("PySpeos GLB import produced no root part")
        import_summary, context_bodies = imported_geometry_summary(project.root_part)
        expected_bounds_mm = [
            1000.0 * value for value in config["geometry_export"]["expected_bounds_m"]
        ]
        close_vector(
            import_summary["bounds_mm"], expected_bounds_mm, 0.05, "PySpeos imported bounds"
        )
        if import_summary["triangle_count"] != config["geometry_export"]["expected_triangle_count"]:
            raise RuntimeError("PySpeos imported triangle count differs from the GLB")
        if import_summary["body_count"] != config["geometry_export"][
            "expected_pyspeos_context_body_count"
        ]:
            raise RuntimeError("PySpeos imported context-body count differs from the config")
        report["pyspeos_import"] = import_summary
        complete_stage("pyspeos_glb_import_verified")

        SimpleScatteringSurfaceFile(
            description="PolyCamera v7 context black absorber for L0 occlusion smoke",
            mode=SimpleScatteringMode.reflection,
            absorption=100.0,
            lambertian=0.0,
            gaussian=0.0,
        ).save(material_work_path)
        context_property = project.create_optical_property(name="OP_V7_CONTEXT_BLACK_ABSORBER")
        context_property.set_volume_none()
        context_property.set_surface_library().file_uri = material_work_path
        context_property.geometries = context_bodies
        context_property.commit()
        complete_stage("context_absorber_committed")

        source_face = add_annular_source_face(project.root_part, config["source"])
        source_axis = normalized(config["source"]["emission_axis_world"])
        actual_source_center = (
            np.asarray(config["source"]["center_world_mm"], dtype=float)
            + config["source"]["numerical_launch_offset_mm"] * source_axis
        )
        report["scene_construction"] = {
            "source_datum_center_world_mm": config["source"]["center_world_mm"],
            "source_launch_center_world_mm": actual_source_center.tolist(),
            "source_numerical_launch_offset_mm": config["source"][
                "numerical_launch_offset_mm"
            ],
            "source_emission_axis_world": source_axis.tolist(),
            "sensor_center_world_mm": config["sensor"]["center_world_mm"],
        }
        project.root_part.commit()
        source = project.create_source(
            name=config["source"]["source_id"],
            feature_type=SourceSurface,
            metadata={"evidence_class": "normalized_L0_import_smoke"},
        )
        source.set_exitance_constant().geometries = [(source_face, False)]
        source.flux.set_radiant()
        source.flux.value = config["source"]["radiant_flux_w"]
        source.spectrum.set_monochromatic().wavelength = config["source"]["wavelength_nm"]
        intensity = source.intensity.set_cos()
        intensity.n = 1.0
        intensity.total_angle = 180.0
        source.commit()
        sensor = configure_sensor(project, config["sensor"])
        complete_stage("source_and_sensor_committed")

        simulation = project.create_simulation(
            name=config["scene_id"],
            metadata={"evidence_class": "normalized_L0_import_smoke"},
        )
        simulation.source_paths = [source]
        simulation.sensor_paths = [sensor]
        simulation.stop_condition_rays_number = config["solver"]["stop_condition_rays"]
        simulation.max_impact = config["solver"]["max_impacts"]
        simulation.commit()
        complete_stage("simulation_committed")

        export_staging_dir = model_cache_dir / "native_export"
        if export_staging_dir.exists():
            shutil.rmtree(export_staging_dir)
        export_staging_dir.mkdir()
        simulation.export(export_staging_dir)
        native_export_path = safe_child(
            export_staging_dir, f"{config['scene_id']}.speos", "native Speos export"
        )
        if native_export_path.is_dir():
            nested_model = safe_child(
                native_export_path, native_export_path.name, "nested native Speos export"
            )
            if not nested_model.is_file():
                raise RuntimeError("nested Speos export is missing")
            shutil.copyfile(nested_model, model_path)
        elif native_export_path.is_file():
            shutil.move(native_export_path, model_path)
        shutil.rmtree(export_staging_dir)
        if not model_path.is_file():
            raise RuntimeError("v7 TT00 Speos model export is missing")
        complete_stage("model_exported_to_local_cache")

        results = simulation.compute_CPU(threads_number=config["solver"]["threads"])
        if simulation.job_link is None:
            raise RuntimeError("Speos compute returned without a job link")
        job_state = simulation.job_link.get_state().state
        report["solver_job_state"] = ProtoJob.State.Name(job_state)
        if job_state != ProtoJob.State.FINISHED:
            raise RuntimeError(f"Speos job did not finish successfully: {report['solver_job_state']}")
        complete_stage("cpu_compute_returned")
        if not results:
            raise RuntimeError("TT00 smoke completed without result artifacts")
        solver_artifacts = [result_metadata(result, artifact_staging_dir) for result in results]
        actual_result_paths = {REPO_ROOT / artifact["path"] for artifact in solver_artifacts}
        if actual_result_paths != expected_staging_result_paths:
            raise RuntimeError(
                "TT00 solver artifact set mismatch: "
                f"expected {[path.name for path in sorted(expected_staging_result_paths)]}, "
                f"got {[path.name for path in sorted(actual_result_paths)]}"
            )
        solver_report = solver_report_metrics(
            safe_child(
                artifact_staging_dir,
                output["solver_report_file_name"],
                "staged solver report file",
            ),
            import_summary["body_names"],
            material_work_path.stem,
        )
        report["solver_report"] = solver_report
        nonnegative_fields = (
            "emitted_rays",
            "stopped_by_max_impacts",
            "total_errors",
            "two_d_tangency_errors",
            "absorbed_power_w",
            "error_power_w",
            "generated_power_w",
            "source_emitted_power_w",
            "stopped_power_w",
            "radiated_power_w",
        )
        if any(solver_report[field] < 0 for field in nonnegative_fields):
            raise RuntimeError("TT00 smoke report contains a negative count or power")
        if solver_report["emitted_rays"] != config["solver"]["stop_condition_rays"]:
            raise RuntimeError("Speos emitted-ray count differs from the config")
        if solver_report["source_count"] != 1:
            raise RuntimeError("TT00 smoke expected exactly one source")
        if solver_report["sensor_count"] != 1 or len(solver_report["sensor_fluxes_w"]) != 1:
            raise RuntimeError("TT00 smoke expected exactly one sensor flux")
        if solver_report["geometry_body_count"] != import_summary["body_count"] + 1:
            raise RuntimeError("Speos HTML geometry-body count differs from the constructed scene")
        if solver_report["geometry_face_count"] != import_summary["face_count"] + 1:
            raise RuntimeError("Speos HTML geometry-face count differs from the constructed scene")
        expected_scene_triangles = import_summary["triangle_count"] + 2 * config["source"][
            "angular_segments"
        ]
        if solver_report["geometry_triangle_count"] != expected_scene_triangles:
            raise RuntimeError("Speos HTML geometry-triangle count differs from the constructed scene")
        if solver_report["sensor_resolution"] != config["sensor"]["samples"]:
            raise RuntimeError("Speos HTML sensor resolution differs from the config")
        close_vector(
            solver_report["sensor_size_mm"],
            config["sensor"]["size_mm"],
            0.001,
            "Speos HTML sensor size",
        )
        close(
            solver_report["source_wavelength_nm"],
            config["source"]["wavelength_nm"],
            1e-9,
            "Speos HTML source wavelength",
        )
        if solver_report["total_errors"] > config["solver"]["maximum_total_errors"]:
            raise RuntimeError("TT00 smoke propagation error count exceeds its threshold")
        if solver_report["total_errors"] != solver_report["two_d_tangency_errors"]:
            raise RuntimeError("TT00 smoke contains an unexpected propagation-error class")
        error_fraction = solver_report["total_errors"] / solver_report["emitted_rays"]
        solver_report["error_fraction"] = error_fraction
        if error_fraction > config["solver"]["maximum_error_fraction"]:
            raise RuntimeError("TT00 smoke propagation error fraction exceeds its threshold")
        if solver_report["error_power_w"] > config["solver"]["maximum_error_power_w"]:
            raise RuntimeError("TT00 smoke error power exceeds its threshold")
        if solver_report["stopped_by_max_impacts"] > config["solver"][
            "maximum_stopped_by_max_impacts"
        ]:
            raise RuntimeError("TT00 max-impact stop count exceeds its threshold")
        if solver_report["stopped_power_w"] > config["solver"]["maximum_stopped_power_w"]:
            raise RuntimeError("TT00 stopped power exceeds its threshold")
        if solver_report["absorbed_power_w"] < config["solver"]["minimum_absorbed_power_w"]:
            raise RuntimeError("TT00 absorbed power does not prove CAD context interaction")
        sensor_flux = solver_report["sensor_fluxes_w"][0]
        if not (
            config["solver"]["minimum_sensor_flux_w"] < sensor_flux <= 1.0
        ):
            raise RuntimeError("TT00 smoke sensor flux is outside the normalized 1 W bound")
        close(
            solver_report["generated_power_w"],
            config["source"]["radiant_flux_w"],
            1e-6,
            "generated power",
        )
        close(
            solver_report["source_emitted_power_w"],
            config["source"]["radiant_flux_w"],
            1e-6,
            "source emitted power",
        )
        power_accounted = (
            solver_report["absorbed_power_w"]
            + solver_report["error_power_w"]
            + solver_report["radiated_power_w"]
            + solver_report["stopped_power_w"]
        )
        close(
            power_accounted,
            solver_report["generated_power_w"],
            1e-4,
            "radiometric power balance",
        )
        speos.close()
        speos = None
        complete_stage("rpc_closed")
        staged_to_publish_names = {
            material_work_path: output["context_material_file_name"],
            safe_child(
                artifact_staging_dir,
                output["sensor_result_file_name"],
                "staged sensor result file",
            ): output["sensor_result_file_name"],
            safe_child(
                artifact_staging_dir,
                output["solver_report_file_name"],
                "staged solver report file",
            ): output["solver_report_file_name"],
        }
        artifact_publish_dir.mkdir()
        published_paths: dict[str, Path] = {}
        for staged_path, publish_name in staged_to_publish_names.items():
            publish_path = safe_child(
                artifact_publish_dir, publish_name, "transactional artifact"
            )
            shutil.copy2(staged_path, publish_path)
            if sha256(staged_path) != sha256(publish_path):
                raise RuntimeError(f"transactional artifact copy mismatch: {publish_name}")
            published_paths[publish_name] = publish_path
        report["artifacts"] = [
            artifact_metadata_for_destination(
                published_paths[output["context_material_file_name"]],
                material_path,
                "context_surface_material",
            ),
            artifact_metadata_for_destination(
                published_paths[output["sensor_result_file_name"]],
                safe_child(artifact_dir, output["sensor_result_file_name"], "sensor result file"),
                "solver_result",
                "local_path",
            ),
            artifact_metadata_for_destination(
                published_paths[output["solver_report_file_name"]],
                safe_child(artifact_dir, output["solver_report_file_name"], "solver report file"),
                "solver_result",
                "local_path",
            ),
        ]
        report["local_cache_artifacts"] = [
            artifact_metadata(stl_path, "solidworks_stl_cache", "ignored_local_cache"),
            artifact_metadata(glb_path, "converted_glb_cache", "ignored_local_cache"),
            artifact_metadata(model_path, "speos_model_cache", "ignored_local_cache"),
        ]
        report["solver_license_checkout"] = "demonstrated_by_completed_cpu_compute"
        report["execution_status"] = "passed"
        report["construction_proof_status"] = "tt00_full_context_import_cpu_compute_passed"
        complete_stage("tt00_import_smoke_verified")
        publish_audit_path = safe_child(
            artifact_publish_dir, audit_path.name, "transactional audit"
        )
        write_json(publish_audit_path, report)
        if artifact_dir.exists():
            artifact_dir.rename(artifact_backup_dir)
        try:
            artifact_publish_dir.rename(artifact_dir)
        except Exception:
            if not artifact_dir.exists() and artifact_backup_dir.exists():
                artifact_backup_dir.rename(artifact_dir)
            raise
        if artifact_backup_dir.exists():
            shutil.rmtree(artifact_backup_dir)
        audit_published = True
    except Exception as exc:  # pragma: no cover - depends on licensed workstation
        report["execution_status"] = "failed"
        report["construction_proof_status"] = "failed"
        report["failure_type"] = type(exc).__name__
        report["failure"] = str(exc)
    finally:
        if speos is not None:
            try:
                speos.close()
            except Exception as close_error:  # pragma: no cover - workstation cleanup path
                report["execution_status"] = "failed"
                report["construction_proof_status"] = "failed"
                report["failure_type"] = type(close_error).__name__
                report["failure"] = f"Speos RPC cleanup failed: {close_error}"
        if artifact_staging_dir.exists():
            try:
                shutil.rmtree(artifact_staging_dir)
            except Exception as cleanup_error:  # pragma: no cover - workstation cleanup path
                report["cleanup_warning"] = str(cleanup_error)
        if not audit_published:
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            write_json(audit_path, report)

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["execution_status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
