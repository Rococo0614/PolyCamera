#!/usr/bin/env python3
"""Aggregate compact SfPUEL three-seed real1/sync attribution results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


MODES = ("B0_s0", "B1_repeat", "B2_raw4")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    seeds = sorted(int(value) for value in config["paired_final_seeds"])
    rows: dict[str, dict[str, list[dict]]] = {}
    for subset in ("real1", "sync"):
        rows[subset] = {}
        for mode in MODES:
            values = []
            for seed in seeds:
                path = args.evidence_dir / f"sfpuel_test_v1_{subset}_{mode}_seed{seed}.json"
                document = json.loads(path.read_text(encoding="utf-8"))
                values.append(
                    {
                        "seed": seed,
                        "evidence": str(path),
                        "checkpoint_step": document["checkpoint_step"],
                        **document["summary"],
                    }
                )
            rows[subset][mode] = values
    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    summaries = {
        subset: {
            mode: {
                **{
                    f"{metric}_mean": float(np.mean([row[metric] for row in values]))
                    for metric in metrics
                },
                **{
                    f"{metric}_seed_std": float(np.std([row[metric] for row in values]))
                    for metric in metrics
                },
                "rows": values,
            }
            for mode, values in mode_rows.items()
        }
        for subset, mode_rows in rows.items()
    }

    def paired(subset: str, control: str, metric: str) -> dict:
        reference = {row["seed"]: row for row in rows[subset]["B2_raw4"]}
        baseline = {row["seed"]: row for row in rows[subset][control]}
        differences = [reference[seed][metric] - baseline[seed][metric] for seed in seeds]
        return {
            "differences": differences,
            "mean": float(np.mean(differences)),
            "seed_std": float(np.std(differences)),
            "all_lower": all(value < 0 for value in differences),
            "all_higher": all(value > 0 for value in differences),
        }

    comparisons = {
        subset: {
            f"B2_minus_{control}": {
                metric: paired(subset, control, metric)
                for metric in ("mean", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
            }
            for control in ("B0_s0", "B1_repeat")
        }
        for subset in ("real1", "sync")
    }
    gate = {
        "complete_three_seed_matrix": True,
        "b2_mae_lower_all_seeds_vs_b0_on_real1": comparisons["real1"][
            "B2_minus_B0_s0"
        ]["mean"]["all_lower"],
        "b2_mae_lower_all_seeds_vs_b1_on_real1": comparisons["real1"][
            "B2_minus_B1_repeat"
        ]["mean"]["all_lower"],
        "b2_mae_lower_all_seeds_vs_b0_on_sync": comparisons["sync"][
            "B2_minus_B0_s0"
        ]["mean"]["all_lower"],
        "b2_mae_lower_all_seeds_vs_b1_on_sync": comparisons["sync"][
            "B2_minus_B1_repeat"
        ]["mean"]["all_lower"],
        "b2_acc11_mean_no_regression_vs_b0_b1": all(
            comparisons[subset][f"B2_minus_{control}"]["acc_11_25"]["mean"] >= 0
            for subset in ("real1", "sync")
            for control in ("B0_s0", "B1_repeat")
        ),
    }
    gate["raw4_real_geometry_gate_pass"] = all(gate.values())
    output = {
        "experiment": "sfpuel-mit-b0-normal-attribution-summary-v1",
        "protocol": config["protocol"],
        "config": str(args.config),
        "summaries": summaries,
        "paired_differences": comparisons,
        "gate": gate,
        "claim_boundary": (
            "This is a matched compact-model input attribution line. It does not compare absolute capability "
            "against the 166M-parameter SfPUEL or PolarAPP architectures, and normal gains are not full 3D gains."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(gate, indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
