#!/usr/bin/env python3
"""Freeze a group-disjoint SfPUEL synthetic fit/development split."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path


def rank(seed: int, group: str) -> str:
    return hashlib.sha256(f"{seed}:{group}".encode()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--development-fraction", type=float, default=0.1)
    args = parser.parse_args()

    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    identifiers = audit["complete_sample_ids"]
    by_group: dict[str, list[str]] = defaultdict(list)
    for identifier in identifiers:
        by_group[identifier.split("_", 1)[0]].append(identifier)
    groups = sorted(by_group, key=lambda value: rank(args.seed, value))
    target = round(len(identifiers) * args.development_fraction)
    development_groups = []
    development_count = 0
    for group in groups:
        if development_count >= target:
            break
        development_groups.append(group)
        development_count += len(by_group[group])
    development_group_set = set(development_groups)
    development = sorted(
        identifier
        for identifier in identifiers
        if identifier.split("_", 1)[0] in development_group_set
    )
    fit = sorted(set(identifiers) - set(development))
    fit_groups = sorted(set(by_group) - development_group_set)
    if not fit or not development or set(fit_groups) & development_group_set:
        raise RuntimeError("Invalid SfPUEL group split")
    result = {
        "protocol": "sfpuel-synthetic-group-split-v1",
        "seed": args.seed,
        "group_key": audit["group_key"],
        "selection": (
            "Rank groups by SHA256(seed:group), then take complete groups for development until "
            "at least the requested fraction of complete samples is covered"
        ),
        "requested_development_fraction": args.development_fraction,
        "counts": {
            "complete_samples": len(identifiers),
            "fit_samples": len(fit),
            "development_samples": len(development),
            "groups": len(by_group),
            "fit_groups": len(fit_groups),
            "development_groups": len(development_groups),
        },
        "fit": fit,
        "development": development,
        "fit_groups": fit_groups,
        "development_groups": sorted(development_groups),
        "source_audit": str(args.audit),
        "source_audit_sha256": hashlib.sha256(args.audit.read_bytes()).hexdigest(),
        "test_policy": (
            "The already viewed real1/sync public tests do not select budget, representation, checkpoint, "
            "normal encoding, or thresholds. Calibration uses synthetic development only."
        ),
        "claim_boundary": (
            "Grouping by the leading numeric ID keeps released variants with the same numeric source together. "
            "The release does not publish richer mesh/environment identities, so this reduces but cannot prove "
            "absence of every synthetic-source correlation across fit and development."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result["counts"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
