#!/usr/bin/env python3
"""Train a matched small segmentation head on a frozen PolaRGB source encoder."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import random
import re
import time
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, RandomSampler

from polrep.pilot import MitB0PolarRestoration, capacity_matched_representation


def read_manifest(path: Path, root: Path, split: str) -> list[dict[str, Path | str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    return [
        {
            "sample_id": row["sample_id"],
            "split": row["split"],
            "angles": [root / row[name] for name in ("i0", "i45", "i90", "i135")],
            "label": root / row["label"],
        }
        for row in rows
        if row["split"] == split
    ]


def image_tensor(path: Path) -> torch.Tensor:
    array = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(array).permute(2, 0, 1)


def capture_date(record: dict) -> str:
    match = re.search(r"__(\d{8})", str(record["sample_id"]))
    if match is None:
        raise ValueError(f"Could not parse acquisition date from {record['sample_id']}")
    return match.group(1)


def split_train_development(records: list[dict], development_date: str) -> tuple[list[dict], list[dict]]:
    fit = [record for record in records if capture_date(record) != development_date]
    development = [record for record in records if capture_date(record) == development_date]
    if not fit or not development:
        raise ValueError(
            f"Date holdout {development_date} produced fit={len(fit)} and development={len(development)}"
        )
    return fit, development


def resize_short_side(
    angles: torch.Tensor,
    label: torch.Tensor,
    short_side: int,
) -> tuple[torch.Tensor, torch.Tensor]:
    height, width = label.shape
    if min(height, width) == short_side:
        return angles, label
    if height < width:
        size = (short_side, round(width * short_side / height))
    else:
        size = (round(height * short_side / width), short_side)
    angles = F.interpolate(angles, size, mode="bilinear", align_corners=False)
    label = F.interpolate(label[None, None].float(), size, mode="nearest")[0, 0].long()
    return angles, label


class ZjuDataset(torch.utils.data.Dataset):
    def __init__(
        self,
        records: list[dict],
        *,
        mode: str,
        patch: int | None,
        short_side: int | None = None,
    ) -> None:
        self.records = records
        self.mode = mode
        self.patch = patch
        self.short_side = short_side

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, index: int) -> dict[str, torch.Tensor | str]:
        record = self.records[index]
        angles = torch.stack([image_tensor(path) for path in record["angles"]])
        label = torch.from_numpy(np.array(Image.open(record["label"]), dtype=np.int64, copy=True))
        if self.short_side is not None:
            angles, label = resize_short_side(angles, label, self.short_side)
        if self.patch is not None:
            height, width = label.shape
            top = int(torch.randint(0, height - self.patch + 1, ()).item())
            left = int(torch.randint(0, width - self.patch + 1, ()).item())
            selection = (..., slice(top, top + self.patch), slice(left, left + self.patch))
            angles = angles[selection]
            label = label[top : top + self.patch, left : left + self.patch]
        intensity = angles.mean(dim=0)
        polar = capacity_matched_representation(self.mode, angles, intensity)
        return {"intensity": intensity, "polar": polar, "label": label, "sample_id": record["sample_id"]}


class SegmentationHead(nn.Module):
    def __init__(self, channels: tuple[int, ...], classes: int = 9, width: int = 64) -> None:
        super().__init__()
        self.projections = nn.ModuleList([nn.Conv2d(value, width, 1) for value in channels])
        self.fuse = nn.Sequential(
            nn.Conv2d(width * len(channels), width, 3, padding=1),
            nn.GELU(),
            nn.Conv2d(width, classes, 1),
        )

    def forward(self, features: tuple[torch.Tensor, ...], size: tuple[int, int]) -> torch.Tensor:
        target = features[0].shape[-2:]
        values = [
            F.interpolate(layer(feature), target, mode="bilinear", align_corners=False)
            for layer, feature in zip(self.projections, features)
        ]
        return F.interpolate(self.fuse(torch.cat(values, dim=1)), size, mode="bilinear", align_corners=False)


def evaluate(
    encoder: MitB0PolarRestoration,
    head: SegmentationHead,
    loader: DataLoader,
    classes: int,
) -> dict[str, object]:
    encoder.eval()
    head.eval()
    confusion = torch.zeros(classes, classes, dtype=torch.int64)
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            intensity = batch["intensity"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            labels = batch["label"].cuda(non_blocking=True)
            logits = head(encoder.encode(intensity, polar), labels.shape[-2:])
            prediction = logits.argmax(dim=1)
            indices = labels.flatten() * classes + prediction.flatten()
            confusion += torch.bincount(indices.cpu(), minlength=classes * classes).reshape(classes, classes)
    intersection = confusion.diag().float()
    union = confusion.sum(0).float() + confusion.sum(1).float() - intersection
    valid = union > 0
    iou = torch.where(valid, intersection / union.clamp_min(1), torch.nan)
    return {
        "miou": float(torch.nanmean(iou)),
        "pixel_accuracy": float(intersection.sum() / confusion.sum().clamp_min(1)),
        "per_class_iou": [None if torch.isnan(value) else float(value) for value in iou],
        "confusion": confusion.tolist(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=600)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--patch-size", type=int, default=256)
    parser.add_argument("--validation-short-side", type=int, default=512)
    parser.add_argument("--validation-interval", type=int, default=100)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--development-date", default="20200609")
    parser.add_argument(
        "--encoder-initialization",
        choices=("source", "random_adapter", "no_adapter"),
        default="source",
    )
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    official_train_records = read_manifest(args.manifest, args.root, "train")
    validation_records = read_manifest(args.manifest, args.root, "validation")
    train_records, development_records = split_train_development(
        official_train_records,
        args.development_date,
    )
    train_dataset = ZjuDataset(train_records, mode=args.mode, patch=args.patch_size)
    samples = args.steps * args.batch_size
    sampler = RandomSampler(
        train_dataset,
        replacement=True,
        num_samples=samples,
        generator=torch.Generator().manual_seed(args.seed),
    )
    train_loader = DataLoader(
        train_dataset,
        batch_size=args.batch_size,
        sampler=sampler,
        num_workers=args.workers,
        pin_memory=True,
        drop_last=True,
    )

    development_loader = DataLoader(
        ZjuDataset(
            development_records,
            mode=args.mode,
            patch=None,
            short_side=args.validation_short_side,
        ),
        batch_size=1,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
    )
    official_validation_loader = DataLoader(
        ZjuDataset(
            validation_records,
            mode=args.mode,
            patch=None,
            short_side=args.validation_short_side,
        ),
        batch_size=1,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
    )
    source = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    config = source["config"]
    encoder = MitB0PolarRestoration(
        config["backbone"],
        pretrained=False,
        residual_scale=float(config.get("residual_scale", 0.1)),
    ).cuda().eval()
    encoder.load_state_dict(source["model"], strict=True)
    if args.encoder_initialization == "random_adapter":
        with torch.random.fork_rng(devices=[torch.cuda.current_device()]):
            adapter_seed = args.seed + 9173
            torch.manual_seed(adapter_seed)
            torch.cuda.manual_seed_all(adapter_seed)

            def reset(module: nn.Module) -> None:
                if hasattr(module, "reset_parameters"):
                    module.reset_parameters()

            encoder.adapter.apply(reset)
        with torch.no_grad():
            encoder.fusion_scale.fill_(0.1)
    elif args.encoder_initialization == "no_adapter":
        with torch.no_grad():
            encoder.fusion_scale.zero_()
    for parameter in encoder.parameters():
        parameter.requires_grad = False
    channels = tuple(layer.in_channels for layer in encoder.head.projections)
    head = SegmentationHead(channels).cuda()
    optimizer = torch.optim.AdamW(head.parameters(), lr=1e-3, weight_decay=1e-4)
    started = time.time()
    history = []
    best = None
    iterator = iter(train_loader)
    for step in range(1, args.steps + 1):
        batch = next(iterator)
        intensity = batch["intensity"].cuda(non_blocking=True)
        polar = batch["polar"].cuda(non_blocking=True)
        labels = batch["label"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
            features = tuple(value.detach() for value in encoder.encode(intensity, polar))
        with torch.autocast("cuda", dtype=torch.bfloat16):
            logits = head(features, labels.shape[-2:])
            loss = F.cross_entropy(logits, labels)
        loss.backward()
        optimizer.step()
        if step % args.validation_interval == 0 or step == args.steps:
            metrics = evaluate(encoder, head, development_loader, 9)
            row = {"step": step, "loss": float(loss.detach()), **metrics}
            history.append(row)
            print(f"step={step} loss={row['loss']:.4f} dev_mIoU={row['miou']:.4f}", flush=True)
            if best is None or row["miou"] > best["miou"]:
                best = row
                args.output_dir.mkdir(parents=True, exist_ok=True)
                torch.save({"head": head.state_dict(), "metrics": row}, args.output_dir / "best_head.pt")

    selected_head = torch.load(args.output_dir / "best_head.pt", map_location="cuda", weights_only=False)
    head.load_state_dict(selected_head["head"], strict=True)
    final_validation = evaluate(encoder, head, official_validation_loader, 9)
    print(f"official_validation_mIoU={final_validation['miou']:.4f}", flush=True)

    result = {
        "experiment": "zju-frozen-polargb-encoder-transfer-v1",
        "source_checkpoint": str(args.checkpoint),
        "source_mode": args.mode,
        "source_seed": int(source["seed"]),
        "head_seed": args.seed,
        "encoder_initialization": args.encoder_initialization,
        "protocol": {
            "official_train_samples": len(official_train_records),
            "fit_samples": len(train_records),
            "development_samples": len(development_records),
            "development_holdout_date": args.development_date,
            "official_validation_samples": len(validation_records),
            "classes": 9,
            "steps": args.steps,
            "batch_size": args.batch_size,
            "patch_size": args.patch_size,
            "validation_short_side": args.validation_short_side,
            "augmentation": "aligned random crop only; no flip or rotation because analyzer coordinates would change",
            "checkpoint_selection": "highest internal date-holdout development mIoU",
            "official_validation_policy": "one evaluation after head checkpoint selection",
            "encoder_frozen": True,
            "trainable_head_parameters": sum(value.numel() for value in head.parameters()),
        },
        "history": history,
        "selected_development": best,
        "final_official_validation": final_validation,
        "runtime_seconds": time.time() - started,
        "claim_boundary": (
            "The official ZJU validation split is evaluated once after selecting the head on an acquisition-date holdout "
            "from the official training split. ZJU has no separate public test split, so this remains a transfer pilot "
            "and does not establish broad cross-task generalization."
        ),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"wrote {args.output_dir / 'result.json'}")


if __name__ == "__main__":
    main()
