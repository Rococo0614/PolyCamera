#!/usr/bin/env python3
"""Summarize PolarAPP paper, public-command, and repaired-interface protocols."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import subprocess

import lpips
import numpy as np
from PIL import Image
import torch


METRICS = ("psnr", "paper_ssim", "skimage_ssim", "lpips", "ciede2000")


def average(rows: list[dict]) -> dict[str, float]:
    return {
        metric: float(np.mean([row[f"polarapp_{metric}"] for row in rows]))
        for metric in METRICS
    }


def image_tensor(path: Path) -> torch.Tensor:
    array = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0).cuda() * 2.0 - 1.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--unmodified-csv", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--seed6-images", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    document = json.loads(args.input.read_text(encoding="utf-8"))
    seeds = [int(seed) for seed in document["protocol"]["seeds"]]
    by_seed = {
        seed: [row for row in document["rows"] if int(row["seed"]) == seed]
        for seed in seeds
    }
    corrected = {}
    for count in (100, 188):
        seed_values = {str(seed): average(rows[:count]) for seed, rows in by_seed.items()}
        corrected[str(count)] = {
            "by_seed": seed_values,
            "three_seed_mean": {
                metric: float(np.mean([values[metric] for values in seed_values.values()]))
                for metric in METRICS
            },
            "three_seed_std": {
                metric: float(np.std([values[metric] for values in seed_values.values()]))
                for metric in METRICS
            },
        }

    unmodified_rows = list(csv.DictReader(args.unmodified_csv.open(encoding="utf-8")))
    unmodified = {
        "samples": len(unmodified_rows),
        **{
            metric: float(np.mean([float(row[metric]) for row in unmodified_rows]))
            for metric in ("psnr", "ssim", "lpips")
        },
    }

    historical_revision = "6e138926cf0861e321ed73b12b8870386fbbc974"
    historical_readme = subprocess.check_output(
        ["git", "-C", str(args.repo), "show", f"{historical_revision}:DfP/README.md"],
        text=True,
    )
    match = re.search(
        r"\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|",
        historical_readme,
    )
    if not match:
        raise RuntimeError("Could not parse historical README result row")
    historical_claim = {
        "revision": historical_revision,
        "scope_text": "Results from the released checkpoints on all 188 public test samples",
        "psnr": float(match.group(1)),
        "ssim": float(match.group(2)),
        "lpips": float(match.group(3)),
        "musiq": float(match.group(4)),
        "removed_in_later_revision": True,
    }
    current_readme = (args.repo / "DfP" / "README.md").read_text(encoding="utf-8")

    squeeze = lpips.LPIPS(net="squeeze").cuda().eval()
    squeeze_values = []
    with torch.inference_mode():
        for scene in sorted(path.name for path in (args.data_root / "test" / "input").iterdir() if path.is_dir()):
            gt = sorted((args.data_root / "test" / "gt" / scene).glob("*_rgb.png"))[0]
            for source in sorted((args.data_root / "test" / "input" / scene).glob("*_rgb.png")):
                capture = source.stem.removesuffix("_rgb")
                prediction = args.seed6_images / scene / f"{capture}_polarapp.png"
                squeeze_values.append(float(squeeze(image_tensor(prediction), image_tensor(gt)).item()))

    interface = {}
    for key in (
        "demnet_uncorrected_psnr_to_reference_polar",
        "demnet_corrected_psnr_to_reference_polar",
    ):
        values = [row[key] for row in by_seed[seeds[0]]]
        interface[key] = float(np.mean(values))

    output = {
        "experiment": "polarapp-dfp-public-release-audit-summary-v1",
        "paper_report": {
            "samples_implied_by_text": 188,
            "psnr": 22.90,
            "ssim": 0.871,
            "lpips": 0.129,
            "musiq": 61.29,
        },
        "public_command_unmodified": unmodified,
        "interface_repair": {
            "operation": "swap R/B independently in each DemNet analyzer block before TaskNet",
            "demnet_audit": interface,
            "corrected_protocols": corrected,
        },
        "lpips_backbone_sensitivity_seed6_quantized_outputs": {
            "backbone": "squeeze",
            "first_100": float(np.mean(squeeze_values[:100])),
            "all_188": float(np.mean(squeeze_values)),
            "note": "Computed from saved uint8 seed-6 outputs; main evidence uses float AlexNet LPIPS.",
        },
        "repository_history": {
            "historical_claim": historical_claim,
            "current_readme_mentions_100_image_protocol": "100-image protocol" in current_readme,
            "current_revision": document["upstream"]["revision"],
        },
        "checkpoint_sha256": document["upstream"]["checkpoint_sha256"],
        "timing_seed6": document["timing_by_seed"][str(seeds[0])],
        "inputs": {
            "corrected_evidence": str(args.input),
            "unmodified_csv": str(args.unmodified_csv),
            "saved_outputs": str(args.seed6_images),
        },
        "claim_boundary": (
            "The public command, local interface repair, first-100 subset, full-188 release, "
            "and LPIPS backbones are separate protocols. Their best values must not be mixed "
            "into one claimed reproduction. The release test was historically inspected."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
