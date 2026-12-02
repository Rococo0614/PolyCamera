#!/usr/bin/env python3
"""Re-evaluate the supplied senior-thesis underwater outputs under one protocol."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import lpips
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity
import torch


SAMPLE_IDS = ("08", "38", "78", "184", "188", "224", "1058", "1554", "1558")
METHODS = {
    "input": ("h_gt/I", "{id}I.png"),
    "senior_color_line": ("external:color_line", "{id}I.png"),
    "polarization_line": ("h_gt/output_Pline", "{id}.png"),
    "deep_energy_dehazing": ("h_gt/Deep_Energy_Dehazing", "{id}I.png"),
    "sclahe": ("h_gt/sclahe", "{id}_gt.jpg"),
    "funie_gan": ("h_gt/FUnIE-GAN", "{id}I.png"),
    "guided_hybrid": ("h_gt/GuidedHybSensUIR76", "{id}I.png"),
    "hclr_net": ("h_gt/HCLR-Net", "{id}I.jpg"),
    "hclr_net12": ("h_gt/HCLR-Net12", "{id}I.jpg"),
    "semi_uir": ("h_gt/Semi-UiR", "{id}I.png"),
    "ucolor": ("h_gt/Ucolor", "{id}I.png_out.png"),
    "learning_to_dehaze": ("h_gt/learntodehaze_gt", "{id}.jpg"),
}
ARCHIVE_NAMES = {
    "senior_color_line": "color_line_gt",
    "polarization_line": "output_Pline",
    "funie_gan": "FUnIE-GAN",
    "guided_hybrid": "GuidedHybSensUIR76",
    "hclr_net": "HCLR-Net",
    "hclr_net12": "HCLR-Net12",
    "semi_uir": "Semi-UiR",
    "ucolor": "Ucolor",
    "learning_to_dehaze": "learntodehaze_gt",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def resolve_path(
    source_root: Path,
    extracted_root: Path,
    method: str,
    sample_id: str,
) -> Path:
    folder, template = METHODS[method]
    if folder.startswith("external:"):
        root = extracted_root / folder.split(":", 1)[1]
    else:
        root = source_root / folder
    path = root / template.format(id=sample_id)
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(path)
    return path


def load_common(path: Path, size: tuple[int, int]) -> tuple[torch.Tensor, Image.Image]:
    with Image.open(path) as source:
        image = source.convert("RGB")
    if image.size != size:
        image = image.resize(size, Image.Resampling.BICUBIC)
    array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).permute(2, 0, 1), image


def metrics(
    prediction: torch.Tensor,
    target: torch.Tensor,
    perceptual: torch.nn.Module,
) -> dict[str, float]:
    pred = prediction.float().clamp(0, 1)
    truth = target.float().clamp(0, 1)
    pred_np = pred.permute(1, 2, 0).numpy()
    truth_np = truth.permute(1, 2, 0).numpy()
    mse = float(np.mean((pred_np - truth_np) ** 2))
    with torch.inference_mode():
        lpips_value = float(
            perceptual(
                (pred[None].cuda() * 2.0 - 1.0),
                (truth[None].cuda() * 2.0 - 1.0),
            ).item()
        )
    return {
        "psnr": 99.0 if mse == 0 else float(-10.0 * np.log10(mse)),
        "ssim": float(
            structural_similarity(pred_np, truth_np, data_range=1.0, channel_axis=-1)
        ),
        "lpips": lpips_value,
        "ciede2000": float(
            np.mean(deltaE_ciede2000(rgb2lab(pred_np), rgb2lab(truth_np)))
        ),
    }


def archived_csv(path: Path) -> dict[str, dict[str, float]]:
    rows = {}
    with path.open(encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            name = row.pop("")
            rows[name] = {key: float(value) for key, value in row.items() if value}
    return rows


def summarize(rows: list[dict[str, Any]], ids: set[str]) -> dict[str, float | int]:
    selected = [row for row in rows if row["sample_id"] in ids]
    return {
        "samples": len(selected),
        **{
            metric: float(np.mean([row[metric] for row in selected]))
            for metric in ("psnr", "ssim", "lpips", "ciede2000")
        },
    }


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
    images: dict[tuple[str, str], Image.Image],
    rows: dict[str, list[dict[str, Any]]],
    output: Path,
) -> None:
    selected_ids = ("08", "78", "188", "1558")
    columns = (
        ("input", "Input"),
        ("senior_color_line", "Senior: color line"),
        ("polarization_line", "Polarization line"),
        ("ucolor", "Ucolor"),
        ("funie_gan", "FUnIE-GAN"),
        ("ground_truth", "Clear-water GT"),
    )
    panel_w, panel_h, label_w, header_h = 250, 196, 170, 76
    canvas = Image.new(
        "RGB",
        (label_w + panel_w * len(columns), header_h + panel_h * len(selected_ids)),
        "white",
    )
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (16, 10),
        "Senior underwater output audit — fixed common RGB protocol",
        fill=(40, 31, 43),
        font=font(22, True),
    )
    for column, (_, label) in enumerate(columns):
        x = label_w + column * panel_w
        draw.rectangle((x, 46, x + panel_w, header_h), fill=(242, 234, 243))
        draw.text((x + 8, 51), label, fill=(102, 8, 116), font=font(14, True))
    row_lookup = {
        (method, row["sample_id"]): row
        for method, method_rows in rows.items()
        for row in method_rows
    }
    for row_index, sample_id in enumerate(selected_ids):
        y = header_h + row_index * panel_h
        draw.rectangle((0, y, label_w, y + panel_h), fill=(249, 247, 249))
        draw.text((12, y + 12), f"sample {sample_id}", fill=(37, 34, 41), font=font(16, True))
        input_psnr = row_lookup[("input", sample_id)]["psnr"]
        senior_psnr = row_lookup[("senior_color_line", sample_id)]["psnr"]
        draw.text((12, y + 46), f"input {input_psnr:.2f} dB", fill=(82, 77, 86), font=font(13))
        draw.text((12, y + 72), f"senior {senior_psnr:.2f} dB", fill=(102, 8, 116), font=font(13, True))
        draw.text((12, y + 98), f"Δ {senior_psnr - input_psnr:+.2f}", fill=(183, 53, 61), font=font(13, True))
        for column, (method, _) in enumerate(columns):
            canvas.paste(fit(images[(method, sample_id)], panel_w, panel_h), (label_w + column * panel_w, y))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--extracted-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--contact-sheet", type=Path, required=True)
    args = parser.parse_args()

    gt_path = args.source_root / "h_gt" / "gt.png"
    with Image.open(gt_path) as gt_source:
        gt_image = gt_source.convert("RGB")
    common_size = gt_image.size
    gt_array = np.asarray(gt_image, dtype=np.float32) / 255.0
    gt_tensor = torch.from_numpy(gt_array).permute(2, 0, 1)
    perceptual = lpips.LPIPS(net="alex").cuda().eval()
    rows_by_method = {}
    rendered_images: dict[tuple[str, str], Image.Image] = {
        ("ground_truth", sample_id): gt_image for sample_id in SAMPLE_IDS
    }
    artifact_rows = []
    for method in METHODS:
        rows = []
        for sample_id in SAMPLE_IDS:
            path = resolve_path(args.source_root, args.extracted_root, method, sample_id)
            tensor, image = load_common(path, common_size)
            row = {
                "sample_id": sample_id,
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
                **metrics(tensor, gt_tensor, perceptual),
            }
            rows.append(row)
            artifact_rows.append({key: row[key] for key in ("path", "bytes", "sha256")})
            rendered_images[(method, sample_id)] = image
        rows_by_method[method] = rows

    archived_psnr = archived_csv(args.source_root / "psnr.csv")
    archived_ssim = archived_csv(args.source_root / "ssim.csv")
    summaries = {}
    all_ids = set(SAMPLE_IDS)
    turbid_ids = all_ids - {"08"}
    input_turbid = summarize(rows_by_method["input"], turbid_ids)
    for method, rows in rows_by_method.items():
        full = summarize(rows, all_ids)
        turbid = summarize(rows, turbid_ids)
        archive_name = ARCHIVE_NAMES.get(method)
        archive = None
        if archive_name in archived_psnr and archive_name in archived_ssim:
            archive = {
                "psnr_mean": float(np.mean(list(archived_psnr[archive_name].values()))),
                "ssim_mean": float(np.mean(list(archived_ssim[archive_name].values()))),
            }
        summaries[method] = {
            "all_9_including_identity_clear_sample": full,
            "turbid_8_primary": turbid,
            "turbid_8_minus_input": {
                metric: float(turbid[metric] - input_turbid[metric])
                for metric in ("psnr", "ssim", "lpips", "ciede2000")
            },
            "archived_csv_descriptive": archive,
            "rows": rows,
        }

    contact_sheet(rendered_images, rows_by_method, args.contact_sheet)
    result = {
        "experiment": "senior-underwater-supplied-output-reevaluation-v1",
        "protocol": {
            "ground_truth": str(gt_path),
            "ground_truth_sha256": sha256(gt_path),
            "samples": list(SAMPLE_IDS),
            "primary_subset": "eight non-identity samples; sample 08 is byte-identical to GT",
            "resize": "PIL bicubic to 1224x1024 when an archived method output differs",
            "metric_domain": "float RGB [0,1]",
            "metrics": ["PSNR", "skimage SSIM", "LPIPS-Alex", "CIEDE2000"],
        },
        "summaries": summaries,
        "artifacts": artifact_rows,
        "contact_sheet": str(args.contact_sheet),
        "claim_boundary": (
            "This is an independent re-evaluation of supplied historical output images, not execution "
            "of the senior thesis method. The supplied snapshot lacks the chapter-4 network code, "
            "checkpoints, four-angle data, split, and metric scripts. Archived CSV values are retained "
            "only as descriptive historical records."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                method: {
                    "turbid_psnr": values["turbid_8_primary"]["psnr"],
                    "delta_psnr": values["turbid_8_minus_input"]["psnr"],
                    "turbid_ssim": values["turbid_8_primary"]["ssim"],
                }
                for method, values in summaries.items()
            },
            indent=2,
        )
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
