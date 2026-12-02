#!/usr/bin/env python3
"""Demultiplex UMPD DoFP mosaics into canonical four-angle uint8 caches."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image


CANONICAL_ANGLES = ("000", "045", "090", "135")
PARITIES = ((0, 0), (0, 1), (1, 0), (1, 1))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def process(
    row: dict,
    *,
    dataset_root: Path,
    cache_root: Path,
    parity_mapping: dict[str, str],
) -> dict:
    source = dataset_root / row["relative_path"]
    with Image.open(source) as image:
        raw = np.asarray(image, dtype=np.uint8)
    channels = {
        parity_mapping[f"{r}{c}"]: np.array(raw[r::2, c::2], copy=True)
        for r, c in PARITIES
    }
    if set(channels) != set(CANONICAL_ANGLES):
        raise RuntimeError(f"Invalid angle mapping {parity_mapping}")
    angles = np.stack([channels[angle] for angle in CANONICAL_ANGLES], axis=0)
    relative_cache = Path(row["scene"]) / Path(row["relative_path"]).stem
    destination = cache_root / relative_cache.with_suffix(".npz")
    destination.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(destination, angles=angles)
    pair_residual = np.abs(
        angles[0].astype(np.float32)
        + angles[2].astype(np.float32)
        - angles[1].astype(np.float32)
        - angles[3].astype(np.float32)
    )
    denominator = 0.5 * (
        angles[0].astype(np.float32)
        + angles[2].astype(np.float32)
        + angles[1].astype(np.float32)
        + angles[3].astype(np.float32)
    )
    return {
        **row,
        "source_path": str(source),
        "cache_path": str(destination),
        "cache_bytes": destination.stat().st_size,
        "cache_sha256": sha256(destination),
        "height": int(angles.shape[1]),
        "width": int(angles.shape[2]),
        "pair_residual_mean": float(np.mean(pair_residual / np.maximum(denominator, 1.0))),
        "saturated_any_angle_share": float(np.mean(np.any(angles == 255, axis=0))),
        "dark_all_angle_share": float(np.mean(np.all(angles <= 2, axis=0))),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--cache-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    mapping_gate = audit["direction_mapping"].get("mapping_gate", {})
    if not mapping_gate.get("pass", False):
        raise RuntimeError(
            f"UMPD direction mapping gate did not pass: {mapping_gate}"
        )
    mapping = audit["direction_mapping"]["aggregate_best_mapping"]
    rows = audit["main"]["records"]
    completed = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(
                process,
                row,
                dataset_root=args.dataset_root,
                cache_root=args.cache_root,
                parity_mapping=mapping,
            ): row["relative_path"]
            for row in rows
        }
        for index, future in enumerate(as_completed(futures), start=1):
            completed.append(future.result())
            if index % 20 == 0 or index == len(futures):
                print(f"{index}/{len(futures)}", flush=True)
    completed.sort(key=lambda row: row["relative_path"])
    output = {
        "experiment": "umpd-v1-canonical-angle-cache",
        "source_audit": str(args.audit),
        "source_audit_sha256": sha256(args.audit),
        "parity_mapping": mapping,
        "canonical_angle_order": list(CANONICAL_ANGLES),
        "records": len(completed),
        "cache_bytes": sum(row["cache_bytes"] for row in completed),
        "rows": completed,
        "claim_boundary": (
            "The cache preserves the four measured parity planes at half spatial resolution. "
            "It does not interpolate missing analyzer pixels or claim radiometric calibration."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
