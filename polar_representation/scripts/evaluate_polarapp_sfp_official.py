#!/usr/bin/env python3
"""Evaluate released PolarAPP-SfP checkpoints and matched input substitutions."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import torch
import torch.nn.functional as F
from torchvision import transforms


MODES = ("full", "rgb_repeat", "shuffle")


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


def sample_metrics(
    prediction: torch.Tensor,
    target: torch.Tensor,
    mask: torch.Tensor,
) -> dict[str, float]:
    pred = prediction.permute(1, 2, 0).detach().float().cpu().numpy()
    truth = target.permute(1, 2, 0).detach().float().cpu().numpy()
    valid = mask.squeeze().detach().cpu().numpy().astype(bool)
    error = np.rad2deg(np.arccos((pred * truth).sum(axis=-1).clip(-1, 1)))
    angles = error[valid]
    return {
        "mean": float(np.mean(angles)),
        "median": float(np.median(angles)),
        "rmse": float(np.sqrt(np.mean(angles**2))),
        "acc_11_25": float(np.mean(angles < 11.25)),
        "acc_22_50": float(np.mean(angles < 22.5)),
        "acc_30_00": float(np.mean(angles < 30.0)),
        "valid_pixels": int(angles.size),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, float | int]:
    metrics = ("mean", "median", "rmse", "acc_11_25", "acc_22_50", "acc_30_00")
    return {
        "samples": len(rows),
        **{metric: float(np.mean([row[metric] for row in rows])) for metric in metrics},
    }


def normal_image(normal: torch.Tensor, mask: torch.Tensor) -> Image.Image:
    values = normal.detach().float().cpu().permute(1, 2, 0).numpy()
    valid = mask.detach().float().cpu().squeeze().numpy()[..., None]
    encoded = np.clip((values + 1.0) * 0.5 * valid, 0, 1)
    return Image.fromarray(np.rint(encoded * 255).astype(np.uint8))


def intensity_image(pol: torch.Tensor) -> Image.Image:
    blocks = pol.reshape(4, 3, *pol.shape[-2:])
    mean = blocks.mean(dim=0).detach().float().cpu().permute(1, 2, 0).numpy()
    return Image.fromarray(np.clip(np.rint(mean * 255), 0, 255).astype(np.uint8))


def integrate_normals(normal: torch.Tensor, mask: torch.Tensor) -> Image.Image:
    values = F.normalize(normal[None].float(), p=2, dim=1)[0].cpu().numpy()
    valid = mask.float().squeeze().cpu().numpy() > 0.5
    nz = values[2]
    safe = np.where(np.abs(nz) > 1e-3, nz, np.sign(nz) * 1e-3 + (nz == 0) * 1e-3)
    p = np.where(valid, -values[0] / safe, 0.0)
    q = np.where(valid, -values[1] / safe, 0.0)
    height, width = p.shape
    wx = 2.0 * np.pi * np.fft.fftfreq(width)
    wy = 2.0 * np.pi * np.fft.fftfreq(height)
    grid_x, grid_y = np.meshgrid(wx, wy)
    denominator = grid_x**2 + grid_y**2
    denominator[0, 0] = 1.0
    z_frequency = (
        -1j * grid_x * np.fft.fft2(p) - 1j * grid_y * np.fft.fft2(q)
    ) / denominator
    z_frequency[0, 0] = 0
    depth = np.real(np.fft.ifft2(z_frequency))
    if valid.any():
        low, high = np.percentile(depth[valid], (2, 98))
        normalized = np.clip((depth - low) / max(high - low, 1e-8), 0, 1)
    else:
        normalized = np.zeros_like(depth)
    normalized *= valid
    rgb = np.stack(
        [
            np.clip(1.5 * normalized, 0, 1),
            np.clip(1.5 - np.abs(normalized - 0.5) * 2.0, 0, 1),
            np.clip(1.5 * (1.0 - normalized), 0, 1),
        ],
        axis=2,
    )
    rgb[~valid] = 0
    return Image.fromarray(np.rint(rgb * 255).astype(np.uint8))


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
        if bold
        else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default()


def fit(image: Image.Image, width: int, height: int) -> Image.Image:
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (round(image.width * scale), round(image.height * scale)),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def contact_sheet(
    names: list[str],
    images: dict[tuple[str, str], Image.Image],
    rows: dict[tuple[str, str], dict[str, Any]],
    output: Path,
) -> None:
    columns = (
        ("input", "Mean polarization input"),
        ("full", "Full-polar normal"),
        ("rgb_repeat", "RGB-repeat normal"),
        ("shuffle", "Wrong-polar normal"),
        ("gt", "GT normal"),
        ("depth", "Integrated 2.5D"),
    )
    panel_w, panel_h, label_w, header_h = 205, 165, 180, 74
    canvas = Image.new(
        "RGB",
        (label_w + panel_w * len(columns), header_h + panel_h * len(names)),
        "white",
    )
    draw = ImageDraw.Draw(canvas)
    draw.text((15, 9), "PolarAPP-SfP geometry probe", fill=(40, 31, 43), font=font(22, True))
    for column, (_, label) in enumerate(columns):
        x = label_w + column * panel_w
        draw.rectangle((x, 44, x + panel_w, header_h), fill=(242, 234, 243))
        draw.text((x + 7, 49), label, fill=(102, 8, 116), font=font(13, True))
    for row_index, name in enumerate(names):
        y = header_h + row_index * panel_h
        draw.rectangle((0, y, label_w, y + panel_h), fill=(249, 247, 249))
        draw.text((10, y + 10), name[:22], fill=(37, 34, 41), font=font(13, True))
        full = rows[("full", name)]
        repeat = rows[("rgb_repeat", name)]
        draw.text((10, y + 43), f"full {full['mean']:.2f}°", fill=(102, 8, 116), font=font(12, True))
        draw.text((10, y + 67), f"repeat {repeat['mean']:.2f}°", fill=(82, 77, 86), font=font(12))
        draw.text((10, y + 91), f"Δ {full['mean'] - repeat['mean']:+.2f}°", fill=(183, 53, 61), font=font(12, True))
        for column, (key, _) in enumerate(columns):
            canvas.paste(fit(images[(key, name)], panel_w, panel_h), (label_w + column * panel_w, y))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint-root", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--contact-sheet", type=Path, required=True)
    args = parser.parse_args()

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo / "SfP"))
    from Dataloader.dataloader import PolarizationDataset
    from polarapp.checkpoints import load_inference_checkpoints
    from polarapp.models import build_models
    from polarapp.operations import get_coordinate, inter_data_process
    from utils.init_interp import init_interp

    dataset = PolarizationDataset(args.data_root, transform=transforms.ToTensor())
    device = torch.device("cuda:0")
    dem_model, task_model, _ = build_models(device, include_alignment=False)
    dem_path, task_path = load_inference_checkpoints(
        dem_model, task_model, args.checkpoint_root, device
    )
    dem_model.eval()
    task_model.eval()
    imaging_operator = init_interp(phase="train").to(device)
    rows_by_mode: dict[str, list[dict[str, Any]]] = {mode: [] for mode in MODES}
    timings = {mode: [] for mode in MODES}
    images: dict[tuple[str, str], Image.Image] = {}
    torch.cuda.reset_peak_memory_stats()

    for index in range(len(dataset)):
        pol, normal, mask, name = dataset[index]
        donor = dataset[(index + 1) % len(dataset)][0]
        normal_gt = F.normalize(normal[None].to(device), p=2, dim=1)[0]
        mask_device = mask.to(device)
        images[("input", name)] = intensity_image(pol)
        images[("gt", name)] = normal_image(normal_gt, mask_device)
        for mode in MODES:
            if mode == "full":
                model_input = pol[None].to(device)
            elif mode == "rgb_repeat":
                mean = pol.reshape(4, 3, *pol.shape[-2:]).mean(dim=0)
                model_input = mean.repeat(4, 1, 1)[None].to(device)
            else:
                model_input = F.interpolate(
                    donor[None],
                    size=pol.shape[-2:],
                    mode="bilinear",
                    align_corners=False,
                ).to(device)
            torch.cuda.synchronize()
            started = time.perf_counter()
            with torch.inference_mode():
                demosaicker_input = imaging_operator(model_input)
                height, width = demosaicker_input.shape[-2:]
                coordinate = get_coordinate(2 * height, 2 * width).to(device)[None]
                pol_pred, _ = dem_model(demosaicker_input, ELT_state=False)
                normal_pred, _ = task_model(inter_data_process(pol_pred, coordinate))
            torch.cuda.synchronize()
            timings[mode].append((time.perf_counter() - started) * 1000.0)
            row = {
                "name": name,
                "mode": mode,
                **sample_metrics(normal_pred[0], normal_gt, mask_device),
            }
            rows_by_mode[mode].append(row)
            output_path = args.output_dir / mode / name
            output_path.mkdir(parents=True, exist_ok=True)
            image = normal_image(normal_pred[0], mask_device)
            image.save(output_path / "normal.png")
            images[(mode, name)] = image
            if mode == "full":
                depth = integrate_normals(normal_pred[0], mask_device)
                depth.save(output_path / "integrated_2p5d.png")
                images[("depth", name)] = depth

    summaries = {mode: summarize(rows) for mode, rows in rows_by_mode.items()}
    timing_summary = {}
    for mode, values in timings.items():
        array = np.asarray(values[1:] or values)
        timing_summary[mode] = {
            "mean_ms": float(array.mean()),
            "p50_ms": float(np.percentile(array, 50)),
            "p95_ms": float(np.percentile(array, 95)),
        }
    row_lookup = {
        (row["mode"], row["name"]): row
        for mode_rows in rows_by_mode.values()
        for row in mode_rows
    }
    contact_sheet(list(dataset.image_bases), images, row_lookup, args.contact_sheet)
    result = {
        "experiment": "polarapp-sfp-official-checkpoint-evaluation-v1",
        "upstream": {
            "repository": "https://github.com/roydon-luo/PolarAPP",
            "revision": git_revision(repo),
            "demnet_sha256": sha256(Path(dem_path)),
            "tasknet_sha256": sha256(Path(task_path)),
        },
        "protocol": {
            "data_root": str(args.data_root),
            "samples": list(dataset.image_bases),
            "aggregation": "unweighted mean of per-sample masked angular metrics, matching public evaluation",
            "modes": {
                "full": "released four analyzer RGB images",
                "rgb_repeat": "per-sample four-angle RGB mean repeated into all analyzer slots",
                "shuffle": "four analyzer images from the next sample",
            },
        },
        "summaries": summaries,
        "rows": rows_by_mode,
        "timing": timing_summary,
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "demnet_parameters": sum(parameter.numel() for parameter in dem_model.parameters()),
            "tasknet_parameters": sum(parameter.numel() for parameter in task_model.parameters()),
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "contact_sheet": str(args.contact_sheet),
        "claim_boundary": (
            "Surface normals are the quantitative geometry probe. The integrated maps are orthographic "
            "Frankot-Chellappa-style 2.5D visualizations without metric depth scale and are not full 3D "
            "reconstructions. rgb_repeat and shuffle are inference sensitivity tests on a polarization-trained "
            "checkpoint, not matched retraining ablations."
        ),
    }
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({"summaries": summaries, "timing": timing_summary}, indent=2))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
