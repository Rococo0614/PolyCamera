#!/usr/bin/env python3
"""Summarize paired B0/B1/B2 DIRS fit/validation calibration runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from polrep.statistics import summarize_with_interval


MODES = ("B0_rgb", "B1_mean4", "B2_raw4")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-iterations", type=int, default=20000)
    args = parser.parse_args()

    documents = [json.loads(path.read_text(encoding="utf-8")) for path in args.run]
    by_mode = {document["mode"]: document for document in documents}
    if set(by_mode) != set(MODES):
        raise ValueError(f"Expected exactly {MODES}, got {sorted(by_mode)}")
    initial_hashes = {document["training"]["initial_state_sha256"] for document in documents}
    plan_hashes = {document["data"]["plan_sha256"] for document in documents}
    if len(initial_hashes) != 1 or len(plan_hashes) != 1:
        raise RuntimeError("Runs are not paired by initialization and sample plan")

    curves = {}
    for mode in MODES:
        curves[mode] = [
            {
                "step": int(item["step"]),
                "mixed_scene_macro_psnr": float(item["mixed"]["scene_macro_psnr"]),
                "mixed_scene_macro_ssim": float(item["mixed"]["scene_macro_ssim"]),
                "clean_scene_macro_psnr": float(item["clean"]["scene_macro_psnr"]),
                "clean_scene_macro_ssim": float(item["clean"]["scene_macro_ssim"]),
            }
            for item in by_mode[mode]["history"]
        ]

    final_step = min(curve[-1]["step"] for curve in curves.values())
    final_items = {
        mode: next(item for item in by_mode[mode]["history"] if int(item["step"]) == final_step)
        for mode in MODES
    }
    paired = {}
    for reference, control in (
        ("B2_raw4", "B0_rgb"),
        ("B2_raw4", "B1_mean4"),
        ("B1_mean4", "B0_rgb"),
    ):
        reference_rows = {
            row["key"]: row for row in final_items[reference]["mixed"]["rows"]
        }
        control_rows = {
            row["key"]: row for row in final_items[control]["mixed"]["rows"]
        }
        keys = sorted(set(reference_rows) & set(control_rows))
        differences = np.asarray(
            [reference_rows[key]["psnr"] - control_rows[key]["psnr"] for key in keys]
        )
        groups = [reference_rows[key]["scene"] for key in keys]
        paired[f"{reference}_minus_{control}"] = {
            **summarize_with_interval(
                groups, differences, iterations=args.bootstrap_iterations
            ),
            "positive_share": float(np.mean(differences > 0)),
            "median": float(np.median(differences)),
        }

    slopes = {}
    for mode, curve in curves.items():
        if len(curve) < 2:
            raise ValueError(f"Need at least two evaluations for {mode}")
        previous, final = curve[-2], curve[-1]
        slopes[mode] = {
            "from_step": previous["step"],
            "to_step": final["step"],
            "mixed_scene_macro_psnr_gain_db": (
                final["mixed_scene_macro_psnr"] - previous["mixed_scene_macro_psnr"]
            ),
        }
    threshold = 0.25
    stabilized = all(
        item["mixed_scene_macro_psnr_gain_db"] < threshold for item in slopes.values()
    )

    output = {
        "experiment": "polargb-dirs-pair-attribution-calibration-summary-v2",
        "protocol": documents[0]["protocol"],
        "seed": documents[0]["seed"],
        "pairing": {
            "initial_state_sha256": next(iter(initial_hashes)),
            "plan_sha256": next(iter(plan_hashes)),
            "same_initialization": True,
            "same_sample_and_augmentation_plan": True,
        },
        "curves": curves,
        "final_step": final_step,
        "final": {
            mode: {
                "mixed_scene_macro_psnr": curves[mode][-1]["mixed_scene_macro_psnr"],
                "mixed_scene_macro_ssim": curves[mode][-1]["mixed_scene_macro_ssim"],
                "clean_scene_macro_psnr": curves[mode][-1]["clean_scene_macro_psnr"],
                "clean_scene_macro_ssim": curves[mode][-1]["clean_scene_macro_ssim"],
            }
            for mode in MODES
        },
        "paired_final_differences": paired,
        "stabilization": {
            "threshold_db_per_final_interval": threshold,
            "slopes": slopes,
            "all_modes_stabilized": stabilized,
            "decision": (
                "freeze_2000_for_three_seed_matrix"
                if stabilized
                else "full_dirs_attribution_compute_limited_use_predeclared_compact_matrix"
            ),
        },
        "resources": {
            mode: {
                "wall_seconds": by_mode[mode]["training"]["wall_seconds"],
                "peak_gpu_memory_bytes": by_mode[mode]["training"]["peak_gpu_memory_bytes"],
                "mean_step_ms": by_mode[mode]["training"]["step_time_ms"]["mean"],
                "checkpoint": by_mode[mode]["selected_checkpoint"],
            }
            for mode in MODES
        },
        "inputs": [str(path) for path in args.run],
        "claim_boundary": (
            "One-seed fit/validation calibration only; release test was not read. "
            "Because the frozen stabilization rule failed, the small final modality "
            "differences are inconclusive and no three-seed full-DIRS attribution claim is made."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "final": output["final"],
                "paired": paired,
                "stabilization": output["stabilization"],
            },
            indent=2,
        )
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
