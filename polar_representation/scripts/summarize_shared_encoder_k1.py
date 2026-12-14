#!/usr/bin/env python3
"""Audit and aggregate full-budget paired K=1 fit/development experiments."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
from typing import Any

from run_shared_encoder_k1 import (
    DEFAULT_CONFIG, MODES, REPO_ROOT, TASKS, Record, checkpoint_score,
    code_hashes, compact_metrics, frozen_records, sha256, text_sha256, training_plan, write_json,
)


def stats(values: list[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    return {"n": len(values), "mean": statistics.mean(values),
            "sample_sd": statistics.stdev(values) if len(values) > 1 else 0.0}


def portable_path(path: Path) -> str:
    resolved = path.resolve()
    return resolved.relative_to(REPO_ROOT).as_posix() if resolved.is_relative_to(REPO_ROOT) else str(resolved)


def verify_pair_identity(legacy: dict[str, Any], shared: dict[str, Any]) -> None:
    if (legacy["seed"] != shared["seed"]
            or legacy["audit"]["initial_head_sha256"] != shared["audit"]["initial_head_sha256"]
            or legacy["audit"]["backbone_sha256"] != shared["audit"]["backbone_sha256"]
            or legacy["training"]["plan_sha256"] != shared["training"]["plan_sha256"]
            or legacy["parameters"]["head"] != shared["parameters"]["head"]):
        raise ValueError(
            "Paired seeds must share their sampling plan, visual backbone, and original head initialization/capacity"
        )


def audit_run(
    path: Path, task: str, mode: str, seed: int, config: dict[str, Any],
    config_hash: str, expected_plan_hash: str, development: list[Record],
    code_hashes: dict[str, str],
) -> dict[str, Any]:
    result = json.loads(path.read_text(encoding="utf-8"))
    spec = config["tasks"][task]
    expected_training = {**config["training_common"], **spec["training"]}
    if (result["task"], result["mode"], result["seed"]) != (task, mode, seed):
        raise ValueError(f"Run identity mismatch: {path}")
    if result["kind"] != "independent K=1 fit/development training":
        raise ValueError(f"Execution smoke is not a full-budget comparison: {path}")
    if result["config_sha256"] != config_hash or result["code_sha256"] != code_hashes:
        raise ValueError(f"Configuration or source hash mismatch: {path}")
    if any(result["training"][key] != value for key, value in expected_training.items()):
        raise ValueError(f"Training budget/protocol mismatch: {path}")
    if result["training"]["plan_sha256"] != expected_plan_hash:
        raise ValueError(f"Sampling plan does not replay the frozen seed: {path}")
    if result["training"]["measurement_loss_weight"] != config["measurement_loss_weight"]:
        raise ValueError(f"Unexpected auxiliary loss: {path}")
    data = result["data"]
    if (data["split_sha256"] != spec["split_sha256"] or data["root"] != spec["root"]
            or data["fit_samples"] != spec["fit_samples"]
            or data["development_samples"] != spec["development_samples"]
            or data["public_test_observations_or_metrics_accessed"] is not False):
        raise ValueError(f"Data protocol mismatch: {path}")
    audit = result["audit"]
    if not all(audit[key] for key in ("backbone_unchanged", "backbone_gradients_absent",
                                      "finite_clipped_gradients")):
        raise ValueError(f"Training/frozen-backbone audit failed: {path}")
    if mode == "shared_k1" and not audit["set_frontend_updated"]:
        raise ValueError(f"Shared frontend did not update: {path}")
    history = result["history"]
    if [row["step"] for row in history] != expected_training["validation_steps"]:
        raise ValueError(f"Incomplete development history: {path}")
    expected_ids = {
        "primary": {record.identifier for record in development if not record.is_clean},
        "clean": {record.identifier for record in development if record.is_clean},
    }
    for row in history:
        for name, identifiers in expected_ids.items():
            metrics = row["development"].get(name)
            if not identifiers:
                if metrics is not None:
                    raise ValueError(f"Unexpected {name} development subset: {path}")
                continue
            actual_ids = [item["sample_id"] for item in metrics["rows"]]
            if (len(actual_ids) != len(identifiers) or set(actual_ids) != identifiers
                    or metrics["samples"] != len(identifiers)):
                raise ValueError(f"Development observations differ from the frozen split: {path}")
    scored = [(checkpoint_score(task, row["development"], spec), row) for row in history]
    eligible = [item for item in scored if item[0][2]]
    (score, secondary, is_eligible), chosen = max(eligible or scored, key=lambda item: item[0][:2])
    selected = result["selected_checkpoint"]
    if (selected["step"], selected["score"], selected["secondary"], selected["eligible"]) != (
            chosen["step"], score, secondary, is_eligible):
        raise ValueError(f"Checkpoint does not follow the frozen selection rule: {path}")
    if selected["development"] != compact_metrics(chosen["development"]):
        raise ValueError(f"Selected metrics differ from development history: {path}")
    checkpoint_path = path.parent / ("best.pt" if is_eligible else "diagnostic_best.pt")
    if Path(selected["path"]).resolve() != checkpoint_path or sha256(checkpoint_path) != selected["sha256"]:
        raise ValueError(f"Selected checkpoint path/hash mismatch: {path}")
    result["full_result"] = str(path)
    result["full_result_sha256"] = sha256(path)
    return result


def aggregate_task(task: str, runs: dict[str, list[dict[str, Any]]], spec: dict[str, Any]) -> dict[str, Any]:
    primary_metric = spec["validation"]["primary"]
    by_mode = {}
    for mode, results in runs.items():
        selected = [result["selected_checkpoint"] for result in results]
        primary = [item["development"]["primary"] for item in selected]
        names = [name for name in primary[0] if name.startswith("group_macro_")]
        if any(result["parameters"] != results[0]["parameters"] for result in results):
            raise ValueError("Parameter counts differ across seeds")
        clean = [item["development"].get("clean") for item in selected]
        by_mode[mode] = {
            "primary_metrics": {name: stats([item[name] for item in primary]) for name in names},
            "clean_metrics": None if clean[0] is None else {
                name: stats([item[name] for item in clean]) for name in clean[0] if name.startswith("group_macro_")},
            "eligible_checkpoints": sum(item["eligible"] for item in selected),
            "parameters": results[0]["parameters"],
            "latency_ms_mean_of_run_medians": stats([result["latency"]["median_ms"] for result in results]),
            "latency_scope": results[0]["latency"],
            "peak_gpu_memory_mib_max": max(result["training"]["peak_gpu_memory_bytes"] for result in results) / 2**20,
            "training_wall_seconds": stats([result["training"]["wall_seconds"] for result in results]),
            "training_wall_seconds_total": sum(result["training"]["wall_seconds"] for result in results),
            "rows": [{"seed": result["seed"], "selected_step": item["step"],
                      "eligible": item["eligible"], "development": item["development"],
                      "full_result": result["full_result"], "full_result_sha256": result["full_result_sha256"],
                      "checkpoint": item["path"], "checkpoint_sha256": item["sha256"],
                      "plan_sha256": result["training"]["plan_sha256"],
                      "initial_head_sha256": result["audit"]["initial_head_sha256"],
                      "backbone_sha256": result["audit"]["backbone_sha256"]}
                     for result, item in zip(results, selected)],
        }
    pairs = []
    for legacy, shared in zip(runs[MODES[0]], runs[MODES[1]]):
        verify_pair_identity(legacy, shared)
        first, second = (result["selected_checkpoint"] for result in (legacy, shared))
        a, b = first["development"]["primary"], second["development"]["primary"]
        for name in a:
            if "input_" in name and a[name] != b[name]:
                raise ValueError("Paired modes must see the same development input/target")
        both_eligible = first["eligible"] and second["eligible"]
        delta = b[primary_metric] - a[primary_metric]
        pairs.append({"seed": legacy["seed"], "both_eligible": both_eligible,
                      "primary_delta_shared_minus_legacy": delta,
                      "shared_improved": both_eligible and (delta < 0 if task == "sfpuel" else delta > 0),
                      "ssim_delta_shared_minus_legacy": None if task == "sfpuel" else
                          b["group_macro_ssim"] - a["group_macro_ssim"]})
    eligible_pairs = [pair for pair in pairs if pair["both_eligible"]]
    return {"primary_metric": primary_metric, "unit": "degrees" if task == "sfpuel" else "dB",
            "direction": "lower is better" if task == "sfpuel" else "higher is better",
            "paired_seeds": spec["paired_seeds"], "training_steps_per_run": spec["training"]["steps"],
            "data": runs[MODES[0]][0]["data"], "modes": by_mode,
            "paired": {"rows": pairs, "eligible_pairs": len(eligible_pairs),
                       "shared_improved_pairs": sum(pair["shared_improved"] for pair in pairs),
                       "primary_delta_shared_minus_legacy": stats([
                           pair["primary_delta_shared_minus_legacy"] for pair in eligible_pairs]),
                       "ssim_delta_shared_minus_legacy": None if task == "sfpuel" else stats([
                           pair["ssim_delta_shared_minus_legacy"] for pair in eligible_pairs])},
            "interpretation": "Means include selected diagnostic values if any run is ineligible; quality comparisons use eligible pairs only. Sample SD describes three-seed variability, not a statistical significance claim."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--run-root", type=Path)
    parser.add_argument("--task", choices=(*TASKS, "all"), default="all")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config_path = args.config.resolve(strict=True)
    if config_path.suffix != ".json":
        parser.error("Expected a JSON protocol")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    run_root = (args.run_root or Path(config["run_root"])).resolve(strict=True)
    ssd_runs = Path("/mnt/ssd/polycamera_offline/runs").resolve(strict=True)
    if not run_root.is_relative_to(ssd_runs):
        parser.error("Expected an SSD runs directory")
    output = args.output.resolve()
    if output.suffix != ".json" or not any(output.is_relative_to(root) for root in (
            ssd_runs, (REPO_ROOT / "polar_representation/evidence").resolve(strict=True))):
        parser.error("Write JSON evidence under the repository evidence or SSD runs directory")
    config_hash = text_sha256(config_path)
    hashes = code_hashes()
    tasks = TASKS if args.task == "all" else (args.task,)
    summaries = {}
    for task in tasks:
        spec = config["tasks"][task]
        fit, development = frozen_records(task, spec)
        training = {**config["training_common"], **spec["training"]}
        runs: dict[str, list[dict[str, Any]]] = {mode: [] for mode in MODES}
        for seed in spec["paired_seeds"]:
            plan = training_plan(task, fit, training, seed)
            plan_hash = hashlib.sha256(json.dumps(plan, separators=(",", ":")).encode()).hexdigest()
            for mode in MODES:
                path = (run_root / task / mode / f"seed_{seed}" / "result.json").resolve(strict=True)
                if not path.is_relative_to(run_root):
                    raise ValueError("Run result path escapes its root")
                runs[mode].append(audit_run(path, task, mode, seed, config, config_hash,
                                            plan_hash, development, hashes))
        summaries[task] = aggregate_task(task, runs, spec)
    result = {"experiment": "shared-encoder-k1-independent-development-summary-v1",
              "protocol": config["protocol"], "config": portable_path(config_path), "config_sha256": config_hash,
              "run_root": str(run_root), "completed_runs": sum(2 * len(config["tasks"][task]["paired_seeds"]) for task in tasks),
              "tasks": summaries, "code_sha256": {**hashes, "summarizer": text_sha256(Path(__file__))},
              "audit": {"full_budget_and_development_ids_verified": True,
                         "paired_head_initialization_and_sampling_verified": True,
                         "paired_visual_backbone_verified": True,
                         "selected_checkpoint_policy_and_hashes_verified": True,
                        "frozen_backbone_and_shared_frontend_updates_verified": True,
                        "public_test_observations_or_metrics_accessed": False},
              "claim_boundary": config["selection_boundary"]}
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, result)
    for task, summary in summaries.items():
        metric = summary["primary_metric"]
        legacy, shared = (summary["modes"][mode]["primary_metrics"][metric]["mean"] for mode in MODES)
        paired = summary["paired"]
        delta = paired["primary_delta_shared_minus_legacy"]
        print(f"{task}: legacy={legacy:.6f}, shared={shared:.6f} {summary['unit']}; "
              f"eligible paired delta={None if delta is None else delta['mean']}; "
              f"shared wins={paired['shared_improved_pairs']}/{paired['eligible_pairs']}")
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
