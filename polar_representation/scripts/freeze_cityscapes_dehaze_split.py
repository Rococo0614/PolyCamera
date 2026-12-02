#!/usr/bin/env python3
"""Freeze a city-disjoint Cityscapes split for synthetic polarization dehazing."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path


def rank(seed: int, city: str) -> str:
    return hashlib.sha256(f"{seed}:{city}".encode()).hexdigest()


def identifiers(root: Path, split: str) -> list[str]:
    base = root / "leftImg8bit" / split
    return sorted(
        f"{split}/{path.parent.name}/{path.name.removesuffix('_leftImg8bit.png')}"
        for path in base.rglob("*_leftImg8bit.png")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--development-fraction", type=float, default=0.1)
    args = parser.parse_args()

    train = identifiers(args.data_root, "train")
    val = identifiers(args.data_root, "val")
    test = identifiers(args.data_root, "test")
    by_city: dict[str, list[str]] = defaultdict(list)
    for identifier in train:
        by_city[identifier.split("/")[1]].append(identifier)
    target = round(len(train) * args.development_fraction)
    development_cities: list[str] = []
    count = 0
    for city in sorted(by_city, key=lambda value: rank(args.seed, value)):
        if count >= target:
            break
        development_cities.append(city)
        count += len(by_city[city])
    development_city_set = set(development_cities)
    development = sorted(
        identifier
        for identifier in train
        if identifier.split("/")[1] in development_city_set
    )
    fit = sorted(set(train) - set(development))
    refined_path = args.data_root / "foggy_trainval_refined_filenames.txt"
    refined = (
        [line.strip() for line in refined_path.read_text().splitlines() if line.strip()]
        if refined_path.exists()
        else []
    )
    result = {
        "protocol": "cityscapes-dehaze-city-split-v1",
        "seed": args.seed,
        "selection": (
            "Rank train cities by SHA256(seed:city), then select complete cities until at least "
            "10% of train images are assigned to development"
        ),
        "counts": {
            "train": len(train),
            "fit": len(fit),
            "development": len(development),
            "val_final": len(val),
            "test_final": len(test),
            "refined_train": sum(value.startswith("train/") for value in refined),
            "refined_val": sum(value.startswith("val/") for value in refined),
        },
        "development_cities": sorted(development_cities),
        "fit_cities": sorted(set(by_city) - development_city_set),
        "city_counts": dict(
            sorted(Counter(identifier.split("/")[1] for identifier in train).items())
        ),
        "fit": fit,
        "development": development,
        "val_final": val,
        "test_final": test,
        "refined": refined,
        "test_policy": (
            "Only fit and development may select synthesis implementation, step budget, mode, "
            "checkpoint, or thresholds. Val and test are opened once after the three-seed protocol "
            "is frozen. Archive structure and decode audits are not model-result access."
        ),
        "claim_boundary": (
            "City groups are disjoint between fit and development. Val and test are official distinct "
            "cities. Polarization is physically synthesized from clear RGB, semantic labels, and DBF "
            "transmittance; it is not a measured polarization-camera benchmark."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result["counts"], indent=2, sort_keys=True))
    print("development_cities", result["development_cities"])
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
