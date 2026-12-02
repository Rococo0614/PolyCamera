#!/usr/bin/env python3
"""Summarize RGBP-Glass v2 development curves and budget stability."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    modes = sorted(config["modes"])
    seeds = sorted(int(value) for value in config["paired_final_seeds"])
    rows = {}
    stable = True
    for mode in modes:
        rows[mode] = []
        for seed in seeds:
            path = args.evidence_dir / f"rgbpglass_calibration_v2_{mode}_seed{seed}.json"
            document = json.loads(path.read_text(encoding="utf-8"))
            history = document["history"]
            by_step = {
                int(row["step"]): row["development"] for row in history
            }
            gain = (
                by_step[2400]["macro_iou_percent"]
                - by_step[2000]["macro_iou_percent"]
            )
            is_stable = abs(gain) < 0.5
            stable = stable and is_stable
            rows[mode].append(
                {
                    "seed": seed,
                    "evidence": str(path),
                    "selected_step": document["selected_checkpoint"]["step"],
                    "selected_development_iou_percent": document[
                        "selected_checkpoint"
                    ]["iou_percent"],
                    "iou_percent_step_2000": by_step[2000][
                        "macro_iou_percent"
                    ],
                    "iou_percent_step_2400": by_step[2400][
                        "macro_iou_percent"
                    ],
                    "final_400_step_gain_pp": gain,
                    "budget_stable": is_stable,
                }
            )
    output = {
        "experiment": "rgbp-glass-attribution-calibration-v2-summary",
        "protocol": config["protocol"],
        "config": str(args.config),
        "rows": rows,
        "gate": {
            "all_nine_runs_complete": all(len(rows[mode]) == 3 for mode in modes),
            "all_final_400_step_absolute_gains_below_0p5_pp": stable,
            "budget_frozen_for_test": stable,
        },
        "claim_boundary": (
            "Budget and checkpoints use fit/development only. The official test set did not select steps, modes, "
            "thresholds, or stopping. Selected checkpoint steps may differ because selection was frozen as highest "
            "development macro IoU."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(output["gate"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
