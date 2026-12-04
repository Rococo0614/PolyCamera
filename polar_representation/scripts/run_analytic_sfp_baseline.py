#!/usr/bin/env python3
"""Evaluate fixed analytic SfP candidates on capability-only public subsets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from polrep.geometry import normal_angular_metrics
from polrep.sfp import (
    analytic_normal_candidates,
    oracle_candidate_error_degrees,
    polarization_from_angle_rgb,
    select_diffuse_convex_candidate,
)


def load_rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float64) / 255.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--subsets", nargs="+", default=("real1", "sync"))
    parser.add_argument("--refractive-index", type=float, default=1.5)
    args = parser.parse_args()
    rows = []
    for subset in args.subsets:
        root = args.data_root / subset
        names = sorted(path.stem for path in (root / "normal").glob("*.png"))
        for name in names:
            angles = np.stack(
                [load_rgb(root / folder / f"{name}.png") for folder in ("pol000", "pol045", "pol090", "pol135")],
                axis=-2,
            )
            pol = polarization_from_angle_rgb(angles)
            candidates = analytic_normal_candidates(
                pol["dolp"], pol["aolp_rad"], refractive_index=args.refractive_index
            )
            mask = np.asarray(Image.open(root / "mask" / f"{name}.png").convert("L")) > 0
            target = load_rgb(root / "normal" / f"{name}.png") * 2.0 - 1.0
            oracle_error, oracle_normal = oracle_candidate_error_degrees(candidates, target)
            fixed = select_diffuse_convex_candidate(candidates, mask)
            fixed_metrics = normal_angular_metrics(fixed, target, mask)
            oracle_metrics = normal_angular_metrics(oracle_normal, target, mask)
            row = {
                "sample_id": f"{subset}/{name}",
                "fixed_diffuse_convex": fixed_metrics,
                "oracle_six_candidate": oracle_metrics,
                "oracle_pixel_mean_direct": float(np.mean(oracle_error[mask])),
                "mean_s0": float(np.mean(pol["s0"][mask])),
                "mean_dolp": float(np.mean(pol["dolp"][mask])),
            }
            rows.append(row)
            print(row["sample_id"], f"fixed={fixed_metrics['mean']:.3f}", f"oracle={oracle_metrics['mean']:.3f}")
    subsets = sorted({row["sample_id"].split("/", 1)[0] for row in rows})
    result = {
        "experiment": "analytic-sfp-public-capability-v1",
        "refractive_index": args.refractive_index,
        "samples": len(rows),
        "fixed_mean_mae": float(np.mean([row["fixed_diffuse_convex"]["mean"] for row in rows])),
        "oracle_mean_mae": float(np.mean([row["oracle_six_candidate"]["mean"] for row in rows])),
        "subset_fixed_mean_mae": {
            subset: float(np.mean([row["fixed_diffuse_convex"]["mean"] for row in rows if row["sample_id"].startswith(subset + "/")]))
            for subset in subsets
        },
        "subset_oracle_mean_mae": {
            subset: float(np.mean([row["oracle_six_candidate"]["mean"] for row in rows if row["sample_id"].startswith(subset + "/")]))
            for subset in subsets
        },
        "rows": rows,
        "claim_boundary": (
            "Previously viewed public capability sets only. The fixed rule assumes diffuse reflection, n=1.5 and a mask-centroid convexity prior. "
            "The six-candidate Oracle reads GT per pixel and is only an ambiguity lower bound, never a deployable baseline."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
