"""Audit helpers for complete encoder freezing and nested data fractions."""

from __future__ import annotations

import hashlib
import io
import random
from collections.abc import Mapping, Sequence

import torch


def state_dict_sha256(module: torch.nn.Module) -> str:
    buffer = io.BytesIO()
    state = {key: value.detach().cpu().contiguous() for key, value in module.state_dict().items()}
    torch.save(state, buffer)
    return hashlib.sha256(buffer.getvalue()).hexdigest()


def freeze_module(module: torch.nn.Module) -> None:
    module.eval()
    for parameter in module.parameters():
        parameter.requires_grad = False


def parameter_counts(modules: Mapping[str, torch.nn.Module]) -> dict[str, dict[str, int]]:
    return {
        name: {
            "total": int(sum(parameter.numel() for parameter in module.parameters())),
            "trainable": int(
                sum(parameter.numel() for parameter in module.parameters() if parameter.requires_grad)
            ),
        }
        for name, module in modules.items()
    }


def nested_scene_fractions(
    scene_ids: Sequence[str],
    fractions: Sequence[float],
    *,
    seed: int,
) -> dict[str, list[str]]:
    scenes = sorted(set(scene_ids))
    rng = random.Random(seed)
    rng.shuffle(scenes)
    output = {}
    previous: set[str] = set()
    for fraction in sorted(float(value) for value in fractions):
        count = max(1, min(len(scenes), int(round(fraction * len(scenes)))))
        selected = set(scenes[:count])
        if not previous.issubset(selected):
            raise RuntimeError("Fractions are not nested")
        output[f"{fraction:.4f}"] = sorted(selected)
        previous = selected
    return output
