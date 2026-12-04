#!/usr/bin/env python3
"""Geometry-only near-field candidate-angle and power coverage simulation."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np


def sample_surfaces() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    theta = np.linspace(0.0, np.pi / 2.0, 36)
    phi = np.linspace(0.0, 2.0 * np.pi, 72, endpoint=False)
    tt, pp = np.meshgrid(theta, phi, indexing="ij")
    radius = 0.06
    sphere_normals = np.stack(
        (np.sin(tt) * np.cos(pp), np.sin(tt) * np.sin(pp), np.cos(tt)), axis=-1
    ).reshape(-1, 3)
    sphere_points = radius * sphere_normals

    z = np.linspace(-0.04, 0.04, 24)
    pp2, zz = np.meshgrid(phi, z, indexing="ij")
    cylinder_points = np.stack(
        (radius * np.cos(pp2), radius * np.sin(pp2), zz), axis=-1
    ).reshape(-1, 3)
    cylinder_normals = np.stack(
        (np.cos(pp2), np.sin(pp2), np.zeros_like(pp2)), axis=-1
    ).reshape(-1, 3)
    return {
        "upper_sphere": (sphere_points, sphere_normals),
        "cylinder_side": (cylinder_points, cylinder_normals),
    }


def light_positions(polar_angle_deg: float, radius: float) -> np.ndarray:
    theta = np.deg2rad(polar_angle_deg)
    azimuth = np.deg2rad((0.0, 90.0, 180.0, 270.0))
    return np.stack(
        (
            radius * np.sin(theta) * np.cos(azimuth),
            radius * np.sin(theta) * np.sin(azimuth),
            np.full(4, radius * np.cos(theta)),
        ),
        axis=-1,
    )


def irradiance(
    points: np.ndarray,
    normals: np.ndarray,
    lights: np.ndarray,
    *,
    power: float,
    anisotropy: float,
) -> np.ndarray:
    output = np.zeros(points.shape[0], dtype=np.float64)
    for light in lights:
        to_point = points - light
        distance = np.linalg.norm(to_point, axis=-1)
        source_axis = -light / np.linalg.norm(light)
        emission = np.maximum(0.0, np.sum(to_point / distance[:, None] * source_axis, axis=-1)) ** anisotropy
        incoming = (light - points) / distance[:, None]
        cosine = np.maximum(0.0, np.sum(normals * incoming, axis=-1))
        output += power * emission * cosine / np.maximum(distance**2, 1e-12)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--radius-mm", type=float, default=280.0)
    parser.add_argument("--anisotropy", type=float, default=1.0)
    args = parser.parse_args()
    radius = args.radius_mm / 1000.0
    rows = []
    for surface, (points, normals) in sample_surfaces().items():
        for angle in (15.0, 25.0, 50.0, 70.0):
            lights = light_positions(angle, radius)
            for power in (1.0 / 3.0, 2.0 / 3.0, 1.0):
                flux = irradiance(
                    points,
                    normals,
                    lights,
                    power=power,
                    anisotropy=args.anisotropy,
                )
                positive = flux > 0
                peak = float(np.max(flux))
                normalized = flux / max(peak, 1e-12)
                rows.append(
                    {
                        "surface": surface,
                        "polar_angle_deg": angle,
                        "relative_power": power,
                        "positive_coverage": float(np.mean(positive)),
                        "coverage_above_10pct_peak": float(np.mean(normalized >= 0.1)),
                        "coverage_above_25pct_peak": float(np.mean(normalized >= 0.25)),
                        "normalized_p10": float(np.percentile(normalized, 10)),
                        "normalized_p50": float(np.percentile(normalized, 50)),
                        "normalized_p90": float(np.percentile(normalized, 90)),
                        "uniformity_cv_positive": float(np.std(flux[positive]) / np.mean(flux[positive])) if positive.any() else float("inf"),
                        "peak_relative_irradiance": peak,
                    }
                )
    result = {
        "experiment": "near-field-light-geometry-coverage-v1",
        "effective_radius_mm": args.radius_mm,
        "object_envelope": "radius 60 mm, height 80 mm",
        "candidate_polar_angles_deg": [15, 25, 50, 70],
        "rows": rows,
        "claim_boundary": (
            "Geometry-only inverse-square/cosine coverage simulation with nominal source anisotropy. It omits measured spectra, "
            "driver response, BRDF/pBRDF, occlusion and camera exposure, so it may narrow a pilot but cannot freeze CAD or power."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    csv_path = args.csv or args.output.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
