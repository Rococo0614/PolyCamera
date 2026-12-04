#!/usr/bin/env python3
"""Evaluate frozen B0--B4 checkpoints under pre-Stokes sensor corruptions."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import random
import sys
import time
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F
from torchvision.transforms.functional import gaussian_blur

from polrep.pilot import MitB0PolarRestoration
from polrep.uncertainty import risk_coverage_summary

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.run_sfpuel_attribution import (  # noqa: E402
    MultiScaleNormalHead,
    group_id,
    load_sample,
    representation,
)


CONDITIONS: dict[str, dict[str, float | int | str]] = {
    "clean": {"kind": "clean", "photon": 1e9, "read": 0.0, "bits": 16},
    "low_signal": {"kind": "sensor", "scale": 0.2, "photon": 4095.0, "read": 2.0, "bits": 12},
    "shot_read": {"kind": "sensor", "scale": 1.0, "photon": 4095.0, "read": 2.0, "bits": 12},
    "quantized_8bit": {"kind": "quantize", "bits": 8, "photon": 4095.0, "read": 0.0},
    "angle_offset_1deg": {"kind": "angle", "offset": 1.0, "photon": 4095.0, "read": 2.0, "bits": 12},
    "saturation": {"kind": "scale_clip", "scale": 2.2, "photon": 4095.0, "read": 2.0, "bits": 12},
    "blur_shift": {"kind": "blur_shift", "photon": 4095.0, "read": 2.0, "bits": 12},
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def deterministic_seed(base: int, *parts: str) -> int:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return (base + int.from_bytes(digest[:4], "little")) % (2**31)


def sensor_noise(
    angles: torch.Tensor,
    *,
    scale: float,
    photon: float,
    read: float,
    bits: int,
    generator: torch.Generator,
) -> torch.Tensor:
    expected = torch.clamp(angles * scale, min=0.0) * photon
    noisy = torch.poisson(expected, generator=generator)
    noisy += torch.randn(noisy.shape, generator=generator) * read
    normalized = torch.clamp(noisy / photon, 0.0, 1.0)
    levels = float((1 << bits) - 1)
    return torch.round(normalized * levels) / levels


def apply_condition(
    angles: torch.Tensor, name: str, *, seed: int
) -> torch.Tensor:
    spec = CONDITIONS[name]
    generator = torch.Generator().manual_seed(seed)
    kind = spec["kind"]
    if kind == "clean":
        return angles.clone()
    if kind == "sensor":
        return sensor_noise(
            angles,
            scale=float(spec["scale"]),
            photon=float(spec["photon"]),
            read=float(spec["read"]),
            bits=int(spec["bits"]),
            generator=generator,
        )
    if kind == "quantize":
        levels = float((1 << int(spec["bits"])) - 1)
        return torch.round(torch.clamp(angles, 0.0, 1.0) * levels) / levels
    if kind == "scale_clip":
        return torch.clamp(angles * float(spec["scale"]), 0.0, 1.0)
    if kind == "angle":
        i0, i45, i90, i135 = angles.unbind(0)
        s0 = 0.5 * (i0 + i45 + i90 + i135)
        s1 = i0 - i90
        s2 = i45 - i135
        nominal = torch.tensor([0.0, 45.0, 90.0, 135.0], dtype=angles.dtype)
        offset = float(spec["offset"]) * torch.tensor([1.0, -1.0, 1.0, -1.0])
        theta = torch.deg2rad(nominal + offset)
        output = 0.5 * (
            s0[None]
            + s1[None] * torch.cos(2.0 * theta)[:, None, None, None]
            + s2[None] * torch.sin(2.0 * theta)[:, None, None, None]
        )
        return sensor_noise(
            output,
            scale=1.0,
            photon=float(spec["photon"]),
            read=float(spec["read"]),
            bits=int(spec["bits"]),
            generator=generator,
        )
    if kind == "blur_shift":
        blurred = gaussian_blur(angles, kernel_size=[5, 5], sigma=[1.0, 1.0])
        shifts = ((0, 0), (0, 1), (1, 0), (-1, 0))
        return torch.stack(
            [torch.roll(value, shifts=shift, dims=(-2, -1)) for value, shift in zip(blurred, shifts)]
        )
    raise ValueError(name)


def pixel_error(prediction: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    return torch.rad2deg(
        torch.acos((prediction * target).sum(dim=0).clamp(-1.0, 1.0))
    )


def measurement_confidence(angles: torch.Tensor, condition: str) -> tuple[torch.Tensor, torch.Tensor]:
    gray = angles.mean(dim=1)
    i0, i45, i90, i135 = gray.unbind(0)
    s0 = 0.5 * (i0 + i45 + i90 + i135)
    q = (i0 - i90) / s0.clamp_min(1e-4)
    u = (i45 - i135) / s0.clamp_min(1e-4)
    dolp = torch.sqrt(q.square() + u.square())
    spec = CONDITIONS[condition]
    photon = float(spec.get("photon", 4095.0))
    read = float(spec.get("read", 0.0))
    bits = int(spec.get("bits", 12))
    quantization = 1.0 / ((1 << bits) - 1)
    noise = torch.sqrt(s0.clamp_min(0.0) / photon + (read / photon) ** 2 + quantization**2 / 12.0)
    confidence = s0 * dolp / noise.clamp_min(1e-8)
    confidence = confidence / (confidence + 1.0)
    saturated = angles.amax(dim=(0, 1)) >= 0.995
    confidence = torch.where(saturated, torch.zeros_like(confidence), confidence)
    hard_valid = (s0 >= 0.05) & (~saturated) & (dolp <= 1.05)
    return confidence, hard_valid.float()


def select_identifiers(split: dict[str, Any], count: int) -> list[str]:
    by_group: dict[str, list[str]] = defaultdict(list)
    for identifier in split["development"]:
        by_group[group_id(identifier)].append(identifier)
    selected = [sorted(by_group[group])[0] for group in sorted(by_group)[:count]]
    if len(selected) != count:
        raise ValueError(f"Requested {count} groups but selected {len(selected)}")
    return selected


def checkpoint_path(existing: Path, new: Path, mode: str, seed: int) -> Path:
    root = existing if mode in ("B0_s0", "B1_repeat", "B2_raw4") else new
    return root / mode / f"seed_{seed}" / "best.pt"


def load_model(path: Path):
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    config = checkpoint["config"]
    encoder = MitB0PolarRestoration(config["backbone"], pretrained=True, residual_scale=0.1).cuda()
    encoder.adapter.load_state_dict(checkpoint["adapter"])
    encoder.fusion_scale.data.copy_(checkpoint["fusion_scale"].to(encoder.fusion_scale))
    channels = tuple(layer.in_channels for layer in encoder.head.projections)
    head = MultiScaleNormalHead(channels, width=int(config["normal_head_width"])).cuda()
    head.load_state_dict(checkpoint["head"])
    encoder.eval()
    head.eval()
    return checkpoint, encoder, head


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--existing-root", type=Path, required=True)
    parser.add_argument("--new-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compact-output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    split = json.loads(args.split.read_text(encoding="utf-8"))
    identifiers = select_identifiers(split, args.samples)
    modes = ("B0_s0", "B1_repeat", "B2_raw4", "B3_qu", "B4_qu_valid")
    seeds = (20261206, 20261207, 20261208)
    aggregate_rows = []
    sample_rows = []
    started_all = time.time()
    for mode in modes:
        for paired_seed in seeds:
            path = checkpoint_path(args.existing_root, args.new_root, mode, paired_seed)
            checkpoint, encoder, head = load_model(path)
            checkpoint_hash = sha256(path)
            condition_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
            risk_values: dict[str, dict[str, list[np.ndarray]]] = {
                condition: {
                    "error": [],
                    "soft": [],
                    "hard": [],
                }
                for condition in CONDITIONS
            }
            with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
                for identifier in identifiers:
                    angles, target, mask = load_sample(args.data_root, identifier)
                    if tuple(mask.shape) != (512, 512):
                        angles = F.interpolate(angles, (512, 512), mode="bilinear", align_corners=False)
                        target = F.interpolate(target[None], (512, 512), mode="bilinear", align_corners=False)[0]
                        target = F.normalize(target[None], p=2, dim=1)[0]
                        mask = F.interpolate(mask[None, None], (512, 512), mode="nearest")[0, 0]
                    for condition in CONDITIONS:
                        corrupted = apply_condition(
                            angles,
                            condition,
                            seed=deterministic_seed(args.seed, identifier, condition),
                        )
                        intensity, polar = representation(mode, corrupted)
                        prediction = head(
                            encoder.encode(intensity[None].cuda(), polar[None].cuda()),
                            tuple(target.shape[-2:]),
                        )[0].float().cpu()
                        error = pixel_error(prediction, target)
                        valid_error = error[mask > 0.5]
                        soft, hard = measurement_confidence(corrupted, condition)
                        stride = 8
                        sampled = (mask > 0.5)[::stride, ::stride]
                        risk_values[condition]["error"].append(error[::stride, ::stride][sampled].numpy())
                        risk_values[condition]["soft"].append(soft[::stride, ::stride][sampled].numpy())
                        risk_values[condition]["hard"].append(hard[::stride, ::stride][sampled].numpy())
                        row = {
                            "mode": mode,
                            "seed": paired_seed,
                            "condition": condition,
                            "sample_id": identifier,
                            "mean": float(valid_error.mean()),
                            "median": float(valid_error.median()),
                            "rmse": float(torch.sqrt(torch.mean(valid_error.square()))),
                            "valid_pixels": int(valid_error.numel()),
                        }
                        sample_rows.append(row)
                        condition_rows[condition].append(row)
            for condition, rows in condition_rows.items():
                errors = np.concatenate(risk_values[condition]["error"])
                soft = np.concatenate(risk_values[condition]["soft"])
                hard = np.concatenate(risk_values[condition]["hard"])
                aggregate_rows.append(
                    {
                        "mode": mode,
                        "seed": paired_seed,
                        "condition": condition,
                        "samples": len(rows),
                        "sample_macro_mean": float(np.mean([row["mean"] for row in rows])),
                        "sample_macro_rmse": float(np.mean([row["rmse"] for row in rows])),
                        "soft_measurement_confidence": risk_coverage_summary(errors, soft),
                        "hard_valid_confidence": risk_coverage_summary(errors, hard),
                        "checkpoint": str(path),
                        "checkpoint_sha256": checkpoint_hash,
                        "checkpoint_step": checkpoint["step"],
                    }
                )
            del encoder, head, checkpoint
            torch.cuda.empty_cache()
            print(mode, paired_seed, "complete", flush=True)
    result = {
        "experiment": "sfpuel-frozen-representation-corruption-robustness-v1",
        "seed": args.seed,
        "identifiers": identifiers,
        "conditions": CONDITIONS,
        "aggregate_rows": aggregate_rows,
        "sample_rows": sample_rows,
        "wall_seconds": time.time() - started_all,
        "claim_boundary": (
            "Existing selected checkpoints are evaluated without retraining on a deterministic synthetic-development subset. "
            "This stress diagnosis cannot select a real-camera representation, validity threshold or final VFM."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {key: value for key, value in result.items() if key != "sample_rows"}
    args.compact_output.parent.mkdir(parents=True, exist_ok=True)
    args.compact_output.write_text(
        json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    csv_path = args.csv or args.compact_output.with_suffix(".csv")
    csv_rows = []
    for row in aggregate_rows:
        csv_rows.append(
            {
                "mode": row["mode"],
                "seed": row["seed"],
                "condition": row["condition"],
                "samples": row["samples"],
                "sample_macro_mean": row["sample_macro_mean"],
                "sample_macro_rmse": row["sample_macro_rmse"],
                "soft_aurc": row["soft_measurement_confidence"]["aurc"],
                "soft_spearman": row["soft_measurement_confidence"]["spearman_confidence_negative_error"],
                "hard_aurc": row["hard_valid_confidence"]["aurc"],
                "hard_spearman": row["hard_valid_confidence"]["spearman_confidence_negative_error"],
            }
        )
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(csv_rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(csv_rows)


if __name__ == "__main__":
    main()
