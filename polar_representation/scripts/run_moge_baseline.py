#!/usr/bin/env python3
"""Run frozen MoGe-family checkpoints on the capability-only RGB manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import cv2
import numpy as np
from PIL import Image
import torch

from polrep.geometry import normal_angular_metrics


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pixel_intrinsics(normalized: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    height, width = shape
    output = np.asarray(normalized, dtype=np.float64).copy()
    output[0, 0] *= width
    output[1, 1] *= height
    output[0, 2] *= width
    output[1, 2] *= height
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--version", choices=("v1", "v2"), required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--resolution-level", type=int, default=9)
    parser.add_argument("--max-samples", type=int)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo.resolve()))
    if args.version == "v1":
        from moge.model.v1 import MoGeModel
    else:
        from moge.model.v2 import MoGeModel

    model = MoGeModel.from_pretrained(args.checkpoint).cuda().eval()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    rows = manifest["rows"][: args.max_samples]
    results = []
    for row in rows:
        image = np.asarray(Image.open(row["rgb"]).convert("RGB"), dtype=np.float32) / 255.0
        tensor = torch.from_numpy(image).permute(2, 0, 1).cuda()
        camera = json.loads(Path(row["camera"]).read_text(encoding="utf-8"))
        fov_x = float(np.rad2deg(2.0 * np.arctan(image.shape[1] / (2.0 * camera["fx"]))))
        torch.cuda.synchronize()
        started = time.perf_counter()
        output = model.infer(
            tensor,
            resolution_level=args.resolution_level,
            fov_x=fov_x,
            use_fp16=True,
            apply_mask=False,
        )
        torch.cuda.synchronize()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        points = output["points"].float().cpu().numpy().astype(np.float32)
        depth = output["depth"].float().cpu().numpy().astype(np.float32)
        predicted_mask = output.get("mask")
        if predicted_mask is None:
            mask_probability = np.ones(depth.shape, dtype=np.float32)
        else:
            mask_probability = predicted_mask.float().cpu().numpy().astype(np.float32)
        normalized_k = output["intrinsics"].float().cpu().numpy()
        k_pixel = pixel_intrinsics(normalized_k, depth.shape)
        if "normal" in output:
            normal_internal = output["normal"].float().cpu().numpy().astype(np.float32)
        else:
            try:
                import utils3d_moge as utils3d
            except ImportError:
                import utils3d
            point_mask = np.isfinite(points).all(axis=-1)
            normal_internal, normal_mask = utils3d.np.point_map_to_normal_map(
                points, mask=point_mask
            )
            normal_internal = normal_internal.astype(np.float32)
            mask_probability *= normal_mask.astype(np.float32)
        # MoGe internal normals use x-right/y-down/z-forward. SfPUEL PNG normals
        # use x-right/y-up/z-toward-viewer.
        normal_sfpuel = normal_internal * np.array([1.0, -1.0, -1.0], dtype=np.float32)
        gt = cv2.imread(row["normal"], cv2.IMREAD_COLOR)[:, :, ::-1].astype(np.float32) / 255.0 * 2.0 - 1.0
        scoring_mask = cv2.imread(row["mask"], cv2.IMREAD_GRAYSCALE) > 0
        metrics = normal_angular_metrics(normal_sfpuel, gt, scoring_mask)
        destination = args.output_root / row["sample_id"]
        destination.mkdir(parents=True, exist_ok=True)
        np.save(destination / "points.npy", points)
        np.save(destination / "depth.npy", depth)
        np.save(destination / "normal.npy", normal_internal)
        np.save(destination / "confidence.npy", mask_probability)
        metadata = {
            "sample_id": row["sample_id"],
            "elapsed_ms": elapsed_ms,
            "assumed_fov_x_deg": fov_x,
            "predicted_intrinsics_normalized": normalized_k.tolist(),
            "normal_coordinate_conversion": [1.0, -1.0, -1.0],
            "normal_metrics_capability_only": metrics,
        }
        (destination / "metadata.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        results.append(metadata)
        print(row["sample_id"], f"{elapsed_ms:.1f} ms", f"MAE={metrics['mean']:.3f}")
    subsets = sorted({row["sample_id"].split("/", 1)[0] for row in results})
    summary = {
        "experiment": f"{args.model_name}-same-sensor-s0-capability-v1",
        "model_name": args.model_name,
        "model_version": args.version,
        "repository": str(args.repo),
        "repository_revision": os.popen(f"git -C '{args.repo}' rev-parse HEAD").read().strip(),
        "checkpoint": str(args.checkpoint),
        "checkpoint_sha256": sha256(args.checkpoint),
        "manifest": str(args.manifest),
        "manifest_sha256": sha256(args.manifest),
        "resolution_level": args.resolution_level,
        "samples": len(results),
        "mean_elapsed_ms": float(np.mean([row["elapsed_ms"] for row in results])),
        "mean_normal_mae": float(np.mean([row["normal_metrics_capability_only"]["mean"] for row in results])),
        "subset_mean_normal_mae": {
            subset: float(np.mean([row["normal_metrics_capability_only"]["mean"] for row in results if row["sample_id"].startswith(subset + "/")]))
            for subset in subsets
        },
        "rows": results,
        "claim_boundary": (
            "Capability-only on previously viewed SfPUEL real1/sync. The manifest uses an assumed 60-degree FOV; "
            "neither metric scale nor this public result may select the final project VFM."
        ),
    }
    args.output_root.mkdir(parents=True, exist_ok=True)
    (args.output_root / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
