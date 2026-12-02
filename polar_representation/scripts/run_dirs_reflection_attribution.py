#!/usr/bin/env python3
"""Run one paired DIRS RGB/polarization attribution calibration on PolaRGB."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import time
from typing import Any

import numpy as np
from PIL import Image, ImageOps
from skimage.metrics import structural_similarity
import torch
from torch.utils.data import DataLoader, Dataset
import torchvision.transforms.functional as TF
import yaml


ANGLES = ("000", "045", "090", "135")
SUPPORTED_MODES = {
    "B0_rgb",
    "B1_mean4",
    "B2_raw4",
    "B3_shuffle",
    "B4_illegal",
    "B5_one_pair",
}


@dataclass(frozen=True)
class Record:
    subset: str
    scene: str
    capture_id: str
    angles: tuple[Path, Path, Path, Path]
    rgb: Path
    target_rgb: Path
    target_angles: tuple[Path, Path, Path, Path]
    donor_angles: tuple[Path, Path, Path, Path] | None = None

    @property
    def key(self) -> str:
        return f"train/{self.subset}/input/{self.scene}/{self.capture_id}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_revision(repo: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def load_image(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGB").copy()


def scan_records(root: Path, scenes: set[str]) -> list[Record]:
    records = []
    for subset in ("easy", "hard"):
        input_root = root / "train" / subset / "input"
        gt_root = root / "train" / subset / "gt"
        for scene in sorted(scenes):
            input_scene = input_root / scene
            gt_scene = gt_root / scene
            if not input_scene.is_dir() or not gt_scene.is_dir():
                continue
            gt_rgb_paths = sorted(gt_scene.glob("*_rgb.png"))
            if not gt_rgb_paths:
                continue
            gt_rgb = gt_rgb_paths[0]
            gt_prefix = gt_rgb.name.removesuffix("_rgb.png")
            target_angles = tuple(gt_scene / f"{gt_prefix}_{angle}.png" for angle in ANGLES)
            for i000 in sorted(input_scene.glob("*_000.png")):
                capture = i000.name.removesuffix("_000.png")
                angles = tuple(input_scene / f"{capture}_{angle}.png" for angle in ANGLES)
                rgb = input_scene / f"{capture}_rgb.png"
                required = (*angles, rgb, gt_rgb, *target_angles)
                if all(path.is_file() and path.stat().st_size > 0 for path in required):
                    records.append(
                        Record(
                            subset=subset,
                            scene=scene,
                            capture_id=capture,
                            angles=angles,
                            rgb=rgb,
                            target_rgb=gt_rgb,
                            target_angles=target_angles,
                        )
                    )
    by_scene: dict[str, list[int]] = defaultdict(list)
    for index, record in enumerate(records):
        by_scene[record.scene].append(index)
    updated = []
    for index, record in enumerate(records):
        candidates = by_scene[record.scene]
        position = candidates.index(index)
        donor = records[candidates[(position + 1) % len(candidates)]]
        updated.append(
            Record(
                **{
                    **record.__dict__,
                    "donor_angles": donor.angles,
                }
            )
        )
    return updated


def unique_clean_records(records: list[Record]) -> list[Record]:
    selected = {}
    for record in sorted(records, key=lambda item: (item.scene, item.subset != "easy")):
        if record.scene in selected:
            continue
        selected[record.scene] = Record(
            subset=record.subset,
            scene=record.scene,
            capture_id="clean",
            angles=record.target_angles,
            rgb=record.target_rgb,
            target_rgb=record.target_rgb,
            target_angles=record.target_angles,
            donor_angles=record.target_angles,
        )
    return list(selected.values())


def resize_short(images: list[Image.Image], short_side: int) -> list[Image.Image]:
    width, height = images[0].size
    scale = short_side / min(width, height)
    size = (round(width * scale), round(height * scale))
    return [image.resize(size, Image.Resampling.LANCZOS) for image in images]


def paired_train_transform(
    images: list[Image.Image], *, crop_size: int, resize_jitter: int, seed: int
) -> list[Image.Image]:
    rng = random.Random(seed)
    short_side = rng.randrange(crop_size // 2, (crop_size + resize_jitter) // 2 + 1) * 2
    images = resize_short(images, short_side)
    width, height = images[0].size
    left = rng.randint(0, max(0, width - crop_size))
    top = rng.randint(0, max(0, height - crop_size))
    images = [image.crop((left, top, left + crop_size, top + crop_size)) for image in images]
    if rng.random() < 0.5:
        images = [image.transpose(Image.Transpose.ROTATE_180) for image in images]
    return images


def validation_transform(images: list[Image.Image], crop_size: int) -> list[Image.Image]:
    images = resize_short(images, crop_size)
    return [ImageOps.fit(image, (crop_size, crop_size), method=Image.Resampling.LANCZOS) for image in images]


def tensors_for_record(
    record: Record,
    *,
    mode: str,
    crop_size: int,
    transform_seed: int | None,
) -> dict[str, torch.Tensor | str]:
    images = [load_image(path) for path in (*record.angles, record.rgb, record.target_rgb)]
    donor_images = []
    if mode == "B3_shuffle":
        if record.donor_angles is None:
            raise RuntimeError(f"Missing donor for {record.key}")
        donor_images = [load_image(path) for path in record.donor_angles]
    all_images = images + donor_images
    if transform_seed is None:
        all_images = validation_transform(all_images, crop_size)
    else:
        all_images = paired_train_transform(
            all_images,
            crop_size=crop_size,
            resize_jitter=256,
            seed=transform_seed,
        )
    tensors = [TF.to_tensor(image) for image in all_images]
    i000, i045, i090, i135, stored_rgb, target = tensors[:6]
    mean4 = (i000 + i045 + i090 + i135) / 4.0

    if mode == "B0_rgb":
        global_input = stored_rgb
        polar_l = torch.cat([stored_rgb, stored_rgb], dim=0)
        polar_r = torch.cat([stored_rgb, stored_rgb], dim=0)
    elif mode == "B1_mean4":
        global_input = mean4
        polar_l = torch.cat([mean4, mean4], dim=0)
        polar_r = torch.cat([mean4, mean4], dim=0)
    elif mode == "B2_raw4":
        global_input = mean4
        polar_l = torch.cat([i000, i090], dim=0)
        polar_r = torch.cat([i045, i135], dim=0)
    elif mode == "B3_shuffle":
        donor = tensors[6:10]
        global_input = mean4
        polar_l = torch.cat([donor[0], donor[2]], dim=0)
        polar_r = torch.cat([donor[1], donor[3]], dim=0)
    elif mode == "B4_illegal":
        global_input = mean4
        polar_l = torch.cat([i000, i045], dim=0)
        polar_r = torch.cat([i090, i135], dim=0)
    elif mode == "B5_one_pair":
        global_input = mean4
        polar_l = torch.cat([i000, i090], dim=0)
        polar_r = polar_l.clone()
    else:
        raise ValueError(f"Unsupported mode {mode}")

    return {
        "global": global_input,
        "polar_l": polar_l,
        "polar_r": polar_r,
        "target_t": target,
        "target_r": torch.clamp(global_input - target, 0.0, 1.0),
        "scene": record.scene,
        "capture_id": record.capture_id,
        "key": record.key,
    }


def make_scene_balanced_plan(
    records: list[Record], *, steps: int, batch_size: int, seed: int
) -> list[tuple[int, int]]:
    by_scene: dict[str, list[int]] = defaultdict(list)
    for index, record in enumerate(records):
        by_scene[record.scene].append(index)
    scenes = sorted(by_scene)
    rng = random.Random(seed)
    plan = []
    for _ in range(steps * batch_size):
        scene = scenes[rng.randrange(len(scenes))]
        candidates = by_scene[scene]
        record_index = candidates[rng.randrange(len(candidates))]
        plan.append((record_index, rng.randrange(2**31)))
    return plan


class PlannedDataset(Dataset):
    def __init__(
        self,
        records: list[Record],
        plan: list[tuple[int, int]],
        *,
        mode: str,
        crop_size: int,
    ) -> None:
        self.records = records
        self.plan = plan
        self.mode = mode
        self.crop_size = crop_size

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        record_index, transform_seed = self.plan[index]
        return tensors_for_record(
            self.records[record_index],
            mode=self.mode,
            crop_size=self.crop_size,
            transform_seed=transform_seed,
        )


def state_without_swin(model: torch.nn.Module) -> dict[str, torch.Tensor]:
    return {
        key: value.detach().cpu()
        for key, value in model.state_dict().items()
        if not key.startswith("backbone.swin_prior.")
    }


def state_hash(model: torch.nn.Module) -> str:
    digest = hashlib.sha256()
    for name, tensor in sorted(state_without_swin(model).items()):
        contiguous = tensor.contiguous()
        digest.update(name.encode())
        digest.update(str(contiguous.dtype).encode())
        digest.update(str(tuple(contiguous.shape)).encode())
        digest.update(contiguous.numpy().tobytes())
    return digest.hexdigest()


def metric_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_scene: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_scene[row["scene"]].append(row)
    return {
        "samples": len(rows),
        "scenes": len(by_scene),
        "sample_micro_psnr": float(np.mean([row["psnr"] for row in rows])),
        "sample_micro_ssim": float(np.mean([row["ssim"] for row in rows])),
        "scene_macro_psnr": float(
            np.mean([np.mean([row["psnr"] for row in values]) for values in by_scene.values()])
        ),
        "scene_macro_ssim": float(
            np.mean([np.mean([row["ssim"] for row in values]) for values in by_scene.values()])
        ),
        "per_scene": {
            scene: {
                "psnr": float(np.mean([row["psnr"] for row in values])),
                "ssim": float(np.mean([row["ssim"] for row in values])),
                "samples": len(values),
            }
            for scene, values in sorted(by_scene.items())
        },
        "rows": rows,
    }


def evaluate(
    network: torch.nn.Module,
    records: list[Record],
    *,
    mode: str,
    crop_size: int,
    image_dir: Path | None = None,
) -> dict[str, Any]:
    network.eval()
    rows = []
    with torch.inference_mode():
        for record in records:
            batch = tensors_for_record(
                record,
                mode=mode,
                crop_size=crop_size,
                transform_seed=None,
            )
            with torch.autocast("cuda", dtype=torch.bfloat16):
                prediction = network(
                    batch["global"][None].cuda(),
                    batch["polar_l"][None].cuda(),
                    batch["polar_r"][None].cuda(),
                )[0].float().clamp(0, 1)[0]
            output = prediction.cpu().permute(1, 2, 0).numpy()
            truth = batch["target_t"].permute(1, 2, 0).numpy()
            mse = float(np.mean((output - truth) ** 2))
            row = {
                "scene": record.scene,
                "capture_id": record.capture_id,
                "key": record.key,
                "psnr": 99.0 if mse == 0 else float(-10.0 * np.log10(mse)),
                "ssim": float(
                    structural_similarity(output, truth, data_range=1.0, channel_axis=-1)
                ),
            }
            rows.append(row)
            if image_dir is not None:
                destination = image_dir / record.scene / f"{record.capture_id}.png"
                destination.parent.mkdir(parents=True, exist_ok=True)
                Image.fromarray(
                    np.clip(np.rint(output * 255), 0, 255).astype(np.uint8)
                ).save(destination)
    network.train()
    return metric_summary(rows)


def save_checkpoint(
    path: Path,
    *,
    network: torch.nn.Module,
    mode: str,
    seed: int,
    step: int,
    metrics: dict[str, Any],
    config: dict[str, Any],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "network_without_swin": state_without_swin(network),
            "mode": mode,
            "seed": seed,
            "step": step,
            "metrics": metrics,
            "config": config,
        },
        path,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--mode", choices=sorted(SUPPORTED_MODES), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path)
    parser.add_argument("--steps", type=int)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.mode not in config["modes"]:
        raise ValueError(f"Mode {args.mode} is not enabled by {args.config}")
    if args.seed != int(config["seed"]):
        raise ValueError(f"Calibration seed is frozen to {config['seed']}")
    train_config = config["training"]
    steps = int(args.steps or train_config["steps"])
    evaluation_steps = sorted(
        {step for step in train_config["evaluation_steps"] if step <= steps} | {steps}
    )
    crop_size = int(train_config["crop_size"])
    batch_size = int(train_config["batch_size"])

    project_root = args.config.parent.parent
    split_path = project_root / config["data"]["split"]
    validation_subset_path = project_root / config["data"]["validation_subset"]
    split = json.loads(split_path.read_text(encoding="utf-8"))
    validation_keys = {
        item["key"]
        for item in json.loads(validation_subset_path.read_text(encoding="utf-8"))["captures"]
    }
    fit_records = scan_records(args.data_root, set(split["fit"]))
    all_validation = scan_records(args.data_root, set(split["validation"]))
    validation_records = [record for record in all_validation if record.key in validation_keys]
    clean_records = unique_clean_records(all_validation)
    if len(fit_records) != 5352 or len(validation_records) != 50 or len(clean_records) != 10:
        raise RuntimeError(
            f"Unexpected data counts fit={len(fit_records)} val={len(validation_records)} "
            f"clean={len(clean_records)}"
        )

    plan = make_scene_balanced_plan(
        fit_records,
        steps=steps,
        batch_size=batch_size,
        seed=args.seed,
    )
    plan_payload = [
        {"key": fit_records[index].key, "transform_seed": transform_seed}
        for index, transform_seed in plan
    ]
    plan_hash = hashlib.sha256(
        json.dumps(plan_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    dataset = PlannedDataset(
        fit_records,
        plan,
        mode=args.mode,
        crop_size=crop_size,
    )
    loader = DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=False,
        num_workers=int(train_config["num_workers"]),
        pin_memory=True,
        persistent_workers=int(train_config["num_workers"]) > 0,
        drop_last=True,
    )

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    from xreflection.models import build_model

    seed_everything(args.seed)
    upstream_config_path = repo / config["upstream"]["training_config"]
    options = yaml.safe_load(upstream_config_path.read_text(encoding="utf-8"))
    options["network_g"]["pretrained_models"]["swin_prior"] = str(
        repo / "checkpoints" / "pretrained" / "swin_large_o365.pth"
    )
    model = build_model(options)
    model.setup_losses()
    model = model.cuda().train()
    network = model.net_g
    trainable_parameters = [parameter for parameter in network.parameters() if parameter.requires_grad]
    optimizer = torch.optim.Adam(
        trainable_parameters,
        lr=float(train_config["learning_rate"]),
        betas=tuple(float(value) for value in train_config["betas"]),
        weight_decay=float(train_config["weight_decay"]),
    )
    initial_state_sha256 = state_hash(network)
    args.run_dir.mkdir(parents=True, exist_ok=True)
    (args.run_dir / "plan.json").write_text(
        json.dumps(plan_payload, indent=2) + "\n", encoding="utf-8"
    )

    history = []
    best = None
    started = time.time()
    torch.cuda.reset_peak_memory_stats()

    def run_validation(step: int) -> None:
        nonlocal best
        mixed = evaluate(
            network,
            validation_records,
            mode=args.mode,
            crop_size=crop_size,
            image_dir=args.run_dir / "images" / f"step_{step:06d}",
        )
        clean = evaluate(
            network,
            clean_records,
            mode=args.mode,
            crop_size=crop_size,
        )
        item = {"step": step, "mixed": mixed, "clean": clean}
        history.append(item)
        score = float(mixed["scene_macro_psnr"])
        if best is None or score > best["score"]:
            best = {"score": score, "step": step, "mixed": mixed, "clean": clean}
            save_checkpoint(
                args.run_dir / "best.pt",
                network=network,
                mode=args.mode,
                seed=args.seed,
                step=step,
                metrics={"mixed": mixed, "clean": clean},
                config=config,
            )
        print(
            f"validation step={step} mixed_psnr={mixed['scene_macro_psnr']:.4f} "
            f"mixed_ssim={mixed['scene_macro_ssim']:.4f} "
            f"clean_psnr={clean['scene_macro_psnr']:.4f}",
            flush=True,
        )

    if 0 in evaluation_steps:
        run_validation(0)
    running_losses: dict[str, float] = defaultdict(float)
    running_count = 0
    step_times = []
    for step, batch in enumerate(loader, start=1):
        step_started = time.perf_counter()
        global_input = batch["global"].cuda(non_blocking=True)
        polar_l = batch["polar_l"].cuda(non_blocking=True)
        polar_r = batch["polar_r"].cuda(non_blocking=True)
        target_t = batch["target_t"].cuda(non_blocking=True)
        target_r = batch["target_r"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            output_t, output_r, output_phi, output_psi = network(
                global_input, polar_l, polar_r
            )
            phi_gt, psi_gt = model._compute_phi_psi_gt(
                global_input, target_t, target_r
            )
            losses = model._losses_for_group(
                group=model.loss_groups["syn"],
                mask=None,
                inp=global_input,
                output_t=output_t,
                output_r=output_r,
                output_phi=output_phi,
                output_psi=output_psi,
                target_t=target_t,
                target_r=target_r,
                phi_gt=phi_gt,
                psi_gt=psi_gt,
            )
            loss = sum(losses.values())
        loss.backward()
        optimizer.step()
        torch.cuda.synchronize()
        step_times.append((time.perf_counter() - step_started) * 1000.0)
        for name, value in losses.items():
            running_losses[name] += float(value.detach())
        running_count += 1
        if step % 25 == 0:
            means = " ".join(
                f"{name}={value / running_count:.4f}"
                for name, value in running_losses.items()
            )
            print(f"step={step}/{steps} {means}", flush=True)
            running_losses.clear()
            running_count = 0
        if step in evaluation_steps:
            run_validation(step)
        if step >= steps:
            break

    save_checkpoint(
        args.run_dir / "final.pt",
        network=network,
        mode=args.mode,
        seed=args.seed,
        step=steps,
        metrics=history[-1],
        config=config,
    )
    elapsed = time.time() - started
    final_state_sha256 = state_hash(network)
    values = np.asarray(step_times[1:] or step_times, dtype=np.float64)
    result = {
        "experiment": "polargb-dirs-pair-attribution-calibration-run-v1",
        "protocol": config["protocol"],
        "mode": args.mode,
        "seed": args.seed,
        "config": str(args.config),
        "config_sha256": sha256(args.config),
        "upstream": {
            "repo": str(repo),
            "revision": git_revision(repo),
            "training_config": str(upstream_config_path),
            "training_config_sha256": sha256(upstream_config_path),
            "swin_prior_sha256": sha256(
                repo / "checkpoints" / "pretrained" / "swin_large_o365.pth"
            ),
        },
        "data": {
            "root": str(args.data_root),
            "fit_samples": len(fit_records),
            "fit_scenes": len({record.scene for record in fit_records}),
            "validation_samples": len(validation_records),
            "validation_scenes": len({record.scene for record in validation_records}),
            "clean_validation_samples": len(clean_records),
            "split_sha256": sha256(split_path),
            "validation_subset_sha256": sha256(validation_subset_path),
            "plan_sha256": plan_hash,
        },
        "training": {
            "steps": steps,
            "batch_size": batch_size,
            "precision": train_config["precision"],
            "trainable_parameters": sum(parameter.numel() for parameter in trainable_parameters),
            "total_parameters": sum(parameter.numel() for parameter in network.parameters()),
            "initial_state_sha256": initial_state_sha256,
            "final_state_sha256": final_state_sha256,
            "wall_seconds": elapsed,
            "step_time_ms": {
                "mean": float(values.mean()),
                "p50": float(np.percentile(values, 50)),
                "p95": float(np.percentile(values, 95)),
                "max": float(values.max()),
            },
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "concurrent_gpu_processes": torch.cuda.list_gpu_processes(),
        },
        "history": history,
        "selected_checkpoint": {
            "path": str(args.run_dir / "best.pt"),
            "sha256": sha256(args.run_dir / "best.pt"),
            "step": int(best["step"]),
            "mixed_scene_macro_psnr": float(best["mixed"]["scene_macro_psnr"]),
            "mixed_scene_macro_ssim": float(best["mixed"]["scene_macro_ssim"]),
            "clean_scene_macro_psnr": float(best["clean"]["scene_macro_psnr"]),
            "clean_scene_macro_ssim": float(best["clean"]["scene_macro_ssim"]),
        },
        "final_checkpoint": {
            "path": str(args.run_dir / "final.pt"),
            "sha256": sha256(args.run_dir / "final.pt"),
        },
        "claim_boundary": (
            "Fit and frozen validation only; release test is not read. This 500-step "
            "calibration is not comparable to the official 200-epoch DIRS capability run."
        ),
    }
    result_path = args.run_dir / "result.json"
    result_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if args.evidence_output is not None:
        args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_output.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(f"wrote {result_path}")


if __name__ == "__main__":
    main()
