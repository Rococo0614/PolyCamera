"""Perspective/orthographic normal integration and geometry metrics."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
from scipy import ndimage, sparse
from scipy.sparse.linalg import lsqr


def normalize_normals(normals: np.ndarray, *, epsilon: float = 1e-12) -> np.ndarray:
    values = np.asarray(normals, dtype=np.float64)
    return values / np.maximum(np.linalg.norm(values, axis=-1, keepdims=True), epsilon)


def normal_angular_metrics(
    prediction: np.ndarray, target: np.ndarray, mask: np.ndarray
) -> dict[str, float | int]:
    pred = normalize_normals(prediction)
    truth = normalize_normals(target)
    valid = np.asarray(mask, dtype=bool)
    error = np.rad2deg(np.arccos(np.clip(np.sum(pred * truth, axis=-1), -1.0, 1.0)))[valid]
    return {
        "mean": float(np.mean(error)),
        "median": float(np.median(error)),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "p90": float(np.percentile(error, 90)),
        "acc_11_25": float(np.mean(error < 11.25)),
        "acc_22_50": float(np.mean(error < 22.5)),
        "acc_30_00": float(np.mean(error < 30.0)),
        "valid_pixels": int(error.size),
    }


def integrate_gradient_field(
    gradient_x: np.ndarray,
    gradient_y: np.ndarray,
    mask: np.ndarray,
    *,
    weight_x: np.ndarray | None = None,
    weight_y: np.ndarray | None = None,
    anchors: Mapping[tuple[int, int], float] | None = None,
    anchor_weight: float = 100.0,
) -> np.ndarray:
    """Least-squares integration on a masked 4-neighbour grid."""

    gx = np.asarray(gradient_x, dtype=np.float64)
    gy = np.asarray(gradient_y, dtype=np.float64)
    valid = np.asarray(mask, dtype=bool)
    if gx.shape != valid.shape or gy.shape != valid.shape:
        raise ValueError("gradient and mask shapes must agree")
    wx = np.ones_like(gx) if weight_x is None else np.asarray(weight_x, dtype=np.float64)
    wy = np.ones_like(gy) if weight_y is None else np.asarray(weight_y, dtype=np.float64)
    index_map = -np.ones(valid.shape, dtype=np.int64)
    index_map[valid] = np.arange(valid.sum())
    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    rhs: list[float] = []

    def equation(first: int, second: int, value: float, weight: float) -> None:
        row = len(rhs)
        scale = float(np.sqrt(max(weight, 1e-12)))
        rows.extend((row, row))
        cols.extend((first, second))
        data.extend((-scale, scale))
        rhs.append(scale * value)

    height, width = valid.shape
    for y in range(height):
        for x in range(width - 1):
            if valid[y, x] and valid[y, x + 1]:
                equation(
                    int(index_map[y, x]),
                    int(index_map[y, x + 1]),
                    0.5 * (gx[y, x] + gx[y, x + 1]),
                    0.5 * (wx[y, x] + wx[y, x + 1]),
                )
    for y in range(height - 1):
        for x in range(width):
            if valid[y, x] and valid[y + 1, x]:
                equation(
                    int(index_map[y, x]),
                    int(index_map[y + 1, x]),
                    0.5 * (gy[y, x] + gy[y + 1, x]),
                    0.5 * (wy[y, x] + wy[y + 1, x]),
                )

    anchor_values = dict(anchors or {})
    labels, count = ndimage.label(valid)
    for component in range(1, count + 1):
        locations = np.argwhere(labels == component)
        if not any(labels[y, x] == component for y, x in anchor_values):
            y, x = map(int, locations[0])
            anchor_values[(y, x)] = 0.0
    for (y, x), value in anchor_values.items():
        if not valid[y, x]:
            raise ValueError(f"anchor {(y, x)} is outside the valid mask")
        row = len(rhs)
        rows.append(row)
        cols.append(int(index_map[y, x]))
        data.append(float(anchor_weight))
        rhs.append(float(anchor_weight) * float(value))

    matrix = sparse.coo_matrix(
        (data, (rows, cols)), shape=(len(rhs), int(valid.sum()))
    ).tocsr()
    solution = lsqr(matrix, np.asarray(rhs), atol=1e-10, btol=1e-10)[0]
    output = np.full(valid.shape, np.nan, dtype=np.float64)
    output[valid] = solution
    return output


def integrate_orthographic_normals(
    normals: np.ndarray,
    mask: np.ndarray,
    *,
    confidence: np.ndarray | None = None,
    anchors: Mapping[tuple[int, int], float] | None = None,
) -> np.ndarray:
    normal = normalize_normals(normals)
    nz = np.where(np.abs(normal[..., 2]) > 1e-8, normal[..., 2], np.nan)
    gx = -normal[..., 0] / nz
    gy = -normal[..., 1] / nz
    weight = np.ones(mask.shape) if confidence is None else np.asarray(confidence)
    return integrate_gradient_field(
        gx, gy, mask, weight_x=weight, weight_y=weight, anchors=anchors
    )


def perspective_log_depth_gradients(normals: np.ndarray, intrinsics: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    normal = normalize_normals(normals)
    k = np.asarray(intrinsics, dtype=np.float64)
    fx, fy = k[0, 0], k[1, 1]
    cx, cy = k[0, 2], k[1, 2]
    height, width = normal.shape[:2]
    y, x = np.mgrid[:height, :width]
    rays = np.stack(((x - cx) / fx, (y - cy) / fy, np.ones_like(x)), axis=-1)
    denominator = np.sum(normal * rays, axis=-1)
    denominator = np.where(np.abs(denominator) > 1e-8, denominator, np.nan)
    gx = -(normal[..., 0] / fx) / denominator
    gy = -(normal[..., 1] / fy) / denominator
    return gx, gy


def integrate_perspective_normals(
    normals: np.ndarray,
    mask: np.ndarray,
    intrinsics: np.ndarray,
    *,
    confidence: np.ndarray | None = None,
    depth_anchors: Mapping[tuple[int, int], float] | None = None,
) -> np.ndarray:
    gx, gy = perspective_log_depth_gradients(normals, intrinsics)
    log_anchors = {
        location: float(np.log(depth))
        for location, depth in (depth_anchors or {}).items()
        if depth > 0
    }
    weight = np.ones(mask.shape) if confidence is None else np.asarray(confidence)
    log_depth = integrate_gradient_field(
        gx, gy, mask, weight_x=weight, weight_y=weight, anchors=log_anchors
    )
    return np.exp(log_depth)


def integrate_perspective_normals_with_boundaries(
    normals: np.ndarray,
    mask: np.ndarray,
    intrinsics: np.ndarray,
    *,
    confidence: np.ndarray | None = None,
    boundary_x: np.ndarray | None = None,
    boundary_y: np.ndarray | None = None,
    depth_anchors: Mapping[tuple[int, int], float] | None = None,
    boundary_floor: float = 1e-6,
) -> np.ndarray:
    """Perspective log-depth integration with externally supplied edge risks.

    ``boundary_x[y,x]`` marks the edge from ``(y,x)`` to ``(y,x+1)``;
    ``boundary_y`` analogously marks the downward edge.  This is an explicit
    boundary-weighted control, not a reproduction of Auxiliary Edges.
    """

    gx, gy = perspective_log_depth_gradients(normals, intrinsics)
    base = np.ones(np.shape(mask), dtype=np.float64) if confidence is None else np.asarray(confidence, dtype=np.float64)
    bx = np.zeros(np.shape(mask), dtype=bool) if boundary_x is None else np.asarray(boundary_x, dtype=bool)
    by = np.zeros(np.shape(mask), dtype=bool) if boundary_y is None else np.asarray(boundary_y, dtype=bool)
    wx = base.copy()
    wy = base.copy()
    bx_neighbor = np.zeros_like(bx)
    bx_neighbor[:, 1:] = bx[:, :-1]
    by_neighbor = np.zeros_like(by)
    by_neighbor[1:, :] = by[:-1, :]
    wx[bx | bx_neighbor] *= boundary_floor
    wy[by | by_neighbor] *= boundary_floor
    log_anchors = {
        location: float(np.log(depth))
        for location, depth in (depth_anchors or {}).items()
        if depth > 0
    }
    return np.exp(
        integrate_gradient_field(
            gx,
            gy,
            mask,
            weight_x=wx,
            weight_y=wy,
            anchors=log_anchors,
        )
    )


def integrate_central_ray_normals(
    normals: np.ndarray,
    mask: np.ndarray,
    rays: np.ndarray,
    *,
    confidence: np.ndarray | None = None,
    boundary_x: np.ndarray | None = None,
    boundary_y: np.ndarray | None = None,
    depth_anchors: Mapping[tuple[int, int], float] | None = None,
    anchor_weight: float = 100.0,
    boundary_floor: float = 1e-6,
) -> np.ndarray:
    """Local-plane normal integration for arbitrary central-camera rays.

    The solver enforces ``n_a dot (z_b r_b - z_a r_a) = 0`` in both edge
    directions.  It is a compact independent control inspired by the generic
    central-camera formulation, not a bitwise reproduction of the ICCV code.
    """

    normal = normalize_normals(normals)
    ray = np.asarray(rays, dtype=np.float64)
    valid = np.asarray(mask, dtype=bool)
    if normal.shape != ray.shape or normal.shape[:2] != valid.shape:
        raise ValueError("normal, ray and mask shapes must agree")
    conf = np.ones(valid.shape, dtype=np.float64) if confidence is None else np.asarray(confidence, dtype=np.float64)
    bx = np.zeros(valid.shape, dtype=bool) if boundary_x is None else np.asarray(boundary_x, dtype=bool)
    by = np.zeros(valid.shape, dtype=bool) if boundary_y is None else np.asarray(boundary_y, dtype=bool)
    index_map = -np.ones(valid.shape, dtype=np.int64)
    index_map[valid] = np.arange(valid.sum())
    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    rhs: list[float] = []

    def plane_equation(
        ya: int, xa: int, yb: int, xb_: int, edge_weight: float
    ) -> None:
        for source_y, source_x in ((ya, xa), (yb, xb_)):
            n = normal[source_y, source_x]
            scale = np.sqrt(max(edge_weight, 1e-12))
            row = len(rhs)
            rows.extend((row, row))
            cols.extend((int(index_map[ya, xa]), int(index_map[yb, xb_])))
            data.extend(
                (
                    -scale * float(np.dot(n, ray[ya, xa])),
                    scale * float(np.dot(n, ray[yb, xb_])),
                )
            )
            rhs.append(0.0)

    height, width = valid.shape
    for y in range(height):
        for x in range(width - 1):
            if valid[y, x] and valid[y, x + 1]:
                weight = 0.5 * (conf[y, x] + conf[y, x + 1])
                if bx[y, x]:
                    weight *= boundary_floor
                plane_equation(y, x, y, x + 1, float(weight))
    for y in range(height - 1):
        for x in range(width):
            if valid[y, x] and valid[y + 1, x]:
                weight = 0.5 * (conf[y, x] + conf[y + 1, x])
                if by[y, x]:
                    weight *= boundary_floor
                plane_equation(y, x, y + 1, x, float(weight))

    anchor_values = dict(depth_anchors or {})
    labels, count = ndimage.label(valid)
    for component in range(1, count + 1):
        locations = np.argwhere(labels == component)
        if not any(labels[y, x] == component for y, x in anchor_values):
            y, x = map(int, locations[0])
            anchor_values[(y, x)] = 1.0
    for (y, x), value in anchor_values.items():
        if not valid[y, x]:
            raise ValueError(f"anchor {(y, x)} is outside the valid mask")
        row = len(rhs)
        rows.append(row)
        cols.append(int(index_map[y, x]))
        data.append(float(anchor_weight))
        rhs.append(float(anchor_weight) * float(value))
    matrix = sparse.coo_matrix(
        (data, (rows, cols)), shape=(len(rhs), int(valid.sum()))
    ).tocsr()
    solution = lsqr(matrix, np.asarray(rhs), atol=1e-10, btol=1e-10)[0]
    output = np.full(valid.shape, np.nan, dtype=np.float64)
    output[valid] = solution
    return output


def pinhole_rays(shape: tuple[int, int], intrinsics: np.ndarray) -> np.ndarray:
    height, width = shape
    k = np.asarray(intrinsics, dtype=np.float64)
    y, x = np.mgrid[:height, :width]
    return np.stack(
        ((x - k[0, 2]) / k[0, 0], (y - k[1, 2]) / k[1, 1], np.ones_like(x)),
        axis=-1,
    )


def depth_to_normals(depth: np.ndarray, intrinsics: np.ndarray) -> np.ndarray:
    z = np.asarray(depth, dtype=np.float64)
    k = np.asarray(intrinsics, dtype=np.float64)
    height, width = z.shape
    y, x = np.mgrid[:height, :width]
    points = np.stack(
        ((x - k[0, 2]) * z / k[0, 0], (y - k[1, 2]) * z / k[1, 1], z),
        axis=-1,
    )
    tangent_y = np.gradient(points, axis=0)
    tangent_x = np.gradient(points, axis=1)
    return normalize_normals(np.cross(tangent_x, tangent_y))


def align_scale_shift(prediction: np.ndarray, target: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, float, float]:
    pred = np.asarray(prediction, dtype=np.float64)
    truth = np.asarray(target, dtype=np.float64)
    valid = np.asarray(mask, dtype=bool) & np.isfinite(pred) & np.isfinite(truth)
    design = np.stack([pred[valid], np.ones(valid.sum())], axis=1)
    scale, shift = np.linalg.lstsq(design, truth[valid], rcond=None)[0]
    return scale * pred + shift, float(scale), float(shift)


def depth_metrics(prediction: np.ndarray, target: np.ndarray, mask: np.ndarray) -> dict[str, float | int]:
    pred = np.asarray(prediction, dtype=np.float64)
    truth = np.asarray(target, dtype=np.float64)
    valid = np.asarray(mask, dtype=bool) & np.isfinite(pred) & np.isfinite(truth)
    error = pred[valid] - truth[valid]
    return {
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "median_abs": float(np.median(np.abs(error))),
        "p90_abs": float(np.percentile(np.abs(error), 90)),
        "valid_pixels": int(error.size),
    }
