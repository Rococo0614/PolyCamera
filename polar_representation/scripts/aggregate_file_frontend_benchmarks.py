#!/usr/bin/env python3
"""Aggregate repeated native-resolution four-file frontend benchmarks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    documents = [json.loads(path.read_text(encoding="utf-8")) for path in args.input]
    protocol_keys = ("mode", "dataset", "split", "samples", "resolution", "precision", "gpu")
    for key in protocol_keys:
        values = [document[key] for document in documents]
        if any(value != values[0] for value in values[1:]):
            raise ValueError(f"Mismatched benchmark field {key}: {values}")
    stage_names = tuple(documents[0]["stage_summaries"])
    if any(tuple(document["stage_summaries"]) != stage_names for document in documents[1:]):
        raise ValueError("Stage names differ across repetitions")

    stages = {}
    for name in stage_names:
        means = [document["stage_summaries"][name]["mean_ms"] for document in documents]
        medians = [document["stage_summaries"][name]["median_ms"] for document in documents]
        p95s = [document["stage_summaries"][name]["p95_ms"] for document in documents]
        maxima = [document["stage_summaries"][name]["max_ms"] for document in documents]
        stages[name] = {
            "repeat_mean_ms": means,
            "mean_ms": float(np.mean(means)),
            "between_repeat_std_ms": float(np.std(means)),
            "median_ms_mean_across_repeats": float(np.mean(medians)),
            "p95_ms_mean_across_repeats": float(np.mean(p95s)),
            "p95_ms_max_across_repeats": float(np.max(p95s)),
            "max_ms_across_repeats": float(np.max(maxima)),
        }

    total_mean = stages["total_ms"]["mean_ms"]
    total_p95_max = stages["total_ms"]["p95_ms_max_across_repeats"]
    output = {
        "experiment": "zju-native-four-file-frontend-benchmark-summary-v1",
        "inputs": [str(path) for path in args.input],
        "protocol": {
            **{key: documents[0][key] for key in protocol_keys},
            "repetitions": len(documents),
            "warmup_samples_per_repetition": documents[0]["warmup_samples"],
            "concurrent_gpu_processes_recorded": [
                document["concurrent_gpu_processes"] for document in documents
            ],
        },
        "stage_summaries": stages,
        "derived": {
            "throughput_fps_from_total_mean": float(1000.0 / total_mean),
            "decode_fraction_of_total_mean": float(stages["decode_ms"]["mean_ms"] / total_mean),
            "host_to_device_fraction_of_total_mean": float(
                stages["host_to_device_ms"]["mean_ms"] / total_mean
            ),
            "compute_fraction_of_total_mean": float(stages["compute_ms"]["mean_ms"] / total_mean),
        },
        "diagnostic_gate": {
            "file_frontend_30fps_p95_pass": total_p95_max <= 1000.0 / 30.0,
            "file_frontend_60fps_p95_pass": total_p95_max <= 1000.0 / 60.0,
            "camera_end_to_end_realtime_pass": None,
        },
        "claim_boundary": documents[0]["claim_boundary"]
        + " This summary uses the maximum p95 across three repetitions for the diagnostic thresholds.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(output["stage_summaries"], indent=2, sort_keys=True))
    print(json.dumps(output["derived"], indent=2, sort_keys=True))
    print(json.dumps(output["diagnostic_gate"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
