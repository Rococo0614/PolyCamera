#!/usr/bin/env python3
"""Evaluate the released SfPUEL checkpoint on one public SfPUEL subset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
from types import SimpleNamespace
import subprocess
import sys
import time

import cv2
import numpy as np
import torch
from torch.utils.data import DataLoader


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_revision(path: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
    ).strip()


def angular_metrics(
    prediction: torch.Tensor, target: torch.Tensor, mask: torch.Tensor
) -> dict[str, float | int]:
    pred = prediction.detach().float().cpu().permute(1, 2, 0).numpy()
    truth = target.detach().float().cpu().permute(1, 2, 0).numpy()
    valid = mask.detach().cpu().squeeze().numpy() > 0.5
    error = np.rad2deg(np.arccos((pred * truth).sum(axis=-1).clip(-1, 1)))[
        valid
    ]
    return {
        "mean": float(error.mean()),
        "median": float(np.median(error)),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "acc_11_25": float(np.mean(error < 11.25)),
        "acc_22_50": float(np.mean(error < 22.5)),
        "acc_30_00": float(np.mean(error < 30.0)),
        "valid_pixels": int(error.size),
    }


def summarize(rows: list[dict]) -> dict[str, float | int]:
    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    return {
        "samples": len(rows),
        **{
            metric: float(np.mean([row[metric] for row in rows]))
            for metric in metrics
        },
    }


def save_normal(path: Path, normal: torch.Tensor, mask: torch.Tensor) -> None:
    values = normal.detach().float().cpu().permute(1, 2, 0).numpy()
    valid = mask.detach().float().cpu().squeeze().numpy()[..., None]
    encoded = np.clip((values + 1.0) * 0.5 * valid, 0, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), (encoded[..., ::-1] * 65535).astype(np.uint16))


def official_saved_metrics(
    prediction_path: Path, data_root: Path, name: str
) -> dict[str, float | int]:
    """Match tools/normal_criterion.py by evaluating the saved uint16 PNG."""

    prediction = cv2.imread(str(prediction_path), cv2.IMREAD_UNCHANGED).astype(np.float32)
    target = cv2.imread(
        str(data_root / "normal" / f"{name}.png"), cv2.IMREAD_UNCHANGED
    ).astype(np.float32)
    mask = cv2.imread(
        str(data_root / "mask" / f"{name}.png"), cv2.IMREAD_UNCHANGED
    )
    prediction = prediction / 65535.0 * 2.0 - 1.0
    target_depth = 65535.0 if target.dtype == np.uint16 else 255.0
    # dtype was promoted above; infer depth from the source range instead.
    target_depth = 65535.0 if target.max() > 255 else 255.0
    target = target / target_depth * 2.0 - 1.0
    if prediction.shape[:2] != target.shape[:2]:
        prediction = cv2.resize(
            prediction, (target.shape[1], target.shape[0]), cv2.INTER_LINEAR
        )
    prediction /= np.linalg.norm(prediction, axis=-1, keepdims=True) + 1e-8
    target /= np.linalg.norm(target, axis=-1, keepdims=True) + 1e-8
    if mask.ndim == 3:
        mask = mask[..., 0]
    valid = mask > 0.5
    error = np.rad2deg(
        np.arccos((prediction * target).sum(axis=-1).clip(-1, 1))
    )[valid]
    return {
        "mean": float(error.mean()),
        "median": float(np.median(error)),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "acc_11_25": float(np.mean(error < 11.25)),
        "acc_22_50": float(np.mean(error < 22.5)),
        "acc_30_00": float(np.mean(error < 30.0)),
        "valid_pixels": int(error.size),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    from datasets.normal_dataloader import normal_dataloader
    from models.SfPUEL import generate_model
    from models import model_utils

    dataset_args = SimpleNamespace(
        grayscale=False,
        loaded_data_names={"name", "polar", "mask", "normal_gt"},
        in_normal_dir="normal",
    )
    dataset = normal_dataloader(dataset_args, str(args.data_root), split="test")
    loader = DataLoader(
        dataset,
        batch_size=1,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
        persistent_workers=args.workers > 0,
    )
    model = generate_model([4, 6])
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    model.load_state_dict(checkpoint["state_dict"], strict=True)
    model = model.cuda().eval()
    rows = []
    model_timings = []
    restored_timings = []
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        for index, sample in enumerate(loader):
            data = model_utils.load_data(sample, torch.device("cuda:0"))
            inputs = model_utils.get_inputs(
                data, [["polar", "mask"], ["stokes"]]
            )
            torch.cuda.synchronize()
            started = time.perf_counter()
            prediction = model(
                inputs,
                decoder_resolution=512,
                canonical_resolution=256,
                pixel_samples=2048,
            )
            torch.cuda.synchronize()
            model_elapsed = (time.perf_counter() - started) * 1000.0
            model_timings.append(model_elapsed)
            restore_started = time.perf_counter()
            model_utils.update_data(data, prediction, "test")
            model_utils.postprocess_data(data, "test")
            torch.cuda.synchronize()
            restored_timings.append(
                model_elapsed + (time.perf_counter() - restore_started) * 1000.0
            )
            name = data["name"][0]
            prediction_path = args.output_dir / "normal" / f"{name}.png"
            save_normal(
                prediction_path,
                data["normal_pred"][0],
                data["mask"][0],
            )
            row = {
                "name": name,
                **official_saved_metrics(prediction_path, args.data_root, name),
            }
            rows.append(row)
            print(f"{index + 1}/{len(loader)} {name} MAE={row['mean']:.4f}", flush=True)

    def timing_summary(values: list[float], scope: str) -> dict:
        array = np.asarray(values[1:] or values)
        return {
            "samples": int(array.size),
            "mean_ms": float(array.mean()),
            "p50_ms": float(np.percentile(array, 50)),
            "p95_ms": float(np.percentile(array, 95)),
            "scope": scope,
        }

    result = {
        "experiment": "sfpuel-official-checkpoint-evaluation-v1",
        "upstream": {
            "repository": "https://github.com/YouweiLyu/SfPUEL",
            "revision": git_revision(repo),
            "checkpoint": str(args.checkpoint),
            "checkpoint_sha256": sha256(args.checkpoint),
            "parameters": sum(value.numel() for value in model.parameters()),
        },
        "protocol": {
            "data_root": str(args.data_root),
            "seed": args.seed,
            "official_crop_and_normalization": True,
            "decoder_resolution": 512,
            "canonical_resolution": 256,
            "pixel_samples": 2048,
            "aggregation": "unweighted mean of per-sample masked angular metrics, matching tools/normal_criterion.py",
            "metric_domain": "released uint16 normal PNG after official save path",
        },
        "summary": summarize(rows),
        "rows": rows,
        "timing": {
            "model": timing_summary(
                model_timings,
                "GPU model forward only; excludes file decode, input construction, native restoration, metrics, and saving",
            ),
            "model_and_native_restore": timing_summary(
                restored_timings,
                "GPU model forward plus official native ROI restoration; excludes file decode, input construction, metrics, and saving",
            ),
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "output_dir": str(args.output_dir),
        "claim_boundary": (
            "This is a local execution of the released SfPUEL checkpoint. It is a capability line, not a matched "
            "RGB-versus-polarization retraining ablation. Surface normals are a geometry probe; saved normal maps "
            "and their orthographic integration are not metric-depth or full-3D reconstructions."
        ),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "result.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result["summary"], indent=2, sort_keys=True))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
