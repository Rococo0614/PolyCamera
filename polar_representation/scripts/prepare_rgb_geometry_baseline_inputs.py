#!/usr/bin/env python3
"""Prepare same-sensor S0 RGB inputs for public monocular geometry baselines."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image


ANGLE_FOLDERS = ("pol000", "pol045", "pol090", "pol135")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def identifiers(root: Path) -> list[str]:
    sets = [
        {path.stem for path in (root / folder).glob("*.png")}
        for folder in (*ANGLE_FOLDERS, "normal", "mask")
    ]
    return sorted(set.intersection(*sets))


def load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--subsets", nargs="+", default=("real1", "sync"))
    parser.add_argument("--assumed-horizontal-fov-deg", type=float, default=60.0)
    args = parser.parse_args()
    rows = []
    for subset in args.subsets:
        source = args.data_root / subset
        for identifier in identifiers(source):
            angles = np.stack(
                [load_rgb(source / folder / f"{identifier}.png") for folder in ANGLE_FOLDERS]
            )
            # A display-safe same-sensor intensity image. The multiplicative distinction
            # between analyzer mean and physical S0 is irrelevant to RGB normalization.
            intensity = np.mean(angles, axis=0)
            height, width = intensity.shape[:2]
            fx = 0.5 * width / np.tan(np.deg2rad(args.assumed_horizontal_fov_deg) / 2.0)
            fy = fx
            destination = args.output_root / subset / identifier
            destination.mkdir(parents=True, exist_ok=True)
            rgb_path = destination / "rgb.png"
            Image.fromarray(np.round(np.clip(intensity, 0, 1) * 255).astype(np.uint8)).save(rgb_path)
            shutil.copy2(source / "normal" / f"{identifier}.png", destination / "normal.png")
            shutil.copy2(source / "mask" / f"{identifier}.png", destination / "mask.png")
            camera = {
                "fx": fx,
                "fy": fy,
                "cx": (width - 1) / 2.0,
                "cy": (height - 1) / 2.0,
                "width": width,
                "height": height,
                "source": f"assumed horizontal FOV {args.assumed_horizontal_fov_deg:g} deg; public release lacks calibrated intrinsics",
            }
            (destination / "camera.json").write_text(
                json.dumps(camera, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            rows.append(
                {
                    "sample_id": f"{subset}/{identifier}",
                    "subset": subset,
                    "rgb": str(rgb_path),
                    "normal": str(destination / "normal.png"),
                    "mask": str(destination / "mask.png"),
                    "camera": str(destination / "camera.json"),
                    "rgb_sha256": sha256(rgb_path),
                }
            )
    manifest = {
        "protocol": "same-sensor-s0-public-rgb-geometry-inputs-v1",
        "data_root": str(args.data_root),
        "samples": len(rows),
        "rows": rows,
        "claim_boundary": (
            "SfPUEL real1/sync have already been viewed in prior work and are capability-only here. "
            "Their public release does not provide calibrated camera intrinsics; assumed FOV results must not "
            "be interpreted as calibrated metric-depth performance. New self-captured test objects will use measured K."
        ),
    }
    args.output_root.mkdir(parents=True, exist_ok=True)
    output = args.output_root / "manifest.json"
    output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {output} ({len(rows)} samples)")


if __name__ == "__main__":
    main()
