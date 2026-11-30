#!/usr/bin/env python3
"""Train one frozen-config MiT-B0 PolaRGB attribution pilot run."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import time
from typing import Any, Iterable

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity
import torch
from torch.utils.data import DataLoader, WeightedRandomSampler

from polrep.pilot import (
    DinoV3ConvNextPolarRestoration,
    MitB0PolarRestoration,
    PIL_KINDS,
    PilotRecord,
    PolaRGBPilotDataset,
    capacity_matched_representation,
    load_rgb_tensor,
)
from polrep.polargb import CaptureGroup, capture_groups, load_metadata


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def groups_for_split(groups: Iterable[CaptureGroup], split: dict[str, Any], name: str, *, side: str) -> list[CaptureGroup]:
    scenes = {str(item) for item in split[name]}
    if name == "test":
        return [group for group in groups if group.side == side and group.subset == "test" and group.scene in scenes]
    return [
        group
        for group in groups
        if group.side == side and group.subset.startswith("train/") and group.scene in scenes
    ]


def make_records(root: Path, groups: list[CaptureGroup], *, clean: bool = False) -> list[PilotRecord]:
    records = []
    for group in groups:
        paths = {kind: root / group.files[kind].path for kind in (*PIL_KINDS, "rgb")}
        target = paths["rgb"] if clean else root / group.subset / "gt" / group.scene / "0000_rgb.png"
        records.append(PilotRecord(group.subset, group.scene, group.capture_id, paths, target, is_clean=clean))
    by_scene: dict[str, list[int]] = defaultdict(list)
    for index, record in enumerate(records):
        by_scene[record.scene].append(index)
    updated = []
    for index, record in enumerate(records):
        candidates = by_scene[record.scene]
        if len(candidates) > 1:
            position = candidates.index(index)
            donor = records[candidates[(position + 1) % len(candidates)]]
        elif len(records) > 1:
            donor = records[(index + 1) % len(records)]
        else:
            donor = record
        updated.append(
            PilotRecord(
                record.subset,
                record.scene,
                record.capture_id,
                record.paths,
                record.target,
                {kind: donor.paths[kind] for kind in PIL_KINDS},
                record.is_clean,
            )
        )
    return updated


def unique_clean_groups(groups: list[CaptureGroup]) -> list[CaptureGroup]:
    selected: dict[str, CaptureGroup] = {}
    for group in sorted(groups, key=lambda item: (item.scene, item.subset != "train/easy", item.subset)):
        selected.setdefault(group.scene, group)
    return list(selected.values())


def resize_short(tensor: torch.Tensor, short: int) -> torch.Tensor:
    _, height, width = tensor.shape
    if min(height, width) == short:
        return tensor
    if height < width:
        size = (short, round(width * short / height))
    else:
        size = (round(height * short / width), short)
    return torch.nn.functional.interpolate(tensor[None], size=size, mode="bilinear", align_corners=False)[0]


def stable_seed(seed: int, record: PilotRecord) -> int:
    digest = hashlib.sha256(f"{seed}:{record.subset}:{record.scene}:{record.capture_id}".encode()).digest()
    return int.from_bytes(digest[:8], "little") % (2**31)


def eval_records(
    model: MitB0PolarRestoration,
    records: list[PilotRecord],
    *,
    mode: str,
    short_side: int,
    noise_sigma: float,
    seed: int,
) -> dict[str, Any]:
    model.eval()
    rows = []
    with torch.inference_mode():
        for record in records:
            intensity = resize_short(load_rgb_tensor(record.paths["rgb"]), short_side)
            angles = torch.stack([resize_short(load_rgb_tensor(record.paths[kind]), short_side) for kind in PIL_KINDS])
            target = resize_short(load_rgb_tensor(record.target), short_side)
            donor = None
            if mode == "C3_shuffle":
                if record.donor_paths is None:
                    raise RuntimeError("Missing validation donor")
                donor = torch.stack(
                    [resize_short(load_rgb_tensor(record.donor_paths[kind]), short_side) for kind in PIL_KINDS]
                )
            generator = torch.Generator().manual_seed(stable_seed(seed, record))
            polar = capacity_matched_representation(
                mode,
                angles,
                intensity,
                donor_angles=donor,
                noise_sigma=noise_sigma,
                generator=generator,
            )
            with torch.autocast("cuda", dtype=torch.bfloat16):
                prediction = model(intensity[None].cuda(), polar[None].cuda())[0]
            output = prediction.float().cpu().permute(1, 2, 0).numpy()
            truth = target.permute(1, 2, 0).numpy()
            mse = float(np.mean((output - truth) ** 2))
            psnr = 99.0 if mse == 0 else float(-10.0 * np.log10(mse))
            ssim = float(structural_similarity(output, truth, data_range=1.0, channel_axis=-1))
            rows.append({"scene": record.scene, "capture_id": record.capture_id, "psnr": psnr, "ssim": ssim})
    by_scene: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        by_scene[row["scene"]]["psnr"].append(row["psnr"])
        by_scene[row["scene"]]["ssim"].append(row["ssim"])
    return {
        "samples": len(rows),
        "scenes": len(by_scene),
        "sample_micro_psnr": float(np.mean([row["psnr"] for row in rows])),
        "sample_micro_ssim": float(np.mean([row["ssim"] for row in rows])),
        "scene_macro_psnr": float(np.mean([np.mean(value["psnr"]) for value in by_scene.values()])),
        "scene_macro_ssim": float(np.mean([np.mean(value["ssim"]) for value in by_scene.values()])),
        "per_scene": {
            scene: {name: float(np.mean(values)) for name, values in metrics.items()}
            for scene, metrics in sorted(by_scene.items())
        },
        "rows": rows,
    }


def worker_init(worker_id: int) -> None:
    worker_seed = torch.initial_seed() % (2**32)
    np.random.seed(worker_seed)
    random.seed(worker_seed)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, help="Smoke-test override; recorded in output.")
    parser.add_argument("--validation-interval", type=int, help="Smoke-test override.")
    parser.add_argument("--random-backbone", action="store_true")
    parser.add_argument("--regularizer", choices=("none", "generic_noise", "stokes_rotation"), default="none")
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.mode not in config["modes"] and args.mode not in config.get("extra_control", {}):
        raise SystemExit(f"Mode {args.mode!r} is not frozen in {args.config}")
    steps = args.steps or int(config["steps"])
    validation_interval = args.validation_interval or int(config["validation_interval"])
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)

    split = json.loads(args.split.read_text(encoding="utf-8"))
    all_groups = capture_groups(load_metadata(args.metadata))
    fit_groups = groups_for_split(all_groups, split, "fit", side="input")
    validation_groups = groups_for_split(all_groups, split, "validation", side="input")
    validation_subset_path = args.config.parent.parent / config["validation_subset"]
    validation_keys = {
        item["key"] for item in json.loads(validation_subset_path.read_text(encoding="utf-8"))["captures"]
    }
    validation_groups = [group for group in validation_groups if group.key in validation_keys]
    clean_groups = unique_clean_groups(groups_for_split(all_groups, split, "validation", side="gt"))
    fit_clean_groups = unique_clean_groups(groups_for_split(all_groups, split, "fit", side="gt"))
    fit_records = make_records(args.root, fit_groups)
    fit_clean_records = make_records(args.root, fit_clean_groups, clean=True)
    validation_records = make_records(args.root, validation_groups)
    clean_records = make_records(args.root, clean_groups, clean=True)

    dataset = PolaRGBPilotDataset(
        fit_records + fit_clean_records,
        mode=args.mode,
        patch_size=int(config["patch_size"]),
        noise_sigma=float(config["noise_sigma"]),
    )
    mixed_scene_counts = Counter(record.scene for record in fit_records)
    clean_scene_counts = Counter(record.scene for record in fit_clean_records)
    clean_probability = float(config.get("clean_sampling_probability", 0.0))
    weights = []
    for record in fit_records + fit_clean_records:
        if record.is_clean:
            weight = clean_probability / (len(clean_scene_counts) * clean_scene_counts[record.scene])
        else:
            weight = (1.0 - clean_probability) / (len(mixed_scene_counts) * mixed_scene_counts[record.scene])
        weights.append(weight)
    weights = torch.as_tensor(weights, dtype=torch.double)
    sample_generator = torch.Generator().manual_seed(args.seed)
    sampler = WeightedRandomSampler(
        weights,
        num_samples=steps * int(config["batch_size"]),
        replacement=True,
        generator=sample_generator,
    )
    loader_generator = torch.Generator().manual_seed(args.seed + 1)
    loader = DataLoader(
        dataset,
        batch_size=int(config["batch_size"]),
        sampler=sampler,
        num_workers=int(config["num_workers"]),
        pin_memory=True,
        drop_last=True,
        persistent_workers=int(config["num_workers"]) > 0,
        worker_init_fn=worker_init,
        generator=loader_generator,
    )

    model_class = DinoV3ConvNextPolarRestoration if config.get("backbone_type") == "dinov3_convnext" else MitB0PolarRestoration
    model = model_class(
        config["backbone"],
        pretrained=not args.random_backbone,
        residual_scale=float(config.get("residual_scale", 0.25)),
    ).cuda()
    freeze_backbone = bool(config.get("freeze_backbone", False))
    for parameter in model.backbone.parameters():
        parameter.requires_grad = not freeze_backbone
    backbone_parameters = [parameter for parameter in model.backbone.parameters() if parameter.requires_grad]
    other_parameters = list(model.adapter.parameters()) + list(model.head.parameters()) + [model.fusion_scale]
    parameter_groups = [{"params": other_parameters, "lr": float(config["adapter_head_lr"])}]
    if backbone_parameters:
        parameter_groups.insert(0, {"params": backbone_parameters, "lr": float(config["backbone_lr"])})
    optimizer = torch.optim.AdamW(
        parameter_groups,
        weight_decay=float(config["weight_decay"]),
    )
    warmup = int(config["warmup_steps"])

    def lr_factor(step: int) -> float:
        if step < warmup:
            return max(step, 1) / max(warmup, 1)
        progress = (step - warmup) / max(steps - warmup, 1)
        return 0.5 * (1.0 + math.cos(math.pi * min(max(progress, 0.0), 1.0)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)
    args.run_dir.mkdir(parents=True, exist_ok=True)
    history = []
    best_eligible: tuple[float, int] | None = None
    best_any: tuple[float, int] | None = None
    started = time.time()
    torch.cuda.reset_peak_memory_stats()
    model.train()
    if freeze_backbone:
        model.backbone.eval()
    running_loss = 0.0
    for step, batch in enumerate(loader, start=1):
        intensity = batch["intensity"].cuda(non_blocking=True)
        polar = batch["polar"].cuda(non_blocking=True)
        target = batch["target"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            prediction = model(intensity, polar)
            if config["loss"] == "MSE+0.1L1":
                difference = prediction - target
                loss = difference.square().mean() + 0.1 * difference.abs().mean()
            else:
                loss = torch.sqrt((prediction - target).square() + 1e-6).mean()
            consistency_loss = None
            if args.regularizer != "none":
                if args.mode != "C5_qu":
                    raise ValueError("Regularizer comparison is frozen for C5_qu only")
                if args.regularizer == "generic_noise":
                    perturbed = polar.clone()
                    perturbed[:, :6] = perturbed[:, :6] + 0.02 * torch.randn_like(perturbed[:, :6])
                else:
                    q, u = polar[:, :3], polar[:, 3:6]
                    perturbed = torch.cat([u, -q, polar[:, 6:]], dim=1)
                second_prediction = model(intensity, perturbed)
                consistency_loss = (prediction - second_prediction).abs().mean()
                loss = loss + float(config.get("regularizer_weight", 0.1)) * consistency_loss
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), float(config["gradient_clip_norm"]))
        optimizer.step()
        scheduler.step()
        running_loss += float(loss.detach())
        if step % 100 == 0:
            print(f"step={step}/{steps} loss={running_loss / 100:.6f}", flush=True)
            running_loss = 0.0
        if step % validation_interval == 0 or step == steps:
            mixed = eval_records(
                model,
                validation_records,
                mode=args.mode,
                short_side=int(config["validation_short_side"]),
                noise_sigma=float(config["noise_sigma"]),
                seed=args.seed,
            )
            clean = eval_records(
                model,
                clean_records,
                mode=args.mode,
                short_side=int(config["validation_short_side"]),
                noise_sigma=float(config["noise_sigma"]),
                seed=args.seed,
            )
            item = {"step": step, "mixed": mixed, "clean": clean}
            history.append(item)
            score = float(mixed["scene_macro_psnr"])
            eligible = float(clean["scene_macro_psnr"]) >= 30.0
            if best_any is None or score > best_any[0]:
                best_any = (score, step)
                torch.save(
                    {
                        "model": model.state_dict(),
                        "mode": args.mode,
                        "seed": args.seed,
                        "step": step,
                        "config": config,
                        "mixed_validation": mixed,
                        "clean_validation": clean,
                    },
                    args.run_dir / "best_any.pt",
                )
            if eligible and (best_eligible is None or score > best_eligible[0]):
                best_eligible = (score, step)
                torch.save(
                    {
                        "model": model.state_dict(),
                        "mode": args.mode,
                        "seed": args.seed,
                        "step": step,
                        "config": config,
                        "mixed_validation": mixed,
                        "clean_validation": clean,
                    },
                    args.run_dir / "best.pt",
                )
            print(
                f"validation step={step} mixed={score:.3f} clean={clean['scene_macro_psnr']:.3f} "
                f"eligible={eligible}",
                flush=True,
            )
            model.train()
            if freeze_backbone:
                model.backbone.eval()

    torch.save(
        {
            "model": model.state_dict(),
            "mode": args.mode,
            "seed": args.seed,
            "step": steps,
            "config": config,
            "history": history,
        },
        args.run_dir / "last.pt",
    )
    selection = best_eligible or best_any
    result = {
        "experiment": "polargb-mit-b0-pilot-run-v1",
        "mode": args.mode,
        "seed": args.seed,
        "random_backbone": args.random_backbone,
        "freeze_backbone": freeze_backbone,
        "regularizer": args.regularizer,
        "regularizer_weight": float(config.get("regularizer_weight", 0.1)),
        "steps": steps,
        "validation_interval": validation_interval,
        "fit_groups": len(fit_records),
        "fit_clean_scenes": len(fit_clean_records),
        "validation_groups": len(validation_records),
        "validation_clean_scenes": len(clean_records),
        "parameters": {
            "total": sum(parameter.numel() for parameter in model.parameters()),
            "backbone": sum(parameter.numel() for parameter in model.backbone.parameters()),
            "adapter": sum(parameter.numel() for parameter in model.adapter.parameters()),
            "head": sum(parameter.numel() for parameter in model.head.parameters()),
        },
        "artifact_hashes": {
            "config": sha256(args.config),
            "metadata": sha256(args.metadata),
            "split": sha256(args.split),
            "validation_subset": sha256(validation_subset_path),
        },
        "history": history,
        "selected_checkpoint": {
            "policy": config["checkpoint_selection"],
            "eligible_checkpoint_exists": best_eligible is not None,
            "score": selection[0] if selection else None,
            "step": selection[1] if selection else None,
            "path": str(args.run_dir / ("best.pt" if best_eligible else "best_any.pt")),
        },
        "runtime": {
            "seconds": time.time() - started,
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
            "torch_version": torch.__version__,
            "device": torch.cuda.get_device_name(),
        },
        "test_evaluated": False,
    }
    (args.run_dir / "result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"wrote {args.run_dir / 'result.json'}")


if __name__ == "__main__":
    main()
