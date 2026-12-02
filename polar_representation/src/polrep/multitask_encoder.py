"""Exploratory shared polarization encoders with post-encoder task conditioning."""

from __future__ import annotations

from collections.abc import Sequence

import torch
from torch import nn

from polrep.pilot import (
    IMAGENET_MEAN,
    IMAGENET_STD,
    PolarPyramidAdapter,
    normalized_qu,
)


TASKS = ("glass", "normal")
VARIANTS = ("M0_separate", "M1_shared_early", "M2_shared_dual", "M3_shared_conditioned")


def normalized_stokes_representation(angle_images: torch.Tensor) -> torch.Tensor:
    """Map four RGB analyzer images to the shared 12-channel q/u/DoLP/zero form."""

    q, u = normalized_qu(angle_images)
    dolp = torch.sqrt(q.square() + u.square()).clamp(0, 1)
    return torch.cat((q, u, dolp, torch.zeros_like(dolp)), dim=-3)


def identity_conv(channels: int) -> nn.Conv2d:
    layer = nn.Conv2d(channels, channels, 1, bias=False)
    with torch.no_grad():
        layer.weight.zero_()
        for index in range(channels):
            layer.weight[index, index, 0, 0] = 1.0
    return layer


class TaskConditioner(nn.Module):
    def __init__(self, channels: Sequence[int], tasks: Sequence[str]) -> None:
        super().__init__()
        self.tasks = tuple(tasks)
        self.offsets = []
        offset = 0
        for value in channels:
            self.offsets.append((offset, offset + 2 * value, value))
            offset += 2 * value
        self.embedding = nn.Embedding(len(self.tasks), offset)
        nn.init.zeros_(self.embedding.weight)

    def forward(self, features: tuple[torch.Tensor, ...], task: str) -> tuple[torch.Tensor, ...]:
        index = self.tasks.index(task)
        values = self.embedding.weight[index]
        output = []
        for feature, (start, end, channels) in zip(features, self.offsets):
            gamma, beta = values[start:end].split(channels)
            output.append(
                feature * (1.0 + gamma.view(1, -1, 1, 1))
                + beta.view(1, -1, 1, 1)
            )
        return tuple(output)


class MultiScaleRestorationHead(nn.Module):
    """Small residual RGB decoder for an auxiliary restoration task."""

    def __init__(self, channels: Sequence[int], width: int = 64) -> None:
        super().__init__()
        self.projections = nn.ModuleList(
            [nn.Conv2d(value, width, 1) for value in channels]
        )
        self.fuse = nn.Sequential(
            nn.Conv2d(width * len(channels), width, 3, padding=1),
            nn.GELU(),
            nn.Conv2d(width, 3, 1),
        )
        nn.init.zeros_(self.fuse[-1].weight)
        nn.init.zeros_(self.fuse[-1].bias)
        self.residual_scale = nn.Parameter(torch.tensor(0.1))

    def forward(
        self,
        features: tuple[torch.Tensor, ...],
        intensity: torch.Tensor,
        size: tuple[int, int],
    ) -> torch.Tensor:
        target = features[0].shape[-2:]
        projected = [
            torch.nn.functional.interpolate(
                layer(feature), target, mode="bilinear", align_corners=False
            )
            for layer, feature in zip(self.projections, features)
        ]
        residual = torch.nn.functional.interpolate(
            self.fuse(torch.cat(projected, dim=1)),
            size,
            mode="bilinear",
            align_corners=False,
        )
        base = torch.nn.functional.interpolate(
            intensity, size, mode="bilinear", align_corners=False
        )
        return (base + self.residual_scale * torch.tanh(residual)).clamp(0, 1)


class EarlyFusionCore(nn.Module):
    def __init__(self, pretrained_name: str, tasks: Sequence[str]) -> None:
        super().__init__()
        from transformers import SegformerModel

        self.backbone = SegformerModel.from_pretrained(pretrained_name)
        self.measurement_maps = nn.ModuleDict({task: identity_conv(12) for task in tasks})
        self.polar_to_rgb = nn.Conv2d(12, 3, 3, padding=1, bias=False)
        nn.init.zeros_(self.polar_to_rgb.weight)
        self.polar_scale = nn.Parameter(torch.tensor(0.1))
        self.channels = tuple(int(value) for value in self.backbone.config.hidden_sizes)
        self.register_buffer("image_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("image_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1), persistent=False)

    def forward(self, intensity: torch.Tensor, polar: torch.Tensor, task: str) -> tuple[torch.Tensor, ...]:
        mapped = self.measurement_maps[task](polar)
        fused = (intensity + self.polar_scale * torch.tanh(self.polar_to_rgb(mapped))).clamp(0, 1)
        normalized = (fused - self.image_mean) / self.image_std
        return tuple(
            self.backbone(normalized, output_hidden_states=True, return_dict=True).hidden_states
        )


