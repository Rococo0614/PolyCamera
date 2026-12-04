#!/usr/bin/env python3
"""Monte-Carlo check of RAW noise propagation into Stokes/DoLP/AoLP."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from polrep.measurement import (
    analyzer_matrix,
    estimate_stokes_wls,
    polarization_from_stokes,
    propagate_polarization_covariance,
    simulate_sensor_measurement,
    stokes_covariance,
)


def angle_error_degrees(prediction: np.ndarray, target: float) -> np.ndarray:
    difference = prediction - target
    return np.abs((difference + np.pi / 2.0) % np.pi - np.pi / 2.0) * 180.0 / np.pi


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--samples", type=int, default=4000)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    nominal = analyzer_matrix()
    rows = []
    for s0 in (0.03, 0.06, 0.12, 0.25, 0.5, 0.8):
        for dolp in (0.03, 0.1, 0.3, 0.6):
            for aolp_deg in (0.0, 30.0, 60.0):
                for angle_error in (0.0, 1.0, 2.0):
                    true_aolp = np.deg2rad(aolp_deg)
                    stokes = np.array(
                        [
                            s0,
                            s0 * dolp * np.cos(2.0 * true_aolp),
                            s0 * dolp * np.sin(2.0 * true_aolp),
                        ]
                    )
                    actual = analyzer_matrix(
                        angle_offsets_deg=(angle_error, -angle_error, angle_error, -angle_error)
                    )
                    repeated = np.broadcast_to(stokes, (args.samples, 3))
                    simulation = simulate_sensor_measurement(
                        repeated,
                        actual,
                        photon_scale=4095.0,
                        read_noise_electrons=2.0,
                        bit_depth=12,
                        rng=rng,
                    )
                    estimate = estimate_stokes_wls(
                        simulation["measurement"], nominal, variance=simulation["variance"]
                    )
                    metrics = polarization_from_stokes(estimate)
                    mean_variance = simulation["variance"].mean(axis=0)
                    predicted_covariance = stokes_covariance(nominal, mean_variance)
                    predicted = propagate_polarization_covariance(stokes, predicted_covariance)
                    rows.append(
                        {
                            "s0": s0,
                            "dolp": dolp,
                            "aolp_deg": aolp_deg,
                            "analyzer_angle_error_deg": angle_error,
                            "q_rmse": float(np.sqrt(np.mean((metrics["q"] - stokes[1] / s0) ** 2))),
                            "u_rmse": float(np.sqrt(np.mean((metrics["u"] - stokes[2] / s0) ** 2))),
                            "dolp_rmse": float(np.sqrt(np.mean((metrics["dolp"] - dolp) ** 2))),
                            "aolp_mae_deg": float(np.mean(angle_error_degrees(metrics["aolp_rad"], true_aolp))),
                            "predicted_dolp_std": float(predicted["dolp_std"]),
                            "predicted_aolp_std_deg": float(np.rad2deg(predicted["aolp_std_rad"])),
                            "saturation_fraction": float(np.mean(simulation["saturated"])),
                            "low_clip_fraction": float(np.mean(simulation["clipped_low"])),
                        }
                    )
    result = {
        "experiment": "dofp-measurement-uncertainty-sweep-v1",
        "seed": args.seed,
        "samples_per_condition": args.samples,
        "conditions": len(rows),
        "rows": rows,
        "claim_boundary": (
            "Synthetic linear-DoFP noise propagation check. It validates equations and expected trends; "
            "it does not replace per-camera dark/flat/polarizer calibration."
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
