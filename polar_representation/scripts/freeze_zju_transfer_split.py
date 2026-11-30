#!/usr/bin/env python3
"""Freeze the date-holdout development split used by the ZJU transfer pilot."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def acquisition_date(sample_id: str) -> str:
    match = re.search(r"__(\d{8})", sample_id)
    if match is None:
        raise ValueError(f"Could not parse acquisition date from {sample_id}")
    return match.group(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--development-date", default="20200609")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with gzip.open(args.manifest, "rt", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    official_train = [row for row in rows if row["split"] == "train"]
    official_validation = [row for row in rows if row["split"] == "validation"]
    fit = [row for row in official_train if acquisition_date(row["sample_id"]) != args.development_date]
    development = [
        row for row in official_train if acquisition_date(row["sample_id"]) == args.development_date
    ]
    if not fit or not development or not official_validation:
        raise ValueError(
            f"Invalid split sizes: fit={len(fit)}, development={len(development)}, "
            f"official_validation={len(official_validation)}"
        )

    def date_counts(selected: list[dict[str, str]]) -> dict[str, int]:
        return dict(sorted(Counter(acquisition_date(row["sample_id"]) for row in selected).items()))

    output = {
        "protocol": "zju-rgb-p-frozen-transfer-split-v1",
        "source_manifest": str(args.manifest),
        "source_manifest_sha256": sha256(args.manifest),
        "development_policy": (
            "Hold out every official-training sample acquired on 20200609. This is the latest acquisition date "
            "and contains all nine label indices. Remaining official-training dates form fit."
        ),
        "development_date": args.development_date,
        "counts": {
            "official_train": len(official_train),
            "fit": len(fit),
            "development": len(development),
            "official_validation": len(official_validation),
        },
        "date_counts": {
            "official_train": date_counts(official_train),
            "fit": date_counts(fit),
            "development": date_counts(development),
            "official_validation": date_counts(official_validation),
        },
        "sample_ids": {
            "fit": sorted(row["sample_id"] for row in fit),
            "development": sorted(row["sample_id"] for row in development),
            "official_validation": sorted(row["sample_id"] for row in official_validation),
        },
        "selection_and_reporting": {
            "head_checkpoint_selection": "development mIoU only",
            "official_validation": "evaluate once after checkpoint selection",
        },
        "claim_boundary": (
            "The release provides timestamps but no explicit route or sequence identity. Date holdout reduces "
            "near-frame leakage relative to a random image split, but cannot guarantee scene independence. The "
            "official validation split has no additional public blind test split."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(output["counts"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
