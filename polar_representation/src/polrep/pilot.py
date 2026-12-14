"""Lightweight MiT-B0 source-task pilot with capacity-matched inputs."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image
import torch
from torch import nn
import torch.nn.functional as F


IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
PIL_KINDS = ("000", "045", "090", "135")


def load_rgb_tensor(path: Path) -> torch.Tensor:
    array = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(array).permute(2, 0, 1)


def normalized_qu(angle_images: torch.Tensor, epsilon: float = 1e-4) -> tuple[torch.Tensor, torch.Tensor]:
    """Return RGB-wise normalized linear Stokes Q and U in approximately [-1, 1]."""

    if angle_images.shape[-4:-3] != (4,):
        raise ValueError(f"Expected [...,4,3,H,W] angle tensor, got {tuple(angle_images.shape)}")
    i0, i45, i90, i135 = angle_images.unbind(dim=-4)
    s0 = 0.5 * (i0 + i45 + i90 + i135)
    q = (i0 - i90) / torch.clamp(s0, min=epsilon)
    u = (i45 - i135) / torch.clamp(s0, min=epsilon)
    return q.clamp(-1, 1), u.clamp(-1, 1)


def capacity_matched_representation(
    mode: str,
    angle_images: torch.Tensor,
    intensity: torch.Tensor,
    *,
    donor_angles: torch.Tensor | None = None,
    noise_sigma: float = 0.1,
    generator: torch.Generator | None = None,
) -> torch.Tensor:
    """Build a fixed 12-channel adapter input for C0--C7 controls."""

    if mode == "C0_s0":
        return torch.zeros_like(angle_images.flatten(-4, -3))
    if mode == "C1_repeat":
        return (2.0 * intensity - 1.0).repeat_interleave(4, dim=-3)
    if mode == "C6_raw4":
        return 2.0 * angle_images.flatten(-4, -3) - 1.0
    q, u = normalized_qu(angle_images)
    if mode == "C2_noise":
        noise = torch.randn(q.shape, dtype=q.dtype, device=q.device, generator=generator) * noise_sigma
        return torch.cat([noise, torch.randn(q.shape, dtype=q.dtype, device=q.device, generator=generator) * noise_sigma, torch.zeros_like(q), torch.zeros_like(q)], dim=-3)
    if mode == "C3_shuffle":
        if donor_angles is None:
            raise ValueError("C3_shuffle requires donor angles")
        donor_q, donor_u = normalized_qu(donor_angles)
        return torch.cat([donor_q, donor_u, torch.zeros_like(donor_q), torch.zeros_like(donor_u)], dim=-3)
    if mode == "C4_cycle":
        # A +45 degree analyzer-coordinate shift: (Q,U) -> (U,-Q).
        return torch.cat([u, -q, torch.zeros_like(q), torch.zeros_like(u)], dim=-3)
    if mode == "C4b_illegal":
        i0, i45, i90, i135 = angle_images.unbind(dim=-4)
        s0 = 0.5 * (i0 + i45 + i90 + i135)
        wrong_q = ((i0 - i45) / torch.clamp(s0, min=1e-4)).clamp(-1, 1)
        wrong_u = ((i90 - i135) / torch.clamp(s0, min=1e-4)).clamp(-1, 1)
        return torch.cat([wrong_q, wrong_u, torch.zeros_like(wrong_q), torch.zeros_like(wrong_u)], dim=-3)
    if mode == "C5_qu":
        return torch.cat([q, u, torch.zeros_like(q), torch.zeros_like(u)], dim=-3)
    if mode == "C7_dolp_cossin":
        dolp = torch.sqrt(q.square() + u.square()).clamp(0, 1)
        valid = dolp > 1e-4
        cos2 = torch.where(valid, q / torch.clamp(dolp, min=1e-4), torch.zeros_like(q))
        sin2 = torch.where(valid, u / torch.clamp(dolp, min=1e-4), torch.zeros_like(u))
        return torch.cat([dolp, cos2, sin2, torch.zeros_like(dolp)], dim=-3)
    if mode == "C8_qu_valid":
        i0, i45, i90, i135 = angle_images.unbind(dim=-4)
        s0 = 0.5 * (i0 + i45 + i90 + i135)
        dolp = torch.sqrt(q.square() + u.square())
        saturated = torch.stack((i0, i45, i90, i135), dim=-4).amax(dim=-4) >= 0.995
        valid = ((s0 >= 0.05) & (~saturated) & (dolp <= 1.05)).to(q.dtype)
        quality = torch.clamp(0.5 * s0, 0.0, 1.0)
        return torch.cat([q, u, valid, quality], dim=-3)
    raise ValueError(f"Unknown representation mode: {mode}")


def _group_norm(channels: int) -> nn.GroupNorm:
    groups = min(8, channels)
    while channels % groups:
        groups -= 1
    return nn.GroupNorm(groups, channels)


class PolarPyramidAdapter(nn.Module):
    """Small convolutional pyramid matching MiT-B0's four feature scales."""

    def __init__(
        self,
        in_channels: int = 12,
        channels: Sequence[int] = (32, 64, 160, 256),
        internal_channels: Sequence[int] | None = None,
    ) -> None:
        super().__init__()
        output_channels = tuple(channels)
        hidden_channels = tuple(internal_channels or output_channels)
        if len(output_channels) != len(hidden_channels):
            raise ValueError("Adapter output and internal pyramids must have equal depth")
        blocks = []
        previous = in_channels
        for index, current in enumerate(hidden_channels):
            stride = 4 if index == 0 else 2
            kernel = 7 if index == 0 else 3
            padding = kernel // 2
            blocks.append(
                nn.Sequential(
                    nn.Conv2d(previous, current, kernel, stride=stride, padding=padding, bias=False),
                    _group_norm(current),
                    nn.GELU(),
                    nn.Conv2d(current, current, 3, padding=1, bias=False),
                    _group_norm(current),
                    nn.GELU(),
                )
            )
            previous = current
        self.blocks = nn.ModuleList(blocks)
        self.projections = nn.ModuleList(
            [
                nn.Identity() if hidden == output else nn.Conv2d(hidden, output, 1, bias=False)
                for hidden, output in zip(hidden_channels, output_channels)
            ]
        )

    def embed_patches(self, values: torch.Tensor) -> torch.Tensor:
        """Shared first stride-four embedding, before illumination aggregation."""

        for index in range(3):
            values = self.blocks[0][index](values)
        return values

    def forward_from_patches(self, values: torch.Tensor) -> tuple[torch.Tensor, ...]:
        for index in range(3, len(self.blocks[0])):
            values = self.blocks[0][index](values)
        outputs = [self.projections[0](values)]
        for block, projection in zip(self.blocks[1:], self.projections[1:]):
            values = block(values)
            outputs.append(projection(values))
        return tuple(outputs)

    def forward(self, values: torch.Tensor) -> tuple[torch.Tensor, ...]:
        return self.forward_from_patches(self.embed_patches(values))


