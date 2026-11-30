#!/usr/bin/env python3
"""Evaluate the released RobustSIRR RGB-only checkpoint on PolaRGB.

RobustSIRR is a task-specific single-image reflection-removal baseline.  The
wrapper loads its released generator directly, avoids downloading an unrelated
ImageNet initialization that is overwritten by the checkpoint, and records
scene-aware metrics on the frozen PolaRGB test scenes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import sys
from typing import Any

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity
import torch
import torch.nn.functional as F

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


def load_rgb(path: Path) -> torch.Tensor:
    array = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(array).permute(2, 0, 1)


def resize_short_and_align(tensor: torch.Tensor, short: int) -> torch.Tensor:
    _, height, width = tensor.shape
    if height <= width:
        new_h, new_w = short, round(width * short / height)
    else:
        new_w, new_h = short, round(height * short / width)
    tensor = F.interpolate(tensor[None], size=(new_h, new_w), mode="bilinear", align_corners=False)[0]
    aligned_h, aligned_w = new_h // 16 * 16, new_w // 16 * 16
    return F.interpolate(tensor[None], size=(aligned_h, aligned_w), mode="bilinear", align_corners=False)[0]


def center_crop_to_multiple(tensor: torch.Tensor, multiple: int) -> torch.Tensor:
    """Center-crop without rescaling so native-resolution inference has valid feature sizes."""
    _, height, width = tensor.shape
    aligned_h, aligned_w = height // multiple * multiple, width // multiple * multiple
    if aligned_h <= 0 or aligned_w <= 0:
        raise ValueError(f"Image {height}x{width} is smaller than alignment multiple {multiple}")
    top = (height - aligned_h) // 2
    left = (width - aligned_w) // 2
    return tensor[:, top : top + aligned_h, left : left + aligned_w]


def metrics(first: torch.Tensor, second: torch.Tensor) -> dict[str, float]:
    a = first.detach().float().clamp(0, 1).cpu().permute(1, 2, 0).numpy()
    b = second.detach().float().clamp(0, 1).cpu().permute(1, 2, 0).numpy()
    mse = float(np.mean((a - b) ** 2))
    psnr = 99.0 if mse == 0 else float(-10.0 * np.log10(mse))
    ssim = float(structural_similarity(a, b, data_range=1.0, channel_axis=-1))
    return {"psnr": psnr, "ssim": ssim}


def summarize(rows: list[dict[str, Any]], metric: str, iterations: int) -> dict[str, Any]:
    return summarize_with_interval(
        [str(row["scene"]) for row in rows],
        np.asarray([float(row[metric]) for row in rows]),
        iterations=iterations,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resize-short", type=int, help="Use the upstream test resize (360).")
    parser.add_argument(
        "--native-crop-multiple",
        type=int,
        help="Keep native scale and center-crop input/GT to this feature-alignment multiple.",
    )
    parser.add_argument("--max-images", type=int)
    parser.add_argument("--bootstrap-iterations", type=int, default=5000)
    parser.add_argument("--save-representatives", type=Path)
    args = parser.parse_args()
    if args.resize_short and args.native_crop_multiple:
        parser.error("--resize-short and --native-crop-multiple are mutually exclusive")

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    from models import arch

    compatibility_patch = (repo / "models" / "base.py").read_text(encoding="utf-8")
    if "models.resnet18(weights=None" not in compatibility_patch:
        raise RuntimeError("Expected offline ResNet initialization compatibility patch is absent")
    options = SimpleNamespace(wo_aid=False, wo_aff=False, wo_scm=False)
    network = arch.robustsirr(3, 3, 48, options).cuda().eval()
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    network.load_state_dict(checkpoint["icnn"], strict=True)

    rows: list[dict[str, Any]] = []
    paths = sorted(args.data_root.glob("input/*/*_rgb.png"))
    if args.max_images:
        paths = paths[: args.max_images]
    saved_scenes: set[str] = set()
    with torch.inference_mode():
        for index, input_path in enumerate(paths, start=1):
            scene = input_path.parent.name
            capture_id = input_path.stem.removesuffix("_rgb")
            gt_path = args.data_root / "gt" / scene / "0000_rgb.png"
            source = load_rgb(input_path)
            target = load_rgb(gt_path)
            if args.resize_short:
                source = resize_short_and_align(source, args.resize_short)
                target = resize_short_and_align(target, args.resize_short)
            elif args.native_crop_multiple:
                source = center_crop_to_multiple(source, args.native_crop_multiple)
                target = center_crop_to_multiple(target, args.native_crop_multiple)
            batch = source[None].cuda()
            attention = network.disc(batch)
            prediction = network(batch, attention)[0].clamp(0, 1)
            row: dict[str, Any] = {
                "scene": scene,
                "capture_id": capture_id,
                "input_path": str(input_path),
                "height": int(source.shape[1]),
                "width": int(source.shape[2]),
            }
            row.update({f"robustsirr_{key}": value for key, value in metrics(prediction, target.cuda()).items()})
            row.update({f"rgb_{key}": value for key, value in metrics(source.cuda(), target.cuda()).items()})
            rows.append(row)
            if args.save_representatives and scene not in saved_scenes:
                folder = args.save_representatives / scene
                folder.mkdir(parents=True, exist_ok=True)
                for name, tensor in (("robustsirr", prediction), ("rgb", source), ("gt", target)):
                    array = tensor.detach().cpu().permute(1, 2, 0).numpy()
                    Image.fromarray(np.clip(np.rint(array * 255), 0, 255).astype(np.uint8)).save(
                        folder / f"{capture_id}_{name}.png"
                    )
                saved_scenes.add(scene)
            if index % 25 == 0:
                print(f"{index}/{len(paths)}", flush=True)

    summary = {
        metric: summarize(rows, metric, args.bootstrap_iterations)
        for metric in ("robustsirr_psnr", "robustsirr_ssim", "rgb_psnr", "rgb_ssim")
    }
    gains = np.asarray([row["robustsirr_psnr"] - row["rgb_psnr"] for row in rows])
    summary["robustsirr_minus_rgb_psnr"] = summarize_with_interval(
        [str(row["scene"]) for row in rows], gains, iterations=args.bootstrap_iterations
    )
    result = {
        "experiment": "robustsirr-official-checkpoint-polargb-v1",
        "upstream": {
            "repository": "https://github.com/ZhenboSong/RobustSIRR",
            "revision": git_revision(repo),
            "checkpoint": str(args.checkpoint),
            "checkpoint_sha256": sha256(args.checkpoint),
            "download_archive_sha256": sha256(args.checkpoint.parent.parent / "RobustSIRR_pretrained_download"),
            "local_compatibility_patch": "ResNet18 weights=None; complete discriminator weights are loaded from checkpoint.",
        },
        "protocol": {
            "data_root": str(args.data_root),
            "input": "stored PolaRGB RGB only",
            "resize_short": args.resize_short,
            "native_crop_multiple": args.native_crop_multiple,
            "official_resize_note": "Upstream CEILTestDataset resizes the short side to 360 then aligns dimensions to multiples of 16.",
            "native_diagnostic_note": (
                "When native_crop_multiple is set, images retain native pixel scale and are center-cropped only "
                "to satisfy network feature alignment; this is not the upstream test preprocessing."
            ),
            "images": len(rows),
            "scenes": len({row["scene"] for row in rows}),
            "bootstrap_iterations": args.bootstrap_iterations,
        },
        "checkpoint_epoch": int(checkpoint["epoch"]),
        "checkpoint_iterations": int(checkpoint["iterations"]),
        "parameters": sum(parameter.numel() for parameter in network.parameters()),
        "summary": summary,
        "rows": rows,
        "claim_boundary": (
            "RobustSIRR was trained on different RGB reflection datasets. This is a cross-dataset capability baseline, "
            "not a same-data/same-budget comparison with PolarFree or the proposed pilot."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
