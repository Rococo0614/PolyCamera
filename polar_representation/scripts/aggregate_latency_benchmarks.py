#!/usr/bin/env python3
"""Aggregate repeated native-resolution CUDA latency benchmark documents."""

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
    protocol_keys = ("mode", "backbone", "resolution", "precision", "batch_size", "iterations")
    for key in protocol_keys:
        values = [document[key] for document in documents]
        if any(value != values[0] for value in values[1:]):
            raise ValueError(f"Mismatched benchmark field {key}: {values}")
    timing_names = tuple(documents[0]["timing"])
    if any(tuple(document["timing"]) != timing_names for document in documents[1:]):
        raise ValueError("Timing row names differ across repetitions")

    timing = {}
    for name in timing_names:
        means = [document["timing"][name]["mean_ms"] for document in documents]
        medians = [document["timing"][name]["median_ms"] for document in documents]
        p95s = [document["timing"][name]["p95_ms"] for document in documents]
        timing[name] = {
            "repeat_mean_ms": means,
            "mean_ms": float(np.mean(means)),
            "between_repeat_std_ms": float(np.std(means)),
            "median_ms_mean_across_repeats": float(np.mean(medians)),
            "p95_ms_mean_across_repeats": float(np.mean(p95s)),
            "p95_ms_max_across_repeats": float(np.max(p95s)),
            "fps_from_repeat_mean": float(1000.0 / np.mean(means)),
            "peak_process_gpu_memory_bytes_max": int(
                max(document["timing"][name]["peak_gpu_memory_bytes"] for document in documents)
            ),
        }

    backbone_ms = timing["backbone_only"]["mean_ms"]
    fused_ms = timing["fused_encoder_from_angles"]["mean_ms"]
    input_head_ms = timing["input_head_from_angles"]["mean_ms"]
    full_p95_max = timing["full_restoration_from_angles"]["p95_ms_max_across_repeats"]
    output = {
        "experiment": "polar-feature-head-native-resolution-benchmark-summary-v1",
        "inputs": [str(path) for path in args.input],
        "protocol": {
            **{key: documents[0][key] for key in protocol_keys},
            "repetitions": len(documents),
            "warmup_per_repetition": documents[0]["warmup"],
            "gpu": documents[0]["gpu"],
            "concurrent_gpu_processes_recorded": [
                document["concurrent_gpu_processes"] for document in documents
            ],
        },
        "parameters": documents[0]["parameters"],
        "timing": timing,
        "derived": {
            "input_head_mean_ms": input_head_ms,
            "input_head_fraction_of_backbone": float(input_head_ms / backbone_ms),
            "fused_encoder_increment_over_backbone_ms": float(fused_ms - backbone_ms),
            "fused_encoder_increment_fraction": float((fused_ms - backbone_ms) / backbone_ms),
            "full_compute_p95_max_ms": full_p95_max,
            "full_compute_fps_from_mean": timing["full_restoration_from_angles"]["fps_from_repeat_mean"],
        },
        "gate": {
            "compute_only_30fps_budget_pass": full_p95_max <= 1000.0 / 30.0,
            "compute_only_60fps_budget_pass": full_p95_max <= 1000.0 / 60.0,
            "end_to_end_camera_realtime_pass": None,
        },
        "claim_boundary": (
            "Three repeated CUDA-event measurements use synthetic resident 1224x1024 four-angle tensors. The "
            "*_from_angles rows include averaging and representation construction but exclude camera acquisition, "
            "decode, host-to-device transfer, and application I/O. A separate GPU-resident service was present and "
            "is recorded in every source document. Passing a 30 FPS compute-only budget is not an end-to-end realtime claim."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(output["derived"], indent=2, sort_keys=True))
    print(json.dumps(output["gate"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
