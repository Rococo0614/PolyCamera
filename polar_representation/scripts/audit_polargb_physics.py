#!/usr/bin/env python3
"""Audit PolaRGB radiometry and four-analyzer consistency without training."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np
from PIL import Image

from polrep.physics import solve_stokes, srgb_decode
from polrep.polargb import capture_groups, load_metadata


def load(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float64) / 255.0


def pair_residual(channels: list[np.ndarray]) -> float:
    first = channels[0] + channels[2]
    second = channels[1] + channels[3]
    return float(np.mean(np.abs(first - second)) / max(float(np.mean((first + second) / 2)), 1e-8))


def quantiles(values: list[float]) -> dict[str, float]:
    array = np.asarray(values, dtype=np.float64)
    return {
        "mean": float(array.mean()),
        "median": float(np.median(array)),
        "p05": float(np.percentile(array, 5)),
        "p95": float(np.percentile(array, 95)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--subset", action="append", default=None)
    parser.add_argument(
        "--scene-split",
        type=Path,
        help="Optional frozen scene-split JSON. Requires --split-name.",
    )
    parser.add_argument(
        "--split-name",
        choices=("fit", "validation", "test"),
        help="Scene split to select from --scene-split.",
    )
    parser.add_argument("--side", choices=("input", "gt"), default="input")
    parser.add_argument(
        "--include-per-group",
        action="store_true",
        help="Store capture-level metrics for downstream risk analysis.",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if bool(args.scene_split) != bool(args.split_name):
        parser.error("--scene-split and --split-name must be provided together")
    subsets = args.subset or (["test"] if args.split_name in (None, "test") else ["train/easy", "train/hard"])
    selected_scenes = None
    if args.scene_split:
        split = json.loads(args.scene_split.read_text(encoding="utf-8"))
        selected_scenes = {str(item) for item in split[args.split_name]}
    groups = [
        group
        for group in capture_groups(load_metadata(args.metadata))
        if group.subset in subsets
        and group.side == args.side
        and (selected_scenes is None or group.scene in selected_scenes)
    ]
    if not groups:
        raise SystemExit("No matching groups")
    metrics: dict[str, list[float]] = defaultdict(list)
    per_scene: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    per_group: list[dict[str, object]] = []
    for index, group in enumerate(groups, start=1):
        paths = {kind: args.root / record.path for kind, record in group.files.items()}
        if not all(path.exists() for path in paths.values()):
            missing = [str(path) for path in paths.values() if not path.exists()]
            raise FileNotFoundError(f"{group.key}: missing {missing[:2]}")
        channels = [load(paths[kind]) for kind in ("000", "045", "090", "135")]
        rgb = load(paths["rgb"])
        stack = np.stack(channels)
        measurements = np.moveaxis(stack, 0, -1)
        stokes = solve_stokes(measurements)
        s0, s1, s2 = np.moveaxis(stokes, -1, 0)
        dolp = np.hypot(s1, s2) / np.maximum(s0, 1e-8)
        valid = s0 > 0.1
        saturated_any = np.any(stack >= 1.0, axis=0)
        dark_any = np.any(stack <= 1.0 / 255.0, axis=0)
        finite_dolp = dolp[np.isfinite(dolp) & valid]
        values = {
            "pair_residual_stored": pair_residual(channels),
            "pair_residual_srgb_decoded": pair_residual([srgb_decode(item) for item in channels]),
            "rgb_mean4_mae": float(np.mean(np.abs(rgb - stack.mean(axis=0)))),
            "dolp_median_valid": float(np.median(dolp[valid])),
            "dolp_p90_valid": float(np.percentile(finite_dolp, 90)),
            "polarized_valid_share": float(np.mean(valid & (dolp >= 0.05) & (dolp <= 1.0))),
            "dolp_gt1_share": float(np.mean(dolp[valid] > 1.0)),
            "saturated_share": float(np.mean(stack >= 1.0)),
            "saturated_any_angle_share": float(np.mean(saturated_any)),
            "dark_share": float(np.mean(stack <= 1.0 / 255.0)),
            "dark_any_angle_share": float(np.mean(dark_any)),
            "low_s0_share": float(np.mean(~valid)),
            "reprojection_rmse": float(
                np.sqrt(np.mean((measurements - stokes @ np.array(
                    [[0.5, 0.5, 0.0], [0.5, 0.0, 0.5], [0.5, -0.5, 0.0], [0.5, 0.0, -0.5]]
                ).T) ** 2))
            ),
        }
        for name, value in values.items():
            metrics[name].append(value)
            per_scene[group.scene][name].append(value)
        if args.include_per_group:
            per_group.append(
                {
                    "key": group.key,
                    "subset": group.subset,
                    "scene": group.scene,
                    "capture_id": group.capture_id,
                    **values,
                }
            )
        if index % 100 == 0:
            print(f"audited {index}/{len(groups)}", flush=True)

    result = {
        "experiment": "polargb-processed-physics-audit",
        "subsets": subsets,
        "split_name": args.split_name,
        "side": args.side,
        "groups": len(groups),
        "scenes": len(per_scene),
        "metrics_sample": {name: quantiles(values) for name, values in metrics.items()},
        "metrics_scene_macro": {
            name: quantiles([float(np.mean(scene[name])) for scene in per_scene.values()])
            for name in metrics
        },
        "per_scene_mean": {
            scene: {name: float(np.mean(values)) for name, values in scene_metrics.items()}
            for scene, scene_metrics in sorted(per_scene.items())
        },
        "per_group": per_group if args.include_per_group else None,
        "domain_decision": {
            "primary": "stored" if np.mean(metrics["pair_residual_stored"]) < np.mean(metrics["pair_residual_srgb_decoded"]) else "srgb_decoded",
            "criterion": "lower orthogonal-pair relative residual; diagnostic evidence, not a RAW response calibration",
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
