#!/usr/bin/env python3
"""Aggregate paired-seed shared-encoder development evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean, pstdev
from typing import Any


PRIMARY_METRICS = {
    "glass_iou": ("glass", "macro_iou_percent", False),
    "glass_ber": ("glass", "macro_ber_percent", True),
    "normal_mae": ("normal", "group_macro_mean", True),
    "normal_acc11": ("normal", "group_macro_acc_11_25", False),
}
REFLECTION_METRICS = {
    "reflection_psnr": ("reflection", "scene_macro_psnr", False),
    "reflection_ssim": ("reflection", "scene_macro_ssim", False),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def summary(values: list[float]) -> dict[str, float | list[float]]:
    return {
        "mean": mean(values),
        "seed_population_std": pstdev(values),
        "values": values,
    }


def paired_difference(
    candidate: list[dict[str, Any]],
    control: list[dict[str, Any]],
    metric: str,
    *,
    lower_is_better: bool,
) -> dict[str, Any]:
    differences = [
        candidate_row[metric] - control_row[metric]
        for candidate_row, control_row in zip(candidate, control)
    ]
    improvements = [
        value < 0 if lower_is_better else value > 0 for value in differences
    ]
    return {
        **summary(differences),
        "improved_seeds": sum(improvements),
        "all_seeds_improved": all(improvements),
    }


def row_from_document(document: dict[str, Any], path: Path) -> dict[str, Any]:
    metrics = dict(PRIMARY_METRICS)
    if "reflection" in document["full_development"]:
        metrics.update(REFLECTION_METRICS)
    row: dict[str, Any] = {
        "seed": int(document["seed"]),
        "selected_step": int(document["selected_checkpoint"]["step"]),
        "evidence": str(path),
        "evidence_sha256": sha256(path),
    }
    for name, (task, source, _) in metrics.items():
        row[name] = float(document["full_development"][task][source])
    parameters = document["parameters"]
    row["resident_parameters"] = int(parameters["resident_total"])
    row["shared_encoder_parameters"] = int(parameters.get("shared_encoder", 0))
    system = document["system"]
    row["training_peak_gpu_memory_bytes"] = int(
        system["training_peak_gpu_memory_bytes"]
    )
    for task in ("glass", "normal", "reflection"):
        key = f"{task}_batch1"
        if key not in system:
            continue
        row[f"{task}_p50_ms"] = float(system[key]["p50_ms"])
        row[f"{task}_p95_ms"] = float(system[key]["p95_ms"])
        row[f"{task}_peak_gpu_memory_bytes"] = int(
            system[key]["peak_gpu_memory_bytes"]
        )
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--evidence-template",
        required=True,
        help="Python format string containing {variant} and {seed}",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    variants = list(config["variants"])
    seeds = [int(value) for value in config["paired_seeds"]]
    rows: dict[str, list[dict[str, Any]]] = {}
    documents: dict[str, list[dict[str, Any]]] = {}
    for variant in variants:
        rows[variant] = []
        documents[variant] = []
        for seed in seeds:
            path = Path(args.evidence_template.format(variant=variant, seed=seed))
            document = json.loads(path.read_text())
            if document["protocol"] != config["protocol"]:
                raise ValueError(f"Protocol mismatch in {path}")
            if document["variant"] != variant or int(document["seed"]) != seed:
                raise ValueError(f"Variant or seed mismatch in {path}")
            if any(bool(value) for value in document["test_access"].values()):
                raise ValueError(f"Test access recorded in {path}")
            rows[variant].append(row_from_document(document, path))
            documents[variant].append(document)

    metric_directions = {
        name: lower for name, (_, _, lower) in PRIMARY_METRICS.items()
    }
    if "reflection_psnr" in rows[variants[0]][0]:
        metric_directions.update(
            {name: lower for name, (_, _, lower) in REFLECTION_METRICS.items()}
        )
    system_metrics = [
        key
        for key in rows[variants[0]][0]
        if key.endswith("_ms")
        or key.endswith("_bytes")
        or key.endswith("_parameters")
    ]
    aggregate_metrics = list(metric_directions) + system_metrics
    aggregates = {
        variant: {
            "rows": variant_rows,
            "metrics": {
                metric: summary([float(row[metric]) for row in variant_rows])
                for metric in aggregate_metrics
                if metric in variant_rows[0]
            },
        }
        for variant, variant_rows in rows.items()
    }

    candidate_name = "M3_shared_conditioned"
    candidate = rows[candidate_name]
    comparisons = {
        control: {
            metric: paired_difference(
                candidate,
                rows[control],
                metric,
                lower_is_better=lower,
            )
            for metric, lower in metric_directions.items()
        }
        for control in variants
        if control != candidate_name
    }
    versus_m0 = comparisons["M0_separate"]
    versus_m1 = comparisons["M1_shared_early"]
    versus_m2 = comparisons["M2_shared_dual"]
    m0_parameters = aggregates["M0_separate"]["metrics"][
        "resident_parameters"
    ]["mean"]
    m3_parameters = aggregates[candidate_name]["metrics"][
        "resident_parameters"
    ]["mean"]
    parameter_reduction = 1.0 - m3_parameters / m0_parameters
    formal_pass = (
        versus_m0["glass_iou"]["all_seeds_improved"]
        and versus_m0["normal_mae"]["all_seeds_improved"]
    )
    architecture_support = (
        versus_m1["glass_iou"]["all_seeds_improved"]
        and versus_m1["normal_mae"]["all_seeds_improved"]
        and versus_m0["glass_iou"]["mean"] >= -1.0
        and versus_m0["normal_mae"]["mean"] <= 1.0
        and parameter_reduction >= 0.3
    )
    gates = {
        "m3_matches_or_beats_m0_each_seed_on_both_primary_tasks": formal_pass,
        "m3_beats_m1_each_seed_on_both_primary_tasks": (
            versus_m1["glass_iou"]["all_seeds_improved"]
            and versus_m1["normal_mae"]["all_seeds_improved"]
        ),
        "m3_task_condition_improves_glass_vs_m2_all_seeds": versus_m2[
            "glass_iou"
        ]["all_seeds_improved"],
        "m3_task_condition_improves_normal_vs_m2_all_seeds": versus_m2[
            "normal_mae"
        ]["all_seeds_improved"],
        "m3_no_mean_regression_over_1pp_glass_vs_m0": versus_m0[
            "glass_iou"
        ]["mean"]
        >= -1.0,
        "m3_no_mean_regression_over_1deg_normal_vs_m0": versus_m0[
            "normal_mae"
        ]["mean"]
        <= 1.0,
        "resident_parameter_reduction_vs_m0": parameter_reduction,
        "architecture_support_pass": architecture_support,
        "formal_shared_gate_pass": formal_pass,
    }
    if "reflection_psnr" in metric_directions:
        gates[
            "m3_task_condition_improves_reflection_psnr_vs_m2_all_seeds"
        ] = versus_m2["reflection_psnr"]["all_seeds_improved"]
        gates[
            "m3_task_condition_improves_reflection_ssim_vs_m2_all_seeds"
        ] = versus_m2["reflection_ssim"]["all_seeds_improved"]

    output = {
        "experiment": f"{config['protocol']}-summary",
        "protocol": config["protocol"],
        "config": str(args.config),
        "config_sha256": sha256(args.config),
        "implementation": {
            str(path): {"sha256": sha256(path)}
            for path in (
                Path("src/polrep/multitask_encoder.py"),
                Path("scripts/run_multitask_shared_encoder.py"),
                Path("scripts/summarize_multitask_shared_encoder.py"),
            )
        },
        "seeds": seeds,
        "aggregates": aggregates,
        "m3_paired_differences": comparisons,
        "gates": gates,
        "test_access": {
            key: False
            for document in documents[candidate_name]
            for key in document["test_access"]
        },
        "interpretation": (
            "The formal shared gate passes only if M3 matches or improves the separate M0 "
            "models in every paired seed on both primary tasks. Auxiliary reflection metrics "
            "are reported but cannot rescue a primary-task failure."
        ),
        "claim_boundary": config["claim_boundary"],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    print(json.dumps(gates, indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
