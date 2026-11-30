#!/usr/bin/env python3
"""Aggregate validation-only evidence from a frozen attribution matrix."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np


def selected_metrics(result: dict) -> dict[str, float | int | bool | str]:
    selected = result["selected_checkpoint"]
    step = int(selected["step"])
    item = next(entry for entry in result["history"] if int(entry["step"]) == step)
    return {
        "seed": int(result["seed"]),
        "step": step,
        "eligible": bool(selected["eligible_checkpoint_exists"]),
        "checkpoint": str(selected["path"]),
        "mixed_scene_macro_psnr": float(item["mixed"]["scene_macro_psnr"]),
        "mixed_scene_macro_ssim": float(item["mixed"]["scene_macro_ssim"]),
        "clean_scene_macro_psnr": float(item["clean"]["scene_macro_psnr"]),
        "clean_scene_macro_ssim": float(item["clean"]["scene_macro_ssim"]),
        "runtime_seconds": float(result["runtime"]["seconds"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    matrix_summary_path = args.run_root / "matrix_run_summary.json"
    matrix_summary = (
        json.loads(matrix_summary_path.read_text(encoding="utf-8"))
        if matrix_summary_path.exists()
        else {}
    )
    protocol = str(matrix_summary.get("protocol", args.run_root.name))
    rows_by_mode: dict[str, list[dict]] = defaultdict(list)
    missing = []
    for mode_dir in sorted(path for path in args.run_root.iterdir() if path.is_dir()):
        for seed_dir in sorted(path for path in mode_dir.iterdir() if path.is_dir()):
            path = seed_dir / "result.json"
            if not path.exists():
                missing.append(str(path))
                continue
            result = json.loads(path.read_text(encoding="utf-8"))
            rows_by_mode[str(result["mode"])].append(selected_metrics(result))

    summaries = {}
    for mode, rows in rows_by_mode.items():
        rows.sort(key=lambda item: int(item["seed"]))
        summaries[mode] = {
            "seeds": len(rows),
            "all_clean_eligible": all(bool(row["eligible"]) for row in rows),
            "mixed_scene_macro_psnr_mean": float(np.mean([row["mixed_scene_macro_psnr"] for row in rows])),
            "mixed_scene_macro_psnr_seed_std": float(np.std([row["mixed_scene_macro_psnr"] for row in rows])),
            "mixed_scene_macro_ssim_mean": float(np.mean([row["mixed_scene_macro_ssim"] for row in rows])),
            "clean_scene_macro_psnr_mean": float(np.mean([row["clean_scene_macro_psnr"] for row in rows])),
            "rows": rows,
        }

    seeds = sorted({int(row["seed"]) for rows in rows_by_mode.values() for row in rows})
    paired = {}
    if "C5_qu" in rows_by_mode:
        c5 = {int(row["seed"]): row for row in rows_by_mode["C5_qu"]}
        for control in ("C0_s0", "C1_repeat", "C2_noise", "C3_shuffle", "C4_cycle", "C4b_illegal"):
            if control not in rows_by_mode:
                continue
            other = {int(row["seed"]): row for row in rows_by_mode[control]}
            common = sorted(set(c5) & set(other))
            differences = [
                c5[seed]["mixed_scene_macro_psnr"] - other[seed]["mixed_scene_macro_psnr"] for seed in common
            ]
            paired[f"C5_qu_minus_{control}"] = {
                "seeds": common,
                "differences_db": differences,
                "mean_db": float(np.mean(differences)),
                "all_positive": all(value > 0 for value in differences),
            }

    required = ("C0_s0", "C1_repeat", "C2_noise", "C3_shuffle", "C5_qu")
    complete = all(mode in rows_by_mode and len(rows_by_mode[mode]) == len(seeds) == 3 for mode in required)
    gate = {
        "complete_three_seed_core": complete,
        "c5_beats_c0_all_seeds": paired.get("C5_qu_minus_C0_s0", {}).get("all_positive"),
        "c5_beats_c1_all_seeds": paired.get("C5_qu_minus_C1_repeat", {}).get("all_positive"),
        "c5_beats_c2_all_seeds": paired.get("C5_qu_minus_C2_noise", {}).get("all_positive"),
        "shuffle_drops_all_seeds": paired.get("C5_qu_minus_C3_shuffle", {}).get("all_positive"),
    }
    gate["sample_correspondence_attribution_pass"] = complete and all(
        gate[name]
        for name in (
            "c5_beats_c0_all_seeds",
            "c5_beats_c1_all_seeds",
            "c5_beats_c2_all_seeds",
            "shuffle_drops_all_seeds",
        )
    )
    gate["illegal_direction_mapping_drops_all_seeds"] = paired.get(
        "C5_qu_minus_C4b_illegal", {}
    ).get("all_positive")
    gate["full_direction_specific_attribution_pass"] = bool(
        gate["sample_correspondence_attribution_pass"]
        and gate["illegal_direction_mapping_drops_all_seeds"]
    )
    # Backward-compatible name used by the one-time test runner.  Passing this
    # permits testing sample correspondence; it does not imply direction-label
    # specificity, which is tracked separately above.
    gate["source_attribution_pass"] = gate["sample_correspondence_attribution_pass"]
    output = {
        "experiment": f"{protocol}-validation-summary",
        "protocol": protocol,
        "run_root": str(args.run_root),
        "test_evaluated": False,
        "missing_results": missing,
        "mode_summaries": summaries,
        "paired_validation_differences": paired,
        "gate": gate,
        "claim_boundary": (
            "All comparisons in this file are on the frozen validation subset. Test remains untouched until "
            "the complete matrix and stopping rule are evaluated."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(gate, indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
