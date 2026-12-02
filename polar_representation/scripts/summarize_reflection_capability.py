#!/usr/bin/env python3
"""Aggregate reflection-removal capability and inference-sensitivity evidence."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from polrep.statistics import summarize_with_interval


METRICS = ("psnr", "ssim", "lpips", "ciede2000")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def dirs_summary(document: dict) -> dict[str, float]:
    return {metric: float(document["summaries"]["dirs"][metric]["sample_micro"]) for metric in METRICS}


def polarfree_summary(document: dict) -> dict[str, float | list[float]]:
    seed_values = {
        metric: [
            float(document["seed_summaries"][str(seed)]["polarfree"][metric]["sample_micro"])
            for seed in document["protocol"]["seeds"]
        ]
        for metric in METRICS
    }
    return {
        metric: float(np.mean(values))
        for metric, values in seed_values.items()
    } | {f"{metric}_seed_values": values for metric, values in seed_values.items()}


def paired_dirs_minus_polarfree(dirs: dict, polarfree: dict, iterations: int) -> dict:
    pf_buckets: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in polarfree["rows"]:
        pf_buckets[(row["scene"], row["capture_id"])].append(row)
    rows = []
    for row in dirs["rows"]:
        key = (row["scene"], row["capture_id"])
        values = pf_buckets[key]
        item = {"scene": row["scene"], "capture_id": row["capture_id"]}
        for metric in METRICS:
            item[metric] = float(row[f"dirs_{metric}"]) - float(
                np.mean([value[f"polarfree_{metric}"] for value in values])
            )
        rows.append(item)
    result = {}
    for metric in METRICS:
        values = np.asarray([row[metric] for row in rows])
        result[metric] = {
            **summarize_with_interval([row["scene"] for row in rows], values, iterations=iterations),
            "positive_share": float(np.mean(values > 0)),
            "negative_share": float(np.mean(values < 0)),
        }
    per_scene = {}
    for scene in sorted({row["scene"] for row in rows}):
        selected = [row for row in rows if row["scene"] == scene]
        per_scene[scene] = {metric: float(np.mean([row[metric] for row in selected])) for metric in METRICS}
    return {"summary": result, "per_scene": per_scene, "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dirs-full", type=Path, required=True)
    parser.add_argument("--polarfree-full", type=Path, required=True)
    parser.add_argument("--dirs-sensitivity", type=Path, action="append", default=[])
    parser.add_argument("--polarfree-sensitivity", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-iterations", type=int, default=20000)
    args = parser.parse_args()

    dirs = read(args.dirs_full)
    polarfree = read(args.polarfree_full)
    capability = {
        "stored_rgb": {
            metric: float(dirs["summaries"]["stored_rgb"][metric]["sample_micro"])
            for metric in METRICS
        },
        "mean4": {
            metric: float(dirs["summaries"]["mean4"][metric]["sample_micro"])
            for metric in METRICS
        },
        "polarfree": polarfree_summary(polarfree),
        "dirs": dirs_summary(dirs),
    }
    dirs_sensitivity = {}
    for path in args.dirs_sensitivity:
        document = read(path)
        mode = document["protocol"]["input_mode"]
        dirs_sensitivity[mode] = dirs_summary(document)
    polarfree_sensitivity = {}
    for path in args.polarfree_sensitivity:
        document = read(path)
        mode = document["protocol"]["input_mode"]
        seed = str(document["protocol"]["seeds"][0])
        polarfree_sensitivity[mode] = {
            metric: float(document["seed_summaries"][seed]["polarfree"][metric]["sample_micro"])
            for metric in METRICS
        }

    output = {
        "experiment": "polargb-reflection-capability-summary-v1",
        "protocol": {
            "resolution_hw": dirs["protocol"]["resolution_hw"],
            "samples": dirs["protocol"]["samples"],
            "scenes": dirs["protocol"]["scenes"],
            "dirs_precision": dirs["protocol"]["precision"],
            "metric_domain": dirs["protocol"]["metric_domain"],
            "polarfree_seeds": polarfree["protocol"]["seeds"],
        },
        "capability": capability,
        "paired_dirs_minus_polarfree": paired_dirs_minus_polarfree(
            dirs, polarfree, args.bootstrap_iterations
        ),
        "inference_sensitivity": {
            "dirs": dirs_sensitivity,
            "polarfree": polarfree_sensitivity,
            "claim_boundary": "Input substitutions use polarization-trained checkpoints and are not matched retraining ablations.",
        },
        "timing": {
            "dirs": dirs["timing"],
            "polarfree": polarfree["timing"],
        },
        "inputs": {
            "dirs_full": str(args.dirs_full),
            "polarfree_full": str(args.polarfree_full),
            "dirs_sensitivity": [str(path) for path in args.dirs_sensitivity],
            "polarfree_sensitivity": [str(path) for path in args.polarfree_sensitivity],
        },
        "claim_boundary": (
            "Capability checkpoints, inference sensitivity, and matched RGB-versus-polarization training are separate. "
            "The release test has been inspected historically and cannot be used to select future ablation settings."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"capability": capability, "paired": output["paired_dirs_minus_polarfree"]["summary"]}, indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
