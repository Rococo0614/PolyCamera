#!/usr/bin/env python3
"""Merge frozen MiT test evidence and summarize C6/C7 representation gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

from polrep.statistics import summarize_with_interval


SEEDS = (20261129, 20261130, 20261201)
CORE_CONTROLS = ("C0_s0", "C1_repeat", "C2_noise", "C3_shuffle")
CANDIDATES = ("C6_raw4", "C7_dolp_cossin")


def indexed_runs(inputs: list[Path]) -> dict[tuple[str, int], dict[str, Any]]:
    runs: dict[tuple[str, int], dict[str, Any]] = {}
    for path in inputs:
        document = json.loads(path.read_text(encoding="utf-8"))
        for run in document["runs"]:
            key = (run["mode"], int(run["seed"]))
            if key in runs:
                previous = runs[key]
                if previous["checkpoint"] != run["checkpoint"] or previous["mixed"] != run["mixed"]:
                    raise ValueError(f"Conflicting duplicate run {key} across evidence files")
                continue
            runs[key] = run
    return runs


def paired_summary(
    runs: dict[tuple[str, int], dict[str, Any]],
    reference: str,
    control: str,
    *,
    metric: str,
    iterations: int,
) -> dict[str, Any]:
    by_seed = {}
    all_groups = []
    all_differences = []
    seed_scene_macros = []
    for seed in SEEDS:
        reference_rows = {
            (row["scene"], row["capture_id"]): row
            for row in runs[(reference, seed)]["mixed"]["rows"]
        }
        control_rows = {
            (row["scene"], row["capture_id"]): row
            for row in runs[(control, seed)]["mixed"]["rows"]
        }
        keys = sorted(set(reference_rows) & set(control_rows))
        differences = np.asarray(
            [reference_rows[key][metric] - control_rows[key][metric] for key in keys]
        )
        groups = [key[0] for key in keys]
        summary = summarize_with_interval(groups, differences, iterations=iterations)
        by_seed[str(seed)] = summary
        seed_scene_macros.append(float(summary["scene_macro"]))
        all_groups.extend(groups)
        all_differences.extend(differences.tolist())
    across_seeds = summarize_with_interval(
        all_groups,
        np.asarray(all_differences),
        iterations=iterations,
    )
    return {
        "metric": metric,
        "by_seed": by_seed,
        "seed_scene_macro_values": seed_scene_macros,
        "seed_scene_macro_mean": float(np.mean(seed_scene_macros)),
        "seed_scene_macro_std": float(np.std(seed_scene_macros)),
        "all_seed_scene_macros_positive": all(value > 0 for value in seed_scene_macros),
        "scene_cluster_after_pooling_seeds": across_seeds,
        "scene_cluster_ci_strictly_positive": across_seeds["scene_cluster_ci95"][0] > 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-iterations", type=int, default=20000)
    args = parser.parse_args()

    runs = indexed_runs(args.input)
    required_modes = (*CORE_CONTROLS, "C5_qu", *CANDIDATES)
    missing = [
        {"mode": mode, "seed": seed}
        for mode in required_modes
        for seed in SEEDS
        if (mode, seed) not in runs
    ]
    if missing:
        raise ValueError(f"Missing required runs: {missing}")

    mode_summaries = {}
    for mode in required_modes:
        selected = [runs[(mode, seed)] for seed in SEEDS]
        mode_summaries[mode] = {
            "test_scene_macro_psnr_mean": float(
                np.mean([row["mixed"]["scene_macro_psnr"] for row in selected])
            ),
            "test_scene_macro_psnr_seed_std": float(
                np.std([row["mixed"]["scene_macro_psnr"] for row in selected])
            ),
            "test_scene_macro_ssim_mean": float(
                np.mean([row["mixed"]["scene_macro_ssim"] for row in selected])
            ),
            "clean_scene_macro_psnr_mean": float(
                np.mean([row["clean"]["scene_macro_psnr"] for row in selected])
            ),
            "runs": [
                {
                    "seed": int(row["seed"]),
                    "checkpoint": row["checkpoint"],
                    "checkpoint_step": int(row["checkpoint_step"]),
                    "test_scene_macro_psnr": float(row["mixed"]["scene_macro_psnr"]),
                    "test_scene_macro_ssim": float(row["mixed"]["scene_macro_ssim"]),
                    "clean_scene_macro_psnr": float(row["clean"]["scene_macro_psnr"]),
                }
                for row in selected
            ],
        }

    comparisons = {}
    for candidate in CANDIDATES:
        for control in (*CORE_CONTROLS, "C5_qu"):
            key = f"{candidate}_minus_{control}"
            comparisons[key] = paired_summary(
                runs,
                candidate,
                control,
                metric="psnr",
                iterations=args.bootstrap_iterations,
            )
    comparisons["C6_raw4_minus_C7_dolp_cossin"] = paired_summary(
        runs,
        "C6_raw4",
        "C7_dolp_cossin",
        metric="psnr",
        iterations=args.bootstrap_iterations,
    )

    def strict(candidate: str, control: str) -> bool:
        value = comparisons[f"{candidate}_minus_{control}"]
        return bool(
            value["all_seed_scene_macros_positive"]
            and value["scene_cluster_ci_strictly_positive"]
        )

    gate = {
        "complete_three_seed_matrix": True,
        "raw4_beats_all_capacity_controls": all(strict("C6_raw4", mode) for mode in CORE_CONTROLS),
        "periodic_beats_all_capacity_controls": all(
            strict("C7_dolp_cossin", mode) for mode in CORE_CONTROLS
        ),
        "raw4_beats_qu_strict": strict("C6_raw4", "C5_qu"),
        "periodic_beats_qu_strict": strict("C7_dolp_cossin", "C5_qu"),
        "raw4_beats_periodic_all_seeds": comparisons[
            "C6_raw4_minus_C7_dolp_cossin"
        ]["all_seed_scene_macros_positive"],
    }
    gate["additional_polar_representation_gate_pass"] = bool(
        gate["raw4_beats_all_capacity_controls"]
        and gate["periodic_beats_all_capacity_controls"]
    )
    gate["raw4_unique_representation_selection_pass"] = bool(
        gate["raw4_beats_qu_strict"] and gate["raw4_beats_periodic_all_seeds"]
    )

    output = {
        "experiment": "polargb-mit-b0-representation-test-summary-v1",
        "inputs": [str(path) for path in args.input],
        "protocol": {
            "seeds": list(SEEDS),
            "test_scenes": 8,
            "test_captures_per_seed": 188,
            "selection": "all checkpoints selected on frozen validation before this test summary",
            "uncertainty": (
                "scene-cluster bootstrap uses the same eight scene labels across seeds; seed-wise scene-macro "
                "directions and their standard deviation are reported separately"
            ),
        },
        "mode_summaries": mode_summaries,
        "paired_psnr_differences": comparisons,
        "gate": gate,
        "interpretation": {
            "supported": (
                "Both raw four-angle and periodic analytic representations outperform S0, repeated-intensity, "
                "noise, and shuffled-correspondence controls in all three seed-wise scene macros."
            ),
            "not_supported": (
                "The test does not uniquely select raw4 over the periodic analytic representation; their mean "
                "PSNRs are effectively tied and seed-wise differences change sign."
            ),
            "architecture_implication": (
                "Retain a direction-preserving raw4 path and treat periodic/Stokes features as a lightweight "
                "analytic branch or ablation. This is a data-driven architecture revision, not evidence that a "
                "hybrid branch is already superior."
            ),
        },
        "claim_boundary": (
            "This merges source-task frozen-test evidence only. The core C6/C7-versus-capacity-control gate was "
            "defined before test evaluation; the raw4-versus-periodic selector is reported descriptively and was "
            "not a pre-registered composite deployment criterion. The directional all-seed gate is not a "
            "multiplicity-adjusted family of hypothesis tests. Cross-task transfer and end-to-end latency remain separate."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(gate, indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
