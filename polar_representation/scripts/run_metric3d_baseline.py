#!/usr/bin/env python3
"""Run the frozen Metric3D-v2 baseline on a prepared RGB geometry manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import time

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from polrep.geometry import normal_angular_metrics


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def preprocess(image: np.ndarray, camera: dict[str, float]) -> tuple[torch.Tensor, list[int], list[float]]:
    input_size = (616, 1064)
    height, width = image.shape[:2]
    scale = min(input_size[0] / height, input_size[1] / width)
    resized = cv2.resize(image, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_LINEAR)
    intrinsic = [
        camera["fx"] * scale,
        camera["fy"] * scale,
        camera["cx"] * scale,
        camera["cy"] * scale,
    ]
    pad_height = input_size[0] - resized.shape[0]
    pad_width = input_size[1] - resized.shape[1]
    padding = [pad_height // 2, pad_height - pad_height // 2, pad_width // 2, pad_width - pad_width // 2]
    resized = cv2.copyMakeBorder(
        resized,
        padding[0],
        padding[1],
        padding[2],
        padding[3],
        cv2.BORDER_CONSTANT,
        value=(123.675, 116.28, 103.53),
    )
    mean = torch.tensor([123.675, 116.28, 103.53])[:, None, None]
    std = torch.tensor([58.395, 57.12, 57.375])[:, None, None]
    tensor = torch.from_numpy(resized.transpose(2, 0, 1)).float()
    return ((tensor - mean) / std)[None], padding, intrinsic


def crop_resize(tensor: torch.Tensor, padding: list[int], shape: tuple[int, int]) -> torch.Tensor:
    bottom = tensor.shape[-2] - padding[1] if padding[1] else tensor.shape[-2]
    right = tensor.shape[-1] - padding[3] if padding[3] else tensor.shape[-1]
    tensor = tensor[..., padding[0] : bottom, padding[2] : right]
    return F.interpolate(tensor, size=shape, mode="bilinear", align_corners=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--model", default="metric3d_vit_small")
    parser.add_argument("--max-samples", type=int)
    parser.add_argument("--normal-sign", type=int, choices=(-1, 1), default=-1)
    parser.add_argument("--torch-home", type=Path, default=Path("/mnt/ssd/polycamera_offline/cache/torch"))
    args = parser.parse_args()
    os.environ["TORCH_HOME"] = str(args.torch_home)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    rows = manifest["rows"][: args.max_samples]
    model = torch.hub.load(str(args.repo), args.model, source="local", pretrain=True)
    model = model.cuda().eval()
    results = []
    for row in rows:
        image = cv2.imread(row["rgb"], cv2.IMREAD_COLOR)
        if image is None:
            raise FileNotFoundError(row["rgb"])
        image = image[:, :, ::-1].copy()
        camera = json.loads(Path(row["camera"]).read_text(encoding="utf-8"))
        tensor, padding, intrinsic = preprocess(image, camera)
        tensor = tensor.cuda()
        torch.cuda.synchronize()
        started = time.perf_counter()
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            depth, confidence, output = model.inference({"input": tensor})
        torch.cuda.synchronize()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        shape = image.shape[:2]
        depth = crop_resize(depth, padding, shape)[0, 0]
        depth = depth * (intrinsic[0] / 1000.0)
        confidence = crop_resize(confidence, padding, shape)[0, 0]
        normal = output.get("prediction_normal")
        normal_array = None
        metrics = None
        if normal is not None:
            normal = crop_resize(normal[:, :3], padding, shape)[0]
            normal = F.normalize(normal.float(), p=2, dim=0)
            normal_array = normal.permute(1, 2, 0).cpu().numpy().astype(np.float32)
            gt = cv2.imread(row["normal"], cv2.IMREAD_COLOR)[:, :, ::-1].astype(np.float32) / 255.0 * 2.0 - 1.0
            mask = cv2.imread(row["mask"], cv2.IMREAD_GRAYSCALE) > 0
            # Metric3D and SfPUEL use opposite facing conventions. The sign is
            # frozen globally by protocol rather than selected per sample.
            metrics = normal_angular_metrics(args.normal_sign * normal_array, gt, mask)
            metrics["normal_sign"] = args.normal_sign
        destination = args.output_root / row["sample_id"]
        destination.mkdir(parents=True, exist_ok=True)
        np.save(destination / "depth.npy", depth.float().cpu().numpy().astype(np.float32))
        np.save(destination / "confidence.npy", confidence.float().cpu().numpy().astype(np.float32))
        if normal_array is not None:
            np.save(destination / "normal.npy", normal_array)
        metadata = {
            "sample_id": row["sample_id"],
            "elapsed_ms": elapsed_ms,
            "camera": camera,
            "canonical_to_real_scale": intrinsic[0] / 1000.0,
            "normal_metrics_capability_only": metrics,
        }
        (destination / "metadata.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        results.append(metadata)
        print(row["sample_id"], f"{elapsed_ms:.1f} ms", metrics and f"MAE={metrics['mean']:.3f}")
    summary = {
        "experiment": "metric3d-v2-same-sensor-s0-capability-v1",
        "model": args.model,
        "repository": str(args.repo),
        "repository_revision": os.popen(f"git -C '{args.repo}' rev-parse HEAD").read().strip(),
        "manifest": str(args.manifest),
        "manifest_sha256": sha256(args.manifest),
        "samples": len(results),
        "mean_elapsed_ms": float(np.mean([row["elapsed_ms"] for row in results])),
        "mean_normal_mae": float(np.mean([row["normal_metrics_capability_only"]["mean"] for row in results if row["normal_metrics_capability_only"]])),
        "rows": results,
        "claim_boundary": (
            "Capability-only on previously viewed public SfPUEL real1/sync. Intrinsics are assumed from FOV, "
            "so metric depth is not treated as calibrated. The Metric3D-to-SfPUEL normal sign is frozen globally "
            "as a coordinate-convention conversion, not selected per sample."
        ),
    }
    args.output_root.mkdir(parents=True, exist_ok=True)
    summary_path = args.output_root / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {summary_path}")


if __name__ == "__main__":
    main()
