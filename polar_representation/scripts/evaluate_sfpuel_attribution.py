#!/usr/bin/env python3
"""Evaluate one frozen compact SfPUEL attribution checkpoint on a real subset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from polrep.pilot import MitB0PolarRestoration
from scripts.run_sfpuel_attribution import (
    ANGLE_FOLDERS,
    MultiScaleNormalHead,
    load_rgb,
    representation,
    sample_metrics,
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class RealEvaluationDataset(Dataset):
    def __init__(self, root: Path, *, mode: str, input_size: int) -> None:
        self.root = root
        self.mode = mode
        self.input_size = input_size
        self.identifiers = sorted(path.stem for path in (root / "pol000").glob("*.png"))

    def __len__(self) -> int:
        return len(self.identifiers)

    def __getitem__(self, index: int) -> dict:
        identifier = self.identifiers[index]
        angles = torch.stack(
            [load_rgb(self.root / folder / f"{identifier}.png") for folder in ANGLE_FOLDERS]
        )
        normal = load_rgb(self.root / "normal" / f"{identifier}.png") * 2.0 - 1.0
        normal = F.normalize(normal[None], p=2, dim=1)[0]
        with Image.open(self.root / "mask" / f"{identifier}.png") as image:
            mask = torch.from_numpy(
                np.array(np.asarray(image.convert("L"), dtype=np.uint8) > 0, copy=True)
            ).float()
        native_size = tuple(mask.shape)
        angles_input = F.interpolate(
            angles,
            size=(self.input_size, self.input_size),
            mode="bilinear",
            align_corners=False,
        )
        intensity, polar = representation(self.mode, angles_input)
        return {
            "intensity": intensity,
            "polar": polar,
            "normal": normal,
            "mask": mask,
            "native_size": torch.tensor(native_size),
            "sample_id": identifier,
        }


def save_normal(path: Path, normal: torch.Tensor, mask: torch.Tensor) -> None:
    values = normal.detach().float().cpu().permute(1, 2, 0).numpy()
    valid = mask.detach().float().cpu().squeeze().numpy()[..., None]
    encoded = np.clip((values + 1.0) * 0.5 * valid, 0, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), (encoded[..., ::-1] * 65535).astype(np.uint16))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--training-result", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()

    training_result = json.loads(args.training_result.read_text(encoding="utf-8"))
    checkpoint_hash = sha256(args.checkpoint)
    if training_result["selected_checkpoint"]["sha256"] != checkpoint_hash:
        raise RuntimeError("Checkpoint hash differs from frozen training result")
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    if checkpoint["mode"] != training_result["mode"] or int(checkpoint["seed"]) != int(
        training_result["seed"]
    ):
        raise RuntimeError("Checkpoint mode/seed mismatch")
    config = checkpoint["config"]
    encoder = MitB0PolarRestoration(
        config["backbone"], pretrained=True, residual_scale=0.1
    ).cuda().eval()
    encoder.adapter.load_state_dict(checkpoint["adapter"], strict=True)
    with torch.no_grad():
        encoder.fusion_scale.copy_(checkpoint["fusion_scale"].cuda())
    channels = tuple(layer.in_channels for layer in encoder.head.projections)
    head = MultiScaleNormalHead(
        channels, width=int(config["normal_head_width"])
    ).cuda().eval()
    head.load_state_dict(checkpoint["head"], strict=True)
    loader = DataLoader(
        RealEvaluationDataset(
            args.data_root,
            mode=checkpoint["mode"],
            input_size=int(config["validation"]["input_size"]),
        ),
        batch_size=1,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
        persistent_workers=args.workers > 0,
    )
    rows = []
    timings = []
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for batch in loader:
            intensity = batch["intensity"].cuda(non_blocking=True)
            polar = batch["polar"].cuda(non_blocking=True)
            target = batch["normal"].cuda(non_blocking=True)
            mask = batch["mask"].cuda(non_blocking=True)
            torch.cuda.synchronize()
            started = time.perf_counter()
            prediction = head(
                encoder.encode(intensity, polar), tuple(intensity.shape[-2:])
            ).float()
            prediction = F.interpolate(
                prediction,
                size=tuple(target.shape[-2:]),
                mode="bilinear",
                align_corners=False,
            )
            prediction = F.normalize(prediction, p=2, dim=1, eps=1e-6)
            torch.cuda.synchronize()
            timings.append((time.perf_counter() - started) * 1000.0)
            identifier = batch["sample_id"][0]
            row = {
                "sample_id": identifier,
                **sample_metrics(prediction[0], target[0], mask[0]),
            }
            rows.append(row)
            save_normal(
                args.output_dir / "normal" / f"{identifier}.png",
                prediction[0],
                mask[0],
            )

    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    summary = {
        "samples": len(rows),
        **{
            metric: float(np.mean([row[metric] for row in rows]))
            for metric in metrics
        },
    }
    timing_values = np.asarray(timings[1:] or timings)
    result = {
        "experiment": "sfpuel-mit-b0-normal-attribution-real-test-v1",
        "protocol": config["protocol"],
        "mode": checkpoint["mode"],
        "seed": int(checkpoint["seed"]),
        "checkpoint_step": int(checkpoint["step"]),
        "checkpoint": str(args.checkpoint),
        "checkpoint_sha256": checkpoint_hash,
        "training_result": str(args.training_result),
        "training_result_sha256": sha256(args.training_result),
        "data_root": str(args.data_root),
        "preprocessing": (
            "Resize four analyzer RGB images to frozen 512x512 model input; predict normals; bilinear restore "
            "to native GT size; renormalize; evaluate only released mask pixels"
        ),
        "summary": summary,
        "rows": rows,
        "timing": {
            "mean_ms": float(timing_values.mean()),
            "p50_ms": float(np.percentile(timing_values, 50)),
            "p95_ms": float(np.percentile(timing_values, 95)),
            "samples": int(timing_values.size),
            "scope": "GPU encoder+adapter+normal head+native interpolation; excludes PNG decode, representation construction, metrics, and saving",
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "claim_boundary": (
            "All modes, budgets, checkpoints, preprocessing, and thresholds were frozen on synthetic "
            "fit/development before this compact-model real evaluation. Surface normals are not metric depth or "
            "full 3D reconstruction."
        ),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    full_path = args.output_dir / "result.json"
    full_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
