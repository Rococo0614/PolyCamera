#!/usr/bin/env python3
"""Evaluate PolarFree under a common resized protocol with perceptual and timing metrics."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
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
import torch.nn.functional as F
from torch.utils.data import DataLoader
import yaml

from polrep.statistics import summarize_with_interval


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_revision(repo: Path) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def aligned_short_side(height: int, width: int, short_side: int, align: int = 96) -> tuple[int, int]:
    scale = float(short_side) / float(min(height, width))
    height = int(round(height * scale))
    width = int(round(width * scale))
    return max(align, int(round(height / align)) * align), max(align, int(round(width / align)) * align)


def resize_tensor(tensor: torch.Tensor, size: tuple[int, int]) -> torch.Tensor:
    return F.interpolate(tensor.float(), size=size, mode="bilinear", align_corners=False)


def rebuild_polar_fields(data: dict[str, Any], size: tuple[int, int], mode: str) -> dict[str, Any]:
    result = dict(data)
    rgb = resize_tensor(data["lq_rgb"], size)
    gt = resize_tensor(data["gt_rgb"], size)
    angles = [resize_tensor(data[name], size) for name in ("lq_img0", "lq_img45", "lq_img90", "lq_img135")]
    if mode == "rgb_repeat":
        gray = 0.299 * rgb[:, 0:1] + 0.587 * rgb[:, 1:2] + 0.114 * rgb[:, 2:3]
        angles = [gray.clone() for _ in range(4)]
    elif mode == "zero_polar":
        angles = [torch.zeros_like(angles[0]) for _ in range(4)]
    elif mode == "illegal_pairing":
        i0, i45, i90, i135 = angles
        angles = [i0, i90, i45, i135]
    elif mode != "full":
        raise ValueError(f"Unknown input mode {mode}")

    i0, i45, i90, i135 = angles
    intensity = 0.5 * (i0 + i45 + i90 + i135) + 1e-4
    q = i0 - i90
    u = i45 - i135
    dolp = (torch.sqrt(q.square() + u.square()) / intensity).clamp(0, 1)
    aolp = 0.5 * torch.atan2(u, torch.where(q == 0, torch.full_like(q, 1e-4), q))
    result.update(
        {
            "lq_img0": i0,
            "lq_img45": i45,
            "lq_img90": i90,
            "lq_img135": i135,
            "lq_rgb": rgb,
            "lq_aolp": aolp,
            "lq_dolp": dolp,
            "lq_Ip": aolp * rgb,
            "lq_Inp": rgb - aolp * rgb,
            "gt_img0": gt,
            "gt_img45": gt,
            "gt_img90": gt,
            "gt_img135": gt,
            "gt_rgb": gt,
        }
    )
    return result


def image_metrics(prediction: torch.Tensor, target: torch.Tensor, perceptual: torch.nn.Module) -> dict[str, float]:
    prediction = prediction.detach().float().clamp(0, 1)
    target = target.detach().float().clamp(0, 1)
    pred_np = prediction[0].cpu().permute(1, 2, 0).numpy()
    target_np = target[0].cpu().permute(1, 2, 0).numpy()
    mse = float(np.mean((pred_np - target_np) ** 2))
    return {
        "psnr": 99.0 if mse == 0 else float(-10.0 * np.log10(mse)),
        "ssim": float(structural_similarity(pred_np, target_np, data_range=1.0, channel_axis=-1)),
        "lpips": float(perceptual(prediction * 2 - 1, target * 2 - 1).item()),
        "ciede2000": float(np.mean(deltaE_ciede2000(rgb2lab(pred_np), rgb2lab(target_np)))),
    }


def save_tensor(tensor: torch.Tensor, path: Path) -> None:
    array = tensor.detach().float().clamp(0, 1)[0].cpu().permute(1, 2, 0).numpy()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(np.rint(array * 255), 0, 255).astype(np.uint8)).save(path)


def summarize(rows: list[dict[str, Any]], prefix: str, metric: str, iterations: int) -> dict[str, Any]:
    return summarize_with_interval(
        [row["scene"] for row in rows],
        np.asarray([row[f"{prefix}_{metric}"] for row in rows]),
        iterations=iterations,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--output-images", type=Path)
    parser.add_argument("--short-side", type=int, default=384)
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--scene", action="append")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--input-mode", choices=("full", "rgb_repeat", "zero_polar", "illegal_pairing"), default="full")
    parser.add_argument("--bootstrap-iterations", type=int, default=10000)
    args = parser.parse_args()

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    import polarfree.archs  # noqa: F401
    import polarfree.data  # noqa: F401
    import polarfree.models  # noqa: F401
    from basicsr.data import build_dataset
    from basicsr.models import build_model

    options = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    scenes = args.scene or [f"{index:02d}" for index in range(8)]
    seeds = args.seed or [100, 101, 102]
    dataset_opt = options["datasets"]["val"]
    dataset_opt.update(
        {
            "dataroot_gt": str(args.data_root),
            "dataroot_lq": str(args.data_root),
            "test_scenes": scenes,
            "phase": "val",
            "scale": options.get("scale", 1),
        }
    )
    options.update({"is_train": False, "dist": False, "rank": 0, "world_size": 1, "num_gpu": 1})
    options["path"]["pretrain_network_g"] = str(repo / "pretrained" / "net_g_latest.pth")
    options["path"]["pretrain_network_le_dm"] = str(repo / "pretrained" / "net_le_dm_latest.pth")
    options["path"]["pretrain_network_d"] = str(repo / "pretrained" / "net_d_latest.pth")
    options["path"]["results_root"] = str(args.output.parent / "polarfree_common_runtime")
    options["path"]["visualization"] = str(args.output.parent / "polarfree_common_runtime" / "visualization")
    options["path"]["log"] = str(args.output.parent / "polarfree_common_runtime")

    dataset = build_dataset(dataset_opt)
    loader = DataLoader(dataset, batch_size=1, shuffle=False, num_workers=0)
    model = build_model(options)
    perceptual = lpips.LPIPS(net="alex").cuda().eval()
    torch.cuda.reset_peak_memory_stats()
    rows = []
    size = None
    timing_rows = []
    for seed in seeds:
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
        for index, raw_data in enumerate(loader):
            if args.limit is not None and index >= args.limit:
                break
            if size is None:
                _, _, height, width = raw_data["lq_rgb"].shape
                size = aligned_short_side(height, width, args.short_side)
            started = time.perf_counter()
            data = rebuild_polar_fields(raw_data, size, args.input_mode)
            prepared = time.perf_counter()
            model.feed_data(data)
            torch.cuda.synchronize()
            transferred = time.perf_counter()
            model.test()
            torch.cuda.synchronize()
            computed = time.perf_counter()
            prediction = model.output.detach().clone()
            target = model.gt_rgb.detach().clone()
            source = model.lq_rgb.detach().clone()
            source_path = Path(raw_data["lq_path"][0])
            scene = source_path.parent.name
            capture = source_path.stem.removesuffix("_rgb")
            row: dict[str, Any] = {
                "seed": seed,
                "scene": scene,
                "capture_id": capture,
                "source_path": str(source_path),
            }
            row.update({f"polarfree_{key}": value for key, value in image_metrics(prediction, target, perceptual).items()})
            row.update({f"rgb_{key}": value for key, value in image_metrics(source, target, perceptual).items()})
            rows.append(row)
            if seed == seeds[0]:
                timing_rows.append(
                    {
                        "prepare_ms": (prepared - started) * 1000,
                        "host_to_device_ms": (transferred - prepared) * 1000,
                        "compute_ms": (computed - transferred) * 1000,
                        "total_ms": (computed - started) * 1000,
                        "warmup": index == 0,
                    }
                )
                if args.output_images is not None:
                    save_tensor(prediction, args.output_images / scene / f"{capture}_polarfree.png")
            del model.output
            torch.cuda.empty_cache()
            if (index + 1) % 25 == 0:
                print(f"seed={seed} {index + 1}/{min(len(dataset), args.limit or len(dataset))}", flush=True)

    metric_names = ("psnr", "ssim", "lpips", "ciede2000")
    seed_summaries = {}
    for seed in seeds:
        selected = [row for row in rows if row["seed"] == seed]
        seed_summaries[str(seed)] = {
            prefix: {metric: summarize(selected, prefix, metric, args.bootstrap_iterations) for metric in metric_names}
            for prefix in ("polarfree", "rgb")
        }
    timed = [row for row in timing_rows if not row["warmup"]] or timing_rows
    timing = {}
    for key in ("prepare_ms", "host_to_device_ms", "compute_ms", "total_ms"):
        values = np.asarray([row[key] for row in timed])
        timing[key] = {
            "mean": float(values.mean()),
            "p50": float(np.percentile(values, 50)),
            "p95": float(np.percentile(values, 95)),
            "max": float(values.max()),
        }
    capture_values: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in rows:
        capture_values[(row["scene"], row["capture_id"])].append(row["polarfree_psnr"])
    stochastic = np.asarray([np.std(values) for values in capture_values.values()])

    checkpoints = ["net_g_latest.pth", "net_d_latest.pth", "net_le_dm_latest.pth"]
    result = {
        "experiment": "polarfree-common-resized-evaluation-v1",
        "upstream": {
            "repository": "https://github.com/mdyao/PolarFree",
            "revision": git_revision(repo),
            "config": str(args.config),
            "checkpoint_sha256": {name: sha256(repo / "pretrained" / name) for name in checkpoints},
        },
        "protocol": {
            "data_root": str(args.data_root),
            "scenes": scenes,
            "seeds": seeds,
            "samples_per_seed": len(rows) // len(seeds),
            "resolution_hw": list(size or ()),
            "resize": "bilinear tensor resize; AoLP/DoLP recomputed from resized grayscale analyzer images",
            "input_mode": args.input_mode,
            "metric_domain": "float RGB [0,1] after common resize",
            "bootstrap_iterations": args.bootstrap_iterations,
            "timing": "tensor preparation, pageable H2D inside feed_data, synchronized inference; first sample excluded",
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "concurrent_gpu_processes": torch.cuda.list_gpu_processes(),
            "peak_process_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
            "parameter_counts": {
                "generator": sum(parameter.numel() for parameter in model.net_g.parameters()),
                "latent_encoder_dm": sum(parameter.numel() for parameter in model.net_le_dm.parameters()),
                "denoiser": sum(parameter.numel() for parameter in model.net_d.parameters()),
            },
        },
        "seed_summaries": seed_summaries,
        "stochastic_psnr_std": {
            "mean": float(stochastic.mean()),
            "p95": float(np.percentile(stochastic, 95)),
            "max": float(stochastic.max()),
        },
        "timing": timing,
        "rows": rows,
        "claim_boundary": (
            "This common-resize run recomputes derived polarization fields after tensor interpolation and therefore "
            "is not the upstream native-resolution protocol. Non-full input modes are inference sensitivity tests, "
            "not matched retraining ablations."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"seed_summaries": seed_summaries, "timing": timing}, indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
