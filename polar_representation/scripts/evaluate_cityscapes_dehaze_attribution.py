#!/usr/bin/env python3
"""Evaluate one frozen Cityscapes synthetic-polarization dehazing checkpoint."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import time

import lpips
import numpy as np
from PIL import Image
import torch
from torch.utils.data import DataLoader
from torchmetrics.functional.image import multiscale_structural_similarity_index_measure

from polrep.pilot import MitB0PolarRestoration
from scripts.run_cityscapes_dehaze_attribution import (
    EvaluationDataset,
    image_metrics,
    sha256,
    worker_init,
)


def severity(value: float) -> str:
    if value < 0.25:
        return "severe_t_lt_0.25"
    if value < 0.50:
        return "medium_t_0.25_0.50"
    if value < 0.75:
        return "mild_t_0.50_0.75"
    return "very_mild_t_ge_0.75"


def macro(rows: list[dict], key: str, group_key: str) -> float:
    groups: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        groups[row[group_key]].append(row[key])
    return float(np.mean([np.mean(values) for values in groups.values()]))


def summarize(rows: list[dict]) -> dict:
    metric_keys = ("psnr", "ssim", "ms_ssim", "lpips")
    summary = {
        "samples": len(rows),
        "cities": len({row["city"] for row in rows}),
        **{f"sample_micro_{key}": float(np.mean([row[key] for row in rows])) for key in metric_keys},
        **{f"city_macro_{key}": macro(rows, key, "city") for key in metric_keys},
        "input_sample_micro_psnr": float(np.mean([row["input_psnr"] for row in rows])),
        "input_sample_micro_ssim": float(np.mean([row["input_ssim"] for row in rows])),
    }
    by_severity: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_severity[row["severity"]].append(row)
    summary["per_severity"] = {
        name: {
            "samples": len(values),
            **{key: float(np.mean([row[key] for row in values])) for key in metric_keys},
            "input_psnr": float(np.mean([row["input_psnr"] for row in values])),
        }
        for name, values in sorted(by_severity.items())
    }
    summary["per_city"] = {
        city: {
            "samples": len(values),
            **{key: float(np.mean([row[key] for row in values])) for key in metric_keys},
        }
        for city, values in sorted(
            (
                (city, [row for row in rows if row["city"] == city])
                for city in {row["city"] for row in rows}
            )
        )
    }
    return summary


def save_rgb(path: Path, tensor: torch.Tensor) -> None:
    values = tensor.detach().float().cpu().clamp(0, 1).permute(1, 2, 0).numpy()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.round(values * 255).astype(np.uint8)).save(path)


def example_ids(identifiers: list[str], count: int) -> set[str]:
    return set(
        sorted(identifiers, key=lambda value: hashlib.sha256(value.encode()).hexdigest())[:count]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--training-result", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--cache-root", type=Path, required=True)
    parser.add_argument("--subset", choices=("val_final", "test_final", "refined_val"), required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--save-examples", type=int, default=6)
    args = parser.parse_args()

    training_result = json.loads(args.training_result.read_text())
    expected_hash = training_result["selected_checkpoint"]["sha256"]
    observed_hash = sha256(args.checkpoint)
    if observed_hash != expected_hash:
        raise RuntimeError("Checkpoint hash differs from frozen training result")
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    if checkpoint["mode"] != training_result["mode"] or checkpoint["seed"] != training_result["seed"]:
        raise RuntimeError("Checkpoint mode/seed mismatch")
    config = checkpoint["config"]
    split = json.loads(args.split.read_text())
    identifiers = (
        [value for value in split["refined"] if value.startswith("val/")]
        if args.subset == "refined_val"
        else split[args.subset]
    )
    dataset = EvaluationDataset(
        args.cache_root,
        identifiers,
        mode=checkpoint["mode"],
        crop_size=tuple(int(value) for value in config["validation"]["crop_size"]),
        synthesis_seed=int(config["validation"]["synthesis_seed"]),
        noise_fraction=float(config["synthesis"]["analyzer_noise_fraction"]),
    )
    loader = DataLoader(
        dataset,
        batch_size=int(config["validation"]["batch_size"]),
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
        persistent_workers=args.workers > 0,
        worker_init_fn=worker_init,
    )
    model = MitB0PolarRestoration(
        config["backbone"], pretrained=True, residual_scale=float(config["residual_scale"])
    ).cuda().eval()
    model.load_state_dict(checkpoint["model"], strict=True)
    perceptual = lpips.LPIPS(net="alex").cuda().eval()
    selected_examples = example_ids(identifiers, args.save_examples)
    rows = []
    timings = []
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        for batch_index, batch in enumerate(loader):
            intensity = batch["intensity"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            target = batch["target"].cuda(non_blocking=True)
            torch.cuda.synchronize()
            started = time.perf_counter()
            with torch.autocast("cuda", dtype=torch.bfloat16):
                output = model(intensity, polar)
            torch.cuda.synchronize()
            if batch_index >= 2:
                timings.append((time.perf_counter() - started) * 1000.0)
            output_float = output.float()
            ms_ssim = multiscale_structural_similarity_index_measure(
                output_float,
                target,
                data_range=1.0,
                reduction="none",
            ).cpu().numpy()
            perceptual_values = (
                perceptual(output_float * 2.0 - 1.0, target * 2.0 - 1.0)
                .reshape(-1)
                .cpu()
                .numpy()
            )
            output_np = output_float.cpu().numpy()
            intensity_np = intensity.float().cpu().numpy()
            target_np = target.float().cpu().numpy()
            transmittance_values = batch["mean_synthetic_transmittance"].numpy()
            for index, identifier in enumerate(batch["sample_id"]):
                prediction = np.transpose(output_np[index], (1, 2, 0))
                target_image = np.transpose(target_np[index], (1, 2, 0))
                input_image = np.transpose(intensity_np[index], (1, 2, 0))
                psnr, ssim = image_metrics(prediction, target_image)
                input_psnr, input_ssim = image_metrics(input_image, target_image)
                mean_t = float(transmittance_values[index])
                rows.append(
                    {
                        "sample_id": identifier,
                        "city": identifier.split("/")[1],
                        "psnr": psnr,
                        "ssim": ssim,
                        "ms_ssim": float(ms_ssim[index]),
                        "lpips": float(perceptual_values[index]),
                        "input_psnr": input_psnr,
                        "input_ssim": input_ssim,
                        "mean_synthetic_transmittance": mean_t,
                        "severity": severity(mean_t),
                    }
                )
                if identifier in selected_examples:
                    stem = identifier.replace("/", "__")
                    save_rgb(args.output_dir / "examples" / f"{stem}__input.png", intensity[index])
                    save_rgb(args.output_dir / "examples" / f"{stem}__output.png", output_float[index])
                    save_rgb(args.output_dir / "examples" / f"{stem}__target.png", target[index])

    timing = np.asarray(timings, dtype=np.float64)
    result = {
        "experiment": "cityscapes-synthetic-polar-dehaze-frozen-evaluation-v1",
        "protocol": config["protocol"],
        "subset": args.subset,
        "mode": checkpoint["mode"],
        "seed": int(checkpoint["seed"]),
        "checkpoint_step": int(checkpoint["step"]),
        "checkpoint": str(args.checkpoint),
        "checkpoint_sha256": observed_hash,
        "training_result": str(args.training_result),
        "training_result_sha256": sha256(args.training_result),
        "split": str(args.split),
        "split_sha256": sha256(args.split),
        "summary": summarize(rows),
        "rows": rows,
        "timing": {
            "batch_size": int(config["validation"]["batch_size"]),
            "mean_ms_per_batch": float(timing.mean()),
            "p50_ms_per_batch": float(np.percentile(timing, 50)),
            "p95_ms_per_batch": float(np.percentile(timing, 95)),
            "batches": int(timing.size),
            "scope": "GPU model only; excludes NPZ loading, physical synthesis, metrics, and saving",
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "claim_boundary": config["claim_boundary"],
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    full_result = args.output_dir / "result.json"
    full_result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    compact = json.loads(json.dumps(result))
    compact.pop("rows", None)
    compact["full_result"] = str(full_result)
    compact["full_result_sha256"] = sha256(full_result)
    args.evidence_output.write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result["summary"], indent=2, sort_keys=True))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
