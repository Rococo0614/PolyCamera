#!/usr/bin/env python3
"""Synthetic color-DoFP mosaic, noise and reconstruction sensitivity sweep."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from polrep.color_dofp import (
    add_mosaic_noise,
    native_superpixel_stokes,
    reconstruct_angle_rgb_tent,
    sample_color_dofp,
    upsample_stokes,
)
from polrep.sfp import (
    analytic_normal_candidates,
    angle_rgb_from_stokes,
    diffuse_dolp,
    oracle_candidate_error_degrees,
    periodic_angle_error_degrees,
    stokes_from_angle_rgb,
)


def make_scene(name: str, size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    y, x = np.mgrid[:size, :size]
    xn = (x - (size - 1) / 2.0) / size
    yn = (y - (size - 1) / 2.0) / size
    theta = np.deg2rad(28.0 + 18.0 * np.sqrt(xn**2 + yn**2))
    phi = np.arctan2(yn, xn + 1e-12)
    s0 = np.empty((size, size, 3), dtype=np.float64)
    s0[...] = (0.45, 0.52, 0.38)
    edge = np.zeros((size, size), dtype=bool)
    if name == "chromatic_edge":
        right = x >= size // 2
        s0[right] = (0.75, 0.24, 0.16)
        edge[:, size // 2 - 2 : size // 2 + 2] = True
    elif name == "polarization_edge":
        phi = np.where(x < size // 2, np.deg2rad(-35.0), np.deg2rad(40.0))
        theta = np.full_like(theta, np.deg2rad(38.0))
        edge[:, size // 2 - 2 : size // 2 + 2] = True
    elif name != "smooth":
        raise ValueError(name)
    rho = diffuse_dolp(theta)
    q = rho * np.cos(2.0 * phi)
    u = rho * np.sin(2.0 * phi)
    stokes = np.stack((s0, s0 * q[..., None], s0 * u[..., None]), axis=-2)
    normal = np.stack(
        (
            np.sin(theta) * np.cos(phi),
            np.sin(theta) * np.sin(phi),
            np.cos(theta),
        ),
        axis=-1,
    )
    return stokes, normal, edge


def metrics(pred: np.ndarray, target: np.ndarray, normal: np.ndarray, mask: np.ndarray) -> dict[str, float]:
    p = pred.mean(axis=-1)
    t = target.mean(axis=-1)
    ps0, ps1, ps2 = np.moveaxis(p, -1, 0)
    ts0, ts1, ts2 = np.moveaxis(t, -1, 0)
    pq, pu = ps1 / np.maximum(ps0, 1e-8), ps2 / np.maximum(ps0, 1e-8)
    tq, tu = ts1 / np.maximum(ts0, 1e-8), ts2 / np.maximum(ts0, 1e-8)
    pdolp, tdolp = np.sqrt(pq**2 + pu**2), np.sqrt(tq**2 + tu**2)
    paolp, taolp = 0.5 * np.arctan2(pu, pq), 0.5 * np.arctan2(tu, tq)
    candidates = analytic_normal_candidates(pdolp, paolp)
    oracle_error, _ = oracle_candidate_error_degrees(candidates, normal)
    valid = np.asarray(mask, dtype=bool)
    rmse = lambda value: float(np.sqrt(np.mean(value[valid] ** 2)))
    return {
        "s0_rmse": rmse(ps0 - ts0),
        "q_rmse": rmse(pq - tq),
        "u_rmse": rmse(pu - tu),
        "dolp_rmse": rmse(pdolp - tdolp),
        "aolp_mae_deg": float(np.mean(periodic_angle_error_degrees(paolp, taolp)[valid])),
        "analytic_oracle_normal_mae_deg": float(np.mean(oracle_error[valid])),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--size", type=int, default=128)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    conditions = {
        "clean": {"scale": 1.0, "photon": None, "read": 0.0, "bits": 16},
        "nominal_12bit": {"scale": 1.0, "photon": 4095.0, "read": 2.0, "bits": 12},
        "low_light": {"scale": 0.2, "photon": 4095.0, "read": 2.0, "bits": 12},
        "quantized_8bit": {"scale": 1.0, "photon": 4095.0, "read": 2.0, "bits": 8},
        "saturation": {"scale": 3.5, "photon": 4095.0, "read": 2.0, "bits": 12},
    }
    rows = []
    for scene in ("smooth", "chromatic_edge", "polarization_edge"):
        base_stokes, normal, edge = make_scene(scene, args.size)
        for condition, settings in conditions.items():
            target = base_stokes * settings["scale"]
            full_angles = angle_rgb_from_stokes(target)
            mosaic = sample_color_dofp(full_angles)
            invalid = np.zeros(mosaic.shape, dtype=bool)
            if settings["photon"] is not None:
                mosaic, invalid = add_mosaic_noise(
                    mosaic,
                    photon_scale=settings["photon"],
                    read_noise_electrons=settings["read"],
                    bit_depth=settings["bits"],
                    rng=rng,
                )
            reconstructions = {
                "full_reference": stokes_from_angle_rgb(np.clip(full_angles, 0.0, 1.0)),
                "channel_tent": stokes_from_angle_rgb(reconstruct_angle_rgb_tent(mosaic)),
                "native_superpixel_stokes": upsample_stokes(
                    native_superpixel_stokes(mosaic), mosaic.shape
                ),
            }
            for method, estimate in reconstructions.items():
                row = {
                    "scene": scene,
                    "condition": condition,
                    "method": method,
                    "invalid_mosaic_fraction": float(invalid.mean()),
                    **metrics(estimate, target, normal, np.ones(edge.shape, dtype=bool)),
                }
                edge_metrics = metrics(estimate, target, normal, edge) if edge.any() else None
                if edge_metrics:
                    row.update({f"edge_{key}": value for key, value in edge_metrics.items()})
                rows.append(row)
    result = {
        "experiment": "color-dofp-sampling-uncertainty-sweep-v1",
        "seed": args.seed,
        "size": [args.size, args.size],
        "conditions": conditions,
        "rows": rows,
        "claim_boundary": (
            "Canonical synthetic 4x4 CPFA phase and transparent interpolation controls. This is neither a Qiu 2021 reproduction "
            "nor a real-camera demosaicking decision; the purchased camera layout and calibration must replace the synthetic phase."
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
