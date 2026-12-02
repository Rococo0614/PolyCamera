#!/usr/bin/env python3
"""Aggregate the frozen three-seed RGBP-Glass official-test matrix."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    rows: dict[str, list[dict]] = {}
    protocols = set()
    for path in sorted(args.evidence_dir.glob("rgbpglass_test_v1_*_seed*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        protocols.add(document["protocol"])
        rows.setdefault(document["mode"], []).append(
            {
                "seed": int(document["seed"]),
                "evidence": str(path),
                "checkpoint_sha256": document["checkpoint_sha256"],
                "checkpoint_step": int(document["checkpoint_step"]),
                **document["summary"],
            }
        )
    for values in rows.values():
        values.sort(key=lambda row: row["seed"])
    expected_modes = set(config["modes"])
    expected_seeds = sorted(int(value) for value in config["paired_final_seeds"])
    complete = set(rows) == expected_modes and all(
        [row["seed"] for row in rows[mode]] == expected_seeds
        for mode in expected_modes
    )
    if protocols != {config["protocol"]}:
        raise RuntimeError(f"Unexpected result protocols: {protocols}")

    metrics = (
        "macro_iou_percent",
        "macro_ber_percent",
        "macro_mae",
        "macro_boundary_f",
        "macro_weighted_f",
        "micro_iou_percent",
    )
    summaries = {
        mode: {
            "seeds": len(values),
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
        for mode, values in sorted(rows.items())
    }

    def paired(reference: str, control: str, metric: str) -> dict:
        ref = {row["seed"]: row for row in rows[reference]}
        base = {row["seed"]: row for row in rows[control]}
        seeds = sorted(set(ref) & set(base))
        differences = [ref[seed][metric] - base[seed][metric] for seed in seeds]
        return {
            "seeds": seeds,
            "differences": differences,
            "mean": float(np.mean(differences)),
            "seed_std": float(np.std(differences)),
            "all_positive": all(value > 0 for value in differences),
        }

    comparisons = {
        f"B2d_minus_{control}": {
            metric: paired("B2d_periodic", control, metric)
            for metric in (
                "macro_iou_percent",
                "macro_ber_percent",
                "macro_boundary_f",
                "macro_weighted_f",
            )
        }
        for control in ("B0_rgb", "B1_repeat")
    }
    gate = {
        "complete_three_seed_matrix": complete,
        "iou_all_seeds_positive_vs_b0": comparisons["B2d_minus_B0_rgb"][
            "macro_iou_percent"
        ]["all_positive"],
        "iou_all_seeds_positive_vs_b1": comparisons["B2d_minus_B1_repeat"][
            "macro_iou_percent"
        ]["all_positive"],
        "iou_mean_gain_at_least_0p5_vs_b0": comparisons["B2d_minus_B0_rgb"][
            "macro_iou_percent"
        ]["mean"]
        >= 0.5,
        "iou_mean_gain_at_least_0p5_vs_b1": comparisons["B2d_minus_B1_repeat"][
            "macro_iou_percent"
        ]["mean"]
        >= 0.5,
        "mean_ber_no_regression_vs_b0": comparisons["B2d_minus_B0_rgb"][
            "macro_ber_percent"
        ]["mean"]
        <= 0,
        "mean_ber_no_regression_vs_b1": comparisons["B2d_minus_B1_repeat"][
            "macro_ber_percent"
        ]["mean"]
        <= 0,
        "mean_boundary_f_no_regression_vs_b0": comparisons[
            "B2d_minus_B0_rgb"
        ]["macro_boundary_f"]["mean"]
        >= 0,
        "mean_boundary_f_no_regression_vs_b1": comparisons[
            "B2d_minus_B1_repeat"
        ]["macro_boundary_f"]["mean"]
        >= 0,
    }
    gate["derived_polarization_gate_pass"] = all(gate.values())
    output = {
        "experiment": "rgbp-glass-mit-b0-attribution-summary-v1",
        "protocol": config["protocol"],
        "config": str(args.config),
        "mode_summaries": summaries,
        "paired_differences": comparisons,
        "gate": gate,
        "claim_boundary": (
            "B2d contains only released derived AoLP/DoLP and is not measured raw4. All test evaluations were "
            "executed after calibration was frozen. A failed gate stops B3/B4/B5 and any claim that this compact "
            "same-budget line establishes a robust polarization gain."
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
