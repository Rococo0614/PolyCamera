#!/usr/bin/env python3
"""Evaluate the released Learning-to-Dehaze-with-Polarization checkpoint."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import lpips
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity
import torch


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


def load_sample(root: Path, name: str) -> dict[str, np.ndarray]:
    return {
        key: np.load(root / folder / f"{name}.npy").astype(np.float32)
        for key, folder in (
            ("I_alpha", "I_alpha"),
            ("I", "I_hat"),
            ("delta_I", "delta_I_hat"),
        )
    }


def to_tensor(array: np.ndarray) -> torch.Tensor:
    return torch.from_numpy(np.transpose(array, (2, 0, 1))).unsqueeze(0)


def image_metrics(
    prediction: torch.Tensor,
    target: torch.Tensor,
    perceptual: torch.nn.Module,
) -> dict[str, float]:
    pred = prediction.detach().float().clamp(0, 1)
    truth = target.detach().float().clamp(0, 1)
    pred_np = pred[0].cpu().permute(1, 2, 0).numpy()
    truth_np = truth[0].cpu().permute(1, 2, 0).numpy()
    mse = float(np.mean((pred_np - truth_np) ** 2))
    with torch.inference_mode():
        perceptual_value = float(
            perceptual(pred * 2.0 - 1.0, truth * 2.0 - 1.0).item()
        )
    return {
        "psnr": 50.0 if mse == 0 else float(-10.0 * np.log10(mse)),
        "ssim": float(
            structural_similarity(pred_np, truth_np, data_range=1.0, channel_axis=-1)
        ),
        "lpips": perceptual_value,
        "ciede2000": float(
            np.mean(deltaE_ciede2000(rgb2lab(pred_np), rgb2lab(truth_np)))
        ),
    }


def tensor_to_image(tensor: torch.Tensor) -> Image.Image:
    array = tensor.detach().float().clamp(0, 1)[0].cpu().permute(1, 2, 0).numpy()
    return Image.fromarray(np.clip(np.rint(array * 255), 0, 255).astype(np.uint8))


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
    has_gt: bool,
) -> None:
    columns = [("input", "Hazy input"), ("full", "Full polarization"), ("rgb_repeat", "RGB repeat"), ("shuffle", "Wrong polarization")]
    if has_gt:
        columns.append(("gt", "Clear GT"))
    panel_w, panel_h, label_w, header_h = 230, 150, 200, 74
    canvas = Image.new(
        "RGB",
        (label_w + panel_w * len(columns), header_h + panel_h * len(names)),
        "white",
    )
    draw = ImageDraw.Draw(canvas)
    draw.text((15, 9), "Official polarization dehazing checkpoint", fill=(40, 31, 43), font=font(22, True))
    for column, (_, label) in enumerate(columns):
        x = label_w + column * panel_w
        draw.rectangle((x, 44, x + panel_w, header_h), fill=(242, 234, 243))
        draw.text((x + 8, 49), label, fill=(102, 8, 116), font=font(14, True))
    for row_index, name in enumerate(names):
        y = header_h + row_index * panel_h
        draw.rectangle((0, y, label_w, y + panel_h), fill=(249, 247, 249))
        short_name = name.replace("CITYSCAPES_val_QUARTER_", "")
        if "__" in short_name:
            short_name = short_name.split("__", 1)[1]
        draw.text((10, y + 10), short_name[:25], fill=(37, 34, 41), font=font(12, True))
        if has_gt:
            full = rows[("full", name)]
            repeat = rows[("rgb_repeat", name)]
            draw.text((10, y + 42), f"full {full['psnr']:.2f} dB", fill=(102, 8, 116), font=font(12, True))
            draw.text((10, y + 66), f"repeat {repeat['psnr']:.2f}", fill=(82, 77, 86), font=font(12))
            draw.text((10, y + 90), f"Δ {full['psnr'] - repeat['psnr']:+.2f}", fill=(183, 53, 61), font=font(12, True))
        for column, (key, _) in enumerate(columns):
            canvas.paste(fit(images[(key, name)], panel_w, panel_h), (label_w + column * panel_w, y))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, optimize=True)


def summarize(rows: list[dict[str, Any]]) -> dict[str, float | int]:
    return {
        "samples": len(rows),
        **{
            metric: float(np.mean([row[metric] for row in rows]))
            for metric in ("psnr", "ssim", "lpips", "ciede2000")
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--gt-root", type=Path)
    parser.add_argument("--released-output-root", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--contact-sheet", type=Path, required=True)
    args = parser.parse_args()

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    config = checkpoint["config"]
    from model.model_full import DefaultModel

    model = DefaultModel(**config["model"]["args"]).cuda().eval()
    model.load_state_dict(checkpoint["model"], strict=True)
    names = sorted(path.stem for path in (args.input_root / "I_alpha").glob("*.npy"))
    if not names:
        raise RuntimeError(f"No inputs under {args.input_root}")
    samples = {name: load_sample(args.input_root, name) for name in names}
    perceptual = lpips.LPIPS(net="alex").cuda().eval()
    rows_by_mode: dict[str, list[dict[str, Any]]] = {mode: [] for mode in MODES}
    rendered: dict[tuple[str, str], Image.Image] = {}
    timings = {mode: [] for mode in MODES}
    released_differences = []
    torch.cuda.reset_peak_memory_stats()

    for index, name in enumerate(names):
        current = samples[name]
        donor = samples[names[(index + 1) % len(names)]]
        I = to_tensor(current["I"]).cuda()
        target = None
        if args.gt_root is not None:
            target = to_tensor(np.load(args.gt_root / f"{name}.npy").astype(np.float32)).cuda()
            rendered[("gt", name)] = tensor_to_image(target)
        rendered[("input", name)] = tensor_to_image(I)
        for mode in MODES:
            if mode == "full":
                I_alpha = to_tensor(current["I_alpha"]).cuda()
                delta_I = to_tensor(current["delta_I"]).cuda()
            elif mode == "rgb_repeat":
                I_alpha = (I * 0.5).repeat(1, 3, 1, 1)
                delta_I = torch.zeros_like(I)
            else:
                I_alpha = to_tensor(donor["I_alpha"]).cuda()
                delta_I = to_tensor(donor["delta_I"]).cuda()
            torch.cuda.synchronize()
            started = time.perf_counter()
            with torch.inference_mode():
                output = model(I_alpha, I, delta_I)[-1].clamp(0, 1)
            torch.cuda.synchronize()
            timings[mode].append((time.perf_counter() - started) * 1000.0)
            destination = args.output_dir / mode / f"{name}.npy"
            destination.parent.mkdir(parents=True, exist_ok=True)
            np.save(destination, output[0].cpu().permute(1, 2, 0).numpy())
            image = tensor_to_image(output)
            image.save(args.output_dir / mode / f"{name}.png")
            rendered[(mode, name)] = image
            row: dict[str, Any] = {"name": name, "mode": mode}
            if target is not None:
                row.update(image_metrics(output, target, perceptual))
            rows_by_mode[mode].append(row)
            if mode == "full" and args.released_output_root is not None:
                released_path = args.released_output_root / f"{name}.npy"
                if released_path.is_file():
                    released = torch.from_numpy(
                        np.transpose(np.load(released_path).astype(np.float32), (2, 0, 1))
                    )[None]
                    difference = (output.cpu() - released).abs()
                    released_differences.append(
                        {
                            "name": name,
                            "mean_absolute_difference": float(difference.mean()),
                            "max_absolute_difference": float(difference.max()),
                        }
                    )

    summaries = {
        mode: summarize(rows) if args.gt_root is not None else {"samples": len(rows)}
        for mode, rows in rows_by_mode.items()
    }
    timing_summary = {}
    for mode, values in timings.items():
        array = np.asarray(values[1:] or values)
        timing_summary[mode] = {
            "mean_ms": float(array.mean()),
            "p50_ms": float(np.percentile(array, 50)),
            "p95_ms": float(np.percentile(array, 95)),
        }
    contact_sheet(names, rendered, {(row["mode"], row["name"]): row for rows in rows_by_mode.values() for row in rows}, args.contact_sheet, args.gt_root is not None)
    result = {
        "experiment": "learning-to-dehaze-with-polarization-official-checkpoint-v1",
        "upstream": {
            "repository": "https://github.com/fourson/Learning-to-dehaze-with-polarization",
            "revision": git_revision(repo),
            "checkpoint": str(args.checkpoint),
            "checkpoint_sha256": sha256(args.checkpoint),
            "checkpoint_epoch": checkpoint.get("epoch"),
        },
        "protocol": {
            "input_root": str(args.input_root),
            "ground_truth_root": str(args.gt_root) if args.gt_root else None,
            "samples": names,
            "modes": {
                "full": "released I_alpha + I_hat + delta_I_hat",
                "rgb_repeat": "repeat I_hat/2 into three analyzer slots and set delta_I_hat=0",
                "shuffle": "I_alpha and delta_I_hat from the next sample with current I_hat",
            },
            "metric_domain": "float RGB [0,1]",
        },
        "summaries": summaries,
        "rows": rows_by_mode,
        "released_output_reproduction": released_differences,
        "timing": timing_summary,
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "parameters": sum(parameter.numel() for parameter in model.parameters()),
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "contact_sheet": str(args.contact_sheet),
        "claim_boundary": (
            "The full row is a local execution of the released checkpoint. rgb_repeat and shuffle "
            "are inference-sensitivity diagnostics on a polarization-trained model, not matched "
            "retraining ablations. The six synthetic examples are a public convenience subset, not "
            "the complete Foggy Cityscapes-DBF test benchmark. Real examples have no GT."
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
