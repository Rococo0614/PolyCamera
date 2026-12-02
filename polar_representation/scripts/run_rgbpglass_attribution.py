#!/usr/bin/env python3
"""Train one matched RGB/derived-polar RGBP-Glass segmentation run."""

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
from PIL import Image
from scipy.ndimage import binary_erosion, distance_transform_edt
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from polrep.pilot import MitB0PolarRestoration
from scripts.run_zju_frozen_transfer import SegmentationHead


MODES = ("B0_rgb", "B1_repeat", "B2d_periodic")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_rgb(path: Path, *, reverse_channels: bool = False) -> torch.Tensor:
    with Image.open(path) as image:
        array = np.asarray(image.convert("RGB"), dtype=np.uint8)
    if reverse_channels:
        array = array[..., ::-1]
    return torch.from_numpy(np.array(array, copy=True)).permute(2, 0, 1).float().div_(255.0)


def load_mask(path: Path) -> torch.Tensor:
    with Image.open(path) as image:
        array = np.asarray(image.convert("1"), dtype=np.bool_)
    return torch.from_numpy(np.array(array, copy=True)).float()


def periodic_components(root: Path, identifier: str) -> tuple[torch.Tensor, ...]:
    rgb = load_rgb(root / "image" / f"{identifier}_rgb.tiff")
    # The released inference code reverses AoLP/DoLP TIFF channels before ToTensor.
    aolp = load_rgb(
        root / "aolp" / f"{identifier}_aolp.tiff", reverse_channels=True
    )
    dolp = load_rgb(
        root / "dolp" / f"{identifier}_dolp.tiff", reverse_channels=True
    ).clamp(0, 1)
    angle2 = 2.0 * math.pi * aolp
    q = dolp * torch.cos(angle2)
    u = dolp * torch.sin(angle2)
    mask = load_mask(root / "mask" / f"{identifier}_mask.png")
    return rgb, q, u, dolp, mask


def make_representation(
    mode: str,
    rgb: torch.Tensor,
    q: torch.Tensor,
    u: torch.Tensor,
    dolp: torch.Tensor,
) -> torch.Tensor:
    if mode == "B0_rgb":
        return torch.zeros((12, *rgb.shape[-2:]), dtype=rgb.dtype)
    if mode == "B1_repeat":
        return (2.0 * rgb - 1.0).repeat(4, 1, 1)
    if mode == "B2d_periodic":
        return torch.cat((q, u, dolp, torch.zeros_like(dolp)), dim=0)
    raise ValueError(f"Unknown mode {mode}")


def resize_components(
    values: tuple[torch.Tensor, ...], size: tuple[int, int]
) -> tuple[torch.Tensor, ...]:
    rgb, q, u, dolp, mask = values
    continuous = torch.cat((rgb, q, u, dolp), dim=0)[None]
    continuous = F.interpolate(
        continuous, size=size, mode="bilinear", align_corners=False
    )[0]
    rgb, q, u, dolp = torch.split(continuous, 3, dim=0)
    mask = F.interpolate(mask[None, None], size=size, mode="nearest")[0, 0]
    return rgb, q, u, dolp, mask


