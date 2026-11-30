#!/usr/bin/env python3
"""Evaluate validation-frozen MiT-B0 pilot checkpoints once on PolaRGB test."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import torch

from polrep.pilot import DinoV3ConvNextPolarRestoration, MitB0PolarRestoration
from polrep.polargb import capture_groups, load_metadata
from polrep.statistics import summarize_with_interval

sys.path.insert(0, str(Path(__file__).parent))
from run_mit_b0_pilot import eval_records, groups_for_split, make_records, unique_clean_groups  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--validation-summary", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", action="append")
    parser.add_argument("--reference-mode", default="C5_qu")
    parser.add_argument("--bootstrap-iterations", type=int, default=5000)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    validation = json.loads(args.validation_summary.read_text(encoding="utf-8"))
    if not validation["gate"]["source_attribution_pass"] and not args.force:
        raise SystemExit("Validation stopping rule did not pass; test evaluation is blocked")
    modes = args.mode or ["C0_s0", "C1_repeat", "C2_noise", "C3_shuffle", "C5_qu", "C4b_illegal"]
    if args.reference_mode not in modes:
        raise ValueError(f"Reference mode {args.reference_mode} is not in requested modes {modes}")
    split = json.loads(args.split.read_text(encoding="utf-8"))
    groups = capture_groups(load_metadata(args.metadata))
    test_records = make_records(args.root, groups_for_split(groups, split, "test", side="input"))
    clean_records = make_records(
        args.root,
        unique_clean_groups(groups_for_split(groups, split, "test", side="gt")),
        clean=True,
    )
    run_rows = []
    for mode in modes:
        for seed_dir in sorted((args.run_root / mode).glob("seed_*")):
            result_path = seed_dir / "result.json"
            if not result_path.exists():
                raise FileNotFoundError(result_path)
            run = json.loads(result_path.read_text(encoding="utf-8"))
            checkpoint_path = Path(run["selected_checkpoint"]["path"])
            checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
            config = checkpoint["config"]
            model_class = (
                DinoV3ConvNextPolarRestoration
                if config.get("backbone_type") == "dinov3_convnext"
                else MitB0PolarRestoration
            )
            model = model_class(
                config["backbone"],
                pretrained=False,
                residual_scale=float(config.get("residual_scale", 0.25)),
            ).cuda()
            model.load_state_dict(checkpoint["model"], strict=True)
            seed = int(run["seed"])
            mixed = eval_records(
                model,
                test_records,
                mode=mode,
                short_side=1024,
                noise_sigma=float(config["noise_sigma"]),
                seed=seed,
            )
            clean = eval_records(
                model,
                clean_records,
                mode=mode,
                short_side=1024,
                noise_sigma=float(config["noise_sigma"]),
                seed=seed,
            )
            item = {
                "mode": mode,
                "seed": seed,
                "checkpoint": str(checkpoint_path),
                "checkpoint_step": int(checkpoint["step"]),
                "mixed": mixed,
                "clean": clean,
            }
            run_rows.append(item)
            (seed_dir / "test_result.json").write_text(json.dumps(item, indent=2, sort_keys=True) + "\n")
            print(
                f"{mode} seed={seed}: test={mixed['scene_macro_psnr']:.3f} "
                f"clean={clean['scene_macro_psnr']:.3f}",
                flush=True,
            )
            del model
            torch.cuda.empty_cache()

    mode_summaries: dict[str, Any] = {}
    for mode in modes:
        selected = [row for row in run_rows if row["mode"] == mode]
        mode_summaries[mode] = {
            "seeds": [row["seed"] for row in selected],
            "test_scene_macro_psnr_mean": float(np.mean([row["mixed"]["scene_macro_psnr"] for row in selected])),
            "test_scene_macro_psnr_seed_std": float(np.std([row["mixed"]["scene_macro_psnr"] for row in selected])),
            "test_scene_macro_ssim_mean": float(np.mean([row["mixed"]["scene_macro_ssim"] for row in selected])),
            "clean_scene_macro_psnr_mean": float(np.mean([row["clean"]["scene_macro_psnr"] for row in selected])),
        }

    paired = {}
    reference_runs = {
        int(row["seed"]): row for row in run_rows if row["mode"] == args.reference_mode
    }
    for control in modes:
        if control == args.reference_mode:
            continue
        control_runs = {int(row["seed"]): row for row in run_rows if row["mode"] == control}
        common_seeds = sorted(set(reference_runs) & set(control_runs))
        if not common_seeds:
            continue
        seed_results = {}
        pooled_groups = []
        pooled_differences = []
        for seed in common_seeds:
            reference_rows = {
                (row["scene"], row["capture_id"]): row
                for row in reference_runs[seed]["mixed"]["rows"]
            }
            other_rows = {(row["scene"], row["capture_id"]): row for row in control_runs[seed]["mixed"]["rows"]}
            keys = sorted(set(reference_rows) & set(other_rows))
            differences = np.asarray(
                [reference_rows[key]["psnr"] - other_rows[key]["psnr"] for key in keys]
            )
            groups_for_ci = [key[0] for key in keys]
            seed_results[str(seed)] = summarize_with_interval(
                groups_for_ci, differences, iterations=args.bootstrap_iterations
            )
            pooled_groups.extend(f"{seed}:{scene}" for scene in groups_for_ci)
            pooled_differences.extend(differences.tolist())
        paired[f"{args.reference_mode}_minus_{control}"] = {
            "by_seed": seed_results,
            "pooled_seed_scene_cluster": summarize_with_interval(
                pooled_groups,
                np.asarray(pooled_differences),
                iterations=args.bootstrap_iterations,
            ),
        }

    output = {
        "experiment": "polargb-mit-b0-attribution-test-v1",
        "validation_summary": str(args.validation_summary),
        "validation_gate": validation["gate"],
        "protocol": {
            "test_policy": "one evaluation after validation freeze",
            "test_captures": len(test_records),
            "test_scenes": len({record.scene for record in test_records}),
            "full_resolution_short_side": 1024,
            "modes": modes,
            "reference_mode": args.reference_mode,
        },
        "mode_summaries": mode_summaries,
        "paired_test_differences": paired,
        "runs": run_rows,
        "claim_boundary": "Source-task test evidence only; it does not establish frozen cross-task transfer.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
