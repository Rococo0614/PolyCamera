#!/usr/bin/env python3
"""Fit frozen quality-risk rules for no-learning polarization suppression.

This pre-training experiment asks whether measurement/polarization quality can
predict when a fit-frozen virtual-min baseline loses to a fit-frozen RGB
baseline.  Logistic models are fitted on fit scenes, selected on validation
scenes, and evaluated once on release test scenes.  The GT-based oracle is
reported only as a ceiling.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image
from scipy.stats import spearmanr
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from polrep.baselines import ChannelAffine
from polrep.polargb import CaptureGroup, capture_groups, load_metadata
from polrep.statistics import summarize_with_interval


ANGLE_ORDER = ("000", "045", "090", "135")
Q_MEAS = (
    "pair_residual_stored",
    "reprojection_rmse",
    "rgb_mean4_mae",
    "saturated_any_angle_share",
    "dark_any_angle_share",
    "low_s0_share",
)
Q_POL = ("dolp_median_valid", "dolp_p90_valid", "polarized_valid_share")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0


def select_groups(groups: Iterable[CaptureGroup], split: dict[str, Any], name: str) -> list[CaptureGroup]:
    scenes = {str(item) for item in split[name]}
    if name == "test":
        return [group for group in groups if group.side == "input" and group.subset == "test" and group.scene in scenes]
    return [
        group
        for group in groups
        if group.side == "input" and group.subset.startswith("train/") and group.scene in scenes
    ]


def target_path(root: Path, group: CaptureGroup) -> Path:
    return root / group.subset / "gt" / group.scene / "0000_rgb.png"


def psnr(first: np.ndarray, second: np.ndarray) -> float:
    mse = float(np.mean((np.asarray(first, dtype=np.float32) - np.asarray(second, dtype=np.float32)) ** 2))
    return 99.0 if mse == 0 else float(-10.0 * np.log10(mse))


def quality_and_views(stack: np.ndarray, rgb: np.ndarray, stride: int) -> tuple[dict[str, float], dict[str, np.ndarray]]:
    i0, i45, i90, i135 = stack
    mean4 = stack.mean(axis=0)
    s0 = 0.5 * stack.sum(axis=0)
    s1 = i0 - i90
    s2 = i45 - i135
    amplitude = np.hypot(s1, s2)
    dolp = amplitude / np.maximum(s0, 1e-8)
    virtual_min = np.clip(0.5 * (s0 - amplitude), 0, 1)
    sampled = stack[:, ::stride, ::stride]
    srgb = rgb[::stride, ::stride]
    si0, si45, si90, si135 = sampled
    ss0 = 0.5 * sampled.sum(axis=0)
    ss1, ss2 = si0 - si90, si45 - si135
    sdolp = np.hypot(ss1, ss2) / np.maximum(ss0, 1e-8)
    valid = ss0 > 0.1
    finite = sdolp[np.isfinite(sdolp) & valid]
    first, second = si0 + si90, si45 + si135
    pair_residual = float(np.mean(np.abs(first - second)) / max(float(np.mean((first + second) * 0.5)), 1e-8))
    reprojection_rmse = float(np.sqrt(np.mean(((first - second) * 0.25) ** 2)))
    quality = {
        "pair_residual_stored": pair_residual,
        "reprojection_rmse": reprojection_rmse,
        "rgb_mean4_mae": float(np.mean(np.abs(srgb - sampled.mean(axis=0)))),
        "saturated_any_angle_share": float(np.mean(np.any(sampled >= 1.0, axis=0))),
        "dark_any_angle_share": float(np.mean(np.any(sampled <= 1.0 / 255.0, axis=0))),
        "low_s0_share": float(np.mean(~valid)),
        "dolp_median_valid": float(np.median(finite)),
        "dolp_p90_valid": float(np.percentile(finite, 90)),
        "polarized_valid_share": float(np.mean(valid & (sdolp >= 0.05) & (sdolp <= 1.0))),
    }
    return quality, {"rgb": rgb, "mean4": mean4, "min4": stack.min(axis=0), "virtual_min": virtual_min}


def feature_matrix(rows: list[dict[str, Any]], names: tuple[str, ...]) -> np.ndarray:
    return np.asarray([[float(row[name]) for name in names] for row in rows], dtype=np.float64)


def sample_weights(rows: list[dict[str, Any]]) -> np.ndarray:
    counts = Counter(str(row["scene"]) for row in rows)
    return np.asarray([1.0 / counts[str(row["scene"])] for row in rows], dtype=np.float64)


def safe_auc(labels: np.ndarray, scores: np.ndarray) -> float | None:
    return float(roc_auc_score(labels, scores)) if len(np.unique(labels)) == 2 else None


def scene_macro(rows: list[dict[str, Any]], values: np.ndarray) -> float:
    by_scene: dict[str, list[float]] = defaultdict(list)
    for row, value in zip(rows, values):
        by_scene[str(row["scene"])].append(float(value))
    return float(np.mean([np.mean(items) for items in by_scene.values()]))


def risk_coverage(rows: list[dict[str, Any]], risk: np.ndarray, gain: np.ndarray) -> list[dict[str, float]]:
    order = np.argsort(risk)
    result = []
    for coverage in (0.1, 0.25, 0.5, 0.75, 0.9, 1.0):
        count = max(1, int(round(coverage * len(rows))))
        selected = order[:count]
        result.append(
            {
                "coverage": float(count / len(rows)),
                "mean_gain_db": float(np.mean(gain[selected])),
                "failure_rate": float(np.mean(gain[selected] < 0)),
                "mean_predicted_risk": float(np.mean(risk[selected])),
            }
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--baseline-evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--quality-stride", type=int, default=4)
    parser.add_argument("--bootstrap-iterations", type=int, default=5000)
    args = parser.parse_args()

    split = json.loads(args.split.read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline_evidence.read_text(encoding="utf-8"))
    affines = {
        name: ChannelAffine(tuple(item["gain"]), tuple(item["offset"]))
        for name, item in baseline["affine_fit"].items()
    }
    groups = capture_groups(load_metadata(args.metadata))
    target_cache: dict[Path, np.ndarray] = {}
    rows_by_split: dict[str, list[dict[str, Any]]] = {}
    for split_name in ("fit", "validation", "test"):
        selected = select_groups(groups, split, split_name)
        rows: list[dict[str, Any]] = []
        for index, group in enumerate(selected, start=1):
            channels = [load(args.root / group.files[name].path) for name in ANGLE_ORDER]
            stack = np.stack(channels)
            rgb = load(args.root / group.files["rgb"].path)
            quality, views = quality_and_views(stack, rgb, args.quality_stride)
            path = target_path(args.root, group)
            if path not in target_cache:
                target_cache[path] = load(path)
            target = target_cache[path]
            rgb_affine = affines["rgb"].apply(views["rgb"])
            min4_affine = affines["min4"].apply(views["min4"])
            virtual_affine = affines["virtual_min"].apply(views["virtual_min"])
            task = {
                "rgb_psnr": psnr(views["rgb"], target),
                "rgb_affine_psnr": psnr(rgb_affine, target),
                "min4_affine_psnr": psnr(min4_affine, target),
                "virtual_min_affine_psnr": psnr(virtual_affine, target),
            }
            task["min4_gain_db"] = task["min4_affine_psnr"] - task["rgb_affine_psnr"]
            task["virtual_min_gain_db"] = task["virtual_min_affine_psnr"] - task["rgb_affine_psnr"]
            rows.append(
                {
                    "split": split_name,
                    "subset": group.subset,
                    "scene": group.scene,
                    "capture_id": group.capture_id,
                    **quality,
                    **task,
                }
            )
            if index % 250 == 0:
                print(f"{split_name}: {index}/{len(selected)}", flush=True)
        rows_by_split[split_name] = rows

    fit_rows, validation_rows, test_rows = (rows_by_split[name] for name in ("fit", "validation", "test"))
    feature_sets = {"q_meas": Q_MEAS, "q_pol": Q_POL, "q_both": Q_MEAS + Q_POL}
    model_results: dict[str, Any] = {}
    for model_name, names in feature_sets.items():
        x_fit, x_val, x_test = (feature_matrix(rows_by_split[name], names) for name in ("fit", "validation", "test"))
        y_fit, y_val, y_test = (
            np.asarray([row["virtual_min_gain_db"] < 0 for row in rows_by_split[name]], dtype=np.int64)
            for name in ("fit", "validation", "test")
        )
        candidates = []
        for c_value in (0.01, 0.1, 1.0, 10.0, 100.0):
            model = Pipeline(
                [
                    ("scale", StandardScaler()),
                    (
                        "logistic",
                        LogisticRegression(C=c_value, class_weight="balanced", max_iter=2000, random_state=20261129),
                    ),
                ]
            )
            model.fit(x_fit, y_fit, logistic__sample_weight=sample_weights(fit_rows))
            val_risk = model.predict_proba(x_val)[:, 1]
            candidates.append((safe_auc(y_val, val_risk), c_value, model, val_risk))
        candidates.sort(key=lambda item: (-1.0 if item[0] is None else item[0], -item[1]), reverse=True)
        val_auc, selected_c, model, val_risk = candidates[0]
        fit_risk = model.predict_proba(x_fit)[:, 1]
        test_risk = model.predict_proba(x_test)[:, 1]
        virtual_val = np.asarray([row["virtual_min_affine_psnr"] for row in validation_rows])
        rgb_val = np.asarray([row["rgb_affine_psnr"] for row in validation_rows])
        thresholds = np.unique(np.concatenate(([0.0], val_risk, [1.0])))
        threshold_rows = []
        for threshold in thresholds:
            use_virtual = val_risk <= threshold
            selected_psnr = np.where(use_virtual, virtual_val, rgb_val)
            threshold_rows.append((scene_macro(validation_rows, selected_psnr), float(threshold), float(np.mean(use_virtual))))
        # Prefer safer/lower coverage when scene-macro PSNR ties numerically.
        threshold_rows.sort(key=lambda item: (item[0], -item[2]), reverse=True)
        validation_gate_psnr, threshold, validation_coverage = threshold_rows[0]
        test_virtual = np.asarray([row["virtual_min_affine_psnr"] for row in test_rows])
        test_rgb = np.asarray([row["rgb_affine_psnr"] for row in test_rows])
        test_use_virtual = test_risk <= threshold
        test_gate_psnr = np.where(test_use_virtual, test_virtual, test_rgb)
        test_oracle_psnr = np.maximum(test_virtual, test_rgb)
        coefficients = model.named_steps["logistic"].coef_[0]
        model_results[model_name] = {
            "features": list(names),
            "selected_c_on_validation_auc": selected_c,
            "failure_prevalence": {
                "fit": float(y_fit.mean()),
                "validation": float(y_val.mean()),
                "test": float(y_test.mean()),
            },
            "auroc": {
                "fit": safe_auc(y_fit, fit_risk),
                "validation": val_auc,
                "test": safe_auc(y_test, test_risk),
            },
            "standardized_coefficients": {name: float(value) for name, value in zip(names, coefficients)},
            "gate": {
                "validation_selected_threshold": threshold,
                "validation_virtual_coverage": validation_coverage,
                "validation_scene_macro_psnr": validation_gate_psnr,
                "test_virtual_coverage": float(np.mean(test_use_virtual)),
                "test_scene_macro_psnr": scene_macro(test_rows, test_gate_psnr),
                "test_sample_micro_psnr": float(np.mean(test_gate_psnr)),
                "test_rgb_scene_macro_psnr": scene_macro(test_rows, test_rgb),
                "test_always_virtual_scene_macro_psnr": scene_macro(test_rows, test_virtual),
                "test_oracle_scene_macro_psnr": scene_macro(test_rows, test_oracle_psnr),
            },
            "risk_coverage_test": risk_coverage(
                test_rows,
                test_risk,
                np.asarray([row["virtual_min_gain_db"] for row in test_rows]),
            ),
        }
        for rows, risk, split_name in (
            (fit_rows, fit_risk, "fit"),
            (validation_rows, val_risk, "validation"),
            (test_rows, test_risk, "test"),
        ):
            for row, value in zip(rows, risk):
                row[f"{model_name}_risk"] = float(value)

    correlations: dict[str, Any] = {}
    for split_name, rows in rows_by_split.items():
        gain = np.asarray([row["virtual_min_gain_db"] for row in rows])
        correlations[split_name] = {}
        for name in Q_MEAS + Q_POL:
            result = spearmanr([row[name] for row in rows], gain)
            correlations[split_name][name] = {"rho": float(result.statistic), "pvalue": float(result.pvalue)}

    test_groups = [str(row["scene"]) for row in test_rows]
    result = {
        "experiment": "polargb-quality-risk-no-learning-v1",
        "protocol": {
            "metadata_sha256": sha256(args.metadata),
            "split_sha256": sha256(args.split),
            "baseline_evidence_sha256": sha256(args.baseline_evidence),
            "quality_stride": args.quality_stride,
            "fit_groups": len(fit_rows),
            "validation_groups": len(validation_rows),
            "test_groups": len(test_rows),
            "fit_policy": "scene-equal sample weights; C selected by validation AUROC",
            "gate_policy": "risk threshold selected by validation scene-macro PSNR and frozen on test",
            "failure_definition": "fit-frozen virtual_min affine PSNR is lower than fit-frozen RGB affine PSNR",
        },
        "test_task_summary": {
            key: summarize_with_interval(
                test_groups,
                np.asarray([row[key] for row in test_rows]),
                iterations=args.bootstrap_iterations,
            )
            for key in (
                "rgb_affine_psnr",
                "min4_affine_psnr",
                "virtual_min_affine_psnr",
                "min4_gain_db",
                "virtual_min_gain_db",
            )
        },
        "feature_correlations_with_virtual_min_gain": correlations,
        "risk_models": model_results,
        "rows": rows_by_split,
        "claim_boundary": (
            "Risk labels come from a no-learning virtual-min baseline, not the future learned B-pol model. "
            "The oracle uses GT and is a ceiling only."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
