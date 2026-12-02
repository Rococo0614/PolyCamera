#!/usr/bin/env python3
"""Create fixed qualitative contact sheets from DIRS and PolarFree reflection results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default()


def fit(image: Image.Image, width: int, height: int) -> Image.Image:
    image = image.convert("RGB")
    scale = max(width / image.width, height / image.height)
    resized = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def load(path: Path, width: int, height: int) -> Image.Image:
    with Image.open(path) as image:
        return fit(image, width, height)


def error_map(prediction: Path, target: Path, width: int, height: int) -> Image.Image:
    with Image.open(prediction) as pred_image, Image.open(target) as target_image:
        pred = np.asarray(fit(pred_image, width, height), dtype=np.float32) / 255.0
        truth = np.asarray(fit(target_image, width, height), dtype=np.float32) / 255.0
    error = np.mean(np.abs(pred - truth), axis=2)
    scale = max(float(np.percentile(error, 99)), 1e-4)
    normalized = np.clip(error / scale, 0, 1)
    heat = np.stack(
        [
            np.clip(2.0 * normalized, 0, 1),
            np.clip(2.0 * (1.0 - np.abs(normalized - 0.5) * 2.0), 0, 1),
            np.clip(2.0 * (1.0 - normalized), 0, 1),
        ],
        axis=2,
    )
    return Image.fromarray(np.rint(heat * 255).astype(np.uint8))


def paths(data_root: Path, dirs_root: Path, polarfree_root: Path, scene: str, capture: str) -> dict[str, Path]:
    gt = sorted((data_root / "test" / "gt" / scene).glob("*_rgb.*"))[0]
    source = data_root / "test" / "input" / scene
    return {
        "RGB input": source / f"{capture}_rgb.png",
        "I0": source / f"{capture}_000.png",
        "I90": source / f"{capture}_090.png",
        "PolarFree": polarfree_root / scene / f"{capture}_polarfree.png",
        "DIRS": dirs_root / scene / f"{capture}_dirs.png",
        "GT": gt,
    }


def sheet(
    selected: list[dict],
    *,
    data_root: Path,
    dirs_root: Path,
    polarfree_root: Path,
    output: Path,
    include_error: bool,
    title: str,
) -> None:
    panel_w, panel_h = 230, 178
    row_label_w, header_h, row_gap = 185, 78, 8
    columns = ["RGB input", "I0", "I90", "PolarFree", "DIRS", "GT"]
    if include_error:
        columns.append("DIRS error")
    canvas = Image.new(
        "RGB",
        (row_label_w + len(columns) * panel_w, header_h + len(selected) * (panel_h + row_gap) + 18),
        "white",
    )
    draw = ImageDraw.Draw(canvas)
    draw.text((18, 12), title, fill=(40, 31, 43), font=font(24, True))
    for index, label in enumerate(columns):
        x = row_label_w + index * panel_w
        draw.rectangle((x, 48, x + panel_w, header_h), fill=(242, 234, 243))
        draw.text((x + 10, 53), label, fill=(102, 8, 116), font=font(16, True))
    for row_index, row in enumerate(selected):
        scene, capture = row["scene"], row["capture_id"]
        y = header_h + row_index * (panel_h + row_gap)
        draw.rectangle((0, y, row_label_w, y + panel_h), fill=(249, 247, 249))
        draw.text((14, y + 14), f"scene {scene} / {capture}", fill=(37, 34, 41), font=font(17, True))
        draw.text((14, y + 48), f"DIRS {row['dirs_psnr']:.2f} dB", fill=(102, 8, 116), font=font(15))
        if "polarfree_psnr" in row:
            draw.text((14, y + 76), f"PolarFree {row['polarfree_psnr']:.2f}", fill=(82, 77, 86), font=font(14))
            draw.text((14, y + 103), f"Δ {row['dirs_psnr'] - row['polarfree_psnr']:+.2f}", fill=(183, 53, 61), font=font(14, True))
        sample_paths = paths(data_root, dirs_root, polarfree_root, scene, capture)
        for column_index, label in enumerate(columns):
            x = row_label_w + column_index * panel_w
            if label == "DIRS error":
                image = error_map(sample_paths["DIRS"], sample_paths["GT"], panel_w, panel_h)
            else:
                image = load(sample_paths[label], panel_w, panel_h)
            canvas.paste(image, (x, y))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dirs-evidence", type=Path, required=True)
    parser.add_argument("--polarfree-evidence", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--dirs-images", type=Path, required=True)
    parser.add_argument("--polarfree-images", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fixed-selections", type=Path)
    args = parser.parse_args()

    dirs = json.loads(args.dirs_evidence.read_text(encoding="utf-8"))
    polarfree = json.loads(args.polarfree_evidence.read_text(encoding="utf-8"))
    pf_rows = {
        (row["scene"], row["capture_id"]): row
        for row in polarfree["rows"]
        if int(row["seed"]) == 100
    }
    rows = []
    for row in dirs["rows"]:
        key = (row["scene"], row["capture_id"])
        merged = dict(row)
        if key in pf_rows:
            merged["polarfree_psnr"] = pf_rows[key]["polarfree_psnr"]
        rows.append(merged)

    fixed = None
    if args.fixed_selections is not None:
        fixed = json.loads(args.fixed_selections.read_text(encoding="utf-8"))
        by_key = {(row["scene"], row["capture_id"]): row for row in rows}
        representatives = [
            by_key[(item["scene"], item["capture_id"])] for item in fixed["representatives"]
        ]
        hard = [by_key[(item["scene"], item["capture_id"])] for item in fixed["hard"]]
        failures = [
            by_key[(item["scene"], item["capture_id"])] for item in fixed["failures"]
        ]
    else:
        representatives = []
        for scene in sorted({row["scene"] for row in rows}):
            scene_rows = sorted(
                (row for row in rows if row["scene"] == scene),
                key=lambda row: row["dirs_psnr"],
            )
            representatives.append(scene_rows[len(scene_rows) // 2])
        hard = sorted(rows, key=lambda row: row["stored_rgb_psnr"])[:4]
        failures = sorted(
            (row for row in rows if "polarfree_psnr" in row),
            key=lambda row: row["dirs_psnr"] - row["polarfree_psnr"],
        )[:4]

    sheet(
        representatives,
        data_root=args.data_root,
        dirs_root=args.dirs_images,
        polarfree_root=args.polarfree_images,
        output=args.output_dir / "scene_representatives.png",
        include_error=False,
        title="PolaRGB 8-scene fixed representatives (scene-median DIRS PSNR)",
    )
    sheet(
        hard,
        data_root=args.data_root,
        dirs_root=args.dirs_images,
        polarfree_root=args.polarfree_images,
        output=args.output_dir / "hard_reflection_cases.png",
        include_error=True,
        title="Hard reflection cases (lowest stored-RGB PSNR)",
    )
    sheet(
        failures,
        data_root=args.data_root,
        dirs_root=args.dirs_images,
        polarfree_root=args.polarfree_images,
        output=args.output_dir / "dirs_failure_cases.png",
        include_error=True,
        title="DIRS relative failure cases (lowest DIRS - PolarFree PSNR)",
    )
    selections = {
        "representatives": [{"scene": row["scene"], "capture_id": row["capture_id"]} for row in representatives],
        "hard": [{"scene": row["scene"], "capture_id": row["capture_id"]} for row in hard],
        "failures": [
            {
                "scene": row["scene"],
                "capture_id": row["capture_id"],
                "dirs_minus_polarfree_psnr": row["dirs_psnr"] - row["polarfree_psnr"],
            }
            for row in failures
        ],
        "selection_policy": {
            **(
                fixed["selection_policy"]
                if fixed is not None
                else {
                    "representatives": "median DIRS PSNR within each release test scene",
                    "hard": "four lowest stored-RGB PSNR samples",
                    "failures": "four lowest paired DIRS-minus-PolarFree PSNR values using PolarFree seed 100",
                }
            ),
        },
        "selection_source": str(args.fixed_selections) if args.fixed_selections else None,
        "dirs_resize_method": dirs["protocol"].get("resize_method", "unspecified"),
        "polarfree_resize": polarfree["protocol"]["resize"],
    }
    (args.output_dir / "selections.json").write_text(
        json.dumps(selections, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(selections, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
