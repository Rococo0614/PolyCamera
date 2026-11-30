#!/usr/bin/env python3
"""Compare task-only, generic, and Stokes-rotation consistency on validation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def selected(path: Path) -> dict:
    result = json.loads(path.read_text(encoding="utf-8"))
    step = int(result["selected_checkpoint"]["step"])
    item = next(value for value in result["history"] if int(value["step"]) == step)
    return {
        "seed": int(result["seed"]),
        "step": step,
        "mixed_psnr": float(item["mixed"]["scene_macro_psnr"]),
        "mixed_ssim": float(item["mixed"]["scene_macro_ssim"]),
        "clean_psnr": float(item["clean"]["scene_macro_psnr"]),
        "checkpoint": str(result["selected_checkpoint"]["path"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--regularizer-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = {
        "none": [selected(path) for path in sorted((args.task_root / "C5_qu").glob("seed_*/result.json"))],
        "generic_noise": [
            selected(path) for path in sorted((args.regularizer_root / "generic_noise").glob("seed_*/result.json"))
        ],
        "stokes_rotation": [
            selected(path) for path in sorted((args.regularizer_root / "stokes_rotation").glob("seed_*/result.json"))
        ],
    }
    by = {name: {row["seed"]: row for row in values} for name, values in rows.items()}
    seeds = sorted(set.intersection(*(set(value) for value in by.values()))) if all(by.values()) else []
    comparisons = {}
    for control in ("none", "generic_noise"):
        differences = [by["stokes_rotation"][seed]["mixed_psnr"] - by[control][seed]["mixed_psnr"] for seed in seeds]
        comparisons[f"stokes_rotation_minus_{control}"] = {
            "differences_db": differences,
            "mean_db": float(np.mean(differences)) if differences else None,
            "all_positive": bool(differences) and all(value > 0 for value in differences),
        }
    gate = {
        "complete_three_seed": len(seeds) == 3,
        "beats_task_only_all_seeds": comparisons.get("stokes_rotation_minus_none", {}).get("all_positive"),
        "beats_generic_all_seeds": comparisons.get("stokes_rotation_minus_generic_noise", {}).get("all_positive"),
    }
    gate["physical_specific_increment_pass"] = bool(
        gate["complete_three_seed"] and gate["beats_task_only_all_seeds"] and gate["beats_generic_all_seeds"]
    )
    output = {
        "experiment": "polargb-mit-b0-regularizer-validation-summary-v1",
        "rows": rows,
        "comparisons": comparisons,
        "gate": gate,
        "test_evaluated": False,
        "claim_boundary": "Rotation consistency is one Stokes-specific constraint, not a complete reprojection/legal-domain study.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    print(json.dumps(gate, indent=2))


if __name__ == "__main__":
    main()
