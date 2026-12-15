#!/usr/bin/env python3
"""Audit paired calibrated-simulation runs and report quality with residuals."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any

from run_simulation_physics_ablation import (
    DEFAULT_CONFIG, MODES, REPO_ROOT, TASKS, Record, code_hashes, compact_metrics,
    load_protocol, make_plan, plan_sha256, records_for_task, safe_child, selection,
    sha256, summarize_rows, text_sha256, write_json,
)


def stats(values: list[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Nonfinite experimental metric")
    return {"n": len(values), "mean": statistics.mean(values),
            "sample_sd": statistics.stdev(values) if len(values) > 1 else 0.0}


def portable_path(path: Path) -> str:
    resolved = path.resolve()
    return resolved.relative_to(REPO_ROOT).as_posix() if resolved.is_relative_to(REPO_ROOT) else str(resolved)


def expected_records(task: str, config: dict[str, Any], base: dict[str, Any],
                     smoke_steps: int | None) -> tuple[list[Record], list[Record], dict[str, Any]]:
    fit, development = records_for_task(task, config, base)
    training = dict(config["training"])
    if smoke_steps is not None:
        training.update(steps=smoke_steps, validation_steps=[smoke_steps], num_workers=0)
        groups = sorted({record.group for record in development})
        primary = [next(record for record in development if record.group == group and not record.is_clean)
                   for group in groups]
        clean = [next(record for record in development if record.group == group and record.is_clean)
                 for group in groups] if task == "dehaze" else []
        development = primary + clean
    return fit, development, training


def audit_run(path: Path, task: str, mode: str, seed: int, config: dict[str, Any],
              config_hash: str, hashes: dict[str, str], fit: list[Record],
              development: list[Record], training: dict[str, Any],
              smoke_steps: int | None = None) -> dict[str, Any]:
    result = json.loads(path.read_text(encoding="utf-8"))
    kind = "execution smoke only" if smoke_steps is not None else "paired calibrated-simulation training"
    if (result["task"], result["mode"], result["seed"], result["kind"], result["protocol"]) != (
            task, mode, seed, kind, config["protocol"]):
        raise ValueError(f"Run identity/budget kind mismatch: {path}")
    if result["config_sha256"] != config_hash or result["code_sha256"] != hashes:
        raise ValueError(f"Source or configuration hash mismatch: {path}")
    actual_training = result["training"]
    if any(actual_training[key] != value for key, value in training.items()):
        raise ValueError(f"Frozen training budget differs: {path}")
    expected_plan = plan_sha256(make_plan(task, fit, config, seed, training))
    if actual_training["plan_sha256"] != expected_plan:
        raise ValueError(f"Sampling plan does not replay the frozen seed: {path}")
    batch_hashes = actual_training["batch_data_hashes"]
    if (len(batch_hashes) != training["steps"] or any(len(value) != 64 for value in batch_hashes)
            or actual_training["observed_data_sha256"] != hashlib.sha256("".join(batch_hashes).encode()).hexdigest()):
        raise ValueError(f"Actual observation hashes/budget differ: {path}")
    coefficient = config["tasks"][task]["integrability_weight" if task == "geometry" else "formation_weight"]
    if result["weights"] != {**config["modes"][mode], "task_specific_coefficient": coefficient}:
        raise ValueError(f"Enabled loss coefficients differ: {path}")
    expected_components = {"task"}
    if config["modes"][mode]["measurement"]:
        expected_components.add("measurement")
    if config["modes"][mode]["task_physics"]:
        expected_components.add("task_physics")
    components = actual_training["mean_loss_components"]
    if set(components) != expected_components or any(not math.isfinite(value) or value < 0 for value in components.values()):
        raise ValueError(f"Logged loss components differ: {path}")
    development_plan = make_plan(task, development, config, seed, None)
    data = result["data"]
    if (data["fit_instances"] != len(fit) or data["development_instances"] != len(development)
            or data["development_ids"] != [entry.identifier for entry in development_plan]
            or data["development_plan_sha256"] != plan_sha256(development_plan)
            or data["public_test_accessed"] is not False or data["calibrated_synthetic_observations"] is not True):
        raise ValueError(f"Frozen data protocol differs: {path}")
    audit = result["audit"]
    if not all(audit[key] is True for key in (
            "backbone_unchanged", "backbone_gradients_absent", "finite_clipped_gradients",
            "frontend_nonzero_gradients", "frontend_updated")):
        raise ValueError(f"Frozen-backbone/gradient audit failed: {path}")
    for key in ("physical_probe_nonzero_gradients", "physical_probe_updated"):
        flags = audit[key]
        if len(flags) != 4 or (config["modes"][mode]["measurement"] and not all(flag is True for flag in flags)):
            raise ValueError(f"Measurement-supervised probes did not learn: {path}")
    history = result["history"]
    if [item["step"] for item in history] != training["validation_steps"]:
        raise ValueError(f"Incomplete scheduled development history: {path}")
    expected = {section: {record.identifier: record for record in development if record.is_clean == is_clean}
                for section, is_clean in (("primary", False), ("clean", True))}
    for item in history:
        for section, identifiers in expected.items():
            metrics = item["development"][section]
            if not identifiers:
                if metrics is not None:
                    raise ValueError(f"Unexpected clear subset: {path}")
                continue
            if metrics is None:
                raise ValueError(f"Missing development subset: {path}")
            rows = metrics["rows"]
            if len(rows) != len(identifiers) or {row["sample_id"] for row in rows} != set(identifiers):
                raise ValueError(f"Development instance identities differ: {path}")
            for row in rows:
                record = identifiers[row["sample_id"]]
                if row["group"] != record.group or row["is_clean"] != record.is_clean:
                    raise ValueError(f"Development grouping/clear labels differ: {path}")
                values = [value for key, value in row.items() if key not in ("sample_id", "group", "is_clean")]
                if not all(math.isfinite(value) for value in values):
                    raise ValueError(f"Nonfinite development metric: {path}")
            if metrics != summarize_rows(rows):
                raise ValueError(f"Instance/group metrics do not recompute from rows: {path}")
    if len({item["development"]["data_sha256"] for item in history}) != 1:
        raise ValueError(f"Development observations changed between scheduled evaluations: {path}")
    scored = [(selection(task, item["development"], config), item) for item in history]
    eligible = [item for item in scored if item[0][2]]
    (score, secondary, is_eligible), chosen = max(eligible or scored, key=lambda item: item[0][:2])
    selected = result["selected_checkpoint"]
    if (selected["step"], selected["score"], selected["secondary"], selected["eligible"]) != (
            chosen["step"], score, secondary, is_eligible):
        raise ValueError(f"Checkpoint does not follow the frozen quality/clear rule: {path}")
    if selected["development"] != compact_metrics(chosen["development"]):
        raise ValueError(f"Selected metrics differ from the recorded checkpoint history: {path}")
    checkpoint = safe_child(path.parent, "best.pt" if is_eligible else "diagnostic_best.pt")
    if Path(selected["path"]).resolve() != checkpoint or sha256(checkpoint) != selected["sha256"]:
        raise ValueError(f"Selected checkpoint path/hash differs: {path}")
    result["full_result"] = str(path)
    result["full_result_sha256"] = sha256(path)
    return result


def verify_pairs(runs: dict[str, list[dict[str, Any]]]) -> None:
    reference = runs[MODES[0]]
    for mode in MODES[1:]:
        if len(runs[mode]) != len(reference):
            raise ValueError("Missing paired seeds")
        for first, second in zip(reference, runs[mode]):
            if (first["seed"] != second["seed"] or first["parameters"] != second["parameters"]
                    or first["training"]["plan_sha256"] != second["training"]["plan_sha256"]
                    or first["training"]["batch_data_hashes"] != second["training"]["batch_data_hashes"]
                    or first["training"]["observed_data_sha256"] != second["training"]["observed_data_sha256"]
                    or first["data"] != second["data"]
                    or any(first["audit"][key] != second["audit"][key] for key in (
                        "initial_model_sha256", "initial_head_sha256", "backbone_sha256"))):
                raise ValueError("Paired modes differ in capacity, initialization or actual observations")
            for a, b in zip(first["history"], second["history"]):
                if a["step"] != b["step"] or a["development"]["data_sha256"] != b["development"]["data_sha256"]:
                    raise ValueError("Paired scheduled development observations differ")
                for section in ("primary", "clean"):
                    x, y = a["development"][section], b["development"][section]
                    if x is not None and any(x[key] != y[key] for key in x if "_input_" in key or "_gt_" in key):
                        raise ValueError("Paired input/ground-truth diagnostics differ")
    for results in runs.values():
        if any(result["parameters"] != results[0]["parameters"] for result in results):
            raise ValueError("Parameter counts differ across seeds")
        if len({result["history"][0]["development"]["data_sha256"] for result in results}) != 1:
            raise ValueError("Development observations differ across paired training seeds")


def reported_values(task: str, metrics: dict[str, Any]) -> dict[str, float]:
    prefix = "instance_macro_" if task == "geometry" else "group_macro_"
    primary = {key.removeprefix(prefix): value for key, value in metrics["primary"].items()
               if key.startswith(prefix) and "_input_" not in key and "_gt_" not in key}
    if metrics.get("clean") is not None:
        primary.update({f"clean_{key}": metrics["clean"][prefix + key] for key in ("psnr", "ssim")})
    return primary


def paired_comparison(task: str, first: list[dict[str, Any]], second: list[dict[str, Any]],
                      config: dict[str, Any], *, final_step: bool = False) -> dict[str, Any]:
    rows = []
    primary_metric = "mae" if task == "geometry" else "psnr"
    physical_metric = "curl_abs" if task == "geometry" else "formation_noise_normalized_rms"
    for a, b in zip(first, second):
        x = a["history"][-1]["development"] if final_step else a["selected_checkpoint"]["development"]
        y = b["history"][-1]["development"] if final_step else b["selected_checkpoint"]["development"]
        both_eligible = (selection(task, x, config)[2] and selection(task, y, config)[2]) if final_step else (
            a["selected_checkpoint"]["eligible"] and b["selected_checkpoint"]["eligible"])
        vx, vy = reported_values(task, x), reported_values(task, y)
        delta = {key: vy[key] - vx[key] for key in vx}
        rows.append({"seed": a["seed"], "both_eligible": both_eligible, "delta": delta,
                     "quality_improved": both_eligible and (delta[primary_metric] < 0 if task == "geometry" else delta[primary_metric] > 0),
                     "probe_residual_reduced": delta["probe_noise_normalized_rms"] < 0,
                     "task_physical_residual_reduced": delta[physical_metric] < 0})
    eligible = [row for row in rows if row["both_eligible"]]
    return {"from_mode": first[0]["mode"], "to_mode": second[0]["mode"],
            "scope": "fixed final budget" if final_step else "frozen quality-selected checkpoint",
            "delta_convention": "to minus from", "rows": rows, "eligible_pairs": len(eligible),
            "quality_improved_pairs": sum(row["quality_improved"] for row in rows),
            "probe_residual_reduced_pairs": sum(row["probe_residual_reduced"] for row in rows),
            "task_physical_residual_reduced_pairs": sum(row["task_physical_residual_reduced"] for row in rows),
            "all_pair_deltas_including_diagnostics": {key: stats([row["delta"][key] for row in rows]) for key in rows[0]["delta"]},
            "eligible_quality_pair_deltas": {key: stats([row["delta"][key] for row in eligible]) for key in rows[0]["delta"]}}


def metric_stats(task: str, metrics: list[dict[str, Any]]) -> dict[str, Any]:
    values = [reported_values(task, item) for item in metrics]
    return {key: stats([item[key] for item in values]) for key in values[0]}


def aggregate_task(task: str, runs: dict[str, list[dict[str, Any]]], config: dict[str, Any]) -> dict[str, Any]:
    verify_pairs(runs)
    modes = {}
    for mode, results in runs.items():
        selected = [result["selected_checkpoint"] for result in results]
        final = [result["history"][-1]["development"] for result in results]
        modes[mode] = {
            "selected_metrics": metric_stats(task, [item["development"] for item in selected]),
            "final_metrics": metric_stats(task, final),
            "eligible_selected_checkpoints": sum(item["eligible"] for item in selected),
            "eligible_final_checkpoints": sum(selection(task, item, config)[2] for item in final),
            "parameters": results[0]["parameters"],
            "training_wall_seconds": stats([result["training"]["wall_seconds"] for result in results]),
            "peak_gpu_memory_mib_max": max(result["training"]["peak_gpu_memory_mib"] or 0 for result in results),
            "mean_loss_components": {key: stats([result["training"]["mean_loss_components"][key] for result in results])
                                     for key in results[0]["training"]["mean_loss_components"]},
            "rows": [{"seed": result["seed"], "selected_step": item["step"], "eligible": item["eligible"],
                      "selected_metrics": reported_values(task, item["development"]),
                      "final_metrics": reported_values(task, last),
                      "full_result": result["full_result"], "full_result_sha256": result["full_result_sha256"],
                      "checkpoint": item["path"], "checkpoint_sha256": item["sha256"],
                      "initial_model_sha256": result["audit"]["initial_model_sha256"],
                      "initial_head_sha256": result["audit"]["initial_head_sha256"],
                      "plan_sha256": result["training"]["plan_sha256"],
                      "observed_data_sha256": result["training"]["observed_data_sha256"]}
                     for result, item, last in zip(results, selected, final)],
        }
    comparisons = [(MODES[0], mode) for mode in MODES[1:]] + [(MODES[1], MODES[2]), (MODES[2], MODES[3])]
    prefix = "instance_macro_" if task == "geometry" else "group_macro_"
    primary = runs[MODES[0]][0]["history"][0]["development"]["primary"]
    return {"primary_metric": "mae" if task == "geometry" else "psnr",
            "quality_unit": "degrees" if task == "geometry" else "linear-RGB dB",
            "aggregation": "instance macro" if task == "geometry" else "city macro",
            "data": {key: value for key, value in runs[MODES[0]][0]["data"].items() if key != "development_ids"},
            "input_and_truth_diagnostics": {key.removeprefix(prefix): value for key, value in primary.items()
                                             if key.startswith(prefix) and ("_input_" in key or "_gt_" in key)},
            "modes": modes,
            "paired_comparisons": [paired_comparison(task, runs[first], runs[second], config) for first, second in comparisons],
            "final_all_losses_vs_task_only": paired_comparison(task, runs[MODES[0]], runs[MODES[3]], config, final_step=True),
            "interpretation": "All-mode means and all-pair deltas retain ineligible diagnostic checkpoints. Only eligible pairs support quality claims. Physical residuals use those same checkpoints, with the fixed final budget reported separately. Three-seed sample SD is descriptive, not a significance claim."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--run-root", type=Path)
    parser.add_argument("--task", choices=(*TASKS, "all"), default="all")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke-steps", type=int)
    args = parser.parse_args()
    config, base = load_protocol(args.config)
    if args.smoke_steps is not None and not 3 <= args.smoke_steps <= 10:
        parser.error("Execution smoke uses 3--10 steps")
    root = (args.run_root or Path(config["run_root"])).resolve(strict=True)
    ssd_runs = Path("/mnt/ssd/polycamera_offline/runs").resolve(strict=True)
    if not root.is_relative_to(ssd_runs):
        parser.error("Read complete runs/checkpoints from the SSD runs directory")
    if args.smoke_steps is not None:
        root = safe_child(root, f"execution_smoke_{args.smoke_steps}")
    output = args.output.resolve()
    evidence = (REPO_ROOT / "polar_representation/evidence").resolve(strict=True)
    if output.suffix != ".json" or not any(output.is_relative_to(parent) for parent in (ssd_runs, evidence)):
        parser.error("Write JSON summaries under SSD runs or repository evidence")
    if args.smoke_steps is not None and not output.is_relative_to(root):
        parser.error("Keep execution smoke summaries with the smoke runs")
    config_path = args.config.resolve(strict=True)
    config_hash, hashes = text_sha256(config_path), code_hashes()
    seeds = config["paired_seeds"][:1] if args.smoke_steps is not None else config["paired_seeds"]
    tasks = TASKS if args.task == "all" else (args.task,)
    summaries = {}
    for task in tasks:
        fit, development, training = expected_records(task, config, base, args.smoke_steps)
        runs: dict[str, list[dict[str, Any]]] = {mode: [] for mode in MODES}
        for seed in seeds:
            for mode in MODES:
                path = safe_child(root, f"{task}/{mode}/seed_{seed}/result.json")
                runs[mode].append(audit_run(path, task, mode, seed, config, config_hash, hashes,
                                            fit, development, training, args.smoke_steps))
        summaries[task] = aggregate_task(task, runs, config)
    result = {"experiment": "calibrated-simulation-physics-summary-v1", "protocol": config["protocol"],
              "kind": "execution smoke audit only" if args.smoke_steps is not None else "full-budget paired physical-loss ablation",
              "config": portable_path(config_path), "config_sha256": config_hash,
              "base_protocol_sha256": config["base_protocol_sha256"], "run_root": str(root),
              "completed_runs": len(tasks) * len(MODES) * len(seeds), "paired_seeds": seeds,
              "code_sha256": {**hashes, "summarizer": text_sha256(Path(__file__))}, "tasks": summaries,
              "audit": {"full_scheduled_budget_and_development_ids_verified": True,
                        "actual_paired_observation_hashes_verified": True,
                        "identical_model_and_head_initialization_verified": True,
                        "identical_capacity_across_modes_verified": True,
                        "frozen_backbone_and_probe_frontend_updates_verified": True,
                        "instance_city_aggregation_recomputed": True,
                        "checkpoint_policy_and_file_hashes_verified": True,
                        "public_test_observations_or_metrics_accessed": False},
              "claim_boundary": config["selection_boundary"]}
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, result)
    for task, summary in summaries.items():
        metric = summary["primary_metric"]
        for mode in MODES:
            values = summary["modes"][mode]
            print(f"{task}/{mode}: {metric}={values['selected_metrics'][metric]['mean']:.6f}; "
                  f"eligible={values['eligible_selected_checkpoints']}/{len(seeds)}")
        paired = summary["paired_comparisons"][2]
        print(f"{task}: all-loss quality wins={paired['quality_improved_pairs']}/{paired['eligible_pairs']}; "
              f"probe residual reductions={paired['probe_residual_reduced_pairs']}/{len(seeds)}")
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
