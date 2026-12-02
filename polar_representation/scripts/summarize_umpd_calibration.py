#!/usr/bin/env python3
"""Summarize UMPD v1/v2 fit-development calibration gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


MODES = ("B0_s0", "B1_repeat", "B2_raw4")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    versions = {}
    for version in ("v1", "v2"):
        mode_rows = {}
        for mode in MODES:
            path = args.evidence_dir / f"umpd_calibration_{version}_{mode}_seed20261202.json"
            document = json.loads(path.read_text(encoding="utf-8"))
            history = document["history"]
            final_gain = (
                history[-1]["mixed"]["scene_macro_psnr"]
                - history[-2]["mixed"]["scene_macro_psnr"]
            )
            mode_rows[mode] = {
                "evidence": str(path),
                "selected_step": document["selected_checkpoint"]["step"],
                "selected_mixed_scene_macro_psnr": document[
                    "selected_checkpoint"
                ]["score"],
                "selected_clean_eligible": document["selected_checkpoint"][
                    "eligible"
                ],
                "final_interval_from_step": history[-2]["step"],
                "final_interval_to_step": history[-1]["step"],
                "final_interval_gain_db": final_gain,
                "final_interval_stable": abs(final_gain) < 0.15,
                "curve": [
                    {
                        "step": row["step"],
                        "mixed_scene_macro_psnr": row["mixed"][
                            "scene_macro_psnr"
                        ],
                        "mixed_scene_macro_ssim": row["mixed"][
                            "scene_macro_ssim"
                        ],
                        "clean_scene_macro_psnr": row["clean"][
                            "scene_macro_psnr"
                        ],
                        "clean_scene_macro_ssim": row["clean"][
                            "scene_macro_ssim"
                        ],
                    }
                    for row in history
                ],
            }
        versions[version] = mode_rows

    v2 = versions["v2"]
    b2_minus_b0 = (
        v2["B2_raw4"]["selected_mixed_scene_macro_psnr"]
        - v2["B0_s0"]["selected_mixed_scene_macro_psnr"]
    )
    b2_minus_b1 = (
        v2["B2_raw4"]["selected_mixed_scene_macro_psnr"]
        - v2["B1_repeat"]["selected_mixed_scene_macro_psnr"]
    )
    stable = all(row["final_interval_stable"] for row in v2.values())
    gate = {
        "v2_all_modes_budget_stable": stable,
        "v2_b2_beats_b0_on_selected_validation_psnr": b2_minus_b0 > 0,
        "v2_b2_beats_b1_on_selected_validation_psnr": b2_minus_b1 > 0,
        "v2_b2_minus_b0_db": b2_minus_b0,
        "v2_b2_minus_b1_db": b2_minus_b1,
        "open_learned_test_evaluation": False,
        "open_b3_to_b5": False,
    }
    output = {
        "experiment": "umpd-attribution-calibration-summary-v2",
        "versions": versions,
        "validation_identity_baseline": "evidence/umpd_identity_validation_v1.json",
        "gate": gate,
        "decision": (
            "Stop after B0/B1/B2 calibration. B2 is below both controls at its clean-eligible best checkpoint, "
            "and B0/B2 fail the v2 final-interval stability rule. Do not run learned models on test and do not "
            "open B3-B5. This is a compact-protocol/compute-limited negative result, not evidence against the "
            "physical usefulness of underwater polarization."
        ),
        "claim_boundary": (
            "All learned-model curves and checkpoint choices use fit/validation scenes only. The separately "
            "recorded identity-baseline test-access incident permanently blocks using this UMPD test split for "
            "future budget, representation, checkpoint, or threshold tuning."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(gate, indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
