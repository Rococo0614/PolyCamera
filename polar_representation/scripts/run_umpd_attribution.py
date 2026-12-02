#!/usr/bin/env python3
"""Train one frozen-backbone UMPD B0/B1/B2 attribution calibration run."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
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
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

from polrep.pilot import MitB0PolarRestoration, capacity_matched_representation


MODE_MAP = {
    "B0_s0": "C0_s0",
    "B1_repeat": "C1_repeat",
    "B2_raw4": "C6_raw4",
}


@dataclass(frozen=True)
class UmpdRecord:
    scene: str
    capture_id: str
    cache_path: Path
    target_path: Path
    is_clean: bool


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_angles(path: Path) -> torch.Tensor:
    with np.load(path) as archive:
        values = np.array(archive["angles"], copy=True)
    return torch.from_numpy(values).float().div_(255.0).unsqueeze(1).repeat(1, 3, 1, 1)


def representation(mode: str, angles: torch.Tensor, intensity: torch.Tensor) -> torch.Tensor:
    return capacity_matched_representation(MODE_MAP[mode], angles, intensity)


class UmpdDataset(Dataset):
    def __init__(self, records: list[UmpdRecord], mode: str, patch_size: int) -> None:
        self.records = records
        self.mode = mode
        self.patch_size = patch_size

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, index: int) -> dict[str, Any]:
        record = self.records[index]
        angles = load_angles(record.cache_path)
        target_angles = load_angles(record.target_path)
        intensity = angles.mean(dim=0)
        target = target_angles.mean(dim=0)
        height, width = intensity.shape[-2:]
        if min(height, width) < self.patch_size:
            raise ValueError(f"Patch {self.patch_size} exceeds {(height, width)}")
        top = int(torch.randint(0, height - self.patch_size + 1, ()).item())
        left = int(torch.randint(0, width - self.patch_size + 1, ()).item())
        selection = (..., slice(top, top + self.patch_size), slice(left, left + self.patch_size))
        angles = angles[selection]
        intensity = intensity[selection]
        target = target[selection]
        return {
            "intensity": intensity,
            "polar": representation(self.mode, angles, intensity),
            "target": target,
            "scene": record.scene,
            "capture_id": record.capture_id,
            "is_clean": record.is_clean,
        }


def resize_short(tensor: torch.Tensor, short_side: int) -> torch.Tensor:
    height, width = tensor.shape[-2:]
    scale = short_side / min(height, width)
    size = (round(height * scale), round(width * scale))
    return torch.nn.functional.interpolate(
        tensor, size=size, mode="bilinear", align_corners=False
    )


def evaluate(
    model: MitB0PolarRestoration,
    records: list[UmpdRecord],
    *,
    mode: str,
    short_side: int,
) -> dict[str, Any]:
    model.eval()
    rows = []
    with torch.inference_mode():
        for record in records:
            angles = resize_short(load_angles(record.cache_path), short_side)
            target_angles = resize_short(load_angles(record.target_path), short_side)
            intensity = angles.mean(dim=0)
            target = target_angles.mean(dim=0)
            polar = representation(mode, angles, intensity)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                output = model(intensity[None].cuda(), polar[None].cuda())[0].float().cpu()
            pred_np = output.permute(1, 2, 0).numpy()
            target_np = target.permute(1, 2, 0).numpy()
            mse = float(np.mean((pred_np - target_np) ** 2))
            rows.append(
                {
                    "scene": record.scene,
                    "capture_id": record.capture_id,
                    "psnr": 99.0 if mse == 0 else float(-10.0 * np.log10(mse)),
                    "ssim": float(
                        structural_similarity(
                            pred_np, target_np, data_range=1.0, channel_axis=-1
                        )
                    ),
                }
            )
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        buckets[row["scene"]].append(row)
    model.train()
    model.backbone.eval()
    return {
        "samples": len(rows),
        "scenes": len(buckets),
        "sample_micro_psnr": float(np.mean([row["psnr"] for row in rows])),
        "sample_micro_ssim": float(np.mean([row["ssim"] for row in rows])),
        "scene_macro_psnr": float(
            np.mean([np.mean([row["psnr"] for row in values]) for values in buckets.values()])
        ),
        "scene_macro_ssim": float(
            np.mean([np.mean([row["ssim"] for row in values]) for values in buckets.values()])
        ),
        "per_scene": {
            scene: {
                "psnr": float(np.mean([row["psnr"] for row in values])),
                "ssim": float(np.mean([row["ssim"] for row in values])),
                "samples": len(values),
            }
            for scene, values in sorted(buckets.items())
        },
        "rows": rows,
    }


def worker_init(worker_id: int) -> None:
    seed = torch.initial_seed() % (2**32)
    random.seed(seed)
    np.random.seed(seed)


def records_for_split(
    cache: dict,
    split: dict,
    name: str,
) -> tuple[list[UmpdRecord], list[UmpdRecord]]:
    scenes = set(split[name])
    rows = [row for row in cache["rows"] if row["scene"] in scenes]
    by_relative = {row["relative_path"]: row for row in cache["rows"]}
    degraded = []
    clean_by_scene = {}
    for row in rows:
        if row["is_clear"]:
            clean_by_scene[row["scene"]] = UmpdRecord(
                row["scene"],
                "clear",
                Path(row["cache_path"]),
                Path(row["cache_path"]),
                True,
            )
        if row["uniform_primary_eligible"]:
            target = by_relative[row["clear_reference"]]
            degraded.append(
                UmpdRecord(
                    row["scene"],
                    Path(row["relative_path"]).stem,
                    Path(row["cache_path"]),
                    Path(target["cache_path"]),
                    False,
                )
            )
    return degraded, [clean_by_scene[scene] for scene in sorted(clean_by_scene)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--cache-manifest", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--mode", choices=sorted(MODE_MAP), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.mode not in config["modes"]:
        raise ValueError(f"Mode {args.mode} is not frozen in config")
    if args.seed != int(config["seed"]):
        raise ValueError(f"Calibration seed is frozen to {config['seed']}")
    cache = json.loads(args.cache_manifest.read_text(encoding="utf-8"))
    split = json.loads(args.split.read_text(encoding="utf-8"))
    fit_degraded, fit_clean = records_for_split(cache, split, "fit")
    val_degraded, val_clean = records_for_split(cache, split, "validation")
    train_config = config["training"]
    clean_probability = float(train_config["clean_sampling_probability"])
    records = fit_degraded + fit_clean
    degraded_counts = Counter(record.scene for record in fit_degraded)
    clean_counts = Counter(record.scene for record in fit_clean)
    weights = []
    for record in records:
        if record.is_clean:
            weights.append(clean_probability / (len(clean_counts) * clean_counts[record.scene]))
        else:
            weights.append((1 - clean_probability) / (len(degraded_counts) * degraded_counts[record.scene]))
    sampler = WeightedRandomSampler(
        torch.as_tensor(weights, dtype=torch.double),
        num_samples=int(train_config["steps"]) * int(train_config["batch_size"]),
        replacement=True,
        generator=torch.Generator().manual_seed(args.seed),
    )
    loader = DataLoader(
        UmpdDataset(records, args.mode, int(train_config["patch_size"])),
        batch_size=int(train_config["batch_size"]),
        sampler=sampler,
        num_workers=int(train_config["num_workers"]),
        pin_memory=True,
        persistent_workers=int(train_config["num_workers"]) > 0,
        drop_last=True,
        worker_init_fn=worker_init,
        generator=torch.Generator().manual_seed(args.seed + 1),
    )

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    model = MitB0PolarRestoration(
        config["backbone"],
        pretrained=True,
        residual_scale=float(config["residual_scale"]),
    ).cuda()
    for parameter in model.backbone.parameters():
        parameter.requires_grad = False
    model.backbone.eval()
    trainable = [*model.adapter.parameters(), *model.head.parameters(), model.fusion_scale]
    optimizer = torch.optim.AdamW(
        trainable,
        lr=float(train_config["adapter_head_lr"]),
        weight_decay=float(train_config["weight_decay"]),
    )
    steps = int(train_config["steps"])
    warmup = int(train_config["warmup_steps"])

    def lr_factor(step: int) -> float:
        if step < warmup:
            return max(step, 1) / max(warmup, 1)
        progress = (step - warmup) / max(steps - warmup, 1)
        return 0.5 * (1.0 + math.cos(math.pi * min(max(progress, 0), 1)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)
    validation_steps = set(int(value) for value in train_config["validation_steps"])
    args.run_dir.mkdir(parents=True, exist_ok=True)
    history = []
    best_any = None
    best_eligible = None
    started = time.time()
    torch.cuda.reset_peak_memory_stats()
    model.train()
    model.backbone.eval()
    running = 0.0
    for step, batch in enumerate(loader, start=1):
        intensity = batch["intensity"].cuda(non_blocking=True)
        polar = batch["polar"].cuda(non_blocking=True)
        target = batch["target"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            prediction = model(intensity, polar)
            difference = prediction - target
            loss = difference.square().mean() + 0.1 * difference.abs().mean()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(trainable, float(train_config["gradient_clip_norm"]))
        optimizer.step()
        scheduler.step()
        running += float(loss.detach())
        if step % 50 == 0:
            print(f"step={step}/{steps} loss={running / 50:.6f}", flush=True)
            running = 0.0
        if step in validation_steps or step == steps:
            mixed = evaluate(
                model,
                val_degraded,
                mode=args.mode,
                short_side=int(config["validation"]["short_side"]),
            )
            clean = evaluate(
                model,
                val_clean,
                mode=args.mode,
                short_side=int(config["validation"]["short_side"]),
            )
            item = {"step": step, "mixed": mixed, "clean": clean}
            history.append(item)
            score = mixed["scene_macro_psnr"]
            eligible = clean["scene_macro_psnr"] >= 30.0
            checkpoint = {
                "model": model.state_dict(),
                "mode": args.mode,
                "seed": args.seed,
                "step": step,
                "config": config,
                "mixed": mixed,
                "clean": clean,
            }
            if best_any is None or score > best_any["score"]:
                best_any = {"score": score, "step": step, "eligible": eligible}
                torch.save(
                    checkpoint,
                    args.run_dir / "best_any.pt",
                )
            if eligible and (best_eligible is None or score > best_eligible["score"]):
                best_eligible = {"score": score, "step": step, "eligible": True}
                torch.save(checkpoint, args.run_dir / "best_eligible.pt")
            print(
                f"validation step={step} mixed={score:.3f} clean={clean['scene_macro_psnr']:.3f}",
                flush=True,
            )
        if step >= steps:
            break

    selected = best_eligible or best_any
    if selected is None:
        raise RuntimeError("No checkpoint selected")
    selected_path = args.run_dir / (
        "best_eligible.pt" if best_eligible is not None else "best_any.pt"
    )
    result = {
        "experiment": "umpd-mit-b0-attribution-calibration-run-v1",
        "protocol": config["protocol"],
        "mode": args.mode,
        "seed": args.seed,
        "data": {
            "fit_degraded": len(fit_degraded),
            "fit_clean": len(fit_clean),
            "validation_degraded": len(val_degraded),
            "validation_clean": len(val_clean),
            "cache_manifest": str(args.cache_manifest),
            "cache_manifest_sha256": sha256(args.cache_manifest),
            "split": str(args.split),
            "split_sha256": sha256(args.split),
        },
        "training": {
            "steps": steps,
            "wall_seconds": time.time() - started,
            "trainable_parameters": sum(parameter.numel() for parameter in trainable),
            "total_parameters": sum(parameter.numel() for parameter in model.parameters()),
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "history": history,
        "selected_checkpoint": {
            "path": str(selected_path),
            "sha256": sha256(selected_path),
            **selected,
        },
        "claim_boundary": (
            "Fit/validation calibration only. Test scenes are not read. Results use half-resolution "
            "measured parity planes without interpolation or radiometric calibration."
        ),
    }
    full_result_path = args.run_dir / "result.json"
    full_result_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if args.evidence_output:
        compact = json.loads(json.dumps(result))
        for row in compact["history"]:
            row["mixed"].pop("rows", None)
            row["clean"].pop("rows", None)
        compact["full_result"] = str(full_result_path)
        compact["full_result_sha256"] = sha256(full_result_path)
        args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_output.write_text(
            json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(f"wrote {full_result_path}")


if __name__ == "__main__":
    main()