class MultiScaleRestorationHead(nn.Module):
    def __init__(
        self,
        feature_channels: Sequence[int] = (32, 64, 160, 256),
        width: int = 64,
        residual_scale: float = 0.25,
    ) -> None:
        super().__init__()
        self.residual_scale = float(residual_scale)
        self.projections = nn.ModuleList([nn.Conv2d(channels, width, 1) for channels in feature_channels])
        self.fuse = nn.Sequential(
            nn.Conv2d(width * len(feature_channels), width * 2, 3, padding=1),
            nn.GELU(),
            nn.Conv2d(width * 2, width, 3, padding=1),
            nn.GELU(),
            nn.Conv2d(width, 3, 3, padding=1),
        )
        nn.init.zeros_(self.fuse[-1].weight)
        nn.init.zeros_(self.fuse[-1].bias)

    def forward(self, features: Sequence[torch.Tensor], output_size: tuple[int, int]) -> torch.Tensor:
        target_size = features[0].shape[-2:]
        projected = [
            F.interpolate(layer(feature), size=target_size, mode="bilinear", align_corners=False)
            for layer, feature in zip(self.projections, features)
        ]
        prediction = self.fuse(torch.cat(projected, dim=1))
        prediction = F.interpolate(prediction, size=output_size, mode="bilinear", align_corners=False)
        return self.residual_scale * torch.tanh(prediction)


class MitB0PolarRestoration(nn.Module):
    """ImageNet MiT-B0 intensity encoder plus a fixed-capacity polar adapter."""

    def __init__(
        self,
        pretrained_name: str = "nvidia/mit-b0",
        *,
        pretrained: bool = True,
        residual_scale: float = 0.25,
    ) -> None:
        super().__init__()
        from transformers import SegformerConfig, SegformerModel

        if pretrained:
            self.backbone = SegformerModel.from_pretrained(pretrained_name)
        else:
            self.backbone = SegformerModel(SegformerConfig.from_pretrained(pretrained_name))
        channels = tuple(int(value) for value in self.backbone.config.hidden_sizes)
        self.adapter = PolarPyramidAdapter(channels=channels)
        self.fusion_scale = nn.Parameter(torch.full((len(channels),), 0.1))
        self.head = MultiScaleRestorationHead(channels, residual_scale=residual_scale)
        self.register_buffer("image_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("image_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1), persistent=False)

    def encode(self, intensity: torch.Tensor, polar: torch.Tensor) -> tuple[torch.Tensor, ...]:
        normalized = (intensity - self.image_mean) / self.image_std
        hidden = self.backbone(normalized, output_hidden_states=True, return_dict=True).hidden_states
        adapted = self.adapter(polar)
        return tuple(base + scale * extra for base, extra, scale in zip(hidden, adapted, self.fusion_scale))

    def forward(self, intensity: torch.Tensor, polar: torch.Tensor) -> torch.Tensor:
        features = self.encode(intensity, polar)
        residual = self.head(features, intensity.shape[-2:])
        # A fixed, parameter-free intensity identity establishes the S0/RGB
        # baseline. All learned task corrections still originate in encoded
        # features; every attribution control uses the same identity path.
        return (intensity + residual).clamp(0, 1)


