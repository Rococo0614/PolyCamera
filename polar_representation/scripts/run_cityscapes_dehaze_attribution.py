#!/usr/bin/env python3
"""Train one matched compact Cityscapes synthetic-polarization dehazing run."""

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
from torch.utils.data import DataLoader, Dataset

from polrep.dehaze_synthetic import adapter_input, synthesize_polarized_haze
from polrep.pilot import MitB0PolarRestoration


MODES = ("B0_intensity", "B1_repeat3", "B2_synthetic_raw3")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def stable_seed(seed: int, text: str) -> int:
    value = hashlib.sha256(f"{seed}:{text}".encode()).digest()[:8]
    return int.from_bytes(value, "little") % (2**32)


def cache_path(root: Path, identifier: str) -> Path:
    return root / f"{identifier}.npz"


def load_cache(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    with np.load(path) as archive:
        image = np.array(archive["image"], copy=True)
        segmentation = np.array(archive["segmentation"], copy=True)
        transmittance = np.array(archive["transmittance"], copy=True)
    return image, segmentation, transmittance


def city_equal_plan(
    identifiers: list[str], *, steps: int, batch_size: int, seed: int
) -> list[tuple[str, int, int]]:
    by_city: dict[str, list[str]] = defaultdict(list)
    for identifier in identifiers:
        by_city[identifier.split("/")[1]].append(identifier)
    cities = sorted(by_city)
    rng = random.Random(seed)
    plan = []
    for _ in range(steps * batch_size):
        city = cities[rng.randrange(len(cities))]
        values = by_city[city]
        plan.append(
            (values[rng.randrange(len(values))], rng.randrange(2**31), rng.randrange(2**31))
        )
    return plan


def to_tensor(values: np.ndarray) -> torch.Tensor:
    return torch.from_numpy(np.ascontiguousarray(values)).permute(2, 0, 1).float()


class TrainingDataset(Dataset):
    def __init__(
        self,
        root: Path,
        plan: list[tuple[str, int, int]],
        *,
        mode: str,
        patch_size: int,
        noise_fraction: float,
    ) -> None:
        self.root = root
        self.plan = plan
        self.mode = mode
        self.patch_size = patch_size
        self.noise_fraction = noise_fraction

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier, crop_seed, synthesis_seed = self.plan[index]
        image, segmentation, transmittance = load_cache(cache_path(self.root, identifier))
        rng = random.Random(crop_seed)
        height, width = segmentation.shape
        top = rng.randint(0, height - self.patch_size)
        left = rng.randint(0, width - self.patch_size)
        selection = (slice(top, top + self.patch_size), slice(left, left + self.patch_size))
        sample = synthesize_polarized_haze(
            image[selection].astype(np.float32) / 255.0,
            segmentation[selection],
            transmittance[selection].astype(np.float32) / 255.0,
            seed=synthesis_seed,
            noise_fraction=self.noise_fraction,
        )
        return {
            "intensity": to_tensor(sample.intensity),
            "polar": to_tensor(adapter_input(self.mode, sample)),
            "target": to_tensor(sample.clear),
        }


class EvaluationDataset(Dataset):
    def __init__(
        self,
        root: Path,
        identifiers: list[str],
        *,
        mode: str,
        crop_size: tuple[int, int],
        synthesis_seed: int,
        noise_fraction: float,
    ) -> None:
        self.root = root
        self.identifiers = identifiers
        self.mode = mode
        self.crop_size = crop_size
        self.synthesis_seed = synthesis_seed
        self.noise_fraction = noise_fraction

    def __len__(self) -> int:
        return len(self.identifiers)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier = self.identifiers[index]
        image, segmentation, transmittance = load_cache(cache_path(self.root, identifier))
        crop_height, crop_width = self.crop_size
        height, width = segmentation.shape
        top = (height - crop_height) // 2
        left = (width - crop_width) // 2
        selection = (slice(top, top + crop_height), slice(left, left + crop_width))
        sample = synthesize_polarized_haze(
            image[selection].astype(np.float32) / 255.0,
            segmentation[selection],
            transmittance[selection].astype(np.float32) / 255.0,
            seed=stable_seed(self.synthesis_seed, identifier),
            noise_fraction=self.noise_fraction,
        )
        return {
            "intensity": to_tensor(sample.intensity),
            "polar": to_tensor(adapter_input(self.mode, sample)),
            "target": to_tensor(sample.clear),
            "sample_id": identifier,
            "mean_synthetic_transmittance": float(sample.transmittance.mean()),
        }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_city: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_city[row["sample_id"].split("/")[1]].append(row)
    return {
        "samples": len(rows),
        "cities": len(by_city),
        "sample_micro_psnr": float(np.mean([row["psnr"] for row in rows])),
        "sample_micro_ssim": float(np.mean([row["ssim"] for row in rows])),
        "input_sample_micro_psnr": float(np.mean([row["input_psnr"] for row in rows])),
        "input_sample_micro_ssim": float(np.mean([row["input_ssim"] for row in rows])),
        "city_macro_psnr": float(
            np.mean([np.mean([row["psnr"] for row in values]) for values in by_city.values()])
        ),
        "city_macro_ssim": float(
            np.mean([np.mean([row["ssim"] for row in values]) for values in by_city.values()])
        ),
        "per_city": {
            city: {
                "samples": len(values),
                "psnr": float(np.mean([row["psnr"] for row in values])),
                "ssim": float(np.mean([row["ssim"] for row in values])),
                "input_psnr": float(np.mean([row["input_psnr"] for row in values])),
                "input_ssim": float(np.mean([row["input_ssim"] for row in values])),
            }
            for city, values in sorted(by_city.items())
        },
        "rows": rows,
    }


def image_metrics(prediction: np.ndarray, target: np.ndarray) -> tuple[float, float]:
    mse = float(np.mean((prediction - target) ** 2))
    psnr = 99.0 if mse == 0 else float(-10.0 * np.log10(mse))
    ssim = float(structural_similarity(prediction, target, data_range=1.0, channel_axis=-1))
    return psnr, ssim


def evaluate(model: MitB0PolarRestoration, loader: DataLoader) -> dict[str, Any]:
    model.eval()
    rows = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            intensity = batch["intensity"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            target = batch["target"].cuda(non_blocking=True)
            output = model(intensity, polar).float().cpu().numpy()
            intensity_np = intensity.float().cpu().numpy()
            target_np = target.float().cpu().numpy()
            for index, identifier in enumerate(batch["sample_id"]):
                prediction = np.transpose(output[index], (1, 2, 0))
                target_image = np.transpose(target_np[index], (1, 2, 0))
                input_image = np.transpose(intensity_np[index], (1, 2, 0))
                psnr, ssim = image_metrics(prediction, target_image)
                input_psnr, input_ssim = image_metrics(input_image, target_image)
                rows.append(
                    {
                        "sample_id": identifier,
                        "psnr": psnr,
                        "ssim": ssim,
                        "input_psnr": input_psnr,
                        "input_ssim": input_ssim,
                    }
                )
    model.train()
    model.backbone.eval()
    return summarize(rows)


def worker_init(worker_id: int) -> None:
    seed = torch.initial_seed() % (2**32)
    random.seed(seed)
    np.random.seed(seed)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--cache-root", type=Path, required=True)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path)
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    split = json.loads(args.split.read_text())
    if args.mode not in config["modes"]:
        raise ValueError("Mode is outside the frozen protocol")
    if args.seed not in [int(value) for value in config["paired_final_seeds"]]:
        raise ValueError("Seed is outside the frozen protocol")
    train_config = config["training"]
    synthesis_config = config["synthesis"]
    plan = city_equal_plan(
        split["fit"],
        steps=int(train_config["steps"]),
        batch_size=int(train_config["batch_size"]),
        seed=args.seed,
    )
    train_loader = DataLoader(
        TrainingDataset(
            args.cache_root,
            plan,
            mode=args.mode,
            patch_size=int(train_config["patch_size"]),
            noise_fraction=float(synthesis_config["analyzer_noise_fraction"]),
        ),
        batch_size=int(train_config["batch_size"]),
        shuffle=False,
        num_workers=int(train_config["num_workers"]),
        pin_memory=True,
        persistent_workers=int(train_config["num_workers"]) > 0,
        drop_last=True,
        worker_init_fn=worker_init,
        generator=torch.Generator().manual_seed(args.seed + 1),
    )
    validation_config = config["validation"]
    validation_loader = DataLoader(
        EvaluationDataset(
            args.cache_root,
            split["development"],
            mode=args.mode,
            crop_size=tuple(int(value) for value in validation_config["crop_size"]),
            synthesis_seed=int(validation_config["synthesis_seed"]),
            noise_fraction=float(synthesis_config["analyzer_noise_fraction"]),
        ),
        batch_size=int(validation_config["batch_size"]),
        shuffle=False,
        num_workers=int(train_config["num_workers"]),
        pin_memory=True,
        persistent_workers=int(train_config["num_workers"]) > 0,
        worker_init_fn=worker_init,
    )

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    model = MitB0PolarRestoration(
        config["backbone"], pretrained=True, residual_scale=float(config["residual_scale"])
    ).cuda()
    for parameter in model.backbone.parameters():
        parameter.requires_grad = False
    trainable = [parameter for parameter in model.parameters() if parameter.requires_grad]
    optimizer = torch.optim.AdamW(
        trainable,
        lr=float(train_config["learning_rate"]),
        weight_decay=float(train_config["weight_decay"]),
    )
    steps = int(train_config["steps"])
    warmup = int(train_config["warmup_steps"])

    def lr_factor(step: int) -> float:
        if step < warmup:
            return max(step, 1) / max(warmup, 1)
        progress = (step - warmup) / max(steps - warmup, 1)
        return 0.5 * (1.0 + math.cos(math.pi * min(max(progress, 0.0), 1.0)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)
    validation_steps = set(int(value) for value in train_config["validation_steps"])
    args.run_dir.mkdir(parents=True, exist_ok=True)
    history = []
    best = None
    running_loss = 0.0
    started = time.time()
    torch.cuda.reset_peak_memory_stats()
    model.train()
    model.backbone.eval()
    for step, batch in enumerate(train_loader, start=1):
        intensity = batch["intensity"].cuda(non_blocking=True)
        polar = batch["polar"].cuda(non_blocking=True)
        target = batch["target"].cuda(non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            output = model(intensity, polar)
            loss = torch.nn.functional.mse_loss(output, target) + 0.1 * torch.nn.functional.l1_loss(
                output, target
            )
        loss.backward()
        torch.nn.utils.clip_grad_norm_(trainable, float(train_config["gradient_clip_norm"]))
        optimizer.step()
        scheduler.step()
        running_loss += float(loss.detach())
        if step % 50 == 0:
            print(f"step={step}/{steps} loss={running_loss / 50:.6f}", flush=True)
            running_loss = 0.0
        if step in validation_steps or step == steps:
            metrics = evaluate(model, validation_loader)
            history.append({"step": step, "development": metrics})
            score = metrics["city_macro_psnr"]
            ssim = metrics["city_macro_ssim"]
            if best is None or score > best["psnr"] or (
                score == best["psnr"] and ssim > best["ssim"]
            ):
                best = {"step": step, "psnr": score, "ssim": ssim}
                torch.save(
                    {
                        "model": model.state_dict(),
                        "mode": args.mode,
                        "seed": args.seed,
                        "step": step,
                        "config": config,
                        "development": metrics,
                    },
                    args.run_dir / "best.pt",
                )
            print(
                f"development step={step} city_PSNR={score:.4f} city_SSIM={ssim:.5f}",
                flush=True,
            )
            model.train()
            model.backbone.eval()
        if step >= steps:
            break
    if best is None:
        raise RuntimeError("No development checkpoint selected")

    result = {
        "experiment": "cityscapes-synthetic-polar-dehaze-attribution-run-v1",
        "protocol": config["protocol"],
        "mode": args.mode,
        "seed": args.seed,
        "data": {
            "fit_samples": len(split["fit"]),
            "development_samples": len(split["development"]),
            "split": str(args.split),
            "split_sha256": sha256(args.split),
            "cache_root": str(args.cache_root),
            "val_or_test_model_results_accessed": False,
        },
        "training": {
            "steps": steps,
            "wall_seconds": time.time() - started,
            "trainable_parameters": sum(value.numel() for value in trainable),
            "backbone_parameters": sum(value.numel() for value in model.backbone.parameters()),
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
        "claim_boundary": config["claim_boundary"],
    }
    full_result = args.run_dir / "result.json"
    full_result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if args.evidence_output is not None:
        compact = json.loads(json.dumps(result))
        for row in compact["history"]:
            row["development"].pop("rows", None)
        compact["full_result"] = str(full_result)
        compact["full_result_sha256"] = sha256(full_result)
        args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_output.write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n")
    print(f"wrote {full_result}")


if __name__ == "__main__":
    main()
