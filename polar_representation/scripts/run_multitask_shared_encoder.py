#!/usr/bin/env python3
"""Explore separate, shared, dual-branch, and task-conditioned encoders."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import time
from typing import Any

import numpy as np
from skimage.metrics import structural_similarity
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from polrep.multitask_encoder import (
    MultiScaleRestorationHead,
    MultiTaskEncoder,
    VARIANTS,
    normalized_stokes_representation,
)
from scripts.run_dirs_reflection_attribution import (
    Record as ReflectionRecord,
    make_scene_balanced_plan as reflection_plan,
    scan_records as scan_reflection_records,
    tensors_for_record as reflection_tensors,
)
from scripts.run_rgbpglass_attribution import (
    EvaluationDataset as GlassEvaluationDataset,
    PlannedTrainingDataset as GlassTrainingDataset,
    group_equal_plan as glass_plan,
    sample_metrics as glass_sample_metrics,
)
from scripts.run_sfpuel_attribution import (
    MultiScaleNormalHead,
    group_equal_plan as normal_plan,
    group_id,
    load_sample,
    sample_metrics as normal_sample_metrics,
)
from scripts.run_zju_frozen_transfer import SegmentationHead


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class NormalTrainingDataset(Dataset):
    def __init__(self, root: Path, plan: list[tuple[str, int]], patch_size: int) -> None:
        self.root = root
        self.plan = plan
        self.patch_size = patch_size

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier, crop_seed = self.plan[index]
        angles, normal, mask = load_sample(self.root, identifier)
        rng = random.Random(crop_seed)
        height, width = mask.shape
        top = rng.randint(0, height - self.patch_size)
        left = rng.randint(0, width - self.patch_size)
        selection = (..., slice(top, top + self.patch_size), slice(left, left + self.patch_size))
        angles = angles[selection]
        normal = normal[selection]
        mask = mask[top : top + self.patch_size, left : left + self.patch_size]
        intensity = angles.mean(dim=0)
        return {
            "intensity": intensity,
            "polar": normalized_stokes_representation(angles),
            "normal": normal,
            "mask": mask,
            "sample_id": identifier,
        }


class NormalEvaluationDataset(Dataset):
    def __init__(self, root: Path, identifiers: list[str], size: int) -> None:
        self.root = root
        self.identifiers = identifiers
        self.size = size

    def __len__(self) -> int:
        return len(self.identifiers)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier = self.identifiers[index]
        angles, normal, mask = load_sample(self.root, identifier)
        if tuple(mask.shape) != (self.size, self.size):
            angles = F.interpolate(angles, (self.size, self.size), mode="bilinear", align_corners=False)
            normal = F.interpolate(normal[None], (self.size, self.size), mode="bilinear", align_corners=False)[0]
            normal = F.normalize(normal[None], p=2, dim=1)[0]
            mask = F.interpolate(mask[None, None], (self.size, self.size), mode="nearest")[0, 0]
        intensity = angles.mean(dim=0)
        return {
            "intensity": intensity,
            "polar": normalized_stokes_representation(angles),
            "normal": normal,
            "mask": mask,
            "sample_id": identifier,
        }


def reflection_common_sample(
    record: ReflectionRecord,
    *,
    crop_size: int,
    transform_seed: int | None,
) -> dict[str, Any]:
    values = reflection_tensors(
        record,
        mode="B2_raw4",
        crop_size=crop_size,
        transform_seed=transform_seed,
    )
    i000, i090 = values["polar_l"].split(3, dim=0)
    i045, i135 = values["polar_r"].split(3, dim=0)
    angles = torch.stack((i000, i045, i090, i135), dim=0)
    return {
        "intensity": values["global"],
        "polar": normalized_stokes_representation(angles),
        "target": values["target_t"],
        "scene": values["scene"],
        "capture_id": values["capture_id"],
        "key": values["key"],
    }


class ReflectionTrainingDataset(Dataset):
    def __init__(
        self,
        records: list[ReflectionRecord],
        plan: list[tuple[int, int]],
        crop_size: int,
    ) -> None:
        self.records = records
        self.plan = plan
        self.crop_size = crop_size

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        record_index, transform_seed = self.plan[index]
        return reflection_common_sample(
            self.records[record_index],
            crop_size=self.crop_size,
            transform_seed=transform_seed,
        )


class ReflectionEvaluationDataset(Dataset):
    def __init__(self, records: list[ReflectionRecord], crop_size: int) -> None:
        self.records = records
        self.crop_size = crop_size

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, index: int) -> dict[str, Any]:
        return reflection_common_sample(
            self.records[index], crop_size=self.crop_size, transform_seed=None
        )


def hash_rank(seed: int, value: str) -> str:
    return hashlib.sha256(f"{seed}:{value}".encode()).hexdigest()


def glass_probe(identifiers: list[str], seed: int, maximum_per_group: int = 20) -> list[str]:
    groups: dict[str, list[str]] = defaultdict(list)
    for identifier in identifiers:
        groups[identifier[:12]].append(identifier)
    return sorted(
        value
        for group, values in groups.items()
        for value in sorted(values, key=lambda item: hash_rank(seed, item))[:maximum_per_group]
    )


def normal_probe(identifiers: list[str], seed: int) -> list[str]:
    groups: dict[str, list[str]] = defaultdict(list)
    for identifier in identifiers:
        groups[group_id(identifier)].append(identifier)
    return sorted(
        min(values, key=lambda item: hash_rank(seed, item)) for values in groups.values()
    )


def reflection_probe(
    records: list[ReflectionRecord], subset_path: Path
) -> list[ReflectionRecord]:
    requested = {
        value["key"] for value in json.loads(subset_path.read_text())["captures"]
    }
    selected = [record for record in records if record.key in requested]
    found = {record.key for record in selected}
    if found != requested:
        missing = sorted(requested - found)
        raise RuntimeError(f"Missing reflection probe records: {missing}")
    return selected


def worker_init(worker_id: int) -> None:
    seed = torch.initial_seed() % (2**32)
    random.seed(seed)
    np.random.seed(seed)


def glass_loss(logits: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    bce = F.binary_cross_entropy_with_logits(logits, mask)
    probability = torch.sigmoid(logits)
    intersection = (probability * mask).sum(dim=(-2, -1))
    dice = 1.0 - (
        (2.0 * intersection + 1.0)
        / (probability.sum(dim=(-2, -1)) + mask.sum(dim=(-2, -1)) + 1.0)
    ).mean()
    return bce + dice


def normal_loss(prediction: torch.Tensor, target: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    cosine = 1.0 - (prediction * target).sum(dim=1).clamp(-1, 1)
    return (cosine * mask).sum() / mask.sum().clamp_min(1.0)


def reflection_loss(prediction: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    pixel = F.smooth_l1_loss(prediction, target, beta=0.02)
    gradient_x = F.l1_loss(
        prediction[..., :, 1:] - prediction[..., :, :-1],
        target[..., :, 1:] - target[..., :, :-1],
    )
    gradient_y = F.l1_loss(
        prediction[..., 1:, :] - prediction[..., :-1, :],
        target[..., 1:, :] - target[..., :-1, :],
    )
    return pixel + 0.1 * (gradient_x + gradient_y)


def evaluate_glass(
    encoder: MultiTaskEncoder,
    head: SegmentationHead,
    loader: DataLoader,
) -> dict[str, Any]:
    encoder.eval()
    head.eval()
    rows = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            intensity = batch["rgb"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            native_mask = batch["mask"]
            logits = head(encoder.encode(intensity, polar, "glass"), tuple(native_mask.shape[-2:]))[:, 0]
            probability = torch.sigmoid(logits).float().cpu().numpy()[0]
            truth = native_mask.numpy()[0]
            rows.append({"sample_id": batch["sample_id"][0], **glass_sample_metrics(probability, truth)})
    names = ("iou_percent", "ber_percent", "mae", "boundary_f")
    return {
        "samples": len(rows),
        **{f"macro_{name}": float(np.mean([row[name] for row in rows])) for name in names},
        "rows": rows,
    }


def evaluate_normal(
    encoder: MultiTaskEncoder,
    head: MultiScaleNormalHead,
    loader: DataLoader,
) -> dict[str, Any]:
    encoder.eval()
    head.eval()
    rows = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            intensity = batch["intensity"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            target = batch["normal"].cuda(non_blocking=True)
            mask = batch["mask"].cuda(non_blocking=True)
            prediction = head(encoder.encode(intensity, polar, "normal"), tuple(target.shape[-2:])).float()
            rows.append({"sample_id": batch["sample_id"][0], **normal_sample_metrics(prediction[0], target[0], mask[0])})
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_group[group_id(row["sample_id"])].append(row)
    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    group_values = {
        group: {metric: float(np.mean([row[metric] for row in values])) for metric in metrics}
        for group, values in by_group.items()
    }
    return {
        "samples": len(rows),
        "groups": len(by_group),
        **{
            f"group_macro_{metric}": float(np.mean([value[metric] for value in group_values.values()]))
            for metric in metrics
        },
        "rows": rows,
    }


def evaluate_reflection(
    encoder: MultiTaskEncoder,
    head: MultiScaleRestorationHead,
    loader: DataLoader,
) -> dict[str, Any]:
    encoder.eval()
    head.eval()
    rows = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            intensity = batch["intensity"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            target = batch["target"].numpy()[0].transpose(1, 2, 0)
            prediction = head(
                encoder.encode(intensity, polar, "reflection"),
                intensity,
                tuple(batch["target"].shape[-2:]),
            )
            output = prediction.float().cpu().numpy()[0].transpose(1, 2, 0)
            mse = float(np.mean((output - target) ** 2))
            rows.append(
                {
                    "scene": batch["scene"][0],
                    "capture_id": batch["capture_id"][0],
                    "key": batch["key"][0],
                    "psnr": 99.0 if mse == 0 else float(-10.0 * np.log10(mse)),
                    "ssim": float(
                        structural_similarity(
                            output, target, data_range=1.0, channel_axis=-1
                        )
                    ),
                }
            )
    by_scene: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_scene[row["scene"]].append(row)
    return {
        "samples": len(rows),
        "scenes": len(by_scene),
        "sample_micro_psnr": float(np.mean([row["psnr"] for row in rows])),
        "sample_micro_ssim": float(np.mean([row["ssim"] for row in rows])),
        "scene_macro_psnr": float(
            np.mean(
                [np.mean([row["psnr"] for row in values]) for values in by_scene.values()]
            )
        ),
        "scene_macro_ssim": float(
            np.mean(
                [np.mean([row["ssim"] for row in values]) for values in by_scene.values()]
            )
        ),
        "rows": rows,
    }


def benchmark(
    encoder: MultiTaskEncoder,
    glass_head: SegmentationHead,
    normal_head: MultiScaleNormalHead,
    reflection_head: MultiScaleRestorationHead | None,
    *,
    task: str,
    size: int,
    repeats: int = 100,
) -> dict[str, float | int]:
    encoder.eval()
    glass_head.eval()
    normal_head.eval()
    if reflection_head is not None:
        reflection_head.eval()
    intensity = torch.rand(1, 3, size, size, device="cuda")
    polar = torch.rand(1, 12, size, size, device="cuda")
    values = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for index in range(20 + repeats):
            torch.cuda.synchronize()
            started = time.perf_counter()
            features = encoder.encode(intensity, polar, task)
            if task == "glass":
                glass_head(features, (size, size))
            elif task == "normal":
                normal_head(features, (size, size))
            elif task == "reflection" and reflection_head is not None:
                reflection_head(features, intensity, (size, size))
            else:
                raise ValueError(task)
            torch.cuda.synchronize()
            if index >= 20:
                values.append((time.perf_counter() - started) * 1000.0)
    array = np.asarray(values)
    return {
        "size": size,
        "batch_size": 1,
        "mean_ms": float(array.mean()),
        "p50_ms": float(np.percentile(array, 50)),
        "p95_ms": float(np.percentile(array, 95)),
    }


def compact_metrics(values: dict[str, Any]) -> dict[str, Any]:
    output = dict(values)
    output.pop("rows", None)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--variant", choices=VARIANTS, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    if args.variant not in config["variants"] or args.seed not in config["paired_seeds"]:
        raise ValueError("Variant or seed is outside the frozen protocol")
    glass_config = config["tasks"]["glass"]
    normal_config = config["tasks"]["normal"]
    reflection_config = config["tasks"].get("reflection")
    tasks = ("glass", "normal") + (
        ("reflection",) if reflection_config is not None else ()
    )
    glass_split = json.loads(Path(glass_config["split"]).read_text())
    normal_split = json.loads(Path(normal_config["split"]).read_text())
    reflection_split = None
    fit_reflection_records: list[ReflectionRecord] = []
    development_reflection_records: list[ReflectionRecord] = []
    if reflection_config is not None:
        reflection_split = json.loads(Path(reflection_config["split"]).read_text())
        reflection_root = Path(reflection_config["data_root"])
        fit_reflection_records = scan_reflection_records(
            reflection_root, set(reflection_split["fit"])
        )
        development_reflection_records = scan_reflection_records(
            reflection_root, set(reflection_split["validation"])
        )
    training = config["training"]
    batch_size = int(training["batch_size_per_task"])
    steps = int(training["steps"])
    patch_size = int(training["patch_size"])

    glass_training = GlassTrainingDataset(
        Path(glass_config["data_root"]),
        glass_plan(glass_split["fit"], steps=steps, batch_size=batch_size, seed=args.seed),
        mode="B2d_periodic",
        patch_size=patch_size,
        short_min=int(training["glass_resize_short_min"]),
        short_max=int(training["glass_resize_short_max"]),
    )
    normal_training = NormalTrainingDataset(
        Path(normal_config["data_root"]),
        normal_plan(normal_split["fit"], steps=steps, batch_size=batch_size, seed=args.seed),
        patch_size,
    )
    reflection_training = None
    if reflection_config is not None:
        reflection_training = ReflectionTrainingDataset(
            fit_reflection_records,
            reflection_plan(
                fit_reflection_records,
                steps=steps,
                batch_size=int(training.get("reflection_batch_size", batch_size)),
                seed=args.seed,
            ),
            int(training["reflection_crop_size"]),
        )
    loader_kwargs = dict(
        batch_size=batch_size,
        shuffle=False,
        num_workers=int(training["num_workers_per_task"]),
        pin_memory=True,
        persistent_workers=int(training["num_workers_per_task"]) > 0,
        drop_last=True,
        worker_init_fn=worker_init,
    )
    glass_loader = DataLoader(glass_training, **loader_kwargs)
    normal_loader = DataLoader(normal_training, **loader_kwargs)
    reflection_loader = None
    if reflection_training is not None:
        reflection_loader = DataLoader(
            reflection_training,
            **{
                **loader_kwargs,
                "batch_size": int(training.get("reflection_batch_size", batch_size)),
            },
        )

    probe_seed = int(config["development_probe"]["seed"])
    glass_probe_ids = glass_probe(glass_split["development"], probe_seed)
    normal_probe_ids = normal_probe(normal_split["development"], probe_seed)
    reflection_probe_records: list[ReflectionRecord] = []
    if reflection_config is not None:
        reflection_probe_records = reflection_probe(
            development_reflection_records,
            Path(config["development_probe"]["reflection_subset"]),
        )
    eval_config = config["evaluation"]

    def glass_eval_loader(identifiers: list[str]) -> DataLoader:
        return DataLoader(
            GlassEvaluationDataset(
                Path(glass_config["data_root"]),
                identifiers,
                mode="B2d_periodic",
                input_size=int(eval_config["glass_input_size"]),
            ),
            batch_size=1,
            shuffle=False,
            num_workers=4,
            pin_memory=True,
            persistent_workers=True,
        )

    def normal_eval_loader(identifiers: list[str]) -> DataLoader:
        return DataLoader(
            NormalEvaluationDataset(
                Path(normal_config["data_root"]), identifiers, int(eval_config["normal_input_size"])
            ),
            batch_size=1,
            shuffle=False,
            num_workers=4,
            pin_memory=True,
            persistent_workers=True,
        )

    def reflection_eval_loader(records: list[ReflectionRecord]) -> DataLoader:
        return DataLoader(
            ReflectionEvaluationDataset(
                records, int(eval_config["reflection_input_size"])
            ),
            batch_size=1,
            shuffle=False,
            num_workers=4,
            pin_memory=True,
            persistent_workers=True,
        )

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    encoder = MultiTaskEncoder(args.variant, config["backbone"], tasks=tasks).cuda()
    glass_head = SegmentationHead(encoder.channels, classes=1, width=64).cuda()
    normal_head = MultiScaleNormalHead(encoder.channels, width=64).cuda()
    reflection_head = (
        MultiScaleRestorationHead(encoder.channels, width=64).cuda()
        if reflection_config is not None
        else None
    )

    backbone = encoder.backbone_parameters()
    new_parameters = (
        encoder.new_parameters()
        + list(glass_head.parameters())
        + list(normal_head.parameters())
        + (list(reflection_head.parameters()) if reflection_head is not None else [])
    )
    optimizer = torch.optim.AdamW(
        [
            {"params": backbone, "lr": float(training["backbone_learning_rate"])},
            {"params": new_parameters, "lr": float(training["new_module_learning_rate"])},
        ],
        weight_decay=float(training["weight_decay"]),
    )
    warmup = int(training["warmup_steps"])

    def lr_factor(step: int) -> float:
        if step < warmup:
            return max(step, 1) / max(warmup, 1)
        progress = (step - warmup) / max(steps - warmup, 1)
        return 0.5 * (1.0 + math.cos(math.pi * min(max(progress, 0.0), 1.0)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)
    validation_steps = set(int(value) for value in training["validation_steps"])
    args.run_dir.mkdir(parents=True, exist_ok=True)
    history = []
    best = None
    started = time.time()
    torch.cuda.reset_peak_memory_stats()
    encoder.train()
    glass_head.train()
    normal_head.train()
    if reflection_head is not None:
        reflection_head.train()
    if reflection_loader is None:
        training_batches = (
            (glass_batch, normal_batch, None)
            for glass_batch, normal_batch in zip(glass_loader, normal_loader)
        )
    else:
        training_batches = zip(glass_loader, normal_loader, reflection_loader)
    reflection_weight = float(training.get("reflection_loss_weight", 0.0))
    trainable_modules = (
        list(encoder.parameters())
        + list(glass_head.parameters())
        + list(normal_head.parameters())
        + (list(reflection_head.parameters()) if reflection_head is not None else [])
    )
    for step, (glass_batch, normal_batch, reflection_batch) in enumerate(
        training_batches, start=1
    ):
        optimizer.zero_grad(set_to_none=True)
        glass_rgb = glass_batch["rgb"].cuda(non_blocking=True)
        glass_polar = glass_batch["polar"].cuda(non_blocking=True)
        glass_mask = glass_batch["mask"].cuda(non_blocking=True)
        normal_intensity = normal_batch["intensity"].cuda(non_blocking=True)
        normal_polar = normal_batch["polar"].cuda(non_blocking=True)
        normal_target = normal_batch["normal"].cuda(non_blocking=True)
        normal_mask = normal_batch["mask"].cuda(non_blocking=True)
        if reflection_batch is not None:
            reflection_intensity = reflection_batch["intensity"].cuda(
                non_blocking=True
            )
            reflection_polar = reflection_batch["polar"].cuda(non_blocking=True)
            reflection_target = reflection_batch["target"].cuda(non_blocking=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            logits = glass_head(
                encoder.encode(glass_rgb, glass_polar, "glass"), tuple(glass_mask.shape[-2:])
            )[:, 0]
            predicted_normal = normal_head(
                encoder.encode(normal_intensity, normal_polar, "normal"),
                tuple(normal_target.shape[-2:]),
            )
            loss_glass = glass_loss(logits, glass_mask)
            loss_normal = normal_loss(predicted_normal, normal_target, normal_mask)
            loss = loss_glass + loss_normal
            loss_reflection = None
            if reflection_batch is not None:
                assert reflection_head is not None
                predicted_reflection = reflection_head(
                    encoder.encode(
                        reflection_intensity, reflection_polar, "reflection"
                    ),
                    reflection_intensity,
                    tuple(reflection_target.shape[-2:]),
                )
                loss_reflection = reflection_loss(
                    predicted_reflection, reflection_target
                )
                loss = loss + reflection_weight * loss_reflection
        loss.backward()
        torch.nn.utils.clip_grad_norm_(
            trainable_modules,
            float(training["gradient_clip_norm"]),
        )
        optimizer.step()
        scheduler.step()
        if step % 50 == 0:
            reflection_message = (
                ""
                if loss_reflection is None
                else f" reflection={loss_reflection.detach().item():.5f}"
            )
            print(
                f"step={step}/{steps} total={loss.detach().item():.5f} "
                f"glass={loss_glass.detach().item():.5f} "
                f"normal={loss_normal.detach().item():.5f}{reflection_message}",
                flush=True,
            )
        if step in validation_steps or step == steps:
            glass_metrics = evaluate_glass(encoder, glass_head, glass_eval_loader(glass_probe_ids))
            normal_metrics = evaluate_normal(encoder, normal_head, normal_eval_loader(normal_probe_ids))
            reflection_metrics = None
            if reflection_head is not None:
                reflection_metrics = evaluate_reflection(
                    encoder,
                    reflection_head,
                    reflection_eval_loader(reflection_probe_records),
                )
            score = glass_metrics["macro_iou_percent"] / 100.0 + 1.0 - normal_metrics["group_macro_mean"] / 90.0
            history_row = {
                "step": step,
                "score": score,
                "glass_probe": compact_metrics(glass_metrics),
                "normal_probe": compact_metrics(normal_metrics),
            }
            if reflection_metrics is not None:
                history_row["reflection_probe"] = compact_metrics(
                    reflection_metrics
                )
            history.append(history_row)
            if best is None or score > best["score"]:
                best = {
                    "step": step,
                    "score": score,
                    "glass_iou": glass_metrics["macro_iou_percent"],
                    "normal_mae": normal_metrics["group_macro_mean"],
                }
                if reflection_metrics is not None:
                    best["reflection_psnr"] = reflection_metrics[
                        "scene_macro_psnr"
                    ]
                checkpoint_state = {
                    "encoder": encoder.state_dict(),
                    "glass_head": glass_head.state_dict(),
                    "normal_head": normal_head.state_dict(),
                    "variant": args.variant,
                    "seed": args.seed,
                    "step": step,
                    "config": config,
                }
                if reflection_head is not None:
                    checkpoint_state["reflection_head"] = reflection_head.state_dict()
                torch.save(
                    checkpoint_state,
                    args.run_dir / "best.pt",
                )
            reflection_message = (
                ""
                if reflection_metrics is None
                else f" reflection_PSNR={reflection_metrics['scene_macro_psnr']:.3f}"
            )
            print(
                f"development step={step} "
                f"glass_IoU={glass_metrics['macro_iou_percent']:.3f} "
                f"normal_MAE={normal_metrics['group_macro_mean']:.3f}"
                f"{reflection_message} score={score:.5f}",
                flush=True,
            )
            encoder.train()
            glass_head.train()
            normal_head.train()
            if reflection_head is not None:
                reflection_head.train()
        if step >= steps:
            break
    if best is None:
        raise RuntimeError("No checkpoint selected")
    training_peak = int(torch.cuda.max_memory_allocated())

    checkpoint = torch.load(args.run_dir / "best.pt", map_location="cpu", weights_only=False)
    encoder.load_state_dict(checkpoint["encoder"], strict=True)
    glass_head.load_state_dict(checkpoint["glass_head"], strict=True)
    normal_head.load_state_dict(checkpoint["normal_head"], strict=True)
    if reflection_head is not None:
        reflection_head.load_state_dict(checkpoint["reflection_head"], strict=True)
    full_glass = evaluate_glass(encoder, glass_head, glass_eval_loader(glass_split["development"]))
    full_normal = evaluate_normal(encoder, normal_head, normal_eval_loader(normal_split["development"]))
    full_reflection = None
    if reflection_head is not None:
        full_reflection = evaluate_reflection(
            encoder,
            reflection_head,
            reflection_eval_loader(development_reflection_records),
        )

    encoder_parameters = encoder.parameter_report()
    glass_head_parameters = sum(parameter.numel() for parameter in glass_head.parameters())
    normal_head_parameters = sum(parameter.numel() for parameter in normal_head.parameters())
    reflection_head_parameters = (
        sum(parameter.numel() for parameter in reflection_head.parameters())
        if reflection_head is not None
        else 0
    )
    head_parameters = {
        "glass": glass_head_parameters,
        "normal": normal_head_parameters,
        **(
            {"reflection": reflection_head_parameters}
            if reflection_head is not None
            else {}
        ),
    }
    total_parameters = int(encoder_parameters["encoder_total"]) + sum(
        head_parameters.values()
    )
    active_by_task = {
        task: encoder.active_encoder_parameters(task) + head_parameters[task]
        for task in tasks
    }
    incremental_by_task = {
        task: encoder.task_specific_parameters(task) + head_parameters[task]
        for task in tasks
    }
    torch.cuda.reset_peak_memory_stats()
    glass_timing = benchmark(
        encoder,
        glass_head,
        normal_head,
        reflection_head,
        task="glass",
        size=int(eval_config["glass_input_size"]),
    )
    glass_peak = int(torch.cuda.max_memory_allocated())
    torch.cuda.reset_peak_memory_stats()
    normal_timing = benchmark(
        encoder,
        glass_head,
        normal_head,
        reflection_head,
        task="normal",
        size=int(eval_config["normal_input_size"]),
    )
    normal_peak = int(torch.cuda.max_memory_allocated())
    reflection_timing = None
    reflection_peak = None
    if reflection_head is not None:
        torch.cuda.reset_peak_memory_stats()
        reflection_timing = benchmark(
            encoder,
            glass_head,
            normal_head,
            reflection_head,
            task="reflection",
            size=int(eval_config["reflection_input_size"]),
        )
        reflection_peak = int(torch.cuda.max_memory_allocated())

    result = {
        "experiment": config["protocol"],
        "protocol": config["protocol"],
        "variant": args.variant,
        "seed": args.seed,
        "probe": {
            "selection_seed": probe_seed,
            "glass_samples": len(glass_probe_ids),
            "normal_samples": len(normal_probe_ids),
            "glass_ids": glass_probe_ids,
            "normal_ids": normal_probe_ids,
            **(
                {
                    "reflection_samples": len(reflection_probe_records),
                    "reflection_keys": [
                        record.key for record in reflection_probe_records
                    ],
                }
                if reflection_head is not None
                else {}
            ),
        },
        "history": history,
        "selected_checkpoint": {
            "path": str(args.run_dir / "best.pt"),
            "sha256": sha256(args.run_dir / "best.pt"),
            **best,
        },
        "full_development": {
            "glass": full_glass,
            "normal": full_normal,
            **(
                {"reflection": full_reflection}
                if full_reflection is not None
                else {}
            ),
        },
        "parameters": {
            **encoder_parameters,
            "heads": head_parameters,
            "active_total_by_task": active_by_task,
            "incremental_by_task": incremental_by_task,
            "resident_total": total_parameters,
        },
        "system": {
            "training_wall_seconds": time.time() - started,
            "training_peak_gpu_memory_bytes": training_peak,
            "glass_batch1": {**glass_timing, "peak_gpu_memory_bytes": glass_peak},
            "normal_batch1": {**normal_timing, "peak_gpu_memory_bytes": normal_peak},
            **(
                {
                    "reflection_batch1": {
                        **reflection_timing,
                        "peak_gpu_memory_bytes": reflection_peak,
                    }
                }
                if reflection_timing is not None
                else {}
            ),
        },
        "test_access": {
            "rgbpglass_official_test": False,
            "sfpuel_real1_sync": False,
            **(
                {"polargb_release_test": False}
                if reflection_head is not None
                else {}
            ),
        },
        "checkpoint_selection": {
            "uses_glass_development": True,
            "uses_normal_development": True,
            "uses_reflection_development": False,
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
        },
        "claim_boundary": config["claim_boundary"],
    }
    full_path = args.run_dir / "result.json"
    full_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    compact = json.loads(json.dumps(result))
    compact["probe"].pop("glass_ids", None)
    compact["probe"].pop("normal_ids", None)
    compact["probe"].pop("reflection_keys", None)
    for metrics in compact["full_development"].values():
        metrics.pop("rows", None)
    compact["full_result"] = str(full_path)
    compact["full_result_sha256"] = sha256(full_path)
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_output.write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"variant": args.variant, "best": best, "parameters": result["parameters"], "system": result["system"]}, indent=2))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