class DinoV3ConvNextPolarRestoration(nn.Module):
    """Frozen DINOv3 ConvNeXt pyramid with the same polar interface and head."""

    def __init__(
        self,
        pretrained_name: str = "convnext_tiny.dinov3_lvd1689m",
        *,
        pretrained: bool = True,
        residual_scale: float = 0.1,
    ) -> None:
        super().__init__()
        import timm

        self.backbone = timm.create_model(pretrained_name, pretrained=pretrained, features_only=True)
        channels = tuple(int(value) for value in self.backbone.feature_info.channels())
        self.adapter = PolarPyramidAdapter(
            channels=channels,
            internal_channels=(32, 64, 128, 256),
        )
        self.fusion_scale = nn.Parameter(torch.full((len(channels),), 0.1))
        self.head = MultiScaleRestorationHead(channels, residual_scale=residual_scale)
        self.register_buffer("image_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("image_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1), persistent=False)

    def encode(self, intensity: torch.Tensor, polar: torch.Tensor) -> tuple[torch.Tensor, ...]:
        hidden = self.backbone((intensity - self.image_mean) / self.image_std)
        adapted = self.adapter(polar)
        aligned = (
            F.interpolate(extra, size=base.shape[-2:], mode="bilinear", align_corners=False)
            if extra.shape[-2:] != base.shape[-2:]
            else extra
            for base, extra in zip(hidden, adapted)
        )
        return tuple(base + scale * extra for base, extra, scale in zip(hidden, aligned, self.fusion_scale))

    def forward(self, intensity: torch.Tensor, polar: torch.Tensor) -> torch.Tensor:
        residual = self.head(self.encode(intensity, polar), intensity.shape[-2:])
        return (intensity + residual).clamp(0, 1)


@dataclass(frozen=True)
class PilotRecord:
    subset: str
    scene: str
    capture_id: str
    paths: dict[str, Path]
    target: Path
    donor_paths: dict[str, Path] | None = None
    is_clean: bool = False


@lru_cache(maxsize=96)
def _cached_rgb_array(path: str) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


class PolaRGBPilotDataset(torch.utils.data.Dataset):
    """Random aligned patches with scene-preserving shuffled-polar controls."""

    def __init__(
        self,
        records: Sequence[PilotRecord],
        *,
        mode: str,
        patch_size: int,
        noise_sigma: float,
    ) -> None:
        self.records = list(records)
        self.mode = mode
        self.patch_size = int(patch_size)
        self.noise_sigma = float(noise_sigma)

    def __len__(self) -> int:
        return len(self.records)

    @staticmethod
    def _tensor(path: Path, *, cache: bool = False) -> torch.Tensor:
        array = _cached_rgb_array(str(path)) if cache else np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
        return torch.from_numpy(np.array(array, copy=True)).permute(2, 0, 1).float().div_(255.0)

    def __getitem__(self, index: int) -> dict[str, object]:
        record = self.records[index]
        rgb = self._tensor(record.paths["rgb"])
        angles = torch.stack([self._tensor(record.paths[kind]) for kind in PIL_KINDS])
        target = self._tensor(record.target, cache=True)
        donor = None
        if self.mode == "C3_shuffle":
            if record.donor_paths is None:
                raise RuntimeError("Shuffled control lacks a donor")
            donor = torch.stack([self._tensor(record.donor_paths[kind]) for kind in PIL_KINDS])
        height, width = rgb.shape[-2:]
        if height < self.patch_size or width < self.patch_size:
            raise ValueError(f"Patch {self.patch_size} exceeds image size {(height, width)}")
        top = int(torch.randint(0, height - self.patch_size + 1, ()).item())
        left = int(torch.randint(0, width - self.patch_size + 1, ()).item())
        selection = (..., slice(top, top + self.patch_size), slice(left, left + self.patch_size))
        rgb, angles, target = rgb[selection], angles[selection], target[selection]
        if donor is not None:
            donor = donor[selection]
        polar = capacity_matched_representation(
            self.mode,
            angles,
            rgb,
            donor_angles=donor,
            noise_sigma=self.noise_sigma,
        )
        return {
            "intensity": rgb,
            "polar": polar,
            "target": target,
            "scene": record.scene,
            "capture_id": record.capture_id,
            "is_clean": record.is_clean,
        }
