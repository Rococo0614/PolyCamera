#!/usr/bin/env python3
"""Exercise complete-freeze hashes, head-only gradients and nested fractions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch

from polrep.frozen_transfer import (
    freeze_module,
    nested_scene_fractions,
    parameter_counts,
    state_dict_sha256,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    torch.manual_seed(args.seed)
    encoder = torch.nn.Sequential(
        torch.nn.Conv2d(3, 8, 3, padding=1),
        torch.nn.GroupNorm(2, 8),
        torch.nn.GELU(),
        torch.nn.Conv2d(8, 8, 3, padding=1),
    )
    head = torch.nn.Conv2d(8, 3, 1)
    freeze_module(encoder)
    before = state_dict_sha256(encoder)
    optimizer = torch.optim.AdamW(head.parameters(), lr=1e-3)
    image = torch.rand(4, 3, 32, 32)
    target = torch.rand(4, 3, 32, 32)
    with torch.no_grad():
        feature = encoder(image)
    prediction = head(feature)
    loss = torch.nn.functional.l1_loss(prediction, target)
    loss.backward()
    optimizer.step()
    after = state_dict_sha256(encoder)
    result = {
        "experiment": "complete-frozen-transfer-harness-smoke-v1",
        "seed": args.seed,
        "encoder_sha256_before": before,
        "encoder_sha256_after": after,
        "encoder_unchanged": before == after,
        "encoder_gradients_all_none": all(
            parameter.grad is None for parameter in encoder.parameters()
        ),
        "parameter_counts": parameter_counts({"encoder": encoder, "head": head}),
        "nested_scene_fractions": nested_scene_fractions(
            [f"scene-{index:03d}" for index in range(100)],
            (0.01, 0.05, 0.1, 0.25, 1.0),
            seed=args.seed,
        ),
        "claim_boundary": "Software contract smoke only. It provides no evidence that the eventual geometry representation transfers to a real target task.",
    }
    if not result["encoder_unchanged"] or not result["encoder_gradients_all_none"]:
        raise RuntimeError("Complete-freeze contract failed")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
