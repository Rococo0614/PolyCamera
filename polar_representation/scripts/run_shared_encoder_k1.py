#!/usr/bin/env python3
"""Train paired K=1 legacy/shared encoders on frozen existing development data."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import random
import re
import time
from typing import Any

import numpy as np
from skimage.metrics import structural_similarity
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset, Subset

from polrep.dehaze_synthetic import adapter_input, synthesize_polarized_haze
from polrep.frozen_transfer import parameter_counts, state_dict_sha256
from polrep.pilot import MitB0PolarRestoration, capacity_matched_representation
from polrep.polar_encoder import PhysicsGuidedPolarEncoder
from polrep.polar_input import PolarInputAdapter
from polrep.polar_set import PolarimetricFrameSet
from run_sfpuel_attribution import (
    MultiScaleNormalHead, group_equal_plan, group_id, load_sample, sample_metrics,
    sha256, summarize as summarize_normals,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "polar_representation/configs/shared_encoder_k1_development_v1.json"
TASKS = ("sfpuel", "umpd", "cityscapes")
MODES = ("legacy_polar", "shared_k1")
CODE_FILES = {
    "runner": "polar_representation/scripts/run_shared_encoder_k1.py",
    "package_init": "polar_representation/src/polrep/__init__.py",
    "geometry": "polar_representation/src/polrep/geometry.py",
    "measurement": "polar_representation/src/polrep/measurement.py",
    "physics": "polar_representation/src/polrep/physics.py",
    "analytic_sfp": "polar_representation/src/polrep/sfp.py",
    "synthetic_generator": "polar_representation/src/polrep/dehaze_synthetic.py",
    "audit_helpers": "polar_representation/src/polrep/frozen_transfer.py",
    "restoration_head": "polar_representation/src/polrep/pilot.py",
    "encoder": "polar_representation/src/polrep/polar_encoder.py",
    "input": "polar_representation/src/polrep/polar_input.py",
    "set_frontend": "polar_representation/src/polrep/polar_set.py",
    "constraints": "polar_representation/src/polrep/polar_constraints.py",
    "normal_head": "polar_representation/scripts/run_sfpuel_attribution.py",
}


def safe_child(root: Path, relative: str) -> Path:
    """Require a normalized relative path contained in an existing data root."""

    parts = PurePosixPath(relative)
    if not relative or parts.is_absolute() or ".." in parts.parts or "\\" in relative:
        raise ValueError(f"Invalid relative dataset path: {relative!r}")
    root = root.resolve(strict=True)
    child = root.joinpath(*parts.parts).resolve()
    if not child.is_relative_to(root):
        raise ValueError("Dataset path escapes its root")
    return child


def code_hashes() -> dict[str, str]:
    return {key: text_sha256(safe_child(REPO_ROOT, path)) for key, path in CODE_FILES.items()}


def text_sha256(path: Path) -> str:
    """Hash repository text with canonical LF endings on every platform."""

    data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def stable_seed(seed: int, identifier: str) -> int:
    digest = hashlib.sha256(f"{seed}:{identifier}".encode()).digest()[:8]
    return int.from_bytes(digest, "little") % (2**32)


@dataclass(frozen=True)
class Record:
    identifier: str
    group: str
    source: Path | None = None
    target: Path | None = None
    is_clean: bool = False


def frozen_records(task: str, spec: dict[str, Any]) -> tuple[list[Record], list[Record]]:
    split_path = safe_child(REPO_ROOT, spec["split"])
    if text_sha256(split_path) != spec["split_sha256"]:
        raise ValueError("Frozen split SHA-256 mismatch")
    split = json.loads(split_path.read_text(encoding="utf-8"))
    development_key = "validation" if task == "umpd" else "development"
    fit_ids, development_ids = split["fit"], split[development_key]
    if len(set(fit_ids)) != len(fit_ids) or len(set(development_ids)) != len(development_ids):
        raise ValueError("Duplicate identifiers in the frozen split")
    if set(fit_ids) & set(development_ids):
        raise ValueError("Fit/development overlap")
    root = Path(spec["root"]).resolve(strict=True)

    def records(identifiers: list[str]) -> list[Record]:
        result = []
        for identifier in identifiers:
            if task == "sfpuel":
                if re.fullmatch(r"[0-9]{5}_[A-Za-z0-9_-]+", identifier) is None:
                    raise ValueError("Invalid SfPUEL identifier")
                result.append(Record(identifier, group_id(identifier)))
            else:
                parts = PurePosixPath(identifier).parts
                if (len(parts) != 3 or parts[0] != "train"
                        or re.fullmatch(r"[a-z]+", parts[1]) is None
                        or re.fullmatch(r"[a-z]+_[0-9]{6}_[0-9]{6}", parts[2]) is None
                        or not parts[2].startswith(parts[1] + "_")):
                    raise ValueError("Only frozen Cityscapes train-city identifiers are allowed")
                result.append(Record(identifier, parts[1], safe_child(root, identifier + ".npz")))
        return result

    if task == "umpd":
        audit_path = safe_child(REPO_ROOT, spec["audit"])
        if text_sha256(audit_path) != split["source_audit_sha256"]:
            raise ValueError("Frozen UMPD inventory SHA-256 mismatch")
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        inventory = audit["main"]["records"]

        def underwater_records(scenes: list[str]) -> list[Record]:
            if any(re.fullmatch(r"S[0-9]{2}", scene) is None for scene in scenes):
                raise ValueError("Invalid UMPD scene")
            # Filter metadata before resolving or reading any image/cache path.
            rows = [row for row in inventory if row["scene"] in set(scenes)]
            by_relative = {row["relative_path"]: row for row in rows}
            degraded, clear = [], []
            for row in rows:
                scene = row["scene"]
                source_stem = PurePosixPath(row["relative_path"]).stem
                source = safe_child(root, f"{scene}/{source_stem}.npz")
                if row["is_clear"]:
                    clear.append(Record(f"{scene}/clear", scene, source, source, True))
                if row["uniform_primary_eligible"]:
                    if row["light_enhanced"] or row["target_repositioned"] or row["is_unmixed"]:
                        raise ValueError("Ineligible UMPD capture in primary inventory")
                    reference = by_relative[row["clear_reference"]]
                    if reference["scene"] != scene or not reference["is_clear"]:
                        raise ValueError("UMPD reference must be clear and in the same split/scene")
                    reference_stem = PurePosixPath(reference["relative_path"]).stem
                    target = safe_child(root, f"{scene}/{reference_stem}.npz")
                    degraded.append(Record(f"{scene}/{source_stem}", scene, source, target))
            return degraded + sorted(clear, key=lambda record: record.group)

        fit, development = underwater_records(fit_ids), underwater_records(development_ids)
    else:
        fit, development = records(fit_ids), records(development_ids)
    if {record.group for record in fit} & {record.group for record in development}:
        raise ValueError("Fit and development must be group-disjoint")
    if len(fit) != spec["fit_samples"] or len(development) != spec["development_samples"]:
        raise ValueError("Frozen sample counts mismatch")
    return fit, development


def training_plan(
    task: str, records: list[Record], training: dict[str, Any], seed: int,
) -> list[tuple[str, int, int]]:
    steps, batch_size = int(training["steps"]), int(training["batch_size"])
    if task == "sfpuel":
        return [(identifier, crop_seed, 0) for identifier, crop_seed in group_equal_plan(
            [record.identifier for record in records], steps=steps, batch_size=batch_size, seed=seed,
        )]
    rng = random.Random(seed)
    if task == "cityscapes":
        by_group: dict[str, list[str]] = defaultdict(list)
        for record in records:
            by_group[record.group].append(record.identifier)
        groups = sorted(by_group)
        plan = []
        for _ in range(steps * batch_size):
            group = groups[rng.randrange(len(groups))]
            candidates = by_group[group]
            plan.append((candidates[rng.randrange(len(candidates))],
                         rng.randrange(2**31), rng.randrange(2**31)))
        return plan
    clean_counts = Counter(record.group for record in records if record.is_clean)
    degraded_counts = Counter(record.group for record in records if not record.is_clean)
    probability = float(training["clean_sampling_probability"])
    if not 0 < probability < 1 or not clean_counts or not degraded_counts:
        raise ValueError("UMPD needs both clean and degraded training records")
    weights = [
        probability / (len(clean_counts) * clean_counts[record.group]) if record.is_clean else
        (1 - probability) / (len(degraded_counts) * degraded_counts[record.group])
        for record in records
    ]
    indices = torch.multinomial(torch.tensor(weights, dtype=torch.double), steps * batch_size,
                                replacement=True, generator=torch.Generator().manual_seed(seed)).tolist()
    crop_rng = random.Random(seed + 1)
    return [(records[index].identifier, crop_rng.randrange(2**31), 0) for index in indices]


def load_monochrome_angles(path: Path) -> torch.Tensor:
    with np.load(path, allow_pickle=False) as archive:
        angles = np.array(archive["angles"], copy=True)
    if angles.ndim != 3 or angles.shape[0] != 4 or angles.dtype != np.uint8:
        raise ValueError("Expected cached UMPD [4,H,W] uint8 analyzer planes")
    return torch.from_numpy(angles).float().div_(255).unsqueeze(1)


def crop_origin(shape: tuple[int, int], size: tuple[int, int], seed: int | None) -> tuple[int, int]:
    height, width = shape
    crop_height, crop_width = size
    if min(size) < 1 or height < crop_height or width < crop_width:
        raise ValueError("Crop exceeds the image dimensions")
    if seed is None:
        return (height - crop_height) // 2, (width - crop_width) // 2
    rng = random.Random(seed)
    return rng.randint(0, height - crop_height), rng.randint(0, width - crop_width)


class K1Dataset(Dataset):
    def __init__(self, task: str, records: list[Record], spec: dict[str, Any], *,
                 training: dict[str, Any] | None = None, seed: int = 0) -> None:
        self.task, self.spec = task, spec
        self.root = Path(spec["root"]).resolve(strict=True)
        self.records = {record.identifier: record for record in records}
        self.training = training
        self.plan = (training_plan(task, records, training, seed) if training is not None else
                     [(record.identifier, 0, 0) for record in records])

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier, crop_seed, synthesis_seed = self.plan[index]
        record = self.records[identifier]
        result: dict[str, Any] = {"sample_id": identifier, "group": record.group,
                                  "is_clean": record.is_clean}
        if self.task == "sfpuel":
            angles, target, mask = load_sample(self.root, identifier)
            if self.training is not None:
                patch = int(self.training["patch_size"])
                top, left = crop_origin(tuple(mask.shape), (patch, patch), crop_seed)
                selection = (..., slice(top, top + patch), slice(left, left + patch))
                angles, target, mask = angles[selection], target[selection], mask[selection]
            else:
                size = int(self.spec["validation"]["input_size"])
                if tuple(mask.shape) != (size, size):
                    angles = F.interpolate(angles, (size, size), mode="bilinear", align_corners=False)
                    target = F.normalize(F.interpolate(target[None], (size, size), mode="bilinear",
                                                        align_corners=False), p=2, dim=1)[0]
                    mask = F.interpolate(mask[None, None], (size, size), mode="nearest")[0, 0]
            result.update(angles=angles, appearance=angles.mean(dim=0), target=target, mask=mask)
        elif self.task == "umpd":
            angles = load_monochrome_angles(record.source)
            target_angles = load_monochrome_angles(record.target)
            if angles.shape != target_angles.shape:
                raise ValueError("UMPD input and reference shapes differ")
            if self.training is not None:
                patch = int(self.training["patch_size"])
                top, left = crop_origin(tuple(angles.shape[-2:]), (patch, patch), crop_seed)
                selection = (..., slice(top, top + patch), slice(left, left + patch))
                angles, target_angles = angles[selection], target_angles[selection]
            else:
                height, width = angles.shape[-2:]
                scale = int(self.spec["validation"]["short_side"]) / min(height, width)
                size = (round(height * scale), round(width * scale))
                angles = F.interpolate(angles, size, mode="bilinear", align_corners=False)
                target_angles = F.interpolate(target_angles, size, mode="bilinear", align_corners=False)
            result.update(angles=angles, appearance=angles.mean(dim=0).repeat(3, 1, 1),
                          target=target_angles.mean(dim=0).repeat(3, 1, 1))
        else:
            with np.load(record.source, allow_pickle=False) as archive:
                image = np.array(archive["image"], copy=True)
                segmentation = np.array(archive["segmentation"], copy=True)
                transmittance = np.array(archive["transmittance"], copy=True)
            if self.training is not None:
                patch = int(self.training["patch_size"])
                size, seed = (patch, patch), crop_seed
            else:
                size = tuple(self.spec["validation"]["crop_size"])
                seed = None
                synthesis_seed = stable_seed(int(self.spec["validation"]["synthesis_seed"]), identifier)
            top, left = crop_origin(tuple(segmentation.shape), size, seed)
            selection = (slice(top, top + size[0]), slice(left, left + size[1]))
            sample = synthesize_polarized_haze(
                image[selection].astype(np.float32) / 255, segmentation[selection],
                transmittance[selection].astype(np.float32) / 255,
                seed=synthesis_seed, noise_fraction=float(self.spec["analyzer_noise_fraction"]),
            )

            def tensor(values: np.ndarray) -> torch.Tensor:
                return torch.from_numpy(np.ascontiguousarray(values)).permute(2, 0, 1).float()

            result.update(angles=torch.from_numpy(sample.analyzer_images).permute(0, 3, 1, 2).contiguous(),
                          appearance=tensor(sample.intensity), target=tensor(sample.clear),
                          legacy_polar=tensor(adapter_input("B2_synthetic_raw3", sample)))
        return result


class TaskModel(nn.Module):
    def __init__(self, task: str, mode: str, encoder: nn.Module, head: nn.Module) -> None:
        super().__init__()
        self.task, self.mode, self.encoder, self.head = task, mode, encoder, head
        self.input_adapter = PolarInputAdapter()

    def train(self, mode: bool = True) -> TaskModel:
        super().train(mode)
        self.encoder.backbone.eval()
        return self

    def forward(self, batch: dict[str, Any]) -> torch.Tensor:
        appearance, angles = batch["appearance"], batch["angles"]
        if self.mode == "shared_k1":
            display = appearance[:, :1] if angles.shape[2] == 1 else appearance
            observation = self.input_adapter.from_analyzers(
                angles, angles_deg=(0, 45, 90) if self.task == "cityscapes" else (0, 45, 90, 135),
                appearance=display,
            )
            features = self.encoder(PolarimetricFrameSet((observation,)))
        else:
            if self.task == "cityscapes":
                polar = batch["legacy_polar"]
            else:
                measured = angles.repeat_interleave(3, dim=2) if angles.shape[2] == 1 else angles
                polar = capacity_matched_representation(
                    "C5_qu" if self.task == "sfpuel" else "C6_raw4", measured, appearance,
                )
            features = self.encoder.encode(appearance, polar)
        prediction = self.head(features, tuple(appearance.shape[-2:]))
        return prediction if self.task == "sfpuel" else (appearance + prediction).clamp(0, 1)


def build_model(task: str, mode: str, config: dict[str, Any], seed: int, device: torch.device) -> TaskModel:
    # Replay the historical construction order so the same exact original
    # head initialization can be used in both modes (including normal heads).
    torch.manual_seed(seed)
    legacy = MitB0PolarRestoration(config["pretrained_path"], pretrained=True,
                                   residual_scale=float(config["tasks"][task].get("residual_scale", 0.1)))
    channels = tuple(layer.in_channels for layer in legacy.head.projections)
    head = (MultiScaleNormalHead(channels, width=int(config["head_width"])) if task == "sfpuel" else
            legacy.head)
    legacy.head = nn.Identity()
    if mode == "shared_k1":
        torch.manual_seed(seed)
        encoder = PhysicsGuidedPolarEncoder.from_mit_b0(
            pretrained=True, pretrained_name=config["pretrained_path"], **config["encoder"],
        )
    else:
        encoder = legacy
        for parameter in encoder.backbone.parameters():
            parameter.requires_grad = False
    return TaskModel(task, mode, encoder, head).to(device)


def move_batch(batch: dict[str, Any], device: torch.device) -> dict[str, Any]:
    return {key: value.to(device, non_blocking=True) if isinstance(value, torch.Tensor) else value
            for key, value in batch.items()}


def image_metrics(prediction: np.ndarray, target: np.ndarray) -> tuple[float, float]:
    mse = float(np.mean((prediction - target) ** 2))
    return (99.0 if mse == 0 else float(-10 * np.log10(mse)),
            float(structural_similarity(prediction, target, data_range=1.0, channel_axis=-1)))


def summarize_restoration(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["group"]].append(row)
    names = ("psnr", "ssim", "input_psnr", "input_ssim")
    per_group = {group: {name: float(np.mean([row[name] for row in values])) for name in names}
                 for group, values in sorted(grouped.items())}
    return {"samples": len(rows), "groups": len(grouped),
            **{f"sample_macro_{name}": float(np.mean([row[name] for row in rows])) for name in names},
            **{f"group_macro_{name}": float(np.mean([value[name] for value in per_group.values()]))
               for name in names}, "per_group": per_group, "rows": rows}


def evaluate(model: TaskModel, loader: DataLoader, device: torch.device) -> dict[str, Any]:
    model.eval()
    rows, clean_rows = [], []
    with torch.inference_mode():
        for raw_batch in loader:
            batch = move_batch(raw_batch, device)
            with torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
                prediction = model(batch).float()
            target = batch["target"]
            for index, identifier in enumerate(batch["sample_id"]):
                if model.task == "sfpuel":
                    rows.append({"sample_id": identifier,
                                 **sample_metrics(prediction[index], target[index], batch["mask"][index])})
                else:
                    predicted_np = prediction[index].permute(1, 2, 0).cpu().numpy()
                    target_np = target[index].permute(1, 2, 0).cpu().numpy()
                    input_np = batch["appearance"][index].permute(1, 2, 0).cpu().numpy()
                    psnr, ssim = image_metrics(predicted_np, target_np)
                    input_psnr, input_ssim = image_metrics(input_np, target_np)
                    row = {"sample_id": identifier, "group": batch["group"][index],
                           "psnr": psnr, "ssim": ssim, "input_psnr": input_psnr, "input_ssim": input_ssim}
                    (clean_rows if bool(batch["is_clean"][index]) else rows).append(row)
    if model.task == "sfpuel":
        return {"primary": summarize_normals(rows)}
    return {"primary": summarize_restoration(rows), "clean": summarize_restoration(clean_rows)}


def checkpoint_score(task: str, metrics: dict[str, Any], spec: dict[str, Any]) -> tuple[float, float, bool]:
    primary = metrics["primary"]
    if task == "sfpuel":
        return -primary["group_macro_mean"], -primary["group_macro_rmse"], True
    clean = metrics.get("clean")
    eligible = (task != "umpd" or (clean is not None and
                clean["group_macro_psnr"] >= float(spec["validation"]["clean_minimum_psnr"])))
    return primary["group_macro_psnr"], primary["group_macro_ssim"], eligible


def compact_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    return {name: None if value is None else
            {key: item for key, item in value.items() if key not in ("rows", "per_group")}
            for name, value in metrics.items()}


def smoke_development(records: list[Record], count: int = 8) -> list[Record]:
    grouped: dict[str, list[Record]] = defaultdict(list)
    for record in records:
        if not record.is_clean:
            grouped[record.group].append(record)
    selected = [record for record in records if record.is_clean]
    for offset in range(count):
        for group in sorted(grouped):
            if offset < len(grouped[group]) and len(selected) < count:
                selected.append(grouped[group][offset])
    return selected


def benchmark(model: TaskModel, loader: DataLoader, device: torch.device) -> dict[str, Any]:
    raw = next(iter(loader))
    single = {key: value[:1] for key, value in raw.items()}
    batch = move_batch(single, device)
    model.eval()
    times = []
    with torch.inference_mode(), torch.autocast(device.type, dtype=torch.bfloat16,
                                               enabled=device.type == "cuda"):
        for index in range(25):
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            started = time.perf_counter()
            model(batch)
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            if index >= 5:
                times.append(1000 * (time.perf_counter() - started))
    return {"batch_size": 1, "input_size": list(batch["appearance"].shape[-2:]),
            "median_ms": float(np.median(times)), "p95_ms": float(np.percentile(times, 95)),
            "scope": "input adaptation + encoder + original head; synchronized host wall time; excludes image IO",
            "precision": "CUDA BF16 autocast with FP32 canonicalization" if device.type == "cuda" else "CPU FP32"}


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def run_one(task: str, mode: str, seed: int, config: dict[str, Any], config_hash: str,
            run_root: Path, device: torch.device, smoke_steps: int | None) -> dict[str, Any]:
    spec = json.loads(json.dumps(config["tasks"][task]))
    training = {**config["training_common"], **spec["training"]}
    fit, development = frozen_records(task, spec)
    if smoke_steps is not None:
        training.update(steps=smoke_steps, patch_size=128, num_workers=0, validation_steps=[smoke_steps])
        spec["validation"].update(input_size=128, short_side=128, crop_size=[128, 256], batch_size=1)
        development = smoke_development(development)
    train_dataset = K1Dataset(task, fit, spec, training=training, seed=seed)
    development_dataset = K1Dataset(task, development, spec)
    plan_hash = hashlib.sha256(json.dumps(train_dataset.plan, separators=(",", ":")).encode()).hexdigest()
    hashes = code_hashes()
    run_dir = run_root / task / mode / f"seed_{seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    result_path = run_dir / "result.json"
    if result_path.exists():
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if (result["config_sha256"] != config_hash or result["training"]["plan_sha256"] != plan_hash
                or result["code_sha256"] != hashes):
            raise ValueError("Existing run uses a different protocol, plan, or source snapshot")
        print(f"completed run already present: {result_path}", flush=True)
        return result
    random.seed(seed)
    np.random.seed(seed)
    model = build_model(task, mode, config, seed, device)
    visual_backbone = getattr(model.encoder.backbone, "model", model.encoder.backbone)
    backbone_before = state_dict_sha256(visual_backbone)
    head_initial = state_dict_sha256(model.head)
    frontend = getattr(model.encoder, "set_frontend", None)
    frontend_before = None if frontend is None else state_dict_sha256(frontend)
    trainable = [parameter for parameter in model.parameters() if parameter.requires_grad]
    optimizer = torch.optim.AdamW(trainable, lr=float(training["learning_rate"]),
                                  weight_decay=float(training["weight_decay"]))
    steps, warmup = int(training["steps"]), int(training["warmup_steps"])

    def lr_factor(step: int) -> float:
        if step < warmup:
            return max(step, 1) / max(warmup, 1)
        progress = (step - warmup) / max(steps - warmup, 1)
        return 0.5 * (1 + math.cos(math.pi * min(max(progress, 0.0), 1.0)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)
    history, best_any, best_eligible, start_step, previous_wall = [], None, None, 0, 0.0
    last_path = run_dir / "last.pt"
    if last_path.exists():
        saved = torch.load(last_path, map_location=device, weights_only=True)
        if (saved["config_sha256"] != config_hash or saved["plan_sha256"] != plan_hash
                or saved.get("code_sha256") != hashes):
            raise ValueError("Partial run uses a different protocol, plan, or source snapshot")
        model.load_state_dict(saved["model"])
        optimizer.load_state_dict(saved["optimizer"])
        scheduler.load_state_dict(saved["scheduler"])
        history, best_any, best_eligible = saved["history"], saved["best_any"], saved["best_eligible"]
        start_step, previous_wall = saved["step"], saved["wall_seconds"]
        print(f"resuming {task}/{mode}/{seed} at step {start_step}", flush=True)
    loader_options = {"num_workers": int(training["num_workers"]), "pin_memory": device.type == "cuda",
                      "persistent_workers": int(training["num_workers"]) > 0}
    train_loader = DataLoader(Subset(train_dataset, range(start_step * int(training["batch_size"]),
                                                         len(train_dataset))),
                              batch_size=int(training["batch_size"]), shuffle=False, drop_last=True,
                              generator=torch.Generator().manual_seed(seed + 1), **loader_options)
    development_loader = DataLoader(development_dataset, batch_size=int(spec["validation"]["batch_size"]),
                                    shuffle=False, **loader_options)
    validation_steps = set(int(value) for value in training["validation_steps"])
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    started = time.perf_counter()
    model.train()
    running, running_count = 0.0, 0
    print(f"training {task}/{mode}/seed_{seed}: steps={steps}, fit={len(fit)}, development={len(development)}", flush=True)
    for step, raw_batch in enumerate(train_loader, start=start_step + 1):
        batch = move_batch(raw_batch, device)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
            prediction = model(batch)
            if task == "sfpuel":
                cosine = 1 - (prediction * batch["target"]).sum(dim=1).clamp(-1, 1)
                loss = (cosine * batch["mask"]).sum() / batch["mask"].sum().clamp_min(1)
            else:
                loss = F.mse_loss(prediction, batch["target"]) + 0.1 * F.l1_loss(prediction, batch["target"])
        loss.backward()
        torch.nn.utils.clip_grad_norm_(trainable, float(training["gradient_clip_norm"]), error_if_nonfinite=True)
        optimizer.step()
        scheduler.step()
        running += float(loss.detach())
        running_count += 1
        if step % 100 == 0 or step == steps:
            print(f"{task}/{mode}/{seed} step={step}/{steps} loss={running / running_count:.6f}", flush=True)
            running, running_count = 0.0, 0
        if step in validation_steps or step == steps:
            metrics = evaluate(model, development_loader, device)
            history.append({"step": step, "development": metrics})
            score, secondary, eligible = checkpoint_score(task, metrics, spec)
            item = {"step": step, "score": score, "secondary": secondary, "eligible": eligible}
            checkpoint = {"model": model.state_dict(), "step": step, "task": task, "mode": mode,
                          "seed": seed, "config": config, "development": metrics}
            if best_any is None or (score, secondary) > (best_any["score"], best_any["secondary"]):
                best_any = item
                torch.save(checkpoint, run_dir / "diagnostic_best.pt")
            if eligible and (best_eligible is None or
                             (score, secondary) > (best_eligible["score"], best_eligible["secondary"])):
                best_eligible = item
                torch.save(checkpoint, run_dir / "best.pt")
            wall = previous_wall + time.perf_counter() - started
            torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(),
                        "scheduler": scheduler.state_dict(), "step": step, "history": history,
                         "best_any": best_any, "best_eligible": best_eligible, "wall_seconds": wall,
                         "config_sha256": config_hash, "code_sha256": hashes,
                         "plan_sha256": plan_hash}, last_path)
            write_json(run_dir / "progress.json", {"step": step, "steps": steps,
                       "development": compact_metrics(metrics), "best_any": best_any,
                       "best_eligible": best_eligible, "wall_seconds": wall})
            primary_score = -score if task == "sfpuel" else score
            print(f"development {task}/{mode}/{seed} step={step}: primary={primary_score:.5f}, eligible={eligible}", flush=True)
            model.train()
    if best_any is None:
        raise RuntimeError("No development checkpoint evaluated")
    wall = previous_wall + time.perf_counter() - started
    peak_memory = int(torch.cuda.max_memory_allocated(device)) if device.type == "cuda" else None
    if state_dict_sha256(visual_backbone) != backbone_before:
        raise RuntimeError("Frozen visual backbone changed")
    if any(parameter.grad is not None for parameter in model.encoder.backbone.parameters()):
        raise RuntimeError("Frozen visual backbone received gradients")
    frontend_updated = frontend is not None and frontend_before != state_dict_sha256(frontend)
    if mode == "shared_k1" and not frontend_updated:
        raise RuntimeError("The shared set frontend did not update during training")
    selected = best_eligible or best_any
    selected_path = run_dir / ("best.pt" if best_eligible is not None else "diagnostic_best.pt")
    selected_state = torch.load(selected_path, map_location=device, weights_only=True)
    model.load_state_dict(selected_state["model"])
    latency = benchmark(model, development_loader, device)
    result = {"experiment": "shared-encoder-k1-independent-task-run-v1", "protocol": config["protocol"],
              "config_sha256": config_hash, "task": task, "mode": mode, "seed": seed,
              "kind": "real-data execution smoke; not an accuracy comparison" if smoke_steps is not None else
                      "independent K=1 fit/development training",
              "data": {"root": spec["root"], "split": spec["split"], "split_sha256": spec["split_sha256"],
                       "fit_samples": len(fit), "development_samples": len(development),
                       "fit_groups": len({record.group for record in fit}),
                       "development_groups": len({record.group for record in development}),
                       "native_channels": 1 if task == "umpd" else 3, "input_contract": spec["input"],
                       "public_test_observations_or_metrics_accessed": False},
              "training": {**training, "plan_sha256": plan_hash, "wall_seconds": wall,
                           "trainable_parameters": sum(parameter.numel() for parameter in trainable),
                           "total_parameters": sum(parameter.numel() for parameter in model.parameters()),
                           "peak_gpu_memory_bytes": peak_memory, "measurement_loss_weight": 0.0},
              "parameters": parameter_counts({"encoder": model.encoder, "head": model.head}),
              "audit": {"backbone_sha256": backbone_before, "backbone_unchanged": True,
                        "backbone_gradients_absent": True, "initial_head_sha256": head_initial,
                        "set_frontend_updated": frontend_updated, "finite_clipped_gradients": True},
              "history": history, "selected_checkpoint": {**selected, "path": str(selected_path),
                        "sha256": sha256(selected_path), "development": compact_metrics(selected_state["development"])},
              "latency": latency, "environment": {"torch": torch.__version__, "cuda": torch.version.cuda,
                        "device": str(device), "gpu": torch.cuda.get_device_name(device) if device.type == "cuda" else None},
              "code_sha256": hashes,
              "claim_boundary": config["selection_boundary"]}
    write_json(result_path, result)
    compact = {**result, "history": [{"step": row["step"], "development": compact_metrics(row["development"])}
                                     for row in history], "full_result": str(result_path),
               "full_result_sha256": sha256(result_path)}
    write_json(run_dir / "compact_result.json", compact)
    print(f"wrote {result_path}", flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--task", choices=(*TASKS, "all"), required=True)
    parser.add_argument("--mode", choices=(*MODES, "all"), default="all")
    parser.add_argument("--seed", type=int, help="Omit to run all three frozen paired seeds")
    parser.add_argument("--run-root", type=Path)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--smoke-steps", type=int, help="Separate small real-data execution check; no quality claim")
    args = parser.parse_args()
    if args.config.suffix != ".json":
        parser.error("Expected a JSON protocol")
    config = json.loads(args.config.resolve(strict=True).read_text(encoding="utf-8"))
    if config["modes"] != list(MODES) or int(config["head_width"]) != 64 or config["measurement_loss_weight"] != 0:
        parser.error("This basic protocol uses the frozen modes, original 64-wide heads and task supervision")
    if args.smoke_steps is not None and not 1 <= args.smoke_steps <= 20:
        parser.error("Execution smoke uses 1--20 steps")
    tasks = TASKS if args.task == "all" else (args.task,)
    if args.audit_only:
        audit = {}
        for task in tasks:
            spec = config["tasks"][task]
            fit, development = frozen_records(task, spec)
            sample = K1Dataset(task, development, spec)[0]
            audit[task] = {"fit": len(fit), "development": len(development),
                           "fit_groups": len({record.group for record in fit}),
                           "development_groups": len({record.group for record in development}),
                           "analyzers": list(sample["angles"].shape), "target": list(sample["target"].shape),
                           "split_sha256": spec["split_sha256"], "public_test_accessed": False}
        print(json.dumps(audit, indent=2))
        return
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA is unavailable")
    torch.set_num_threads(1)
    torch.set_float32_matmul_precision("highest")
    if args.device == "cuda":
        torch.backends.cudnn.allow_tf32 = False
    pretrained = Path(config["pretrained_path"]).resolve(strict=True)
    if not pretrained.is_dir() or not (pretrained / "config.json").is_file():
        parser.error("An existing offline MiT snapshot with config and weights is required")
    config_hash = text_sha256(args.config.resolve(strict=True))
    run_root = (args.run_root or Path(config["run_root"])).resolve()
    if not run_root.is_relative_to(Path("/mnt/ssd/polycamera_offline/runs").resolve(strict=True)):
        parser.error("Keep checkpoints and complete runs in the SSD runs directory")
    if args.smoke_steps is not None:
        run_root = run_root / f"execution_smoke_{args.smoke_steps}"
    run_root.mkdir(parents=True, exist_ok=True)
    write_json(run_root / "protocol.json", config)
    for task in tasks:
        seeds = config["tasks"][task]["paired_seeds"]
        if args.seed is not None:
            if args.seed not in seeds:
                parser.error(f"Seed is outside the frozen {task} protocol")
            seeds = [args.seed]
        elif args.smoke_steps is not None:
            seeds = seeds[:1]
        for seed in seeds:
            for mode in MODES if args.mode == "all" else (args.mode,):
                run_one(task, mode, seed, config, config_hash, run_root, torch.device(args.device), args.smoke_steps)


if __name__ == "__main__":
    main()
