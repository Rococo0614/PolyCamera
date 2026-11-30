#!/usr/bin/env python3
"""Evaluate the released PolarFree checkpoint with scene-aware statistics.

The upstream test script only reports a sample average and identifies images by
capture basename, which is not unique across scenes.  This wrapper leaves the
upstream repository and checkpoints unchanged while recording scene/capture
metrics, stochastic-seed variation, hashes, and representative outputs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys
from typing import Any

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity
import torch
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
    head = (repo / ".git" / "HEAD").read_text(encoding="utf-8").strip()
    if head.startswith("ref: "):
        return (repo / ".git" / head[5:]).read_text(encoding="utf-8").strip()
    return head


def image_metrics(first: torch.Tensor, second: torch.Tensor) -> dict[str, float]:
    a = first.detach().float().clamp(0, 1).cpu().permute(1, 2, 0).numpy()
    b = second.detach().float().clamp(0, 1).cpu().permute(1, 2, 0).numpy()
    mse = float(np.mean((a - b) ** 2))
    psnr = 99.0 if mse == 0 else float(-10.0 * np.log10(mse))
    ssim = float(structural_similarity(a, b, data_range=1.0, channel_axis=-1))
    au8 = np.clip(np.rint(a * 255), 0, 255).astype(np.uint8)
    bu8 = np.clip(np.rint(b * 255), 0, 255).astype(np.uint8)
    mse_u8 = float(np.mean((au8.astype(np.float64) - bu8.astype(np.float64)) ** 2))
    psnr_u8 = 99.0 if mse_u8 == 0 else float(10.0 * np.log10(255.0**2 / mse_u8))
    return {"psnr_float": psnr, "ssim_float": ssim, "psnr_uint8": psnr_u8}


def save_image(tensor: torch.Tensor, path: Path) -> None:
    array = tensor.detach().float().clamp(0, 1).cpu().permute(1, 2, 0).numpy()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(np.rint(array * 255), 0, 255).astype(np.uint8)).save(path)


def summarize(rows: list[dict[str, Any]], metric: str, iterations: int) -> dict[str, Any]:
    groups = [str(row["scene"]) for row in rows]
    values = np.asarray([float(row[metric]) for row in rows])
    return summarize_with_interval(groups, values, iterations=iterations)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, action="append", default=None)
    parser.add_argument("--scene", action="append", default=None)
    parser.add_argument("--bootstrap-iterations", type=int, default=5000)
    parser.add_argument("--save-representatives", type=Path)
    parser.add_argument(
        "--clean-preservation",
        action="store_true",
        help="Label a diagnostic run where clean GT directions are also supplied as the model input.",
    )
    args = parser.parse_args()

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    # Imports register upstream architectures, datasets, and models in BasicSR.
    import polarfree.archs  # noqa: F401
    import polarfree.data  # noqa: F401
    import polarfree.models  # noqa: F401
    from basicsr.data import build_dataset
    from basicsr.models import build_model

    opt = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    scenes = args.scene or [f"{index:02d}" for index in range(8)]
    seeds = args.seed or [100]
    dataset_opt = opt["datasets"]["val"]
    dataset_opt.update(
        {
            "dataroot_gt": str(args.data_root),
            "dataroot_lq": str(args.data_root),
            "test_scenes": scenes,
            "phase": "val",
            "scale": opt.get("scale", 1),
        }
    )
    opt.update({"is_train": False, "dist": False, "rank": 0, "world_size": 1, "num_gpu": 1})
    opt["path"]["pretrain_network_g"] = str(repo / "pretrained" / "net_g_latest.pth")
    opt["path"]["pretrain_network_le_dm"] = str(repo / "pretrained" / "net_le_dm_latest.pth")
    opt["path"]["pretrain_network_d"] = str(repo / "pretrained" / "net_d_latest.pth")
    opt["path"]["results_root"] = str(args.output.parent / "polarfree_runtime")
    opt["path"]["visualization"] = str(args.output.parent / "polarfree_runtime" / "visualization")
    opt["path"]["log"] = str(args.output.parent / "polarfree_runtime")

    dataset = build_dataset(dataset_opt)
    loader = DataLoader(dataset, batch_size=1, shuffle=False, num_workers=0)
    model = build_model(opt)
    rows: list[dict[str, Any]] = []
    representatives_saved: set[tuple[int, str]] = set()
    for seed in seeds:
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
        for index, data in enumerate(loader, start=1):
            source_path = Path(data["lq_path"][0])
            scene = source_path.parent.name
            capture_id = source_path.stem.removesuffix("_rgb")
            model.feed_data(data)
            gt = model.gt_rgb[0].detach().clone()
            lq = model.lq_rgb[0].detach().clone()
            model.test()
            prediction = model.output[0].detach().clone()
            row: dict[str, Any] = {
                "seed": seed,
                "scene": scene,
                "capture_id": capture_id,
                "source_path": str(source_path),
            }
            row.update({f"polarfree_{key}": value for key, value in image_metrics(prediction, gt).items()})
            row.update({f"rgb_{key}": value for key, value in image_metrics(lq, gt).items()})
            rows.append(row)
            if args.save_representatives and (seed, scene) not in representatives_saved:
                save_image(prediction, args.save_representatives / f"seed_{seed}" / scene / f"{capture_id}_polarfree.png")
                save_image(lq, args.save_representatives / f"seed_{seed}" / scene / f"{capture_id}_rgb.png")
                save_image(gt, args.save_representatives / f"seed_{seed}" / scene / f"{capture_id}_gt.png")
                representatives_saved.add((seed, scene))
            del model.output
            torch.cuda.empty_cache()
            if index % 25 == 0:
                print(f"seed {seed}: {index}/{len(dataset)}", flush=True)

    metric_names = [
        "polarfree_psnr_float",
        "polarfree_ssim_float",
        "polarfree_psnr_uint8",
        "rgb_psnr_float",
        "rgb_ssim_float",
        "rgb_psnr_uint8",
    ]
    seed_summaries = {}
    for seed in seeds:
        selected = [row for row in rows if int(row["seed"]) == seed]
        seed_summaries[str(seed)] = {
            metric: summarize(selected, metric, args.bootstrap_iterations) for metric in metric_names
        }
        gains = np.asarray([row["polarfree_psnr_float"] - row["rgb_psnr_float"] for row in selected])
        seed_summaries[str(seed)]["polarfree_minus_rgb_psnr"] = summarize_with_interval(
            [str(row["scene"]) for row in selected], gains, iterations=args.bootstrap_iterations
        )

    by_capture: dict[tuple[str, str], list[float]] = {}
    for row in rows:
        by_capture.setdefault((str(row["scene"]), str(row["capture_id"])), []).append(
            float(row["polarfree_psnr_float"])
        )
    stochastic_std = [float(np.std(values, ddof=0)) for values in by_capture.values()]
    result = {
        "experiment": (
            "polarfree-official-clean-preservation-v1"
            if args.clean_preservation
            else "polarfree-official-checkpoint-evaluation-v1"
        ),
        "upstream": {
            "repository": "https://github.com/mdyao/PolarFree",
            "revision": git_revision(repo),
            "config": str(args.config),
            "config_sha256": sha256(args.config),
            "checkpoint_sha256": {
                name: sha256(repo / "pretrained" / name)
                for name in ("net_g_latest.pth", "net_d_latest.pth", "net_le_dm_latest.pth")
            },
        },
        "protocol": {
            "data_root": str(args.data_root),
            "scenes": scenes,
            "seeds": seeds,
            "images_per_seed": len(dataset),
            "bootstrap_iterations": args.bootstrap_iterations,
            "metric_primary": "float RGB in stored [0,1] domain",
            "official_config_scene_issue": "upstream config lists 1..8; current release directories are 00..07",
            "stochastic_note": "Stage-2 inference samples a random latent prior; seeds are evaluated separately.",
            "input_condition": (
                "clean transmission GT directions supplied as both input and target"
                if args.clean_preservation
                else "mixed reflection input with transmission GT target"
            ),
        },
        "parameter_counts": {
            "generator": sum(parameter.numel() for parameter in model.net_g.parameters()),
            "latent_encoder_dm": sum(parameter.numel() for parameter in model.net_le_dm.parameters()),
            "denoiser": sum(parameter.numel() for parameter in model.net_d.parameters()),
        },
        "seed_summaries": seed_summaries,
        "stochastic_psnr_std_across_seeds": {
            "mean": float(np.mean(stochastic_std)),
            "median": float(np.median(stochastic_std)),
            "p95": float(np.percentile(stochastic_std, 95)),
            "max": float(np.max(stochastic_std)),
        },
        "rows": rows,
        "claim_boundary": (
            "This is a clean-input preservation diagnostic using the eight release GT scenes, not an upstream "
            "reported benchmark or an independent clean dataset."
            if args.clean_preservation
            else "This is a local execution of the released code and checkpoints on the observed 00..07 release. "
            "It does not establish that the paper used the same release split or stochastic seed policy."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
