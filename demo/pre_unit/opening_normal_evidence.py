"""Authenticated, report-only snapshots of the completed normal experiments.

This module reads archived evidence, never training code or external models.
Both the report and the presentation use the same quality and timing records.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import statistics


ASSETS = Path(__file__).resolve().parent / "images/opening_v3"
NORMAL_MODES = (
    "baseline", "rgb_refine", "qu_refine", "confidence_refine",
    "feature_distill", "distill_confidence",
)
NORMAL_LABELS = ("基线", "RGB细化", "Q/U细化", "可信细化", "特征蒸馏", "蒸馏＋可信细化")
NORMAL_SNAPSHOT_SHA256 = {
    "normal_optimization_summary_v1.json": "b3556172bfc220475fe75174271a7b3b09fd0917a814f5654ce53e6ce990b3c3",
    "normal_interleaved_latency_v1.json": "a982b303db8fb5de700971671b696cc43282f97e120f8b3af2f93e98b4b76fe2",
    "external_normal_baselines_v1.json": "fff5abe7bd70cbe50f2dfd527b53f7999951548b35c10b92029a833dfb5f7517",
}


def format_stat(stat: dict, digits: int = 3, *, scale: float = 1.0) -> str:
    return f"{stat['mean'] * scale:.{digits}f} ± {stat['sample_sd'] * scale:.{digits}f}"


def check_statistics(values: list[float], recorded: dict) -> None:
    if recorded["n"] != len(values):
        raise ValueError("The number of evidence replicates changed")
    for key, value in (("mean", statistics.mean(values)), ("sample_sd", statistics.stdev(values))):
        if not math.isclose(value, recorded[key], rel_tol=1e-10, abs_tol=1e-10):
            raise ValueError(f"Frozen evidence {key} does not match its individual rows")


def load_normal_evidence() -> tuple[dict, dict, dict]:
    root = ASSETS.resolve(strict=True)
    snapshots = []
    for name, expected in NORMAL_SNAPSHOT_SHA256.items():
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError("Normal evidence must remain inside the report assets")
        data = path.read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Frozen normal evidence changed: {name}")
        snapshots.append(json.loads(data))
    quality, timing, external = snapshots
    seeds = quality["paired_seeds"]
    if seeds != [20261206, 20261207, 20261208] or quality["completed_runs"] != 18 or quality["steps_per_run"] != 3000:
        raise ValueError("The formal normal budget or paired seeds changed")
    if quality["audit"]["public_test_observations_or_metrics_accessed"] is not False:
        raise ValueError("Public capability data must not enter model selection")

    for scope, paired_scope in (("selected", "paired_selected"), ("fixed_endpoint", "paired_fixed_endpoint")):
        modes = quality[scope]
        if set(modes) != set(NORMAL_MODES):
            raise ValueError("All six normal modes must be retained")
        by_seed = {}
        for mode in NORMAL_MODES:
            rows = modes[mode]["rows"]
            if [row["seed"] for row in rows] != seeds:
                raise ValueError("Normal quality rows are not paired by seed")
            by_seed[mode] = {row["seed"]: row for row in rows}
            for metric, stat in modes[mode]["metrics"].items():
                check_statistics([row["development"]["group_macro_" + metric] for row in rows], stat)
        for comparison in quality[paired_scope].values():
            for metric, stat in comparison["delta"].items():
                values = [sum(coefficient * by_seed[mode][seed]["development"]["group_macro_" + metric]
                              for mode, coefficient in comparison["terms"]) for seed in seeds]
                check_statistics(values, stat)

    if timing["identity"]["quality_summary_sha256"] != NORMAL_SNAPSHOT_SHA256["normal_optimization_summary_v1.json"]:
        raise ValueError("Interleaved timing refers to different quality evidence")
    rows = timing["rows"]
    expected_blocks = {(mode, seed, round_) for mode in NORMAL_MODES for seed in seeds for round_ in (1, 2, 3)}
    if len(rows) != 54 or {(row["mode"], row["seed"], row["round"]) for row in rows} != expected_blocks:
        raise ValueError("The 54 interleaved timing blocks are incomplete")
    selected = {(mode, row["seed"]): row for mode in NORMAL_MODES for row in quality["selected"][mode]["rows"]}
    for row in rows:
        reference = selected[row["mode"], row["seed"]]
        if row["checkpoint"] != {"path": reference["checkpoint"], "sha256": reference["checkpoint_sha256"], "step": reference["step"]}:
            raise ValueError("Timing and quality checkpoints differ")
    for mode in NORMAL_MODES:
        for scope in ("normal", "normal_and_confidence"):
            check_statistics([row["latency"][scope]["median_ms"] for row in rows if row["mode"] == mode], timing["modes"][mode][scope])
    for name in ("DeepSfP", "DSINE"):
        model = external[name]
        if sum(model["modules"].values()) != model["parameters"]:
            raise ValueError(f"External model capacity does not sum: {name}")
        if model["same_development_quality_measured"] or model["same_hardware_latency_measured"]:
            raise ValueError("This snapshot contains literature references, not unified external measurements")
    return quality, timing, external
