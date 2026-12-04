#!/usr/bin/env python3
"""Synthetic anchors, boundaries and public normal-integration controls."""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
from pathlib import Path
import sys
import time
import types

import numpy as np

from polrep.geometry import (
    depth_metrics,
    depth_to_normals,
    integrate_central_ray_normals,
    integrate_perspective_normals,
    integrate_perspective_normals_with_boundaries,
    normalize_normals,
    pinhole_rays,
)


def perturb(normals: np.ndarray, sigma: float, rng: np.random.Generator) -> np.ndarray:
    noise = rng.normal(0.0, np.deg2rad(sigma), normals.shape)
    noise -= np.sum(noise * normals, axis=-1, keepdims=True) * normals
    return normalize_normals(normals + noise)


def surfaces(size: int) -> dict[str, np.ndarray]:
    y, x = np.mgrid[:size, :size]
    xn = (x - (size - 1) / 2.0) / size
    yn = (y - (size - 1) / 2.0) / size
    return {
        "tilted_plane": 0.8 + 0.08 * xn - 0.05 * yn,
        "smooth_relief": 0.8 + 0.025 * np.sin(4 * np.pi * xn) * np.cos(3 * np.pi * yn),
        "step_relief": 0.8 + 0.025 * np.sin(3 * np.pi * yn) + 0.05 * (xn > 0.0),
    }


def boundaries(depth: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    bx = np.zeros(depth.shape, dtype=bool)
    by = np.zeros(depth.shape, dtype=bool)
    bx[:, :-1] = np.abs(np.diff(depth, axis=1)) > 0.02
    by[:-1, :] = np.abs(np.diff(depth, axis=0)) > 0.02
    return bx, by


def anchor_locations(size: int, count: int) -> list[tuple[int, int]]:
    candidates = [
        (size // 2, size // 2),
        (size // 4, size // 4),
        (3 * size // 4, 3 * size // 4),
        (size // 4, 3 * size // 4),
        (3 * size // 4, size // 4),
    ]
    return candidates[:count]


def load_bini(repo: Path):
    class DummyPolyData:
        def __init__(self, *_args, **_kwargs):
            pass

    sys.modules.setdefault("pyvista", types.SimpleNamespace(PolyData=DummyPolyData))
    path = repo / "bilateral_normal_integration_simple.py"
    spec = importlib.util.spec_from_file_location("bini_reference", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.bilateral_normal_integration


def edge_metrics(prediction: np.ndarray, target: np.ndarray, edge: np.ndarray) -> dict[str, float | int]:
    band = edge.copy()
    band[:, 1:] |= edge[:, :-1]
    band[:, :-1] |= edge[:, 1:]
    return depth_metrics(prediction, target, band)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--bini-repo", type=Path, required=True)
    parser.add_argument("--size", type=int, default=48)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    size = args.size
    k = np.array([[120.0, 0.0, (size - 1) / 2], [0.0, 122.0, (size - 1) / 2], [0.0, 0.0, 1.0]])
    rays = pinhole_rays((size, size), k)
    bini = load_bini(args.bini_repo)
    rows = []
    for surface, depth in surfaces(size).items():
        gt_normal = depth_to_normals(depth, k)
        bx, by = boundaries(depth)
        edge = bx | by
        for sigma in (0.0, 5.0):
            normal = perturb(gt_normal, sigma, rng) if sigma else gt_normal.copy()
            confidence = np.full((size, size), np.exp(-np.deg2rad(sigma) ** 2))
            mask = np.ones((size, size), dtype=bool)
            for anchor_count in (1, 3, 5):
                for anchor_noise_mm in (0.0, 0.1):
                    locations = anchor_locations(size, anchor_count)
                    anchor = {
                        location: float(depth[location] + rng.normal(0.0, anchor_noise_mm / 1000.0))
                        for location in locations
                    }
                    methods = {}
                    started = time.perf_counter()
                    methods["perspective_log_depth_ls"] = (
                        integrate_perspective_normals(normal, mask, k, confidence=confidence, depth_anchors=anchor),
                        (time.perf_counter() - started) * 1000.0,
                    )
                    started = time.perf_counter()
                    methods["known_boundary_weighted_log_depth_proxy"] = (
                        integrate_perspective_normals_with_boundaries(
                            normal,
                            mask,
                            k,
                            confidence=confidence,
                            boundary_x=bx,
                            boundary_y=by,
                            depth_anchors=anchor,
                        ),
                        (time.perf_counter() - started) * 1000.0,
                    )
                    started = time.perf_counter()
                    methods["central_ray_local_plane_control"] = (
                        integrate_central_ray_normals(
                            normal,
                            mask,
                            rays,
                            confidence=confidence,
                            boundary_x=bx,
                            boundary_y=by,
                            depth_anchors=anchor,
                        ),
                        (time.perf_counter() - started) * 1000.0,
                    )
                    # Official BiNI expects OpenGL normals: x right, y up, z viewer.
                    normal_bini = normal * np.array([1.0, -1.0, -1.0])
                    depth_prior = np.ones(depth.shape, dtype=np.float64)
                    depth_prior_mask = np.zeros(depth.shape, dtype=bool)
                    for location, value in anchor.items():
                        depth_prior[location] = value
                        depth_prior_mask[location] = True
                    started = time.perf_counter()
                    bini_depth, _, _, _, _ = bini(
                        normal_bini,
                        mask,
                        k=2,
                        depth_map=depth_prior,
                        depth_mask=depth_prior_mask,
                        lambda1=100.0,
                        K=k,
                        max_iter=150,
                        tol=1e-4,
                        cg_max_iter=1000,
                        cg_tol=1e-4,
                    )
                    methods["official_bini"] = (
                        bini_depth,
                        (time.perf_counter() - started) * 1000.0,
                    )
                    for method, (prediction, elapsed_ms) in methods.items():
                        row = {
                            "surface": surface,
                            "normal_noise_deg": sigma,
                            "anchor_count": anchor_count,
                            "anchor_noise_mm": anchor_noise_mm,
                            "method": method,
                            "elapsed_ms": elapsed_ms,
                            **depth_metrics(prediction, depth, mask),
                        }
                        if edge.any():
                            row.update({f"edge_{key}": value for key, value in edge_metrics(prediction, depth, edge).items()})
                            left = np.nanmedian(prediction[:, size // 2 - 4 : size // 2 - 1])
                            right = np.nanmedian(prediction[:, size // 2 + 1 : size // 2 + 4])
                            row["estimated_step_height"] = float(right - left)
                        rows.append(row)
    result = {
        "experiment": "normal-integration-supplement-v1",
        "seed": args.seed,
        "size": [size, size],
        "intrinsics": k.tolist(),
        "bini_repository": str(args.bini_repo),
        "methods": sorted({row["method"] for row in rows}),
        "rows": rows,
        "claim_boundary": (
            "BiNI is loaded from the frozen official repository. The known-boundary method is an explicit proxy, not Auxiliary Edges. "
            "The central-ray method is an independent compact control, not a bitwise reproduction of the ICCV 2025 implementation."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    csv_path = args.csv or args.output.with_suffix(".csv")
    fields = sorted({key for row in rows for key in row})
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
