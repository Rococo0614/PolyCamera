#!/usr/bin/env python3
"""Evaluate one frozen RGBP-Glass attribution checkpoint on official test once."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
from PIL import Image
from scipy.ndimage import convolve, distance_transform_edt
import torch
from torch.utils.data import DataLoader

from polrep.pilot import MitB0PolarRestoration
from scripts.run_rgbpglass_attribution import (
    EvaluationDataset,
    sample_metrics,
    summarize,
)
from scripts.run_zju_frozen_transfer import SegmentationHead


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def weighted_f_measure(probability: np.ndarray, target: np.ndarray) -> float:
    """Margolin et al. weighted F measure matching the released MATLAB code."""

    truth = target.astype(bool)
    if not truth.any():
        return 0.0
    error = np.abs(probability.astype(np.float64) - truth.astype(np.float64))
    distance, indices = distance_transform_edt(~truth, return_indices=True)
    propagated = error.copy()
    background = ~truth
    propagated[background] = error[
        indices[0][background], indices[1][background]
    ]
    coordinates = np.arange(7, dtype=np.float64) - 3.0
    xx, yy = np.meshgrid(coordinates, coordinates)
    kernel = np.exp(-(xx**2 + yy**2) / (2.0 * 5.0**2))
    kernel /= kernel.sum()
    smoothed = convolve(propagated, kernel, mode="constant", cval=0.0)
    minimum = error.copy()
    replace = truth & (smoothed < error)
    minimum[replace] = smoothed[replace]
    importance = np.ones_like(error)
    importance[background] = 2.0 - np.exp(
        math.log(0.5) / 5.0 * distance[background]
    )
    weighted_error = minimum * importance
    true_positive = float(truth.sum() - weighted_error[truth].sum())
    false_positive = float(weighted_error[background].sum())
    recall = 1.0 - float(weighted_error[truth].mean())
    precision = true_positive / max(true_positive + false_positive, np.finfo(float).eps)
    return 2.0 * recall * precision / max(
        recall + precision, np.finfo(float).eps
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--training-result", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    checkpoint_hash = sha256(args.checkpoint)
    training_result = json.loads(args.training_result.read_text(encoding="utf-8"))
    if training_result["selected_checkpoint"]["sha256"] != checkpoint_hash:
        raise RuntimeError("Checkpoint hash differs from the frozen training result")
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    if checkpoint["mode"] != training_result["mode"] or int(
        checkpoint["seed"]
    ) != int(training_result["seed"]):
        raise RuntimeError("Checkpoint mode/seed differs from its training result")
    config = checkpoint["config"]
    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    identifiers = audit["test"]["sample_ids"]
    expected = int(config["dataset"]["official_test_samples"])
    if len(identifiers) != expected:
        raise RuntimeError(f"Expected {expected} official test samples, got {len(identifiers)}")

    encoder = MitB0PolarRestoration(
        config["backbone"], pretrained=True, residual_scale=0.1
    ).cuda().eval()
    encoder.adapter.load_state_dict(checkpoint["adapter"], strict=True)
    with torch.no_grad():
        encoder.fusion_scale.copy_(checkpoint["fusion_scale"].cuda())
    channels = tuple(layer.in_channels for layer in encoder.head.projections)
    head = SegmentationHead(
        channels, classes=1, width=int(config["segmentation_head_width"])
    ).cuda().eval()
    head.load_state_dict(checkpoint["head"], strict=True)
    loader = DataLoader(
        EvaluationDataset(
            args.data_root,
            identifiers,
            mode=checkpoint["mode"],
            input_size=int(config["evaluation"]["model_input_size"]),
        ),
        batch_size=1,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
        persistent_workers=args.workers > 0,
    )
    probability_dir = args.output_dir / "probability"
    probability_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    timings = []
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for index, batch in enumerate(loader):
            rgb = batch["rgb"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            native_mask = batch["mask"]
            torch.cuda.synchronize()
            started = time.perf_counter()
            logits = head(
                encoder.encode(rgb, polar), tuple(native_mask.shape[-2:])
            )[:, 0]
            torch.cuda.synchronize()
            timings.append((time.perf_counter() - started) * 1000.0)
            probability = torch.sigmoid(logits).float().cpu().numpy()[0]
            truth = native_mask.numpy()[0]
            metrics = sample_metrics(probability, truth)
            metrics["weighted_f"] = weighted_f_measure(probability, truth)
            identifier = batch["sample_id"][0]
            rows.append({"sample_id": identifier, **metrics})
            Image.fromarray(
                np.clip(np.rint(probability * 255.0), 0, 255).astype(np.uint8)
            ).save(probability_dir / f"{identifier}_mask.png", optimize=True)
            if (index + 1) % 100 == 0:
                print(f"{index + 1}/{len(loader)}", flush=True)

    summary = summarize(rows)
    summary["macro_weighted_f"] = float(
        np.mean([row["weighted_f"] for row in rows])
    )
    timing_values = np.asarray(timings[1:] or timings)
    timing = {
        "samples": int(timing_values.size),
        "mean_ms": float(timing_values.mean()),
        "p50_ms": float(np.percentile(timing_values, 50)),
        "p95_ms": float(np.percentile(timing_values, 95)),
        "scope": "GPU model only at 416x416 plus native-size logit interpolation; excludes file decode, representation construction, metric computation, and saving",
    }
    full = {
        "experiment": "rgbp-glass-mit-b0-attribution-official-test-v1",
        "protocol": config["protocol"],
        "mode": checkpoint["mode"],
        "seed": int(checkpoint["seed"]),
        "checkpoint_step": int(checkpoint["step"]),
        "checkpoint": str(args.checkpoint),
        "checkpoint_sha256": checkpoint_hash,
        "training_result": str(args.training_result),
        "training_result_sha256": sha256(args.training_result),
        "data": {
            "root": str(args.data_root),
            "audit": str(args.audit),
            "audit_sha256": sha256(args.audit),
            "test_archive_sha256": audit["test"]["archive_sha256"],
            "samples": len(identifiers),
        },
        "metric_protocol": config["evaluation"],
        "summary": summary,
        "timing": timing,
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "probability_dir": str(probability_dir),
        "claim_boundary": (
            "The official test set is read only after v2 calibration, all three modes, and all three paired seeds "
            "were frozen. B2d is derived AoLP/DoLP, not measured raw4. This is a segmentation representation "
            "probe and must not be presented as an image-quality score."
        ),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    full_path = args.output_dir / "full_result.json"
    full_path.write_text(json.dumps(full, indent=2, sort_keys=True) + "\n")
    compact_summary = dict(summary)
    compact_summary.pop("rows")
    compact = {
        **{key: value for key, value in full.items() if key != "summary"},
        "summary": compact_summary,
        "full_result": str(full_path),
        "full_result_sha256": sha256(full_path),
    }
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_output.write_text(
        json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(compact_summary, indent=2, sort_keys=True))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