class DualFusionCore(nn.Module):
    def __init__(
        self,
        pretrained_name: str,
        tasks: Sequence[str],
        *,
        conditioned: bool,
    ) -> None:
        super().__init__()
        from transformers import SegformerModel

        self.backbone = SegformerModel.from_pretrained(pretrained_name)
        self.channels = tuple(int(value) for value in self.backbone.config.hidden_sizes)
        self.measurement_maps = nn.ModuleDict({task: identity_conv(12) for task in tasks})
        self.polar_encoder = PolarPyramidAdapter(channels=self.channels)
        self.fusion_scale = nn.Parameter(torch.full((len(self.channels),), 0.1))
        self.conditioner = TaskConditioner(self.channels, tasks) if conditioned else None
        self.register_buffer("image_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("image_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1), persistent=False)

    def forward(self, intensity: torch.Tensor, polar: torch.Tensor, task: str) -> tuple[torch.Tensor, ...]:
        normalized = (intensity - self.image_mean) / self.image_std
        visual = self.backbone(normalized, output_hidden_states=True, return_dict=True).hidden_states
        mapped = self.measurement_maps[task](polar)
        polarization = self.polar_encoder(mapped)
        fused = tuple(
            base + scale * extra
            for base, extra, scale in zip(visual, polarization, self.fusion_scale)
        )
        if self.conditioner is not None:
            fused = self.conditioner(fused, task)
        return tuple(fused)


class MultiTaskEncoder(nn.Module):
    def __init__(
        self,
        variant: str,
        pretrained_name: str = "nvidia/mit-b0",
        tasks: Sequence[str] = TASKS,
    ) -> None:
        super().__init__()
        if variant not in VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")
        self.variant = variant
        self.tasks = tuple(tasks)
        if variant == "M0_separate":
            self.cores = nn.ModuleDict(
                {
                    task: DualFusionCore(pretrained_name, (task,), conditioned=False)
                    for task in self.tasks
                }
            )
            self.core = None
            self.channels = next(iter(self.cores.values())).channels
        elif variant == "M1_shared_early":
            self.cores = None
            self.core = EarlyFusionCore(pretrained_name, self.tasks)
            self.channels = self.core.channels
        else:
            self.cores = None
            self.core = DualFusionCore(
                pretrained_name,
                self.tasks,
                conditioned=variant == "M3_shared_conditioned",
            )
            self.channels = self.core.channels

    def encode(self, intensity: torch.Tensor, polar: torch.Tensor, task: str) -> tuple[torch.Tensor, ...]:
        if task not in self.tasks:
            raise ValueError(task)
        if self.cores is not None:
            return self.cores[task](intensity, polar, task)
        assert self.core is not None
        return self.core(intensity, polar, task)

    def backbone_parameters(self) -> list[nn.Parameter]:
        if self.cores is not None:
            return [parameter for core in self.cores.values() for parameter in core.backbone.parameters()]
        assert self.core is not None
        return list(self.core.backbone.parameters())

    def new_parameters(self) -> list[nn.Parameter]:
        backbone_ids = {id(parameter) for parameter in self.backbone_parameters()}
        return [parameter for parameter in self.parameters() if id(parameter) not in backbone_ids]

    def active_encoder_parameters(self, task: str) -> int:
        """Parameters needed in memory when serving one task."""

        if task not in self.tasks:
            raise ValueError(task)
        if self.cores is not None:
            return sum(parameter.numel() for parameter in self.cores[task].parameters())
        return sum(parameter.numel() for parameter in self.parameters())

    def task_specific_parameters(self, task: str) -> int:
        """Encoder parameters that cannot be shared with another task."""

        if task not in self.tasks:
            raise ValueError(task)
        if self.cores is not None:
            return self.active_encoder_parameters(task)
        assert self.core is not None
        count = sum(
            parameter.numel()
            for parameter in self.core.measurement_maps[task].parameters()
        )
        conditioner = getattr(self.core, "conditioner", None)
        if conditioner is not None:
            count += int(conditioner.embedding.embedding_dim)
        return count

    def parameter_report(self) -> dict[str, int | dict[str, int]]:
        total = sum(parameter.numel() for parameter in self.parameters())
        backbone = sum(parameter.numel() for parameter in self.backbone_parameters())
        measurement = sum(
            parameter.numel()
            for name, parameter in self.named_parameters()
            if "measurement_maps" in name
        )
        conditioning = sum(
            parameter.numel()
            for name, parameter in self.named_parameters()
            if "conditioner" in name
        )
        task_specific = {
            task: self.task_specific_parameters(task) for task in self.tasks
        }
        active = {task: self.active_encoder_parameters(task) for task in self.tasks}
        shared = 0 if self.cores is not None else total - sum(task_specific.values())
        return {
            "encoder_total": total,
            "backbone": backbone,
            "measurement_maps": measurement,
            "task_conditioning": conditioning,
            "new_encoder_parameters": total - backbone,
            "shared_encoder": shared,
            "task_specific_encoder": task_specific,
            "active_encoder_by_task": active,
        }
