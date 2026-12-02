#!/usr/bin/env python3
"""Freeze a scene-disjoint UMPD fit/validation/test split before model evaluation."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


TEST_CLASS_COUNTS = {"H": 1, "L": 2, "M": 1}
VALIDATION_CLASS_COUNTS = {"H": 0, "L": 2, "M": 2}


def rank(seed: int, scene: str) -> str:
    return hashlib.sha256(f"{seed}:{scene}".encode()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--validation-scenes", type=int, default=4)
    parser.add_argument("--test-scenes", type=int, default=4)
    args = parser.parse_args()

    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    records = audit["main"]["records"]
    scene_classes = {
        row["scene"]: row["polarization_class"]
        for row in records
        if row["clear_reference"]
    }
    scenes = sorted(scene_classes)
    needed = args.validation_scenes + args.test_scenes
    if len(scenes) <= needed:
        raise ValueError("Not enough clear-reference scenes for requested split")
    if args.test_scenes != sum(TEST_CLASS_COUNTS.values()) or args.validation_scenes != sum(
        VALIDATION_CLASS_COUNTS.values()
    ):
        raise ValueError("Requested split sizes differ from frozen class allocations")
    test = []
    validation = []
    for polarization_class in ("H", "L", "M"):
        candidates = sorted(
            (
                scene
                for scene, value in scene_classes.items()
                if value == polarization_class
            ),
            key=lambda scene: rank(args.seed, scene),
        )
        test_count = TEST_CLASS_COUNTS[polarization_class]
        validation_count = VALIDATION_CLASS_COUNTS[polarization_class]
        test.extend(candidates[:test_count])
        validation.extend(candidates[test_count : test_count + validation_count])
    test = sorted(test)
    validation = sorted(validation)
    fit = sorted(set(scenes) - set(test) - set(validation))
    assignments = {
        scene: split
        for split, values in (("fit", fit), ("validation", validation), ("test", test))
        for scene in values
    }
    counts = {}
    for split in ("fit", "validation", "test"):
        selected = [row for row in records if assignments.get(row["scene"]) == split]
        counts[split] = {
            "scenes": len({row["scene"] for row in selected}),
            "all_captures": len(selected),
            "paired_degraded": sum(row["paired_pixel_gt_eligible"] for row in selected),
            "uniform_primary": sum(row["uniform_primary_eligible"] for row in selected),
            "clear": sum(row["is_clear"] for row in selected),
        }
    output = {
        "protocol": "umpd-scene-split-v1",
        "seed": args.seed,
        "selection": (
            "Within H/L/M target-polarization classes, SHA-256 rank seed:scene; allocate frozen "
            "class counts to test first and validation second, then assign the remainder to fit"
        ),
        "stratification": {
            "test_class_counts": TEST_CLASS_COUNTS,
            "validation_class_counts": VALIDATION_CLASS_COUNTS,
            "fit_class_counts": {
                value: sum(scene_classes[scene] == value for scene in fit)
                for value in ("H", "L", "M")
            },
        },
        "fit": fit,
        "validation": validation,
        "test": test,
        "excluded_no_clear_reference": sorted(
            {row["scene"] for row in records if not row["clear_reference"]}
        ),
        "counts": counts,
        "source_audit": str(args.audit),
        "source_audit_sha256": hashlib.sha256(args.audit.read_bytes()).hexdigest(),
        "claim_boundary": (
            "The split is scene-disjoint and frozen before any validation or test model result. "
            "Target-repositioned captures remain in the inventory but are not pixel-GT eligible."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
