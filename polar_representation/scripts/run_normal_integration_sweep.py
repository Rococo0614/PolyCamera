#!/usr/bin/env python3
"""Synthetic normal-integration sweep with anchors, noise and invalid regions."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from polrep.geometry import (
    depth_metrics,
    depth_to_normals,
    integrate_orthographic_normals,
    integrate_perspective_normals,
    normalize_normals,
)


def perturb_normals(normals: np.ndarray, sigma_deg: float, rng: np.random.Generator) -> np.ndarray:
    if sigma_deg == 0:
        return normals.copy()
    noise = rng.normal(0.0, np.deg2rad(sigma_deg), normals.shape)
    noise -= np.sum(noise * normals, axis=-1, keepdims=True) * normals
    return normalize_normals(normals + noise)


def surfaces(height: int, width: int) -> dict[str, np.ndarray]:
    y, x = np.mgrid[:height, :width]
    xn = (x - (width - 1) / 2.0) / width
    yn = (y - (height - 1) / 2.0) / height
    return {
        "tilted_plane": 0.8 + 0.12 * xn - 0.08 * yn,
        "smooth_relief": 0.8 + 0.035 * np.sin(4.0 * np.pi * xn) * np.cos(3.0 * np.pi * yn),
        "step_relief": 0.8 + 0.04 * np.sin(3.0 * np.pi * yn) + 0.06 * (xn > 0.05),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--size", type=int, default=96)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    height = width = args.size
    intrinsics = np.array(
        [[180.0, 0.0, (width - 1) / 2.0], [0.0, 180.0, (height - 1) / 2.0], [0.0, 0.0, 1.0]]
    )
    rows = []
    for name, depth in surfaces(height, width).items():
        normal = depth_to_normals(depth, intrinsics)
        for sigma in (0.0, 2.0, 5.0, 10.0):
            noisy = perturb_normals(normal, sigma, rng)
            for invalid_fraction in (0.0, 0.05, 0.15):
                mask = rng.random((height, width)) >= invalid_fraction
                mask[[0, -1], :] = True
                mask[:, [0, -1]] = True
                mask[height // 2, width // 2] = True
                anchor = {(height // 2, width // 2): float(depth[height // 2, width // 2])}
                confidence = np.exp(-np.deg2rad(sigma) ** 2) * mask.astype(np.float64)
                perspective = integrate_perspective_normals(
                    noisy, mask, intrinsics, confidence=confidence, depth_anchors=anchor
                )
                perspective_metrics = depth_metrics(perspective, depth, mask)
                orthographic = integrate_orthographic_normals(
                    noisy, mask, confidence=confidence, anchors=anchor
                )
                orthographic_aligned = orthographic - orthographic[height // 2, width // 2] + depth[height // 2, width // 2]
                orthographic_metrics = depth_metrics(orthographic_aligned, depth, mask)
                for method, metrics in (
                    ("perspective_log_depth", perspective_metrics),
                    ("naive_orthographic_pixel_height", orthographic_metrics),
                ):
                    rows.append(
                        {
                            "surface": name,
                            "normal_noise_deg": sigma,
                            "invalid_fraction_requested": invalid_fraction,
                            "valid_fraction": float(mask.mean()),
                            "method": method,
                            **metrics,
                        }
                    )
    result = {
        "experiment": "normal-integration-synthetic-sweep-v1",
        "seed": args.seed,
        "size": [height, width],
        "intrinsics": intrinsics.tolist(),
        "rows": rows,
        "claim_boundary": (
            "Synthetic implementation and sensitivity test. The naive orthographic row intentionally applies "
            "pixel-height gradients to perspective normals and is only a misuse control, not a calibrated "
            "orthographic benchmark. BiNI/Auxiliary-Edges/public methods remain external baselines."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    csv_path = args.csv or args.output.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {args.output}")
    print(f"wrote {csv_path}")


if __name__ == "__main__":
    main()
