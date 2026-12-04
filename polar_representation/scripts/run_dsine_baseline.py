#!/usr/bin/env python3
"""Run the official DSINE checkpoint on a prepared RGB geometry manifest."""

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
import torch.nn.functional as F
from torchvision import transforms

from polrep.geometry import normal_angular_metrics


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--config", default="projects/dsine/experiments/exp001_cvpr2024/dsine.txt")
    parser.add_argument("--normal-sign", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--max-samples", type=int)
    parser.add_argument("--torch-home", type=Path, default=Path("/mnt/ssd/polycamera_offline/cache/torch"))
    args = parser.parse_args()
    os.environ["TORCH_HOME"] = str(args.torch_home)
    repo = args.repo.resolve()
    project = repo / "projects/dsine"
    config_path = repo / args.config
    if not config_path.exists():
        raise FileNotFoundError(config_path)
    previous_cwd = Path.cwd()
    os.chdir(project)
    sys.path.insert(0, str(repo))
    original_argv = sys.argv
    try:
        sys.argv = [str(Path(__file__)), str(config_path)]
        import projects

        projects.DATASET_DIR = str(args.output_root / ".runtime/datasets")
        projects.EXPERIMENT_DIR = str(args.output_root / ".runtime/experiments")
        import utils.utils as dsine_utils
        import projects.dsine.config as dsine_config
        from utils.projection import intrins_from_txt

        config = dsine_config.get_args(test=True)
        if config.NNET_architecture != "v02":
            raise RuntimeError("Frozen protocol expects DSINE v02")
        from models.dsine.v02 import DSINE_v02

        checkpoint_path = (project / config.ckpt_path).resolve()
        model = dsine_utils.load_checkpoint(str(checkpoint_path), DSINE_v02(config).cuda()).eval()
        padding_fn = dsine_utils.get_padding
    finally:
        sys.argv = original_argv
        os.chdir(previous_cwd)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    rows = manifest["rows"][: args.max_samples]
    normalize = transforms.Normalize(
        mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]
    )
    results = []
    for row in rows:
        image = np.asarray(Image.open(row["rgb"]).convert("RGB"), dtype=np.float32) / 255.0
        tensor = torch.from_numpy(image).permute(2, 0, 1).unsqueeze(0).cuda()
        _, _, height, width = tensor.shape
        lrtb = padding_fn(height, width)
        tensor = normalize(F.pad(tensor, lrtb, mode="constant", value=0.0))
        camera = json.loads(Path(row["camera"]).read_text(encoding="utf-8"))
        camera_txt = args.output_root / ".intrinsics.txt"
        camera_txt.parent.mkdir(parents=True, exist_ok=True)
        camera_txt.write_text(
            f"{camera['fx']},{camera['fy']},{camera['cx']},{camera['cy']}\n",
            encoding="utf-8",
        )
        intrinsic = intrins_from_txt(str(camera_txt), device=torch.device("cuda")).unsqueeze(0)
        intrinsic[:, 0, 2] += lrtb[0]
        intrinsic[:, 1, 2] += lrtb[2]
        torch.cuda.synchronize()
        started = time.perf_counter()
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            normal = model(tensor, intrins=intrinsic, mode="test")[-1]
        torch.cuda.synchronize()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        normal = normal[:, :, lrtb[2] : lrtb[2] + height, lrtb[0] : lrtb[0] + width]
        normal_array = normal[0].float().permute(1, 2, 0).cpu().numpy().astype(np.float32)
        gt = cv2.imread(row["normal"], cv2.IMREAD_COLOR)[:, :, ::-1].astype(np.float32) / 255.0 * 2.0 - 1.0
        mask = cv2.imread(row["mask"], cv2.IMREAD_GRAYSCALE) > 0
        metrics = normal_angular_metrics(args.normal_sign * normal_array, gt, mask)
        metrics["normal_sign"] = args.normal_sign
        destination = args.output_root / row["sample_id"]
        destination.mkdir(parents=True, exist_ok=True)
        np.save(destination / "normal.npy", normal_array)
        metadata = {
            "sample_id": row["sample_id"],
            "elapsed_ms": elapsed_ms,
            "camera": camera,
            "normal_metrics_capability_only": metrics,
        }
        (destination / "metadata.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        results.append(metadata)
        print(row["sample_id"], f"{elapsed_ms:.1f} ms", f"MAE={metrics['mean']:.3f}")
    camera_txt.unlink(missing_ok=True)
    summary = {
        "experiment": "dsine-same-sensor-s0-capability-v1",
        "repository": str(repo),
        "repository_revision": os.popen(f"git -C '{repo}' rev-parse HEAD").read().strip(),
        "checkpoint": str(checkpoint_path),
        "checkpoint_sha256": sha256(checkpoint_path),
        "manifest": str(args.manifest),
        "manifest_sha256": sha256(args.manifest),
        "samples": len(results),
        "mean_elapsed_ms": float(np.mean([row["elapsed_ms"] for row in results])),
        "mean_normal_mae": float(np.mean([row["normal_metrics_capability_only"]["mean"] for row in results])),
        "rows": results,
        "claim_boundary": (
            "Capability-only on previously viewed public SfPUEL real1/sync with assumed-FOV intrinsics. "
            "The normal sign is frozen globally. New self-captured evaluation will use measured intrinsics."
        ),
    }
    args.output_root.mkdir(parents=True, exist_ok=True)
    summary_path = args.output_root / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {summary_path}")


if __name__ == "__main__":
    main()
