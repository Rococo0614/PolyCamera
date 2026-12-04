#!/usr/bin/env python3
"""Build a compact question-oriented summary of S1--S5 and preparation runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.evidence_root
    moge_files = {
        "moge_v1_vitl": root / "moge_v1_sfpuel_capability_v1.json",
        "moge2_vits_normal": root / "moge2_vits_sfpuel_capability_v1.json",
        "moge2_vitl_normal": root / "moge2_vitl_sfpuel_capability_v1.json",
    }
    moge = {name: load(path) for name, path in moge_files.items()}
    dsine = load(root / "dsine_sfpuel_capability_v1.json")
    metric3d = load(root / "metric3d_v2_sfpuel_capability_v1.json")
    analytic = load(root / "analytic_sfp_sfpuel_capability_v1.json")
    poppy = load(root / "public_polar_capability_summary_v1.json")
    color = load(root / "color_dofp_sampling_sweep_v1.json")
    integration = load(root / "normal_integration_supplement_v1.json")
    generic_official = load(root / "generic_central_official_synthetic_smoke_v1.json")
    robustness = load(root / "sfpuel_corruption_robustness_summary_v1.json")
    transfer = load(root / "frozen_transfer_harness_smoke_v1.json")
    lighting = load(root / "near_field_light_coverage_v1.json")

    robustness_table = {}
    for mode in sorted({row["mode"] for row in robustness["aggregate_rows"]}):
        robustness_table[mode] = {}
        for condition in sorted({row["condition"] for row in robustness["aggregate_rows"]}):
            rows = [
                row
                for row in robustness["aggregate_rows"]
                if row["mode"] == mode and row["condition"] == condition
            ]
            robustness_table[mode][condition] = {
                "mean_mae": float(np.mean([row["sample_macro_mean"] for row in rows])),
                "seed_std": float(np.std([row["sample_macro_mean"] for row in rows])),
                "mean_soft_confidence_aurc": float(
                    np.mean([row["soft_measurement_confidence"]["aurc"] for row in rows])
                ),
            }
    for mode, conditions in robustness_table.items():
        clean = conditions["clean"]["mean_mae"]
        for values in conditions.values():
            values["mae_change_from_clean"] = values["mean_mae"] - clean
    robustness_index = {
        (row["mode"], row["seed"], row["condition"]): row["sample_macro_mean"]
        for row in robustness["aggregate_rows"]
    }
    robustness_gates = {
        condition: {
            "qu_beats_raw4_seeds": int(
                sum(
                    robustness_index[("B3_qu", seed, condition)]
                    < robustness_index[("B2_raw4", seed, condition)]
                    for seed in (20261206, 20261207, 20261208)
                )
            ),
            "qu_valid_beats_qu_seeds": int(
                sum(
                    robustness_index[("B4_qu_valid", seed, condition)]
                    < robustness_index[("B3_qu", seed, condition)]
                    for seed in (20261206, 20261207, 20261208)
                )
            ),
        }
        for condition in robustness_table["B3_qu"]
    }

    integration_rows = [
        row
        for row in integration["rows"]
        if row["surface"] == "step_relief"
        and row["normal_noise_deg"] == 5.0
        and row["anchor_count"] == 3
        and row["anchor_noise_mm"] == 0.0
    ]
    color_rows = [
        row
        for row in color["rows"]
        if row["scene"] == "polarization_edge"
        and row["condition"] in ("clean", "nominal_12bit", "low_light")
        and row["method"] in ("channel_tent", "native_superpixel_stokes")
    ]
    light_rows = [
        row
        for row in lighting["rows"]
        if row["relative_power"] == 1.0
    ]
    moge2_rows = {
        row["sample_id"]: row["normal_metrics_capability_only"]["mean"]
        for row in moge["moge2_vitl_normal"]["rows"]
    }
    poppy_differences = [
        {
            "sample_id": row["sample_id"],
            "poppy_minus_moge2_mae": row["mean"] - moge2_rows[row["sample_id"]],
        }
        for row in poppy["poppy"]["rows"]
    ]
    result = {
        "experiment": "compact-3d-supplementary-software-summary-v1",
        "S1_rgb_geometry_capability": {
            "dsine": {
                "mean_mae": dsine["mean_normal_mae"],
                "mean_elapsed_ms_including_first_warmup": dsine["mean_elapsed_ms"],
            },
            "metric3d_v2": {
                "mean_mae": metric3d["mean_normal_mae"],
                "mean_elapsed_ms_including_first_warmup": metric3d["mean_elapsed_ms"],
            },
            **{
            name: {
                "mean_mae": data["mean_normal_mae"],
                "subset_mean_mae": data["subset_mean_normal_mae"],
                "mean_elapsed_ms_including_first_warmup": data["mean_elapsed_ms"],
            }
            for name, data in moge.items()
            },
        },
        "S2_public_polar_capability": {
            "analytic_fixed_mean_mae": analytic["fixed_mean_mae"],
            "analytic_six_candidate_oracle_mean_mae": analytic["oracle_mean_mae"],
            "sfpuel_official": {
                subset: poppy["sfpuel_official"][subset]["summary"]
                for subset in ("real1", "sync")
            },
            "poppy": {
                "overall_mean_mae": poppy["poppy"]["overall_mean_mae"],
                "overall_mean_elapsed_seconds": poppy["poppy"]["overall_mean_elapsed_seconds"],
                "subset": poppy["poppy"]["subset"],
                "paired_vs_moge2_vitl": {
                    "mean_mae_difference": float(
                        np.mean([row["poppy_minus_moge2_mae"] for row in poppy_differences])
                    ),
                    "improved_samples": int(
                        sum(row["poppy_minus_moge2_mae"] < 0 for row in poppy_differences)
                    ),
                    "samples": len(poppy_differences),
                    "rows": poppy_differences,
                },
            },
        },
        "S3_color_dofp_selected_rows": color_rows,
        "S4_step_noise5_anchor3_selected_rows": integration_rows,
        "S4_official_generic_central_smoke": generic_official["rows"],
        "S5_frozen_representation_robustness": robustness_table,
        "S5_paired_seed_gates": robustness_gates,
        "P1_frozen_transfer_contract": {
            "encoder_unchanged": transfer["encoder_unchanged"],
            "encoder_gradients_all_none": transfer["encoder_gradients_all_none"],
            "parameter_counts": transfer["parameter_counts"],
        },
        "P2_light_geometry_full_power": light_rows,
        "claim_boundary": (
            "S1/S2 public real rows are capability-only and cross-model numbers are not matched attribution. "
            "S3--S5 and P2 are synthetic diagnostics. P1 is a software contract smoke. No row establishes real-device illumination, metric 3D, confidence or transfer success."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
