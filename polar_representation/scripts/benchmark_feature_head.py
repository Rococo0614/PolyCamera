#!/usr/bin/env python3
"""Benchmark backbone, polarization adapter, encoder, and full pilot latency."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from polrep.pilot import (
    DinoV3ConvNextPolarRestoration,
    MitB0PolarRestoration,
    capacity_matched_representation,
)


def timed(callable_, *, warmup: int, iterations: int) -> dict[str, float]:
    for _ in range(warmup):
        callable_()
    torch.cuda.synchronize()
    samples = []
    for _ in range(iterations):
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        start.record()
        callable_()
        end.record()
        torch.cuda.synchronize()
        samples.append(float(start.elapsed_time(end)))
    values = np.asarray(samples)
    return {
        "mean_ms": float(values.mean()),
        "median_ms": float(np.median(values)),
        "p95_ms": float(np.percentile(values, 95)),
        "fps_from_mean": float(1000.0 / values.mean()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--height", type=int, default=1024)
    parser.add_argument("--width", type=int, default=1224)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--iterations", type=int, default=100)
    args = parser.parse_args()

    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    config = checkpoint["config"]
    model_class = (
        DinoV3ConvNextPolarRestoration
        if config.get("backbone_type") == "dinov3_convnext"
        else MitB0PolarRestoration
    )
    model = model_class(
        config["backbone"],
        pretrained=False,
        residual_scale=float(config.get("residual_scale", 0.1)),
    ).cuda().eval()
    model.load_state_dict(checkpoint["model"], strict=True)
    angles = torch.rand(4, 3, args.height, args.width, device="cuda")
    intensity = angles.mean(dim=0)
    polar = capacity_matched_representation(args.mode, angles, intensity)

    def measurement_mapping():
        mapped_intensity = angles.mean(dim=0)
        mapped_polar = capacity_matched_representation(args.mode, angles, mapped_intensity)
        return mapped_intensity, mapped_polar

    def backbone_only():
        normalized = (intensity[None] - model.image_mean) / model.image_std
        if isinstance(model, MitB0PolarRestoration):
            return model.backbone(normalized, output_hidden_states=True, return_dict=True).hidden_states
        return model.backbone(normalized)

    def adapter_only():
        return model.adapter(polar[None])

    def input_head_from_angles():
        _, mapped_polar = measurement_mapping()
        return model.adapter(mapped_polar[None])

    def encoder():
        return model.encode(intensity[None], polar[None])

    def full_model():
        return model(intensity[None], polar[None])

    def fused_encoder_from_angles():
        mapped_intensity, mapped_polar = measurement_mapping()
        return model.encode(mapped_intensity[None], mapped_polar[None])

    def full_model_from_angles():
        mapped_intensity, mapped_polar = measurement_mapping()
        return model(mapped_intensity[None], mapped_polar[None])

    results = {}
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for name, function in (
            ("measurement_mapping", measurement_mapping),
            ("backbone_only", backbone_only),
            ("adapter_only", adapter_only),
            ("input_head_from_angles", input_head_from_angles),
            ("fused_encoder", encoder),
            ("fused_encoder_from_angles", fused_encoder_from_angles),
            ("full_restoration_pilot", full_model),
            ("full_restoration_from_angles", full_model_from_angles),
        ):
            torch.cuda.reset_peak_memory_stats()
            results[name] = timed(function, warmup=args.warmup, iterations=args.iterations)
            results[name]["peak_gpu_memory_bytes"] = int(torch.cuda.max_memory_allocated())

    output = {
        "experiment": "polar-feature-head-native-resolution-benchmark-v1",
        "checkpoint": str(args.checkpoint),
        "checkpoint_step": int(checkpoint["step"]),
        "mode": args.mode,
        "backbone": config["backbone"],
        "resolution": [args.height, args.width],
        "precision": "bfloat16 autocast",
        "batch_size": 1,
        "gpu": torch.cuda.get_device_name(),
        "concurrent_gpu_processes": torch.cuda.list_gpu_processes(),
        "warmup": args.warmup,
        "iterations": args.iterations,
        "parameters": {
            "total": sum(parameter.numel() for parameter in model.parameters()),
            "backbone": sum(parameter.numel() for parameter in model.backbone.parameters()),
            "adapter": sum(parameter.numel() for parameter in model.adapter.parameters()),
            "head": sum(parameter.numel() for parameter in model.head.parameters()),
        },
        "timing": results,
        "claim_boundary": (
            "CUDA kernel latency on one GPU with synthetic resident four-angle tensors. The *_from_angles rows include "
            "four-angle averaging and representation construction, but exclude camera I/O, image decoding, host-to-device "
            "transfer, and downstream application logic. Concurrent GPU processes are recorded; full deployment latency "
            "must be measured separately."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(output["timing"], indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
