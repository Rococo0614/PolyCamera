#!/usr/bin/env python3
"""Aggregate the frozen SfPUEL B0-B4 synthetic-development representation matrix."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


SEEDS = (20261206, 20261207, 20261208)


def selected(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "step": int(data["selected_checkpoint"]["step"]),
        "mae": float(data["selected_checkpoint"]["mean"]),
        "rmse": float(data["selected_checkpoint"]["rmse"]),
        "result": str(path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-root", type=Path, required=True)
    parser.add_argument("--new-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    roots = {
        "B0_s0": args.existing_root,
        "B1_repeat": args.existing_root,
        "B2_raw4": args.existing_root,
        "B3_qu": args.new_root,
        "B4_qu_valid": args.new_root,
    }
    by_mode = {}
    for mode, root in roots.items():
        rows = {
            str(seed): selected(root / mode / f"seed_{seed}" / "result.json")
            for seed in SEEDS
        }
        by_mode[mode] = {
            "mean_mae": float(np.mean([row["mae"] for row in rows.values()])),
            "std_mae": float(np.std([row["mae"] for row in rows.values()], ddof=1)),
            "mean_rmse": float(np.mean([row["rmse"] for row in rows.values()])),
            "rows": rows,
        }
    comparisons = {}
    for candidate in ("B2_raw4", "B3_qu", "B4_qu_valid"):
        controls = ["B0_s0", "B1_repeat", "B2_raw4"]
        if candidate == "B4_qu_valid":
            controls.append("B3_qu")
        for control in controls:
            if candidate == control:
                continue
            differences = [
                by_mode[candidate]["rows"][str(seed)]["mae"]
                - by_mode[control]["rows"][str(seed)]["mae"]
                for seed in SEEDS
            ]
            comparisons[f"{candidate}_minus_{control}"] = {
                "mae_differences": differences,
                "mean": float(np.mean(differences)),
                "all_improved": all(value < 0 for value in differences),
            }
    result = {
        "experiment": "sfpuel-geometry-representation-development-summary-v1",
        "seeds": list(SEEDS),
        "modes": by_mode,
        "comparisons": comparisons,
        "gate": {
            "qu_beats_s0_repeat_raw4_all_seeds": all(
                comparisons[f"B3_qu_minus_{control}"]["all_improved"]
                for control in ("B0_s0", "B1_repeat", "B2_raw4")
            ),
            "analytical_valid_beats_qu_all_seeds": comparisons[
                "B4_qu_valid_minus_B3_qu"
            ]["all_improved"],
        },
        "claim_boundary": (
            "Frozen synthetic fit/development only. Public real1/sync remain closed for representation, "
            "budget, checkpoint and validity-threshold selection. Q/U improvement here does not establish "
            "real-camera superiority; the analytical valid mask is a first fixed rule, not learned uncertainty."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({mode: value["mean_mae"] for mode, value in by_mode.items()}, indent=2))
    print(json.dumps(result["gate"], indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
