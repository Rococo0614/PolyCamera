#!/usr/bin/env python3
"""Audit and evaluate the released PolarAPP-DfP checkpoints on PolaRGB.

The public July 2026 loader returns RGB tensors, while the released DemNet
checkpoint reconstructs each three-channel analyzer block in BGR order.  The
paper-compatible path therefore exposes an explicit BGR-to-RGB boundary
between DemNet and TaskNet rather than editing the upstream repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import time
from typing import Any

import lpips
import numpy as np
from PIL import Image
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity
import torch

from polrep.statistics import summarize_with_interval


METRICS = ("psnr", "paper_ssim", "skimage_ssim", "lpips", "ciede2000")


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
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def analyzer_bgr_to_rgb(tensor: torch.Tensor) -> torch.Tensor:
    """Swap R/B independently in each of the four analyzer RGB blocks."""

    batch, channels, height, width = tensor.shape
    if channels != 12:
        raise ValueError(f"Expected 12 analyzer channels, got {channels}")
    return tensor.reshape(batch, 4, 3, height, width)[:, :, [2, 1, 0]].reshape_as(tensor)


def image_metrics(
    prediction: torch.Tensor,
    target: torch.Tensor,
    perceptual: torch.nn.Module,
    paper_ssim,
) -> dict[str, float]:
    prediction = prediction.detach().float().clamp(0, 1)
    target = target.detach().float().clamp(0, 1)
    pred_np = prediction[0].cpu().permute(1, 2, 0).numpy()
    target_np = target[0].cpu().permute(1, 2, 0).numpy()
    mse = float(np.mean((pred_np - target_np) ** 2))
    return {
        "psnr": 99.0 if mse == 0 else float(-10.0 * np.log10(mse)),
        "paper_ssim": float(paper_ssim(prediction, target).item()),
        "skimage_ssim": float(
            structural_similarity(pred_np, target_np, data_range=1.0, channel_axis=-1)
        ),
        "lpips": float(perceptual(prediction * 2 - 1, target * 2 - 1).item()),
        "ciede2000": float(
            np.mean(deltaE_ciede2000(rgb2lab(pred_np), rgb2lab(target_np)))
        ),
    }


def tensor_psnr(prediction: torch.Tensor, target: torch.Tensor) -> float:
    mse = torch.mean((prediction.detach().float() - target.detach().float()) ** 2)
    return 99.0 if mse.item() == 0 else float((-10.0 * torch.log10(mse)).item())


def save_tensor(tensor: torch.Tensor, path: Path) -> None:
    array = tensor.detach().float().clamp(0, 1)[0].cpu().permute(1, 2, 0).numpy()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(np.rint(array * 255), 0, 255).astype(np.uint8)).save(path)


def summarize(rows: list[dict[str, Any]], prefix: str, metric: str, iterations: int) -> dict[str, Any]:
    values = np.asarray([float(row[f"{prefix}_{metric}"]) for row in rows])
    return summarize_with_interval(
        [str(row["scene"]) for row in rows], values, iterations=iterations
    )


def timing_summary(rows: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    timed = [row for row in rows if not row["warmup"]] or rows
    result = {}
    for key in (
        "decode_ms",
        "host_to_device_ms",
        "imaging_operator_ms",
        "demnet_ms",
        "tasknet_ms",
        "model_pipeline_ms",
        "disk_to_prediction_ms",
    ):
        values = np.asarray([row[key] for row in timed], dtype=np.float64)
        result[key] = {
            "mean": float(values.mean()),
            "p50": float(np.percentile(values, 50)),
            "p95": float(np.percentile(values, 95)),
            "max": float(values.max()),
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--checkpoint-root", type=Path, required=True)
    parser.add_argument("--polarfree-checkpoint-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--output-images", type=Path)
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--bootstrap-iterations", type=int, default=10000)
    args = parser.parse_args()

    repo = args.repo.resolve()
    dfp_root = repo / "DfP"
    sys.path.insert(0, str(dfp_root))
    from Dataloader.dataloader import PolaRGBDataset
    from polarapp.checkpoints import load_inference_checkpoints
    from polarapp.losses import ssim as paper_ssim
    from polarapp.models import build_models
    from polarapp.operations import inter_data_process
    from utils.init_interp import init_interp

    seeds = args.seed or [6, 7, 8]
    dataset = PolaRGBDataset(args.data_root, "test")
    count = min(len(dataset), args.limit or len(dataset))
    device = torch.device("cuda:0")
    all_rows: list[dict[str, Any]] = []
    seed_summaries = {}
    timing_by_seed = {}
    parameter_counts = None
    peak_memory = 0

    for seed in seeds:
        # Match the official entry point: seed before model construction.
        seed_everything(seed)
        dem_model, task_model, _ = build_models(
            dfp_root / "configs" / "dm_config.yaml",
            args.polarfree_checkpoint_root,
            device,
            load_generator=False,
            include_alignment=False,
        )
        dem_path, task_path = load_inference_checkpoints(
            dem_model, task_model, args.checkpoint_root, device
        )
        dem_model.eval()
        task_model.eval()
        perceptual = lpips.LPIPS(net="alex").to(device).eval()
        imaging_operator = init_interp(phase="train").to(device)
        if parameter_counts is None:
            parameter_counts = {
                "demnet": sum(parameter.numel() for parameter in dem_model.parameters()),
                "task_generator": sum(
                    parameter.numel() for parameter in task_model.net_g.parameters()
                ),
                "task_latent_encoder_dm": sum(
                    parameter.numel() for parameter in task_model.net_le_dm.parameters()
                ),
                "task_denoiser": sum(
                    parameter.numel() for parameter in task_model.net_d.parameters()
                ),
            }
        torch.cuda.reset_peak_memory_stats()
        rows = []
        timing_rows = []

        for index in range(count):
            disk_started = time.perf_counter()
            item = dataset[index]
            decoded = time.perf_counter()
            polar = item["polar"].unsqueeze(0).to(device)
            target = item["gt_rgb"].unsqueeze(0).to(device)
            source = item["rgb"].unsqueeze(0).to(device)
            torch.cuda.synchronize()
            transferred = time.perf_counter()
            with torch.inference_mode():
                low_resolution = imaging_operator(polar)
            torch.cuda.synchronize()
            imaged = time.perf_counter()
            with torch.inference_mode():
                restored_bgr, _ = dem_model(low_resolution, ELT_state=False)
            torch.cuda.synchronize()
            demosaicked = time.perf_counter()
            restored_rgb = analyzer_bgr_to_rgb(restored_bgr)
            with torch.inference_mode():
                prediction, _, _, _ = task_model(
                    inter_data_process(restored_rgb), phase="val"
                )
                prediction = prediction.clamp(0, 1)
            torch.cuda.synchronize()
            predicted = time.perf_counter()

            row: dict[str, Any] = {
                "seed": seed,
                "scene": str(item["scene"]),
                "capture_id": str(item["prefix"]),
                "demnet_uncorrected_psnr_to_reference_polar": tensor_psnr(
                    restored_bgr, polar
                ),
                "demnet_corrected_psnr_to_reference_polar": tensor_psnr(
                    restored_rgb, polar
                ),
            }
            row.update(
                {
                    f"polarapp_{key}": value
                    for key, value in image_metrics(
                        prediction, target, perceptual, paper_ssim
                    ).items()
                }
            )
            row.update(
                {
                    f"stored_rgb_{key}": value
                    for key, value in image_metrics(
                        source, target, perceptual, paper_ssim
                    ).items()
                }
            )
            rows.append(row)
            timing_rows.append(
                {
                    "decode_ms": (decoded - disk_started) * 1000.0,
                    "host_to_device_ms": (transferred - decoded) * 1000.0,
                    "imaging_operator_ms": (imaged - transferred) * 1000.0,
                    "demnet_ms": (demosaicked - imaged) * 1000.0,
                    "tasknet_ms": (predicted - demosaicked) * 1000.0,
                    "model_pipeline_ms": (predicted - transferred) * 1000.0,
                    "disk_to_prediction_ms": (predicted - disk_started) * 1000.0,
                    "warmup": index == 0,
                }
            )
            if args.output_images is not None and seed == seeds[0]:
                save_tensor(
                    prediction,
                    args.output_images / str(item["scene"]) / f"{item['prefix']}_polarapp.png",
                )
            if (index + 1) % 25 == 0 or index + 1 == count:
                print(f"seed={seed} {index + 1}/{count}", flush=True)

        seed_summaries[str(seed)] = {
            prefix: {
                metric: summarize(rows, prefix, metric, args.bootstrap_iterations)
                for metric in METRICS
            }
            for prefix in ("polarapp", "stored_rgb")
        }
        demosaic_values = {
            name: np.asarray([row[name] for row in rows], dtype=np.float64)
            for name in (
                "demnet_uncorrected_psnr_to_reference_polar",
                "demnet_corrected_psnr_to_reference_polar",
            )
        }
        seed_summaries[str(seed)]["demnet_interface_audit"] = {
            name: {
                "sample_micro": float(values.mean()),
                "median": float(np.median(values)),
            }
            for name, values in demosaic_values.items()
        }
        timing_by_seed[str(seed)] = timing_summary(timing_rows)
        all_rows.extend(rows)
        peak_memory = max(peak_memory, int(torch.cuda.max_memory_allocated()))
        del perceptual, imaging_operator, dem_model, task_model
        torch.cuda.empty_cache()

    stochastic = {}
    by_capture: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in all_rows:
        by_capture.setdefault((row["scene"], row["capture_id"]), []).append(row)
    for metric in METRICS:
        std_values = np.asarray(
            [
                np.std([row[f"polarapp_{metric}"] for row in capture_rows])
                for capture_rows in by_capture.values()
            ],
            dtype=np.float64,
        )
        stochastic[metric] = {
            "mean_per_capture_std": float(std_values.mean()),
            "p95_per_capture_std": float(np.percentile(std_values, 95)),
            "max_per_capture_std": float(std_values.max()),
        }

    checkpoint_paths = {
        "demnet": Path(dem_path),
        "tasknet": Path(task_path),
        "polarfree_latent_encoder_dm": args.polarfree_checkpoint_root
        / "net_le_dm_latest.pth",
        "polarfree_denoiser": args.polarfree_checkpoint_root / "net_d_latest.pth",
    }
    result = {
        "experiment": "polarapp-dfp-official-checkpoint-audit-v1",
        "upstream": {
            "repository": "https://github.com/roydon-luo/PolarAPP",
            "revision": git_revision(repo),
            "checkpoint_sha256": {
                name: sha256(path) for name, path in checkpoint_paths.items()
            },
        },
        "protocol": {
            "data_root": str(args.data_root),
            "samples_per_seed": count,
            "scenes": sorted({row["scene"] for row in all_rows}),
            "seeds": seeds,
            "resolution": "native PolaRGB processed release, 1024x1224",
            "imaging_operator": "upstream init_interp(phase='train')",
            "interface_correction": (
                "swap R/B independently in each DemNet analyzer block before "
                "inter_data_process and TaskNet"
            ),
            "interface_correction_reason": (
                "the July 2026 public loader emits PIL RGB, whereas the released DemNet "
                "checkpoint reconstructs BGR blocks; the explicit swap restores demosaic "
                "agreement and is not applied to input or GT"
            ),
            "bootstrap_iterations": args.bootstrap_iterations,
            "metric_domain": "float RGB [0,1] at stored native resolution",
            "paper_ssim": "upstream polarapp.losses.ssim",
            "skimage_ssim": "skimage structural_similarity, channel_axis=-1",
            "timing": (
                "batch 1 FP32; sequential PNG decode; synchronized phase boundaries; "
                "first sample excluded per seed"
            ),
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "concurrent_gpu_processes": torch.cuda.list_gpu_processes(),
            "peak_process_gpu_memory_bytes": peak_memory,
            "parameter_counts": parameter_counts,
        },
        "seed_summaries": seed_summaries,
        "stochastic_variation": stochastic,
        "timing_by_seed": timing_by_seed,
        "rows": all_rows,
        "claim_boundary": (
            "The unmodified public evaluation path produced 15.8400 dB / 0.7477 "
            "upstream-SSIM / 0.3658 LPIPS locally and does not reproduce the paper. "
            "The corrected path is a local source/checkpoint interface repair, not an "
            "unchanged execution claim. The release test was historically inspected."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({"seed_summaries": seed_summaries, "timing": timing_by_seed}, indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
