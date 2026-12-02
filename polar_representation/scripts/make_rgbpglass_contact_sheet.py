#!/usr/bin/env python3
"""Create a hash-selected RGBP-Glass qualitative sheet without error cherry-picking."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont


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


def load_rgb(path: Path, reverse: bool = False) -> Image.Image:
    with Image.open(path) as image:
        image = image.convert("RGB")
        if reverse:
            image = Image.merge("RGB", tuple(reversed(image.split())))
        return image.copy()


def overlay(image: Image.Image, mask: Image.Image, color: tuple[int, int, int]) -> Image.Image:
    base = np.asarray(image.convert("RGB"), dtype=np.float32)
    values = np.asarray(mask.convert("L"), dtype=np.uint8) >= 128
    result = base.copy()
    result[values] = 0.45 * result[values] + 0.55 * np.asarray(color)
    return Image.fromarray(np.clip(np.rint(result), 0, 255).astype(np.uint8))


def fit(image: Image.Image, width: int, height: int) -> Image.Image:
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (round(image.width * scale), round(image.height * scale)),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def result_rows(path: Path) -> dict[str, dict]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return {row["sample_id"]: row for row in document["summary"]["rows"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--b0-root", type=Path, required=True)
    parser.add_argument("--b1-root", type=Path, required=True)
    parser.add_argument("--b2-root", type=Path, required=True)
    parser.add_argument("--pgsnet-root", type=Path, required=True)
    parser.add_argument("--b0-result", type=Path, required=True)
    parser.add_argument("--b1-result", type=Path, required=True)
    parser.add_argument("--b2-result", type=Path, required=True)
    parser.add_argument("--pgsnet-result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--selection-output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=8)
    args = parser.parse_args()

    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    identifiers = sorted(
        audit["test"]["sample_ids"],
        key=lambda value: hashlib.sha256(f"rgbpglass-contact-v1:{value}".encode()).hexdigest(),
    )[: args.samples]
    metrics = {
        "b0": result_rows(args.b0_result),
        "b1": result_rows(args.b1_result),
        "b2": result_rows(args.b2_result),
        "pgs": result_rows(args.pgsnet_result),
    }
    columns = (
        ("rgb", "RGB"),
        ("aolp", "AoLP (released)"),
        ("dolp", "DoLP ×4 display"),
        ("gt", "GT glass"),
        ("b0", "B0 RGB"),
        ("b1", "B1 repeat"),
        ("b2", "B2d periodic"),
        ("pgs", "PGSNet official"),
    )
    panel_w, panel_h, label_w, header_h = 205, 172, 190, 76
    canvas = Image.new(
        "RGB",
        (label_w + panel_w * len(columns), header_h + panel_h * len(identifiers)),
        "white",
    )
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (14, 8),
        "RGBP-Glass · hash-selected test examples",
        fill=(42, 31, 45),
        font=font(22, True),
    )
    for column, (_, title) in enumerate(columns):
        x = label_w + column * panel_w
        draw.rectangle((x, 44, x + panel_w, header_h), fill=(242, 234, 243))
        draw.text((x + 7, 49), title, fill=(102, 8, 116), font=font(13, True))

    selection_rows = []
    for row_index, identifier in enumerate(identifiers):
        y = header_h + row_index * panel_h
        rgb = load_rgb(args.data_root / "image" / f"{identifier}_rgb.tiff")
        aolp = load_rgb(
            args.data_root / "aolp" / f"{identifier}_aolp.tiff", reverse=True
        )
        dolp = ImageEnhance.Brightness(
            load_rgb(args.data_root / "dolp" / f"{identifier}_dolp.tiff", reverse=True)
        ).enhance(4.0)
        gt_path = args.data_root / "mask" / f"{identifier}_mask.png"
        with Image.open(gt_path) as image:
            gt = image.convert("L").copy()
        masks = {
            "b0": Image.open(args.b0_root / f"{identifier}_mask.png").convert("L"),
            "b1": Image.open(args.b1_root / f"{identifier}_mask.png").convert("L"),
            "b2": Image.open(args.b2_root / f"{identifier}_mask.png").convert("L"),
            "pgs": Image.open(args.pgsnet_root / f"{identifier}_mask.png").convert("L"),
        }
        images = {
            "rgb": rgb,
            "aolp": aolp,
            "dolp": dolp,
            "gt": overlay(rgb, gt, (48, 190, 109)),
            "b0": overlay(rgb, masks["b0"], (220, 73, 74)),
            "b1": overlay(rgb, masks["b1"], (219, 130, 50)),
            "b2": overlay(rgb, masks["b2"], (119, 72, 193)),
            "pgs": overlay(rgb, masks["pgs"], (33, 126, 177)),
        }
        draw.rectangle((0, y, label_w, y + panel_h), fill=(249, 247, 249))
        draw.text((9, y + 9), identifier, fill=(38, 34, 42), font=font(12, True))
        for offset, key in enumerate(("b0", "b1", "b2", "pgs")):
            draw.text(
                (9, y + 38 + offset * 25),
                f"{key}: {metrics[key][identifier]['iou_percent']:.1f} IoU",
                fill=(102, 8, 116) if key == "b2" else (76, 71, 79),
                font=font(11, key == "b2"),
            )
        for column, (key, _) in enumerate(columns):
            canvas.paste(
                fit(images[key], panel_w, panel_h),
                (label_w + column * panel_w, y),
            )
        selection_rows.append(
            {
                "sample_id": identifier,
                "selection_hash": hashlib.sha256(
                    f"rgbpglass-contact-v1:{identifier}".encode()
                ).hexdigest(),
                "iou_percent": {
                    key: metrics[key][identifier]["iou_percent"]
                    for key in ("b0", "b1", "b2", "pgs")
                },
            }
        )
        for image in masks.values():
            image.close()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(args.output, optimize=True)
    selection = {
        "protocol": "lowest SHA256('rgbpglass-contact-v1:' + sample_id)",
        "samples": selection_rows,
        "image": str(args.output),
        "claim_boundary": (
            "Examples are selected by sample-ID hash before inspecting per-image errors. DoLP is brightened fourfold "
            "for display only. Masks are thresholded at the frozen 0.5 threshold and overlaid for visualization."
        ),
    }
    args.selection_output.parent.mkdir(parents=True, exist_ok=True)
    args.selection_output.write_text(
        json.dumps(selection, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output}")
    print(f"wrote {args.selection_output}")


if __name__ == "__main__":
    main()
