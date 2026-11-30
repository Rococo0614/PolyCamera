#!/usr/bin/env python3
"""Aggregate paired three-seed ZJU frozen-transfer validation results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference-mode", default="C6_raw4")
    parser.add_argument("--split-evidence", type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    rows = {}
    protocols = []
    for mode_dir in sorted(path for path in args.run_root.iterdir() if path.is_dir()):
        mode_rows = []
        for path in sorted(mode_dir.glob("seed_*/result.json")):
            result = json.loads(path.read_text(encoding="utf-8"))
            protocols.append(result["protocol"])
            mode_rows.append(
                {
                    "seed": int(result["source_seed"]),
                    "result_path": str(path),
                    "source_checkpoint": result["source_checkpoint"],
                    "encoder_initialization": result["encoder_initialization"],
                    "development_miou": float(result["selected_development"]["miou"]),
                    "miou": float(result["final_official_validation"]["miou"]),
                    "pixel_accuracy": float(result["final_official_validation"]["pixel_accuracy"]),
                    "per_class_iou": result["final_official_validation"]["per_class_iou"],
                    "step": int(result["selected_development"]["step"]),
                    "runtime_seconds": float(result["runtime_seconds"]),
                }
            )
        if mode_rows:
            rows[mode_dir.name] = sorted(mode_rows, key=lambda value: value["seed"])
    if not protocols:
        raise ValueError(f"No completed transfer results under {args.run_root}")
    if any(protocol != protocols[0] for protocol in protocols[1:]):
        raise ValueError("Transfer result protocols differ across modes or seeds")
    if args.split_evidence is not None:
        split_document = json.loads(args.split_evidence.read_text(encoding="utf-8"))
        expected_counts = split_document["counts"]
        observed_counts = {
            "official_train": protocols[0]["official_train_samples"],
            "fit": protocols[0]["fit_samples"],
            "development": protocols[0]["development_samples"],
            "official_validation": protocols[0]["official_validation_samples"],
        }
        if expected_counts != observed_counts:
            raise ValueError(
                f"Frozen split counts {expected_counts} do not match run protocol {observed_counts}"
            )
    if args.config is not None:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        checks = {
            "steps": (config["training"]["steps"], protocols[0]["steps"]),
            "batch_size": (config["training"]["batch_size"], protocols[0]["batch_size"]),
            "patch_size": (config["training"]["patch_size"], protocols[0]["patch_size"]),
            "validation_short_side": (
                config["evaluation"]["development_and_validation_short_side"],
                protocols[0]["validation_short_side"],
            ),
            "development_date": (
                config["split"]["development_holdout_date"],
                protocols[0]["development_holdout_date"],
            ),
        }
        mismatched = {key: values for key, values in checks.items() if values[0] != values[1]}
        if mismatched:
            raise ValueError(f"Frozen config does not match completed runs: {mismatched}")
    summaries = {
        mode: {
            "seeds": len(values),
            "miou_mean": float(np.mean([value["miou"] for value in values])),
            "miou_seed_std": float(np.std([value["miou"] for value in values])),
            "pixel_accuracy_mean": float(np.mean([value["pixel_accuracy"] for value in values])),
            "rows": values,
        }
        for mode, values in rows.items()
    }
    all_pairwise = {}
    for reference_name in sorted(rows):
        reference = {value["seed"]: value for value in rows[reference_name]}
        for control in sorted(rows):
            if control == reference_name:
                continue
            other = {value["seed"]: value for value in rows.get(control, [])}
            common = sorted(set(reference) & set(other))
            differences = [reference[seed]["miou"] - other[seed]["miou"] for seed in common]
            all_pairwise[f"{reference_name}_minus_{control}"] = {
                "seeds": common,
                "differences": differences,
                "mean": float(np.mean(differences)) if differences else None,
                "seed_std": float(np.std(differences)) if differences else None,
                "all_positive": bool(differences) and all(value > 0 for value in differences),
            }
    paired = {
        key: value
        for key, value in all_pairwise.items()
        if key.startswith(f"{args.reference_mode}_minus_")
    }
    required = (
        "ImageNet_no_adapter",
        "C0_s0",
        "C1_repeat",
        "C5_qu",
        "C6_raw4",
        "C7_dolp_cossin",
        "C6_raw4_random_adapter",
    )
    gate = {
        "complete_three_seed_core": all(len(rows.get(mode, [])) == 3 for mode in required),
        "raw4_beats_original_all_seeds": paired.get(
            "C6_raw4_minus_ImageNet_no_adapter", {}
        ).get("all_positive"),
        "raw4_beats_zero_adapter_all_seeds": paired.get("C6_raw4_minus_C0_s0", {}).get(
            "all_positive"
        ),
        "raw4_beats_repeat_all_seeds": paired.get("C6_raw4_minus_C1_repeat", {}).get("all_positive"),
        "raw4_beats_qu_all_seeds": paired.get("C6_raw4_minus_C5_qu", {}).get("all_positive"),
        "raw4_beats_periodic_all_seeds": paired.get("C6_raw4_minus_C7_dolp_cossin", {}).get("all_positive"),
        "raw4_beats_random_adapter_all_seeds": paired.get(
            "C6_raw4_minus_C6_raw4_random_adapter", {}
        ).get("all_positive"),
    }
    gate["frozen_transfer_input_advantage_pass"] = bool(
        gate["complete_three_seed_core"]
        and gate["raw4_beats_original_all_seeds"]
        and gate["raw4_beats_zero_adapter_all_seeds"]
        and gate["raw4_beats_repeat_all_seeds"]
        and gate["raw4_beats_random_adapter_all_seeds"]
    )
    gate["raw4_unique_representation_pass"] = bool(
        gate["complete_three_seed_core"]
        and gate["raw4_beats_qu_all_seeds"]
        and gate["raw4_beats_periodic_all_seeds"]
    )
    output = {
        "experiment": "zju-frozen-polargb-encoder-transfer-summary-v1",
        "reference_mode": args.reference_mode,
        "protocol": protocols[0],
        "config": str(args.config) if args.config is not None else None,
        "split_evidence": str(args.split_evidence) if args.split_evidence is not None else None,
        "aggregation_environment": {
            "torch_version": torch.__version__,
            "cuda_version": torch.version.cuda,
            "gpu": torch.cuda.get_device_name() if torch.cuda.is_available() else None,
        },
        "mode_summaries": summaries,
        "paired_differences": paired,
        "all_pairwise_differences": all_pairwise,
        "mean_miou_ranking": [
            {"mode": mode, "miou_mean": value["miou_mean"]}
            for mode, value in sorted(
                summaries.items(),
                key=lambda item: item[1]["miou_mean"],
                reverse=True,
            )
        ],
        "checkpoint_selection_diagnostic": {
            "runs_selected_at_final_budget_step": sum(
                row["step"] == protocols[0]["steps"]
                for values in rows.values()
                for row in values
            ),
            "completed_runs": sum(len(values) for values in rows.values()),
            "all_selected_at_final_budget_step": all(
                row["step"] == protocols[0]["steps"]
                for values in rows.values()
                for row in values
            ),
            "interpretation": (
                "Every head selected step 600 on the internal development holdout. The fixed-budget comparison "
                "is fair across encoders but is not evidence that any head converged. The official validation "
                "results must not be used to extend or retune this frozen pilot."
            ),
        },
        "gate": gate,
        "claim_boundary": (
            "Heads are selected on a 20200609 acquisition-date holdout from official training data, then evaluated once "
            "on official ZJU validation. There is no public blind test split; this is a transfer pilot, not a final "
            "generalization claim. Three source/head seed pairs quantify seed direction but are too few for asymptotic inference."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    print(json.dumps(gate, indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
