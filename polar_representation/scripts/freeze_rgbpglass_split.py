#!/usr/bin/env python3
"""Freeze an acquisition-group holdout inside RGBP-Glass official training data."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path


BAD_SAMPLES = {"20210808013065", "20210811002205"}


def group_rank(seed: int, group: str) -> str:
    return hashlib.sha256(f"{seed}:{group}".encode()).hexdigest()


def select_development_groups(
    identifiers: list[str], seed: int, folds: int
) -> set[str]:
    """Select whole sequence groups to approximate 1/folds samples per date."""

    counts = Counter(value[:12] for value in identifiers)
    groups_by_date: dict[str, list[str]] = defaultdict(list)
    for group in counts:
        groups_by_date[group[:8]].append(group)
    selected = set()
    for date, groups in sorted(groups_by_date.items()):
        target = math.ceil(sum(counts[group] for group in groups) / folds)
        running = 0
        for group in sorted(groups, key=lambda value: group_rank(seed, value)):
            selected.add(group)
            running += counts[group]
            if running >= target:
                break
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args()

    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    identifiers = [
        value for value in audit["train"]["sample_ids"] if value not in BAD_SAMPLES
    ]
    groups = sorted({value[:12] for value in identifiers})
    development_groups = select_development_groups(
        identifiers, args.seed, args.folds
    )
    fit = sorted(value for value in identifiers if value[:12] not in development_groups)
    development = sorted(
        value for value in identifiers if value[:12] in development_groups
    )
    fit_groups = {value[:12] for value in fit}
    if not fit or not development or fit_groups & development_groups:
        raise RuntimeError("Invalid RGBP-Glass group split")

    def date_counts(values: list[str]) -> dict[str, int]:
        return {
            date: sum(value.startswith(date) for value in values)
            for date in sorted({value[:8] for value in values})
        }

    result = {
        "protocol": "rgbp-glass-train-development-group-split-v1",
        "seed": args.seed,
        "folds": args.folds,
        "group_key": "first 12 digits of the released sample ID",
        "assignment": (
            "Within each acquisition date, rank 12-digit groups by SHA256(seed:group) and take complete "
            "groups until at least ceil(date_samples/folds) development samples are covered"
        ),
        "excluded_corrupt_samples": sorted(BAD_SAMPLES),
        "fit": fit,
        "development": development,
        "fit_groups": sorted(fit_groups),
        "development_groups": sorted(development_groups),
        "counts": {
            "official_train": len(audit["train"]["sample_ids"]),
            "valid_train": len(identifiers),
            "fit": len(fit),
            "development": len(development),
            "fit_groups": len(fit_groups),
            "development_groups": len(development_groups),
        },
        "date_counts": {
            "fit": date_counts(fit),
            "development": date_counts(development),
        },
        "source_audit": str(args.audit),
        "source_audit_sha256": hashlib.sha256(args.audit.read_bytes()).hexdigest(),
        "test_policy": (
            "The official 1304-image test set is not read for model, budget, input, checkpoint, or threshold "
            "selection. It is evaluated once after the fit/development protocol and three paired seeds are frozen."
        ),
        "claim_boundary": (
            "The 12-digit prefix groups adjacent released IDs and reduces near-frame leakage, but the release does "
            "not provide explicit scene or video identities. This is therefore a conservative acquisition-group "
            "holdout, not a guaranteed scene-disjoint split."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result["counts"], indent=2, sort_keys=True))
    print(json.dumps(result["date_counts"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
