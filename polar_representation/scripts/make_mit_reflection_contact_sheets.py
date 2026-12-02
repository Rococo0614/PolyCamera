#!/usr/bin/env python3
"""Render fixed RGB-versus-polarization contact sheets from MiT-B0 checkpoints."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import torch

from polrep.pilot import (
    MitB0PolarRestoration,
    PIL_KINDS,
    capacity_matched_representation,
    load_rgb_tensor,
)
from polrep.polargb import capture_groups, load_metadata

sys.path.insert(0, str(Path(__file__).parent))
from run_mit_b0_pilot import groups_for_split, make_records, resize_short, stable_seed  # noqa: E402


MODES = (
    "C0_s0",
    "C1_repeat",
    "C2_noise",
    "C3_shuffle",
    "C4b_illegal",
    "C5_qu",
    "C6_raw4",
    "C7_dolp_cossin",
)
LABELS = {
    "C0_s0": "RGB only",
    "C1_repeat": "RGB repeat",
    "C2_noise": "noise control",
    "C3_shuffle": "wrong capture",
    "C4b_illegal": "illegal pairing",
    "C5_qu": "Q/U",
    "C6_raw4": "raw4",
    "C7_dolp_cossin": "periodic",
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
    image = image.convert("RGB")
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (round(image.width * scale), round(image.height * scale)),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def tensor_to_image(tensor: torch.Tensor) -> Image.Image:
    array = tensor.detach().float().clamp(0, 1).cpu().permute(1, 2, 0).numpy()
    return Image.fromarray(np.clip(np.rint(array * 255), 0, 255).astype(np.uint8))


def psnr(prediction: torch.Tensor, target: torch.Tensor) -> float:
    mse = float(torch.mean((prediction.float() - target.float()) ** 2))
    return 99.0 if mse == 0 else float(-10.0 * np.log10(mse))


def error_map(prediction: Image.Image, target: Image.Image, width: int, height: int) -> Image.Image:
    pred = np.asarray(fit(prediction, width, height), dtype=np.float32) / 255.0
    truth = np.asarray(fit(target, width, height), dtype=np.float32) / 255.0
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


def load_checkpoint(path: Path) -> tuple[MitB0PolarRestoration, dict]:
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    config = checkpoint["config"]
    model = MitB0PolarRestoration(
        config["backbone"],
        pretrained=False,
        residual_scale=float(config.get("residual_scale", 0.1)),
    ).cuda()
    model.load_state_dict(checkpoint["model"], strict=True)
    model.eval()
    return model, config


def predict(
    model: MitB0PolarRestoration,
    record,
    *,
    mode: str,
    short_side: int,
    noise_sigma: float,
    seed: int,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    intensity = resize_short(load_rgb_tensor(record.paths["rgb"]), short_side)
    angles = torch.stack(
        [resize_short(load_rgb_tensor(record.paths[kind]), short_side) for kind in PIL_KINDS]
    )
    target = resize_short(load_rgb_tensor(record.target), short_side)
    donor = None
    if mode == "C3_shuffle":
        donor = torch.stack(
            [
                resize_short(load_rgb_tensor(record.donor_paths[kind]), short_side)
                for kind in PIL_KINDS
            ]
        )
    generator = torch.Generator().manual_seed(stable_seed(seed, record))
    polar = capacity_matched_representation(
        mode,
        angles,
        intensity,
        donor_angles=donor,
        noise_sigma=noise_sigma,
        generator=generator,
    )
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        output = model(intensity[None].cuda(), polar[None].cuda())[0].float().cpu()
    return output, intensity, target


def render_sheet(
    rows: list[dict],
    columns: list[str],
    *,
    output: Path,
    title: str,
    include_error: bool,
) -> None:
    panel_w, panel_h = 220, 170
    row_label_w, header_h, row_gap = 175, 78, 8
    labels = list(columns) + (["raw4 error"] if include_error else [])
    canvas = Image.new(
        "RGB",
        (row_label_w + len(labels) * panel_w, header_h + len(rows) * (panel_h + row_gap) + 18),
        "white",
    )
    draw = ImageDraw.Draw(canvas)
    draw.text((18, 12), title, fill=(40, 31, 43), font=font(23, True))
    for index, label in enumerate(labels):
        x = row_label_w + index * panel_w
        draw.rectangle((x, 48, x + panel_w, header_h), fill=(242, 234, 243))
        draw.text((x + 9, 53), label, fill=(102, 8, 116), font=font(15, True))
    for row_index, row in enumerate(rows):
        y = header_h + row_index * (panel_h + row_gap)
        draw.rectangle((0, y, row_label_w, y + panel_h), fill=(249, 247, 249))
        draw.text(
            (12, y + 12),
            f"scene {row['scene']} / {row['capture_id']}",
            fill=(37, 34, 41),
            font=font(16, True),
        )
        draw.text(
            (12, y + 45),
            f"RGB {row['metrics']['C0_s0']:.2f} dB",
            fill=(82, 77, 86),
            font=font(14),
        )
        draw.text(
            (12, y + 72),
            f"raw4 {row['metrics']['C6_raw4']:.2f} dB",
            fill=(102, 8, 116),
            font=font(14, True),
        )
        draw.text(
            (12, y + 99),
            f"Δ {row['metrics']['C6_raw4'] - row['metrics']['C0_s0']:+.2f}",
            fill=(183, 53, 61),
            font=font(14, True),
        )
        for column_index, label in enumerate(columns):
            canvas.paste(fit(row["images"][label], panel_w, panel_h), (row_label_w + column_index * panel_w, y))
        if include_error:
            image = error_map(
                row["images"][LABELS["C6_raw4"]],
                row["images"]["GT"],
                panel_w,
                panel_h,
            )
            canvas.paste(image, (row_label_w + len(columns) * panel_w, y))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--selections", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261129)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--ssd-output-dir", type=Path, required=True)
    parser.add_argument("--short-side", type=int, default=1024)
    args = parser.parse_args()

    split = json.loads(args.split.read_text(encoding="utf-8"))
    groups = capture_groups(load_metadata(args.metadata))
    records = make_records(
        args.data_root,
        groups_for_split(groups, split, "test", side="input"),
    )
    by_key = {(record.scene, record.capture_id): record for record in records}
    selections = json.loads(args.selections.read_text(encoding="utf-8"))
    requested = []
    for category in ("representatives", "hard", "failures"):
        for item in selections[category]:
            key = (item["scene"], item["capture_id"])
            if key not in requested:
                requested.append(key)
    selected_records = [by_key[key] for key in requested]

    predictions: dict[str, dict[tuple[str, str], torch.Tensor]] = {}
    metric_rows: dict[str, dict[tuple[str, str], float]] = {}
    intensities = {}
    targets = {}
    for mode in MODES:
        checkpoint = args.run_root / mode / f"seed_{args.seed}" / "best.pt"
        model, config = load_checkpoint(checkpoint)
        predictions[mode] = {}
        metric_rows[mode] = {}
        for record in selected_records:
            output, intensity, target = predict(
                model,
                record,
                mode=mode,
                short_side=args.short_side,
                noise_sigma=float(config["noise_sigma"]),
                seed=args.seed,
            )
            key = (record.scene, record.capture_id)
            predictions[mode][key] = output
            metric_rows[mode][key] = psnr(output, target)
            intensities[key] = intensity
            targets[key] = target
            destination = args.ssd_output_dir / mode / record.scene / f"{record.capture_id}.png"
            destination.parent.mkdir(parents=True, exist_ok=True)
            tensor_to_image(output).save(destination)
        del model
        torch.cuda.empty_cache()

    def rows_for(items: list[dict]) -> list[dict]:
        rows = []
        for item in items:
            key = (item["scene"], item["capture_id"])
            images = {
                "RGB input": tensor_to_image(intensities[key]),
                "GT": tensor_to_image(targets[key]),
            }
            images.update(
                {LABELS[mode]: tensor_to_image(predictions[mode][key]) for mode in MODES}
            )
            rows.append(
                {
                    "scene": key[0],
                    "capture_id": key[1],
                    "images": images,
                    "metrics": {mode: metric_rows[mode][key] for mode in MODES},
                }
            )
        return rows

    representative_rows = rows_for(selections["representatives"])
    hard_rows = rows_for(selections["hard"])
    failure_rows = rows_for(selections["failures"])
    main_columns = [
        "RGB input",
        LABELS["C0_s0"],
        LABELS["C1_repeat"],
        LABELS["C6_raw4"],
        "GT",
    ]
    render_sheet(
        representative_rows,
        main_columns,
        output=args.output_dir / "matched_representatives.png",
        title=f"Matched MiT-B0 RGB vs raw4 — fixed seed {args.seed}",
        include_error=True,
    )
    render_sheet(
        hard_rows,
        main_columns,
        output=args.output_dir / "matched_hard_cases.png",
        title=f"Matched MiT-B0 hard reflection cases — fixed seed {args.seed}",
        include_error=True,
    )
    control_columns = [LABELS[mode] for mode in MODES] + ["GT"]
    render_sheet(
        failure_rows,
        control_columns,
        output=args.output_dir / "matched_control_ablation.png",
        title=f"Matched input controls on fixed SOTA-failure samples — seed {args.seed}",
        include_error=False,
    )
    evidence = {
        "experiment": "polargb-mit-b0-reflection-contact-sheets-v1",
        "seed": args.seed,
        "short_side": args.short_side,
        "selection_source": str(args.selections),
        "selection_policy": selections["selection_policy"],
        "modes": list(MODES),
        "checkpoint_policy": "first preregistered seed; no image-specific model selection",
        "rows": [
            {
                "scene": row["scene"],
                "capture_id": row["capture_id"],
                "psnr": row["metrics"],
            }
            for row in representative_rows + hard_rows + failure_rows
        ],
        "outputs": [
            "matched_representatives.png",
            "matched_hard_cases.png",
            "matched_control_ablation.png",
        ],
        "claim_boundary": (
            "Qualitative rendering uses the first preregistered seed and fixed selections. "
            "Quantitative claims use all three seeds and all 188 captures from the separate summary."
        ),
    }
    (args.output_dir / "evidence.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(evidence, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
