#!/usr/bin/env python3
"""Train the frozen calibrated-simulation physical-loss ablation matrix."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import time
from typing import Any

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset, Subset

from polrep.calibrated_simulation import geometry_scene, scattering_scene, sensor_response
from polrep.frozen_transfer import parameter_counts, state_dict_sha256
from polrep.physics_regularization import (
    analyzer_residual, formation_loss, formation_stokes, integrability_loss,
    measurement_diagnostics, measurement_loss, perspective_curl, sample_average,
)
from polrep.polar_encoder import PolarEncoderOutput
from polrep.polar_input import PolarInputAdapter, PolarimetricBatch
from polrep.polar_set import PolarimetricFrameSet
from run_shared_encoder_k1 import (
    Record, build_model, crop_origin, frozen_records, image_metrics, move_batch,
    safe_child, sha256, stable_seed, text_sha256, training_plan, write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "polar_representation/configs/simulation_physics_ablation_v1.json"
TASKS = ("geometry", "dehaze")
MODES = ("task_only", "measurement", "measurement_noise", "measurement_noise_task")
CODE_FILES = {
    "runner": "polar_representation/scripts/run_simulation_physics_ablation.py",
    "package_init": "polar_representation/src/polrep/__init__.py",
    "geometry": "polar_representation/src/polrep/geometry.py",
    "measurement": "polar_representation/src/polrep/measurement.py",
    "physics": "polar_representation/src/polrep/physics.py",
    "analytic_sfp": "polar_representation/src/polrep/sfp.py",
    "synthetic_generator": "polar_representation/src/polrep/dehaze_synthetic.py",
    "simulator": "polar_representation/src/polrep/calibrated_simulation.py",
    "losses": "polar_representation/src/polrep/physics_regularization.py",
    "encoder": "polar_representation/src/polrep/polar_encoder.py",
    "input": "polar_representation/src/polrep/polar_input.py",
    "set_frontend": "polar_representation/src/polrep/polar_set.py",
    "constraints": "polar_representation/src/polrep/polar_constraints.py",
    "audit_helpers": "polar_representation/src/polrep/frozen_transfer.py",
    "restoration_head": "polar_representation/src/polrep/pilot.py",
    "normal_head": "polar_representation/scripts/run_sfpuel_attribution.py",
    "base_runner": "polar_representation/scripts/run_shared_encoder_k1.py",
}


def code_hashes() -> dict[str, str]:
    return {key: text_sha256(safe_child(REPO_ROOT, path)) for key, path in CODE_FILES.items()}


def load_protocol(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    path = path.resolve(strict=True)
    if not path.is_relative_to(REPO_ROOT) or path.suffix != ".json":
        raise ValueError("Use an existing repository JSON protocol")
    config = json.loads(path.read_text(encoding="utf-8"))
    if config["protocol"] != "calibrated-simulation-physics-ablation-v1" or tuple(config["modes"]) != MODES:
        raise ValueError("Unexpected physical-ablation protocol/modes")
    seeds = config["paired_seeds"]
    if (tuple(config["tasks"]) != TASKS or len(seeds) != 3 or len(set(seeds)) != 3
            or any(type(seed) is not int or not 0 <= seed < 2**32 for seed in seeds)):
        raise ValueError("Expected two tasks and three paired seeds")
    base_path = safe_child(REPO_ROOT, config["base_protocol"])
    if text_sha256(base_path) != config["base_protocol_sha256"]:
        raise ValueError("Frozen base protocol changed")
    base = json.loads(base_path.read_text(encoding="utf-8"))
    if base["head_width"] != 64 or base["encoder"]["fusion_mode"] != "physics_gate":
        raise ValueError("Use the original heads and shared encoder")
    steps = int(config["training"]["steps"])
    scheduled = config["training"]["validation_steps"]
    if (steps <= 0 or not scheduled or scheduled != sorted(set(scheduled))
            or any(type(step) is not int or not 0 < step <= steps for step in scheduled)
            or scheduled[-1] != steps):
        raise ValueError("The full budget must have a final scheduled evaluation")
    if config["training"]["optimizer"] != "AdamW" or config["training"]["precision"] != "bfloat16":
        raise ValueError("Unexpected optimizer/precision")
    if (config["tasks"]["dehaze"]["source_task"] != "cityscapes"
            or not 0 < config["tasks"]["dehaze"]["clean_sampling_probability"] < 1):
        raise ValueError("Use the frozen Cityscapes source and clean mixture")
    expected_modes = {
        "task_only": {"measurement": 0.0, "noise_weighted": False, "task_physics": 0.0},
        "measurement": {"measurement": 0.001, "noise_weighted": False, "task_physics": 0.0},
        "measurement_noise": {"measurement": 0.001, "noise_weighted": True, "task_physics": 0.0},
        "measurement_noise_task": {"measurement": 0.001, "noise_weighted": True, "task_physics": 1.0},
    }
    if config["modes"] != expected_modes:
        raise ValueError("Physical-loss modes differ from the frozen ablation")
    return config, base


@dataclass(frozen=True)
class Entry:
    identifier: str
    crop_seed: int
    simulation_seed: int
    is_clean: bool = False


def plan_sha256(plan: list[Entry]) -> str:
    return hashlib.sha256(json.dumps([asdict(entry) for entry in plan], separators=(",", ":")).encode()).hexdigest()


def records_for_task(task: str, config: dict[str, Any], base: dict[str, Any]) -> tuple[list[Record], list[Record]]:
    spec = config["tasks"][task]
    if task == "geometry":
        families = spec["families"]
        fit = [Record(f"geometry/fit/{index:06d}", families[index % len(families)])
               for index in range(int(spec["fit_instances"]))]
        development = [Record(f"geometry/development/{index:06d}", families[index % len(families)])
                       for index in range(int(spec["development_instances"]))]
    else:
        fit, development = frozen_records("cityscapes", base["tasks"]["cityscapes"])
        if len(fit) != spec["fit_instances"] or len(development) != spec["development_degraded_instances"]:
            raise ValueError("Unexpected frozen Cityscapes counts")
        grouped: dict[str, list[Record]] = defaultdict(list)
        for record in development:
            grouped[record.group].append(record)
        clear = [Record(record.identifier + "::clear", record.group, record.source, is_clean=True)
                 for group in sorted(grouped)
                 for record in sorted(grouped[group], key=lambda item: item.identifier)[:spec["development_clear_per_city"]]]
        if len(clear) != len(grouped) * spec["development_clear_per_city"]:
            raise ValueError("Insufficient clear-preservation development references")
        development = development + clear
    if {record.identifier.split("::")[0] for record in fit} & {record.identifier.split("::")[0] for record in development}:
        raise ValueError("Simulation source instances overlap fit/development")
    return fit, development


def make_plan(task: str, records: list[Record], config: dict[str, Any], seed: int,
              training: dict[str, Any] | None) -> list[Entry]:
    spec = config["tasks"][task]
    if training is None:
        return [Entry(record.identifier, 0, stable_seed(spec["development_seed"], record.identifier), record.is_clean)
                for record in records]
    if task == "dehaze":
        plan = training_plan("cityscapes", records, training, seed)
        probability = float(spec["clean_sampling_probability"])
        return [Entry(identifier, crop, simulation,
                      stable_seed(simulation, "clean-mixture") / 2**32 < probability)
                for identifier, crop, simulation in plan]
    rng = random.Random(seed)
    return [Entry(records[rng.randrange(len(records))].identifier, 0, rng.randrange(2**32))
            for _ in range(int(training["steps"]) * int(training["batch_size"]))]


class SimulationDataset(Dataset):
    def __init__(self, task: str, records: list[Record], config: dict[str, Any], seed: int,
                 training: dict[str, Any] | None = None) -> None:
        self.task, self.config, self.training = task, config, training
        self.spec = config["tasks"][task]
        self.size = int(config["training"]["size"])
        self.records = {record.identifier: record for record in records}
        self.plan = make_plan(task, records, config, seed, training)

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        entry = self.plan[index]
        record = self.records[entry.identifier]
        if self.task == "geometry":
            shape_seed = stable_seed(self.spec["fit_seed"] if self.training is not None else
                                     self.spec["development_seed"], entry.identifier + ":shape")
            fields = geometry_scene(self.size, self.spec, self.config["sensor"], shape_seed,
                                    entry.simulation_seed, record.group)
        else:
            with np.load(record.source, allow_pickle=False) as archive:
                image = np.array(archive["image"], copy=True)
                reference = np.array(archive["transmittance"], copy=True)
            if image.ndim != 3 or image.shape[2] != 3 or image.shape[:2] != reference.shape:
                raise ValueError("Invalid frozen Cityscapes source arrays")
            top, left = crop_origin(tuple(reference.shape), (self.size, self.size),
                                    entry.crop_seed if self.training is not None else None)
            selection = (slice(top, top + self.size), slice(left, left + self.size))
            fields = scattering_scene(image[selection].astype(np.float32) / 255,
                                      reference[selection].astype(np.float32) / 255,
                                      self.config["sensor"], entry.simulation_seed, is_clean=entry.is_clean)
        result = {key: torch.from_numpy(np.ascontiguousarray(value)).float() for key, value in fields.items()}
        return {**result, "sample_id": entry.identifier, "group": record.group, "is_clean": entry.is_clean}


class SimulationModel(nn.Module):
    def __init__(self, task: str, encoder: nn.Module, head: nn.Module, response: torch.Tensor) -> None:
        super().__init__()
        self.task, self.encoder, self.head = task, encoder, head
        self.adapter = PolarInputAdapter()
        self.register_buffer("response", response)

    def train(self, mode: bool = True) -> SimulationModel:
        super().train(mode)
        self.encoder.backbone.eval()
        return self

    def forward_with_evidence(self, batch: dict[str, Any]) -> tuple[torch.Tensor, PolarimetricBatch, PolarEncoderOutput]:
        observation = self.adapter.from_analyzers(
            batch["angles"], response=self.response, variance=batch["variance"], valid=batch["valid"],
            appearance=batch["appearance"], view_rays=batch.get("view_rays"),
        )
        encoded = self.encoder.forward_with_physics(PolarimetricFrameSet((observation,)))
        prediction = self.head(encoded.features, tuple(batch["appearance"].shape[-2:]))
        if self.task == "dehaze":
            prediction = (batch["appearance"] + prediction).clamp(0, 1)
        else:
            with torch.autocast(device_type=prediction.device.type, enabled=False):
                prediction = F.normalize(prediction.float(), dim=1, eps=1e-6)
        return prediction, observation, encoded

    def forward(self, batch: dict[str, Any]) -> torch.Tensor:
        return self.forward_with_evidence(batch)[0]


def build_simulation_model(task: str, config: dict[str, Any], base: dict[str, Any],
                           seed: int, device: torch.device) -> SimulationModel:
    old = build_model("sfpuel" if task == "geometry" else "cityscapes", "shared_k1", base, seed, device)
    return SimulationModel(task, old.encoder, old.head, torch.from_numpy(sensor_response(config["sensor"]))).to(device)


def batch_digest(batch: dict[str, Any]) -> str:
    digest = hashlib.sha256()
    for key in sorted(batch):
        value = batch[key]
        digest.update(key.encode())
        if isinstance(value, torch.Tensor):
            array = value.detach().cpu().contiguous().numpy()
            digest.update(str((array.shape, array.dtype)).encode())
            digest.update(array.tobytes())
        else:
            digest.update(json.dumps(value, sort_keys=True).encode())
    return digest.hexdigest()


def summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    fields = [key for key in rows[0] if key not in ("sample_id", "group", "is_clean")]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row["group"]].append(row)
    grouped = {group: {key: float(np.mean([row[key] for row in values])) for key in fields}
               for group, values in sorted(groups.items())}
    return {"samples": len(rows), "groups": len(groups), "rows": rows, "per_group": grouped,
            **{f"instance_macro_{key}": float(np.mean([row[key] for row in rows])) for key in fields},
            **{f"group_macro_{key}": float(np.mean([values[key] for values in grouped.values()])) for key in fields}}


def compact_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    return {section: None if values is None else
            {key: value for key, value in values.items() if key not in ("rows", "per_group")}
            for section, values in metrics.items() if section in ("primary", "clean")}


def evaluate(model: SimulationModel, loader: DataLoader, device: torch.device) -> dict[str, Any]:
    rows, clear_rows, data_hash = [], [], hashlib.sha256()
    model.eval()
    with torch.inference_mode():
        for raw in loader:
            data_hash.update(batch_digest(raw).encode())
            batch = move_batch(raw, device)
            with torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
                prediction, observation, encoded = model.forward_with_evidence(batch)
            prediction = prediction.float()
            diagnostics = measurement_diagnostics(encoded.physical_stokes, observation, per_sample=True)
            if model.task == "geometry":
                cosine = (prediction * batch["target"]).sum(dim=1).clamp(-1, 1)
                angle = torch.rad2deg(torch.acos(cosine))
                mask = batch["mask"][:, 0]
                diagnostics.update(mae=sample_average(angle, mask), rmse=sample_average(angle.square(), mask).sqrt())
                curl, support = perspective_curl(prediction, batch["intrinsics"], batch["mask"])
                gt_curl, _ = perspective_curl(batch["target"], batch["intrinsics"], batch["mask"])
                diagnostics.update(curl_abs=sample_average(curl.abs(), support),
                                   gt_curl_abs=sample_average(gt_curl.abs(), support))
            else:
                formed = formation_stokes(prediction, batch["clean_qu"], batch["transmission"], batch["backscatter"])
                residual, support = analyzer_residual(formed, observation, noise_weighted=True)
                gt_residual, _ = analyzer_residual(batch["true_stokes"], observation, noise_weighted=True)
                diagnostics.update(formation_noise_normalized_rms=sample_average(residual.square(), support).sqrt(),
                                   gt_formation_noise_normalized_rms=sample_average(gt_residual.square(), support).sqrt())
            values = {key: value.cpu().tolist() for key, value in diagnostics.items()}
            for index, identifier in enumerate(batch["sample_id"]):
                row = {"sample_id": identifier, "group": batch["group"][index],
                       "is_clean": bool(batch["is_clean"][index]),
                       **{key: values[key][index] for key in values}}
                if model.task == "dehaze":
                    target_np = batch["target"][index].permute(1, 2, 0).cpu().numpy()
                    row["psnr"], row["ssim"] = image_metrics(prediction[index].permute(1, 2, 0).cpu().numpy(), target_np)
                    row["input_psnr"], row["input_ssim"] = image_metrics(
                        batch["appearance"][index].permute(1, 2, 0).cpu().numpy(), target_np)
                (clear_rows if row["is_clean"] else rows).append(row)
    return {"primary": summarize_rows(rows), "clean": summarize_rows(clear_rows),
            "data_sha256": data_hash.hexdigest()}


def selection(task: str, metrics: dict[str, Any], config: dict[str, Any]) -> tuple[float, float, bool]:
    primary = metrics["primary"]
    if task == "geometry":
        return -primary["instance_macro_mae"], -primary["instance_macro_rmse"], True
    clean = metrics["clean"]
    eligible = clean is not None and clean["group_macro_psnr"] >= config["tasks"][task]["clean_minimum_psnr"]
    return primary["group_macro_psnr"], primary["group_macro_ssim"], eligible


def training_loss(task: str, mode: str, prediction: torch.Tensor, observation: PolarimetricBatch,
                  encoded: PolarEncoderOutput, batch: dict[str, Any], config: dict[str, Any]) -> tuple[torch.Tensor, dict[str, float]]:
    weights, spec = config["modes"][mode], config["tasks"][task]
    if task == "geometry":
        cosine = 1 - (prediction.float() * batch["target"]).sum(dim=1).clamp(-1, 1)
        supervised = (cosine * batch["mask"][:, 0]).sum() / batch["mask"].sum().clamp_min(1)
    else:
        supervised = F.mse_loss(prediction.float(), batch["target"]) + 0.1 * F.l1_loss(prediction.float(), batch["target"])
    loss, log = supervised, {"task": float(supervised.detach())}
    if weights["measurement"]:
        measured = measurement_loss(encoded.physical_stokes, observation, noise_weighted=weights["noise_weighted"])
        loss = loss + weights["measurement"] * measured
        log["measurement"] = float(measured.detach())
    if weights["task_physics"]:
        if task == "geometry":
            physical = integrability_loss(prediction, batch["intrinsics"], batch["mask"])
            coefficient = spec["integrability_weight"]
        else:
            physical = formation_loss(prediction, observation, batch["clean_qu"], batch["transmission"], batch["backscatter"])
            coefficient = spec["formation_weight"]
        loss = loss + weights["task_physics"] * coefficient * physical
        log["task_physics"] = float(physical.detach())
    return loss, log


def run_one(task: str, mode: str, seed: int, config: dict[str, Any], base: dict[str, Any],
             config_hash: str, root: Path, device: torch.device, smoke_steps: int | None) -> dict[str, Any]:
    training = dict(config["training"])
    fit, development = records_for_task(task, config, base)
    if smoke_steps is not None:
        training.update(steps=smoke_steps, validation_steps=[smoke_steps], num_workers=0)
        development = [record for group in sorted({item.group for item in development})
                       for record in [next(item for item in development if item.group == group and not item.is_clean)]]
        if task == "dehaze":
            _, full_development = records_for_task(task, config, base)
            development += [next(item for item in full_development if item.group == group and item.is_clean)
                            for group in sorted({item.group for item in development})]
    train_set = SimulationDataset(task, fit, config, seed, training)
    development_set = SimulationDataset(task, development, config, seed)
    plan_hash, development_plan_hash = plan_sha256(train_set.plan), plan_sha256(development_set.plan)
    run_dir = root / task / mode / f"seed_{seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    hashes = code_hashes()
    result_path, last_path = run_dir / "result.json", run_dir / "last.pt"
    if result_path.exists():
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if (result["config_sha256"] != config_hash or result["code_sha256"] != hashes
                or result["training"]["plan_sha256"] != plan_hash):
            raise ValueError("Completed run provenance differs; do not overwrite it")
        print(f"already complete: {task}/{mode}/{seed}", flush=True)
        return result
    torch.manual_seed(seed)
    random.seed(seed)
    np.random.seed(seed)
    model = build_simulation_model(task, config, base, seed, device)
    initial_model, initial_head = state_dict_sha256(model), state_dict_sha256(model.head)
    backbone_initial = state_dict_sha256(model.encoder.backbone)
    frontend_initial = state_dict_sha256(model.encoder.set_frontend)
    probe_initial = [state_dict_sha256(fusion.physical_probe) for fusion in model.encoder.fusions]
    trainable = [parameter for parameter in model.parameters() if parameter.requires_grad]
    optimizer = torch.optim.AdamW(trainable, lr=config["tasks"][task]["learning_rate"],
                                  weight_decay=training["weight_decay"])
    steps, warmup = training["steps"], training["warmup_steps"]

    def schedule(step: int) -> float:
        if step < warmup:
            return max(step, 1) / warmup
        return 0.5 * (1 + math.cos(math.pi * min((step - warmup) / max(steps - warmup, 1), 1)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, schedule)
    start_step, previous_wall, history, data_hashes = 0, 0.0, [], []
    best_any, best_eligible, frontend_gradient_seen = None, None, False
    probe_gradient_seen = [False] * len(model.encoder.fusions)
    loss_log_sums: dict[str, float] = defaultdict(float)
    previous_peak_memory = 0.0
    if last_path.exists():
        saved = torch.load(last_path, map_location=device, weights_only=True)
        if (saved["config_sha256"] != config_hash or saved["code_sha256"] != hashes
                or saved["plan_sha256"] != plan_hash or saved["initial_model_sha256"] != initial_model):
            raise ValueError("Partial run provenance differs")
        model.load_state_dict(saved["model"])
        optimizer.load_state_dict(saved["optimizer"])
        scheduler.load_state_dict(saved["scheduler"])
        start_step, previous_wall = saved["step"], saved["wall_seconds"]
        history, data_hashes = saved["history"], saved["data_hashes"]
        best_any, best_eligible = saved["best_any"], saved["best_eligible"]
        frontend_gradient_seen = saved["frontend_gradient_seen"]
        probe_gradient_seen = saved["probe_gradient_seen"]
        loss_log_sums.update(saved["loss_log_sums"])
        previous_peak_memory = saved["peak_gpu_memory_mib"]
        torch.set_rng_state(saved["torch_rng"].cpu())
        if device.type == "cuda":
            torch.cuda.set_rng_state_all([state.cpu() for state in saved["cuda_rng"]])
    options = {"num_workers": training["num_workers"], "pin_memory": device.type == "cuda",
               "persistent_workers": training["num_workers"] > 0}
    train_loader = DataLoader(Subset(train_set, range(start_step * training["batch_size"], len(train_set))),
                              batch_size=training["batch_size"], shuffle=False, drop_last=True,
                              generator=torch.Generator().manual_seed(seed + 1), **options)
    development_loader = DataLoader(development_set, batch_size=8, shuffle=False,
                                    generator=torch.Generator().manual_seed(seed + 2), **options)
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    started = time.perf_counter()
    model.train()
    print(f"training {task}/{mode}/{seed}: {steps} steps", flush=True)
    for step, raw in enumerate(train_loader, start=start_step + 1):
        data_hashes.append(batch_digest(raw))
        batch = move_batch(raw, device)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
            prediction, observation, encoded = model.forward_with_evidence(batch)
            loss, log = training_loss(task, mode, prediction, observation, encoded, batch, config)
        loss.backward()
        for key, value in log.items():
            loss_log_sums[key] += value
        if not frontend_gradient_seen:
            gradients = [parameter.grad.detach().abs().max() for parameter in model.encoder.set_frontend.parameters()
                         if parameter.grad is not None]
            frontend_gradient_seen = bool(gradients and torch.stack(gradients).max() > 0)
        for index, fusion in enumerate(model.encoder.fusions):
            if not probe_gradient_seen[index]:
                gradients = [parameter.grad.detach().abs().max() for parameter in fusion.physical_probe.parameters()
                             if parameter.grad is not None]
                probe_gradient_seen[index] = bool(gradients and torch.stack(gradients).max() > 0)
        torch.nn.utils.clip_grad_norm_(trainable, training["gradient_clip_norm"], error_if_nonfinite=True)
        optimizer.step()
        scheduler.step()
        if step % 100 == 0 or step == steps:
            print(f"{task}/{mode}/{seed} step={step} loss={float(loss.detach()):.6f} components={log}", flush=True)
        if step in training["validation_steps"]:
            metrics = evaluate(model, development_loader, device)
            score, secondary, eligible = selection(task, metrics, config)
            item = {"step": step, "score": score, "secondary": secondary, "eligible": eligible}
            history.append({"step": step, "development": metrics})
            checkpoint = {"model": model.state_dict(), "step": step, "development": metrics,
                          "config": config, "config_sha256": config_hash, "task": task, "mode": mode, "seed": seed}
            if best_any is None or (score, secondary) > (best_any["score"], best_any["secondary"]):
                best_any = item
                torch.save(checkpoint, run_dir / "diagnostic_best.pt")
            if eligible and (best_eligible is None or (score, secondary) > (best_eligible["score"], best_eligible["secondary"])):
                best_eligible = item
                torch.save(checkpoint, run_dir / "best.pt")
            wall = previous_wall + time.perf_counter() - started
            torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(), "scheduler": scheduler.state_dict(),
                        "step": step, "wall_seconds": wall, "history": history, "data_hashes": data_hashes,
                         "best_any": best_any, "best_eligible": best_eligible, "frontend_gradient_seen": frontend_gradient_seen,
                         "probe_gradient_seen": probe_gradient_seen, "loss_log_sums": dict(loss_log_sums),
                         "peak_gpu_memory_mib": max(previous_peak_memory, torch.cuda.max_memory_allocated(device) / 2**20)
                         if device.type == "cuda" else 0.0,
                        "config_sha256": config_hash, "code_sha256": hashes, "plan_sha256": plan_hash,
                        "initial_model_sha256": initial_model, "torch_rng": torch.get_rng_state(),
                        "cuda_rng": torch.cuda.get_rng_state_all() if device.type == "cuda" else []}, last_path)
            write_json(run_dir / "progress.json", {"step": step, "steps": steps, "development": compact_metrics(metrics),
                                                   "best_any": best_any, "best_eligible": best_eligible})
            print(f"development {task}/{mode}/{seed} step={step} primary={-score if task == 'geometry' else score:.5f}, eligible={eligible}", flush=True)
            model.train()
    wall = previous_wall + time.perf_counter() - started
    if best_any is None or len(data_hashes) != steps:
        raise RuntimeError("Incomplete training/evaluation budget")
    if (state_dict_sha256(model.encoder.backbone) != backbone_initial
            or any(parameter.grad is not None for parameter in model.encoder.backbone.parameters())):
        raise RuntimeError("Frozen visual backbone changed or received gradients")
    if not frontend_gradient_seen or state_dict_sha256(model.encoder.set_frontend) == frontend_initial:
        raise RuntimeError("Set frontend did not learn")
    probe_updated = [state_dict_sha256(fusion.physical_probe) != initial
                     for fusion, initial in zip(model.encoder.fusions, probe_initial)]
    if config["modes"][mode]["measurement"] and not all(probe_gradient_seen + probe_updated):
        raise RuntimeError("Measurement-supervised physical probes did not learn")
    selected = best_eligible or best_any
    selected_path = run_dir / ("best.pt" if best_eligible is not None else "diagnostic_best.pt")
    selected_state = torch.load(selected_path, map_location=device, weights_only=True)
    result = {"experiment": "calibrated-simulation-physics-run-v1", "protocol": config["protocol"],
              "kind": "execution smoke only" if smoke_steps is not None else "paired calibrated-simulation training",
              "task": task, "mode": mode, "seed": seed, "config_sha256": config_hash, "code_sha256": hashes,
              "weights": {**config["modes"][mode], "task_specific_coefficient": config["tasks"][task].get(
                  "integrability_weight", config["tasks"][task].get("formation_weight"))},
              "training": {**training, "plan_sha256": plan_hash, "observed_data_sha256": hashlib.sha256(
                  "".join(data_hashes).encode()).hexdigest(), "batch_data_hashes": data_hashes,
                   "wall_seconds": wall, "peak_gpu_memory_mib": torch.cuda.max_memory_allocated(device) / 2**20
                   if device.type == "cuda" else None,
                   "mean_loss_components": {key: value / steps for key, value in loss_log_sums.items()}},
              "data": {"fit_instances": len(fit), "development_instances": len(development),
                       "development_plan_sha256": development_plan_hash,
                       "development_ids": [entry.identifier for entry in development_set.plan],
                       "public_test_accessed": False, "calibrated_synthetic_observations": True},
              "parameters": parameter_counts({"encoder": model.encoder, "head": model.head}),
              "audit": {"initial_model_sha256": initial_model, "initial_head_sha256": initial_head,
                        "backbone_sha256": backbone_initial, "backbone_unchanged": True,
                        "backbone_gradients_absent": True, "frontend_nonzero_gradients": frontend_gradient_seen,
                         "frontend_updated": True, "finite_clipped_gradients": True},
              "history": history, "selected_checkpoint": {**selected, "path": str(selected_path),
                   "sha256": sha256(selected_path), "development": compact_metrics(selected_state["development"])},
              "environment": {"torch": torch.__version__, "cuda": torch.version.cuda,
                              "gpu": torch.cuda.get_device_name(device) if device.type == "cuda" else None},
               "claim_boundary": config["selection_boundary"]}
    if device.type == "cuda":
        result["training"]["peak_gpu_memory_mib"] = max(previous_peak_memory, result["training"]["peak_gpu_memory_mib"])
    result["audit"].update(physical_probe_nonzero_gradients=probe_gradient_seen, physical_probe_updated=probe_updated)
    write_json(result_path, result)
    print(f"wrote {result_path}", flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--task", choices=(*TASKS, "all"), default="all")
    parser.add_argument("--mode", choices=(*MODES, "all"), default="all")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--run-root", type=Path)
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--smoke-steps", type=int)
    args = parser.parse_args()
    config, base = load_protocol(args.config)
    torch.set_num_threads(1)
    torch.set_float32_matmul_precision("highest")
    if args.device == "cuda":
        if not torch.cuda.is_available():
            parser.error("CUDA unavailable")
        torch.backends.cudnn.allow_tf32 = False
    tasks = TASKS if args.task == "all" else (args.task,)
    if args.audit_only:
        audit = {}
        for task in tasks:
            fit, development = records_for_task(task, config, base)
            sample = SimulationDataset(task, development, config, config["paired_seeds"][0])[0]
            audit[task] = {"fit_instances": len(fit), "development_instances": len(development),
                           "fields": {key: list(value.shape) for key, value in sample.items() if isinstance(value, torch.Tensor)},
                           "public_test_accessed": False}
        print(json.dumps(audit, indent=2))
        return
    if args.smoke_steps is not None and not 3 <= args.smoke_steps <= 10:
        parser.error("Execution smoke uses 3--10 steps")
    seeds = config["paired_seeds"]
    if args.seed is not None:
        if args.seed not in seeds:
            parser.error("Seed outside frozen protocol")
        seeds = [args.seed]
    elif args.smoke_steps is not None:
        seeds = seeds[:1]
    root = (args.run_root or Path(config["run_root"])).resolve()
    if not root.is_relative_to(Path("/mnt/ssd/polycamera_offline/runs").resolve(strict=True)):
        parser.error("Keep complete runs/checkpoints in the SSD run directory")
    if args.smoke_steps is not None:
        root = root / f"execution_smoke_{args.smoke_steps}"
    root.mkdir(parents=True, exist_ok=True)
    protocol_path = root / "protocol.json"
    if protocol_path.exists() and json.loads(protocol_path.read_text(encoding="utf-8")) != config:
        parser.error("Output directory has a different frozen protocol")
    write_json(protocol_path, config)
    for task in tasks:
        for seed in seeds:
            for mode in MODES if args.mode == "all" else (args.mode,):
                run_one(task, mode, seed, config, base, text_sha256(args.config.resolve(strict=True)), root,
                        torch.device(args.device), args.smoke_steps)


if __name__ == "__main__":
    main()
