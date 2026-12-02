#!/usr/bin/env python3
"""Summarize SfPUEL synthetic calibration and the gate for real evaluation."""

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
    rows = {}
    for mode in MODES:
        values = []
        for seed in seeds:
            path = args.evidence_dir / f"sfpuel_calibration_v2_{mode}_seed{seed}.json"
            document = json.loads(path.read_text(encoding="utf-8"))
            history = document["history"]
            values.append(
                {
                    "seed": seed,
                    "evidence": str(path),
                    "selected_step": document["selected_checkpoint"]["step"],
                    "selected_group_macro_mae": document["selected_checkpoint"]["mean"],
                    "selected_group_macro_rmse": document["selected_checkpoint"]["rmse"],
                    "final_interval_mae_change": history[-1]["development"]["group_macro_mean"]
                    - history[-2]["development"]["group_macro_mean"],
                }
            )
        rows[mode] = values

    def differences(control: str) -> list[float]:
        b2 = {row["seed"]: row for row in rows["B2_raw4"]}
        base = {row["seed"]: row for row in rows[control]}
        return [
            b2[seed]["selected_group_macro_mae"]
            - base[seed]["selected_group_macro_mae"]
            for seed in seeds
        ]

    b0_diff = differences("B0_s0")
    b1_diff = differences("B1_repeat")
    calibration_seed = int(config["calibration_seed"])
    stable = all(
        abs(next(row for row in rows[mode] if row["seed"] == calibration_seed)["final_interval_mae_change"])
        < 0.2
        for mode in MODES
    )
    gate = {
        "calibration_seed_budget_stable_all_modes": stable,
        "complete_three_seed_development_matrix": all(len(rows[mode]) == 3 for mode in MODES),
        "b2_mae_lower_than_b0_all_development_seeds": all(value < 0 for value in b0_diff),
        "b2_mae_lower_than_b1_all_development_seeds": all(value < 0 for value in b1_diff),
        "b2_minus_b0_mean_degrees": float(np.mean(b0_diff)),
        "b2_minus_b1_mean_degrees": float(np.mean(b1_diff)),
    }
    gate["open_single_frozen_real_evaluation"] = bool(
        gate["calibration_seed_budget_stable_all_modes"]
        and gate["complete_three_seed_development_matrix"]
        and gate["b2_mae_lower_than_b0_all_development_seeds"]
        and gate["b2_mae_lower_than_b1_all_development_seeds"]
    )
    output = {
        "experiment": "sfpuel-mit-b0-normal-calibration-summary-v2",
        "protocol": config["protocol"],
        "config": str(args.config),
        "rows": rows,
        "gate": gate,
        "claim_boundary": (
            "Budget stability is decided by the pre-registered calibration seed. Additional paired seeds quantify "
            "direction under the frozen budget. Only this synthetic development gate can open one frozen real1/sync "
            "evaluation; real results cannot change the protocol."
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