def training_transform(
    values: tuple[torch.Tensor, ...],
    *,
    seed: int,
    patch_size: int,
    short_min: int,
    short_max: int,
) -> tuple[torch.Tensor, ...]:
    rng = random.Random(seed)
    rgb = values[0]
    height, width = rgb.shape[-2:]
    short = rng.randrange(short_min // 8, short_max // 8 + 1) * 8
    scale = short / min(height, width)
    size = (round(height * scale), round(width * scale))
    values = resize_components(values, size)
    height, width = values[0].shape[-2:]
    top = rng.randint(0, height - patch_size)
    left = rng.randint(0, width - patch_size)
    crop = (..., slice(top, top + patch_size), slice(left, left + patch_size))
    output = tuple(value[crop] for value in values[:-1]) + (
        values[-1][top : top + patch_size, left : left + patch_size],
    )
    if rng.random() < 0.5:
        output = tuple(torch.rot90(value, 2, dims=(-2, -1)) for value in output)
    return output


def group_equal_plan(
    identifiers: list[str], *, steps: int, batch_size: int, seed: int
) -> list[tuple[str, int]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for identifier in identifiers:
        groups[identifier[:12]].append(identifier)
    ordered = sorted(groups)
    rng = random.Random(seed)
    plan = []
    for _ in range(steps * batch_size):
        group = ordered[rng.randrange(len(ordered))]
        candidates = groups[group]
        plan.append((candidates[rng.randrange(len(candidates))], rng.randrange(2**31)))
    return plan


class PlannedTrainingDataset(Dataset):
    def __init__(
        self,
        root: Path,
        plan: list[tuple[str, int]],
        *,
        mode: str,
        patch_size: int,
        short_min: int,
        short_max: int,
    ) -> None:
        self.root = root
        self.plan = plan
        self.mode = mode
        self.patch_size = patch_size
        self.short_min = short_min
        self.short_max = short_max

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier, transform_seed = self.plan[index]
        rgb, q, u, dolp, mask = training_transform(
            periodic_components(self.root, identifier),
            seed=transform_seed,
            patch_size=self.patch_size,
            short_min=self.short_min,
            short_max=self.short_max,
        )
        return {
            "rgb": rgb,
            "polar": make_representation(self.mode, rgb, q, u, dolp),
            "mask": mask,
            "sample_id": identifier,
        }


class EvaluationDataset(Dataset):
    def __init__(
        self, root: Path, identifiers: list[str], *, mode: str, input_size: int
    ) -> None:
        self.root = root
        self.identifiers = identifiers
        self.mode = mode
        self.input_size = input_size

    def __len__(self) -> int:
        return len(self.identifiers)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier = self.identifiers[index]
        native = periodic_components(self.root, identifier)
        mask = native[-1]
        rgb, q, u, dolp, _ = resize_components(
            native, (self.input_size, self.input_size)
        )
        return {
            "rgb": rgb,
            "polar": make_representation(self.mode, rgb, q, u, dolp),
            "mask": mask,
            "sample_id": identifier,
        }


def boundary_f_score(prediction: np.ndarray, target: np.ndarray) -> float:
    pred_boundary = prediction ^ binary_erosion(prediction)
    target_boundary = target ^ binary_erosion(target)
    tolerance = int(math.ceil(0.0075 * math.hypot(*target.shape)))
    if not pred_boundary.any():
        return 1.0 if not target_boundary.any() else 0.0
    if not target_boundary.any():
        return 0.0
    target_distance = distance_transform_edt(~target_boundary)
    pred_distance = distance_transform_edt(~pred_boundary)
    precision = float(np.mean(target_distance[pred_boundary] <= tolerance))
    recall = float(np.mean(pred_distance[target_boundary] <= tolerance))
    return 2.0 * precision * recall / max(precision + recall, 1e-12)


def sample_metrics(probability: np.ndarray, target: np.ndarray) -> dict[str, float]:
    prediction = probability >= 0.5
    truth = target.astype(bool)
    tp = int(np.logical_and(prediction, truth).sum())
    tn = int(np.logical_and(~prediction, ~truth).sum())
    fp = int(np.logical_and(prediction, ~truth).sum())
    fn = int(np.logical_and(~prediction, truth).sum())
    recall_positive = tp / max(tp + fn, 1)
    recall_negative = tn / max(tn + fp, 1)
    return {
        "iou_percent": 100.0 * tp / max(tp + fp + fn, 1),
        "ber_percent": 100.0 * (1.0 - 0.5 * (recall_positive + recall_negative)),
        "mae": float(np.mean(np.abs(probability - truth))),
        "boundary_f": boundary_f_score(prediction, truth),
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    names = ("iou_percent", "ber_percent", "mae", "boundary_f")
    totals = {name: sum(row[name] for row in rows) / len(rows) for name in names}
    tp = sum(row["tp"] for row in rows)
    fp = sum(row["fp"] for row in rows)
    fn = sum(row["fn"] for row in rows)
    return {
        "samples": len(rows),
        **{f"macro_{name}": float(value) for name, value in totals.items()},
        "micro_iou_percent": 100.0 * tp / max(tp + fp + fn, 1),
        "rows": rows,
    }


def set_train_mode(encoder: MitB0PolarRestoration, head: nn.Module) -> None:
    encoder.eval()
    encoder.adapter.train()
    head.train()


def evaluate(
    encoder: MitB0PolarRestoration,
    head: SegmentationHead,
    loader: DataLoader,
) -> dict[str, Any]:
    encoder.eval()
    head.eval()
    rows = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            rgb = batch["rgb"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            native_mask = batch["mask"]
            logits = head(
                encoder.encode(rgb, polar), tuple(native_mask.shape[-2:])
            )[:, 0]
            probability = torch.sigmoid(logits).float().cpu().numpy()[0]
            truth = native_mask.numpy()[0]
            rows.append(
                {
                    "sample_id": batch["sample_id"][0],
                    **sample_metrics(probability, truth),
                }
            )
    return summarize(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    split = json.loads(args.split.read_text(encoding="utf-8"))
    if args.mode not in config["modes"]:
        raise ValueError(f"Mode {args.mode} is not frozen in config")
    if args.seed not in config["paired_final_seeds"]:
        raise ValueError(f"Seed {args.seed} is not frozen in paired_final_seeds")
    training = config["training"]
    plan = group_equal_plan(
        split["fit"],
        steps=int(training["steps"]),
        batch_size=int(training["batch_size"]),
        seed=args.seed,
    )
    train_loader = DataLoader(
        PlannedTrainingDataset(
            args.data_root,
            plan,
            mode=args.mode,
            patch_size=int(training["patch_size"]),
            short_min=int(training["resize_short_side_min"]),
            short_max=int(training["resize_short_side_max"]),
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
            input_size=int(config["evaluation"]["model_input_size"]),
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
    head = SegmentationHead(
        channels, classes=1, width=int(config["segmentation_head_width"])
    ).cuda()
    trainable = [
        *encoder.adapter.parameters(),
        encoder.fusion_scale,
        *head.parameters(),
    ]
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
        rgb = batch["rgb"].cuda(non_blocking=True)
        polar = batch["polar"].cuda(non_blocking=True)
        mask = batch["mask"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            logits = head(encoder.encode(rgb, polar), tuple(mask.shape[-2:]))[:, 0]
            bce = F.binary_cross_entropy_with_logits(logits, mask)
            probability = torch.sigmoid(logits)
            intersection = (probability * mask).sum(dim=(-2, -1))
            dice_loss = 1.0 - (
                (2.0 * intersection + 1.0)
                / (probability.sum(dim=(-2, -1)) + mask.sum(dim=(-2, -1)) + 1.0)
            ).mean()
            loss = bce + dice_loss
        loss.backward()
        torch.nn.utils.clip_grad_norm_(
            trainable, float(training["gradient_clip_norm"])
        )
        optimizer.step()
        scheduler.step()
        running_loss += float(loss.detach())
        if step % 50 == 0:
            print(
                f"step={step}/{steps} loss={running_loss / 50:.6f}", flush=True
            )
            running_loss = 0.0
        if step in validation_steps or step == steps:
            metrics = evaluate(encoder, head, development_loader)
            row = {"step": step, "development": metrics}
            history.append(row)
            score = metrics["macro_iou_percent"]
            ber = metrics["macro_ber_percent"]
            if best is None or score > best["iou_percent"] or (
                score == best["iou_percent"] and ber < best["ber_percent"]
            ):
                best = {"step": step, "iou_percent": score, "ber_percent": ber}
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
                f"development step={step} IoU={score:.3f} BER={ber:.3f}",
                flush=True,
            )
            set_train_mode(encoder, head)
        if step >= steps:
            break
    if best is None:
        raise RuntimeError("No development checkpoint was selected")

    result = {
        "experiment": "rgbp-glass-mit-b0-attribution-run-v1",
        "protocol": config["protocol"],
        "mode": args.mode,
        "seed": args.seed,
        "data": {
            "fit_samples": len(split["fit"]),
            "development_samples": len(split["development"]),
            "data_root": str(args.data_root),
            "split": str(args.split),
            "split_sha256": sha256(args.split),
            "official_test_accessed": False,
        },
        "training": {
            "steps": steps,
            "wall_seconds": time.time() - started,
            "trainable_parameters": sum(value.numel() for value in trainable),
            "backbone_parameters": sum(
                value.numel() for value in encoder.backbone.parameters()
            ),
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
            "Fit/development calibration only; official test files are not read. B2d uses released derived "
            "AoLP/DoLP and is not measured raw4. Segmentation is a representation probe, not image quality."
        ),
    }
    full_result_path = args.run_dir / "result.json"
    full_result_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if args.evidence_output is not None:
        compact = json.loads(json.dumps(result))
        for row in compact["history"]:
            row["development"].pop("rows", None)
        compact["full_result"] = str(full_result_path)
        compact["full_result_sha256"] = sha256(full_result_path)
        args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_output.write_text(
            json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(f"wrote {full_result_path}")


if __name__ == "__main__":
    main()
