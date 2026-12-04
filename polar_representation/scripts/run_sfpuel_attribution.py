#!/usr/bin/env python3
"""Train one matched SfPUEL B0/B1/B2 compact surface-normal run."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import time
from typing import Any, Sequence

import numpy as np
from PIL import Image
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from polrep.pilot import MitB0PolarRestoration, capacity_matched_representation


MODE_MAP = {
    "B0_s0": "C0_s0",
    "B1_repeat": "C1_repeat",
    "B2_raw4": "C6_raw4",
    "B3_qu": "C5_qu",
    "B4_qu_valid": "C8_qu_valid",
}
ANGLE_FOLDERS = ("pol000", "pol045", "pol090", "pol135")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def group_id(identifier: str) -> str:
    return identifier.split("_", 1)[0]


def load_rgb(path: Path) -> torch.Tensor:
    with Image.open(path) as image:
        array = np.asarray(image.convert("RGB"), dtype=np.uint8)
    return torch.from_numpy(np.array(array, copy=True)).permute(2, 0, 1).float().div_(255.0)


def load_sample(root: Path, identifier: str) -> tuple[torch.Tensor, ...]:
    angles = torch.stack(
        [load_rgb(root / folder / f"{identifier}.png") for folder in ANGLE_FOLDERS]
    )
    normal = load_rgb(root / "normal" / f"{identifier}.png") * 2.0 - 1.0
    normal = F.normalize(normal[None], p=2, dim=1)[0]
    with Image.open(root / "mask" / f"{identifier}.png") as image:
        mask_array = np.asarray(image.convert("L"), dtype=np.uint8) > 0
    mask = torch.from_numpy(np.array(mask_array, copy=True)).float()
    return angles, normal, mask


def representation(mode: str, angles: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    intensity = angles.mean(dim=0)
    polar = capacity_matched_representation(MODE_MAP[mode], angles, intensity)
    return intensity, polar


def group_equal_plan(
    identifiers: list[str], *, steps: int, batch_size: int, seed: int
) -> list[tuple[str, int]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for identifier in identifiers:
        groups[group_id(identifier)].append(identifier)
    ordered = sorted(groups)
    rng = random.Random(seed)
    plan = []
    for _ in range(steps * batch_size):
        group = ordered[rng.randrange(len(ordered))]
        candidates = groups[group]
        plan.append((candidates[rng.randrange(len(candidates))], rng.randrange(2**31)))
    return plan


class TrainingDataset(Dataset):
    def __init__(
        self, root: Path, plan: list[tuple[str, int]], *, mode: str, patch_size: int
    ) -> None:
        self.root = root
        self.plan = plan
        self.mode = mode
        self.patch_size = patch_size

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier, crop_seed = self.plan[index]
        angles, normal, mask = load_sample(self.root, identifier)
        height, width = mask.shape
        rng = random.Random(crop_seed)
        top = rng.randint(0, height - self.patch_size)
        left = rng.randint(0, width - self.patch_size)
        selection = (..., slice(top, top + self.patch_size), slice(left, left + self.patch_size))
        angles = angles[selection]
        normal = normal[selection]
        mask = mask[top : top + self.patch_size, left : left + self.patch_size]
        intensity, polar = representation(self.mode, angles)
        return {
            "intensity": intensity,
            "polar": polar,
            "normal": normal,
            "mask": mask,
            "sample_id": identifier,
        }


class EvaluationDataset(Dataset):
    def __init__(self, root: Path, identifiers: list[str], *, mode: str, size: int) -> None:
        self.root = root
        self.identifiers = identifiers
        self.mode = mode
        self.size = size

    def __len__(self) -> int:
        return len(self.identifiers)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier = self.identifiers[index]
        angles, normal, mask = load_sample(self.root, identifier)
        if tuple(mask.shape) != (self.size, self.size):
            angles = F.interpolate(
                angles, size=(self.size, self.size), mode="bilinear", align_corners=False
            )
            normal = F.interpolate(
                normal[None], size=(self.size, self.size), mode="bilinear", align_corners=False
            )[0]
            normal = F.normalize(normal[None], p=2, dim=1)[0]
            mask = F.interpolate(
                mask[None, None], size=(self.size, self.size), mode="nearest"
            )[0, 0]
        intensity, polar = representation(self.mode, angles)
        return {
            "intensity": intensity,
            "polar": polar,
            "normal": normal,
            "mask": mask,
            "sample_id": identifier,
        }


class MultiScaleNormalHead(nn.Module):
    def __init__(
        self, channels: Sequence[int] = (32, 64, 160, 256), width: int = 64
    ) -> None:
        super().__init__()
        self.projections = nn.ModuleList([nn.Conv2d(value, width, 1) for value in channels])
        self.fuse = nn.Sequential(
            nn.Conv2d(width * len(channels), width * 2, 3, padding=1),
            nn.GELU(),
            nn.Conv2d(width * 2, width, 3, padding=1),
            nn.GELU(),
            nn.Conv2d(width, 3, 1),
        )

    def forward(
        self, features: Sequence[torch.Tensor], output_size: tuple[int, int]
    ) -> torch.Tensor:
        target = features[0].shape[-2:]
        projected = [
            F.interpolate(layer(feature), target, mode="bilinear", align_corners=False)
            for layer, feature in zip(self.projections, features)
        ]
        normal = self.fuse(torch.cat(projected, dim=1))
        normal = F.interpolate(normal, output_size, mode="bilinear", align_corners=False)
        return F.normalize(normal, p=2, dim=1, eps=1e-6)


def sample_metrics(
    prediction: torch.Tensor, target: torch.Tensor, mask: torch.Tensor
) -> dict[str, float | int]:
    dot = (prediction * target).sum(dim=0).clamp(-1, 1)
    error = torch.rad2deg(torch.acos(dot))[mask > 0.5].float().cpu().numpy()
    return {
        "mean": float(error.mean()),
        "median": float(np.median(error)),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "acc_11_25": float(np.mean(error < 11.25)),
        "acc_22_50": float(np.mean(error < 22.5)),
        "acc_30_00": float(np.mean(error < 30.0)),
        "valid_pixels": int(error.size),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_group[group_id(row["sample_id"])].append(row)
    group_values = {
        group: {
            metric: float(np.mean([row[metric] for row in values]))
            for metric in metrics
        }
        for group, values in by_group.items()
    }
    return {
        "samples": len(rows),
        "groups": len(by_group),
        **{
            f"sample_macro_{metric}": float(np.mean([row[metric] for row in rows]))
            for metric in metrics
        },
        **{
            f"group_macro_{metric}": float(
                np.mean([value[metric] for value in group_values.values()])
            )
            for metric in metrics
        },
        "per_group": dict(sorted(group_values.items())),
        "rows": rows,
    }


def set_train_mode(encoder: MitB0PolarRestoration, head: nn.Module) -> None:
    encoder.eval()
    encoder.adapter.train()
    head.train()


def evaluate(
    encoder: MitB0PolarRestoration,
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
            prediction = head(
                encoder.encode(intensity, polar), tuple(target.shape[-2:])
            ).float()
            rows.append(
                {
                    "sample_id": batch["sample_id"][0],
                    **sample_metrics(prediction[0], target[0], mask[0]),
                }
            )
    return summarize(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--mode", choices=sorted(MODE_MAP), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    split = json.loads(args.split.read_text(encoding="utf-8"))
    if args.mode not in config["modes"] or args.seed not in config["paired_final_seeds"]:
        raise ValueError("Mode or seed is outside the frozen protocol")
    training = config["training"]
    plan = group_equal_plan(
        split["fit"],
        steps=int(training["steps"]),
        batch_size=int(training["batch_size"]),
        seed=args.seed,
    )
    train_loader = DataLoader(
        TrainingDataset(
            args.data_root,
            plan,
            mode=args.mode,
            patch_size=int(training["patch_size"]),
        ),
        batch_size=int(training["batch_size"]),
        shuffle=False,
        num_workers=int(training["num_workers"]),
        pin_memory=True,
        persistent_workers=int(training["num_workers"]) > 0,
        drop_last=True,
    )
    development_loader = DataLoader(
        EvaluationDataset(
            args.data_root,
            split["development"],
            mode=args.mode,
            size=int(config["validation"]["input_size"]),
        ),
        batch_size=1,
        shuffle=False,
        num_workers=int(training["num_workers"]),
        pin_memory=True,
        persistent_workers=int(training["num_workers"]) > 0,
    )

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    encoder = MitB0PolarRestoration(
        config["backbone"], pretrained=True, residual_scale=0.1
    ).cuda()
    for parameter in encoder.parameters():
        parameter.requires_grad = False
    encoder.fusion_scale.requires_grad = True
    for parameter in encoder.adapter.parameters():
        parameter.requires_grad = True
    channels = tuple(layer.in_channels for layer in encoder.head.projections)
    head = MultiScaleNormalHead(
        channels, width=int(config["normal_head_width"])
    ).cuda()
    trainable = [*encoder.adapter.parameters(), encoder.fusion_scale, *head.parameters()]
    optimizer = torch.optim.AdamW(
        trainable,
        lr=float(training["learning_rate"]),
        weight_decay=float(training["weight_decay"]),
    )
    steps = int(training["steps"])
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
    set_train_mode(encoder, head)
    running_loss = 0.0
    for step, batch in enumerate(train_loader, start=1):
        intensity = batch["intensity"].cuda(non_blocking=True)
        polar = batch["polar"].cuda(non_blocking=True)
        target = batch["normal"].cuda(non_blocking=True)
        mask = batch["mask"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            prediction = head(
                encoder.encode(intensity, polar), tuple(target.shape[-2:])
            )
            cosine = 1.0 - (prediction * target).sum(dim=1).clamp(-1, 1)
            loss = (cosine * mask).sum() / mask.sum().clamp_min(1.0)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(
            trainable, float(training["gradient_clip_norm"])
        )
        optimizer.step()
        scheduler.step()
        running_loss += float(loss.detach())
        if step % 50 == 0:
            print(f"step={step}/{steps} loss={running_loss / 50:.6f}", flush=True)
            running_loss = 0.0
        if step in validation_steps or step == steps:
            metrics = evaluate(encoder, head, development_loader)
            row = {"step": step, "development": metrics}
            history.append(row)
            score = metrics["group_macro_mean"]
            rmse = metrics["group_macro_rmse"]
            if best is None or score < best["mean"] or (
                score == best["mean"] and rmse < best["rmse"]
            ):
                best = {"step": step, "mean": score, "rmse": rmse}
                torch.save(
                    {
                        "adapter": encoder.adapter.state_dict(),
                        "fusion_scale": encoder.fusion_scale.detach().cpu(),
                        "head": head.state_dict(),
                        "mode": args.mode,
                        "seed": args.seed,
                        "step": step,
                        "config": config,
                        "development": metrics,
                    },
                    args.run_dir / "best.pt",
                )
            print(
                f"development step={step} MAE={score:.4f} RMSE={rmse:.4f}",
                flush=True,
            )
            set_train_mode(encoder, head)
        if step >= steps:
            break
    if best is None:
        raise RuntimeError("No development checkpoint selected")

    result = {
        "experiment": "sfpuel-mit-b0-normal-attribution-run-v1",
        "protocol": config["protocol"],
        "mode": args.mode,
        "seed": args.seed,
        "data": {
            "root": str(args.data_root),
            "fit_samples": len(split["fit"]),
            "development_samples": len(split["development"]),
            "split": str(args.split),
            "split_sha256": sha256(args.split),
            "public_real_test_accessed": False,
        },
        "training": {
            "steps": steps,
            "wall_seconds": time.time() - started,
            "trainable_parameters": sum(value.numel() for value in trainable),
            "backbone_parameters": sum(value.numel() for value in encoder.backbone.parameters()),
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "history": history,
        "selected_checkpoint": {
            "path": str(args.run_dir / "best.pt"),
            "sha256": sha256(args.run_dir / "best.pt"),
            **best,
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
        },
        "claim_boundary": (
            "Synthetic fit/development calibration only. Public real tests do not select budget or checkpoints. "
            "B0/B1/B2 share initialization, sampler, trainable capacity, loss, and checkpoint policy. Normal "
            "estimation is a geometry probe rather than image quality or full 3D reconstruction."
        ),
    }
    full_result = args.run_dir / "result.json"
    full_result.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if args.evidence_output is not None:
        compact = json.loads(json.dumps(result))
        for row in compact["history"]:
            row["development"].pop("rows", None)
            row["development"].pop("per_group", None)
        compact["full_result"] = str(full_result)
        compact["full_result_sha256"] = sha256(full_result)
        args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_output.write_text(
            json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(f"wrote {full_result}")


if __name__ == "__main__":
    main()
