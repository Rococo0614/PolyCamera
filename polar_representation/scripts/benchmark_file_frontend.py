#!/usr/bin/env python3
"""Benchmark an actual four-file decode-to-restoration path at native resolution."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from pathlib import Path
import time

import numpy as np
from PIL import Image
import torch

from polrep.pilot import MitB0PolarRestoration, capacity_matched_representation


def records(path: Path, root: Path, split: str) -> list[dict[str, object]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    return [
        {
            "sample_id": row["sample_id"],
            "paths": [root / row[key] for key in ("i0", "i45", "i90", "i135")],
        }
        for row in rows
        if row["split"] == split
    ]


def decode(paths: list[Path]) -> torch.Tensor:
    arrays = []
    for path in paths:
        with Image.open(path) as image:
            arrays.append(np.array(image.convert("RGB"), dtype=np.uint8, copy=True))
    packed = np.stack(arrays)
    return torch.from_numpy(packed).permute(0, 3, 1, 2).float().div_(255.0)


def summary(values: list[float]) -> dict[str, float]:
    array = np.asarray(values, dtype=np.float64)
    return {
        "mean_ms": float(array.mean()),
        "median_ms": float(np.median(array)),
        "p95_ms": float(np.percentile(array, 95)),
        "max_ms": float(array.max()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--mode", default="C6_raw4")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--split", default="validation")
    parser.add_argument("--samples", type=int, default=50)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    selected = records(args.manifest, args.root, args.split)[: args.samples]
    if len(selected) != args.samples:
        raise ValueError(f"Requested {args.samples} samples, found {len(selected)}")

    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    config = checkpoint["config"]
    model = MitB0PolarRestoration(
        config["backbone"],
        pretrained=False,
        residual_scale=float(config.get("residual_scale", 0.1)),
    ).cuda().eval()
    model.load_state_dict(checkpoint["model"], strict=True)

    def run(record: dict[str, object]) -> dict[str, float | str]:
        total_start = time.perf_counter()
        decode_start = total_start
        angles_cpu = decode(record["paths"])
        decode_end = time.perf_counter()
        transfer_start = decode_end
        angles = angles_cpu.cuda(non_blocking=False)
        torch.cuda.synchronize()
        transfer_end = time.perf_counter()
        compute_start = transfer_end
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            intensity = angles.mean(dim=0)
            polar = capacity_matched_representation(args.mode, angles, intensity)
            _ = model(intensity[None], polar[None])
        torch.cuda.synchronize()
        compute_end = time.perf_counter()
        return {
            "sample_id": str(record["sample_id"]),
            "decode_ms": (decode_end - decode_start) * 1000.0,
            "host_to_device_ms": (transfer_end - transfer_start) * 1000.0,
            "compute_ms": (compute_end - compute_start) * 1000.0,
            "total_ms": (compute_end - total_start) * 1000.0,
        }

    for record in selected[: args.warmup]:
        run(record)
    torch.cuda.reset_peak_memory_stats()
    rows = [run(record) for record in selected]
    stage_summaries = {
        key: summary([float(row[key]) for row in rows])
        for key in ("decode_ms", "host_to_device_ms", "compute_ms", "total_ms")
    }
    total_p95 = stage_summaries["total_ms"]["p95_ms"]
    output = {
        "experiment": "zju-native-four-file-frontend-benchmark-v1",
        "checkpoint": str(args.checkpoint),
        "checkpoint_step": int(checkpoint["step"]),
        "mode": args.mode,
        "dataset": "ZJU RGB-P",
        "manifest": str(args.manifest),
        "root": str(args.root),
        "split": args.split,
        "samples": len(rows),
        "resolution": [1024, 1224],
        "precision": "bfloat16 autocast",
        "gpu": torch.cuda.get_device_name(),
        "concurrent_gpu_processes": torch.cuda.list_gpu_processes(),
        "warmup_samples": args.warmup,
        "stage_summaries": stage_summaries,
        "peak_process_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        "rows": rows,
        "diagnostic_gate": {
            "file_frontend_30fps_p95_pass": total_p95 <= 1000.0 / 30.0,
            "file_frontend_60fps_p95_pass": total_p95 <= 1000.0 / 60.0,
            "camera_end_to_end_realtime_pass": None,
        },
        "claim_boundary": (
            "This is a warm-cache diagnostic over four JPEG-bitstream files stored with .png names. It includes "
            "Pillow decode, NumPy/Torch packing, pageable host-to-device copy, representation construction, and the "
            "restoration pilot. It does not include camera exposure, SDK acquisition, RAW demosaic, display, or "
            "downstream application I/O, and it is not a production-optimized zero-copy pipeline."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(stage_summaries, indent=2, sort_keys=True))
    print(json.dumps(output["diagnostic_gate"], indent=2, sort_keys=True))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
