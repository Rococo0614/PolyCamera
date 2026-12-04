#!/usr/bin/env python3
"""Combine official SfPUEL and Poppy capability-only outputs."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_poppy(path: Path, subset: str) -> list[dict[str, float | str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = []
        for row in csv.DictReader(handle):
            rows.append(
                {
                    "sample_id": f"{subset}/{row['object']}",
                    "elapsed_seconds": float(row["time_sec"]),
                    "mean": float(row["mean_loss"]),
                    "median": float(row["median"]),
                    "rmse": float(row["rmse"]),
                    "acc_11_25": float(row["acc_11"]),
                    "acc_22_50": float(row["acc_22"]),
                    "acc_30_00": float(row["acc_30"]),
                }
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poppy-root", type=Path, required=True)
    parser.add_argument("--sfpuel-root", type=Path, required=True)
    parser.add_argument("--poppy-repo", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    poppy_rows = []
    sfpuel = {}
    for subset in ("real1", "sync"):
        poppy_rows.extend(read_poppy(args.poppy_root / subset / "log.csv", subset))
        source = args.sfpuel_root / subset / "result.json"
        sfpuel[subset] = json.loads(source.read_text(encoding="utf-8"))
    poppy_subset = {
        subset: {
            "samples": sum(row["sample_id"].startswith(subset + "/") for row in poppy_rows),
            "mean_mae": float(np.mean([row["mean"] for row in poppy_rows if row["sample_id"].startswith(subset + "/")])),
            "mean_elapsed_seconds": float(np.mean([row["elapsed_seconds"] for row in poppy_rows if row["sample_id"].startswith(subset + "/")])),
        }
        for subset in ("real1", "sync")
    }
    result = {
        "experiment": "public-polar-method-capability-summary-v1",
        "poppy": {
            "repository": str(args.poppy_repo),
            "repository_revision": (
                __import__("subprocess")
                .check_output(["git", "-C", str(args.poppy_repo), "rev-parse", "HEAD"], text=True)
                .strip()
            ),
            "protocol": {
                "backbone": "Ruicheng/moge-2-vitl-normal",
                "num_opt": 100,
                "image_lr": 1e-5,
                "fs_lr": 1e-2,
                "normal_lr": 1e-3,
            },
            "subset": poppy_subset,
            "overall_mean_mae": float(np.mean([row["mean"] for row in poppy_rows])),
            "overall_mean_elapsed_seconds": float(np.mean([row["elapsed_seconds"] for row in poppy_rows])),
            "rows": poppy_rows,
            "log_sha256": {
                subset: sha256(args.poppy_root / subset / "log.csv")
                for subset in ("real1", "sync")
            },
        },
        "sfpuel_official": {
            subset: {
                "summary": sfpuel[subset]["summary"],
                "timing": sfpuel[subset]["timing"],
                "upstream": sfpuel[subset]["upstream"],
            }
            for subset in ("real1", "sync")
        },
        "claim_boundary": (
            "All rows are local executions on previously viewed public real1/sync. They are capability lines with different models, "
            "training data and optimization costs; they cannot select the project VFM or establish a matched polarization increment."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
