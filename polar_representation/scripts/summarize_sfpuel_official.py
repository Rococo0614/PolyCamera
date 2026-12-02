#!/usr/bin/env python3
"""Aggregate released SfPUEL checkpoint runs and paper-reference differences."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    real_pairs = [
        (path, json.loads(path.read_text(encoding="utf-8")))
        for path in args.evidence_dir.glob("sfpuel_official_real1*_v1.json")
    ]
    real_pairs.sort(key=lambda pair: int(pair[1]["protocol"]["seed"]))
    real_paths = [pair[0] for pair in real_pairs]
    real = [pair[1] for pair in real_pairs]
    if len(real) != 3 or sorted(row["protocol"]["seed"] for row in real) != [0, 1, 2]:
        raise RuntimeError("Expected SfPUEL real1 seeds 0, 1, and 2")
    sync_path = args.evidence_dir / "sfpuel_official_sync_v1.json"
    sync = json.loads(sync_path.read_text(encoding="utf-8"))
    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    real_summary = {
        "seeds": [row["protocol"]["seed"] for row in real],
        **{
            f"{metric}_mean": float(
                np.mean([row["summary"][metric] for row in real])
            )
            for metric in metrics
        },
        **{
            f"{metric}_seed_std": float(
                np.std([row["summary"][metric] for row in real])
            )
            for metric in metrics
        },
        "rows": [
            {
                "seed": row["protocol"]["seed"],
                "evidence": str(path),
                **row["summary"],
            }
            for path, row in zip(real_paths, real)
        ],
    }
    paper = {
        "mean": 11.16,
        "median": 9.464,
        "rmse": 13.94,
        "acc_11_25": 0.612,
        "acc_22_50": 0.922,
        "acc_30_00": 0.969,
    }
    output = {
        "experiment": "sfpuel-official-checkpoint-summary-v1",
        "upstream": real[0]["upstream"],
        "real1_three_seed": real_summary,
        "paper_real_world_reference": paper,
        "local_minus_paper": {
            metric: real_summary[f"{metric}_mean"] - paper[metric]
            for metric in metrics
        },
        "sync_seed0": {
            "evidence": str(sync_path),
            **sync["summary"],
        },
        "timing_reference": {
            "real1_seed0": real[0]["timing"],
            "sync_seed0": sync["timing"],
        },
        "claim_boundary": (
            "The released implementation randomly permutes valid pixels before chunked decoding, so three real1 "
            "seeds quantify its small inference variation. Results are evaluated after the official uint16 normal "
            "save path. This remains a checkpoint capability line rather than a matched modality ablation."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(real_summary, indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
