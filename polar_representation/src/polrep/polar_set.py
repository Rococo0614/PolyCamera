"""Registered illumination-frame sets and spatial, permutation-invariant pooling.

K counts captured frames. L counts lights contributing to each frame; a frame
illuminated by several lights is still one observation. All spatial samples in
a set must refer to the same registered camera view and radiometric scale.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite, pi, sqrt

import torch
from torch import nn
import torch.nn.functional as F

from .polar_input import PolarimetricBatch


def _binary_mask(mask: torch.Tensor, shape: tuple[int, ...], name: str) -> torch.Tensor:
    if mask.shape != shape or not bool(torch.isfinite(mask).all()):
        raise ValueError(f"{name} must be finite and have shape {shape}")
    if bool(((mask != 0) & (mask != 1)).any()):
        raise ValueError(f"{name} must mark presence with boolean or 0/1 values")
    return mask.bool()


def light_directions_from_angles_deg(theta: torch.Tensor, phi: torch.Tensor) -> torch.Tensor:
    """Nominal point-to-light unit vectors; theta is measured from camera +Z.

    Camera +X is image-right and +Y image-down. These nominal directions at a
    calibrated reference point are not per-pixel near-field incident rays.
    Encoding Cartesian vectors avoids a discontinuity at phi=0/360 degrees.
    """

    theta, phi = torch.broadcast_tensors(theta, phi)
    if not bool(torch.isfinite(theta).all() & torch.isfinite(phi).all()):
        raise ValueError("Light angles must be finite")
    theta, phi = theta.deg2rad(), phi.deg2rad()
    return torch.stack((theta.sin() * phi.cos(), theta.sin() * phi.sin(), theta.cos()), dim=-1)


@dataclass(frozen=True)
class IlluminationMetadata:
    """A possibly partial light list for every captured frame.

    light_mask/known masks: [B,K,L], directions/positions: [B,K,L,3],
    intensities: [B,K,L]. Positions are in camera-frame metres. Strengths use
    one calibrated nonnegative scale shared across a set. Every supplied field
    requires an explicit known mask; unknown values may be NaN and are ignored.
    """

    light_mask: torch.Tensor
    directions: torch.Tensor | None = None
    direction_known: torch.Tensor | None = None
    intensities: torch.Tensor | None = None
    intensity_known: torch.Tensor | None = None
    positions: torch.Tensor | None = None
    position_known: torch.Tensor | None = None

    def __post_init__(self) -> None:
        if self.light_mask.ndim != 3 or min(self.light_mask.shape) < 1:
            raise ValueError("Expected light presence [B,K,L] with nonempty axes")
        shape = tuple(self.light_mask.shape)
        present = _binary_mask(self.light_mask, shape, "Light mask")
        object.__setattr__(self, "light_mask", present)
        fields = (("directions", "direction_known", True), ("intensities", "intensity_known", False),
                  ("positions", "position_known", True))
        for name, mask_name, vector in fields:
            value, known = getattr(self, name), getattr(self, mask_name)
            if value is not None:
                expected = (*shape, 3) if vector else shape
                if value.shape != expected:
                    raise ValueError(f"Unexpected {name} shape")
                if not value.is_floating_point() or value.device != present.device:
                    raise ValueError(f"{name} must be floating point on the light-mask device")
                if known is None:
                    raise ValueError(f"Supplied {name} require an explicit {mask_name} mask")
            known = torch.zeros_like(present) if known is None else _binary_mask(known, shape, mask_name)
            if known.device != present.device:
                raise ValueError("Light known masks must share the light-mask device")
            known = known & present
            object.__setattr__(self, mask_name, known)
            if value is None:
                if bool(known.any()):
                    raise ValueError(f"Known {name} need supplied values")
                continue
            finite = torch.isfinite(value).all(dim=-1) if vector else torch.isfinite(value)
            if bool((known & ~finite).any()):
                raise ValueError(f"Known {name} must be finite")
            if name == "directions":
                safe = torch.where(known[..., None], value, torch.zeros_like(value))
                if bool((known & (safe.float().norm(dim=-1) < 1e-8)).any()):
                    raise ValueError("Known light directions must be nonzero")
            elif name == "intensities" and bool((known & (value < 0)).any()):
                raise ValueError("Known light strengths must be nonnegative")

    @classmethod
    def unknown(cls, batch_size: int, frames: int, *, device=None) -> IlluminationMetadata:
        """One unknown-condition placeholder, not a claim of one physical lamp."""

        return cls(torch.ones(batch_size, frames, 1, dtype=torch.bool, device=device))

    def to(self, *args, **kwargs) -> IlluminationMetadata:
        names = ("light_mask", "directions", "direction_known", "intensities", "intensity_known",
                 "positions", "position_known")
        return IlluminationMetadata(**{
            name: None if getattr(self, name) is None else getattr(self, name).to(*args, **kwargs)
            for name in names
        })


@dataclass(frozen=True)
class PolarimetricFrameSet:
    """Padded slots of canonical [B,...] observations, with per-sample lengths.

    Keeping batches separately preserves each frame's analyzer calibration,
    covariance and raw measurements. frame_mask [B,K] describes capture
    presence, not quality. Empty samples are rejected; missing pixels remain
    represented by the observation masks within each batch.
    """

    frames: tuple[PolarimetricBatch, ...]
    frame_mask: torch.Tensor | None = None
    illumination: IlluminationMetadata | None = None

    def __post_init__(self) -> None:
        frames = tuple(self.frames)
        if not frames:
            raise ValueError("An illumination set needs at least one frame slot")
        object.__setattr__(self, "frames", frames)
        first = frames[0].appearance
        if first.ndim != 4 or first.shape[1] != 3 or first.shape[0] < 1:
            raise ValueError("Canonical frame appearance must have shape [B,3,H,W]")
        for frame in frames:
            image = frame.appearance
            if image.shape != first.shape or image.dtype != first.dtype or image.device != first.device:
                raise ValueError("Set frames must share batch, registered spatial shape, device and dtype")
            if not bool(torch.isfinite(image).all()):
                raise ValueError("Canonical frame appearance must be finite")
        shape = (first.shape[0], len(frames))
        mask = torch.ones(shape, dtype=torch.bool, device=first.device) if self.frame_mask is None else self.frame_mask
        mask = _binary_mask(mask, shape, "Frame mask").to(device=first.device)
        if bool((~mask.any(dim=1)).any()):
            raise ValueError("Each sample needs at least one captured frame; empty sets are unsupported")
        object.__setattr__(self, "frame_mask", mask)
        if self.illumination is not None and self.illumination.light_mask.shape[:2] != shape:
            raise ValueError("Light metadata must match the frame set's [B,K] axes")

    @property
    def batch_size(self) -> int:
        return self.frames[0].appearance.shape[0]

    @property
    def num_frames(self) -> int:
        return len(self.frames)

    @property
    def image_size(self) -> tuple[int, int]:
        return tuple(self.frames[0].appearance.shape[-2:])

    def observed_frame(self, index: int) -> PolarimetricBatch:
        """Mask padded captures before either feature extraction or physics."""

        frame = self.frames[index]
        valid = self.frame_mask[:, index, None, None, None]
        observation = frame.analyzers
        if observation is not None:
            observation = replace(observation, mask=observation.mask * valid[:, None])
        return replace(
            frame,
            appearance=torch.where(valid, frame.appearance, torch.zeros_like(frame.appearance)),
            appearance_mask=frame.appearance_support() * valid,
            stokes_mask=frame.stokes_mask * valid[:, None],
            degree_mask=frame.degree_mask * valid,
            fit_residual=torch.where(valid, frame.fit_residual, torch.zeros_like(frame.fit_residual)),
            analyzers=observation,
        )

    def to(self, *args, **kwargs) -> PolarimetricFrameSet:
        return PolarimetricFrameSet(
            tuple(frame.to(*args, **kwargs) for frame in self.frames),
            self.frame_mask.to(*args, **kwargs),
            None if self.illumination is None else self.illumination.to(*args, **kwargs),
        )


class LightMetadataEncoder(nn.Module):
    """Fourier direction/position encoding with a learned UNKNOWN_LIGHT vector.

    The light-list reduction is also permutation invariant. Unknown individual
    strengths are never treated as calibrated zero power. Total strength is
    encoded only when every listed, present light has a measured strength.
    """

    def __init__(self, width: int, *, fourier_bands: int = 4, position_scale: float = 1.0,
                 intensity_scale: float = 1.0) -> None:
        super().__init__()
        if width < 1 or fourier_bands < 1 or not isfinite(position_scale) or not isfinite(intensity_scale) or position_scale <= 0 or intensity_scale <= 0:
            raise ValueError("Light encoding dimensions and calibration scales must be positive")
        self.width = width
        self.position_scale = float(position_scale)
        self.intensity_scale = float(intensity_scale)
        self.register_buffer("frequencies", 2.0 ** torch.arange(fourier_bands), persistent=False)
        self.input_dim = 2 * (3 + 6 * fourier_bands) + 4
        self.light_mlp = nn.Sequential(nn.Linear(self.input_dim, width), nn.GELU(), nn.Linear(width, width))
        self.total_strength = nn.Linear(2, width, bias=False)
        self.unknown_light = nn.Parameter(torch.empty(width))
        nn.init.normal_(self.unknown_light, std=0.02)

    def _fourier(self, values: torch.Tensor) -> torch.Tensor:
        phase = pi * values[..., None] * self.frequencies.to(values)
        return torch.cat((values, phase.sin().flatten(-2), phase.cos().flatten(-2)), dim=-1)

    def forward(self, metadata: IlluminationMetadata | None, batch_size: int, frames: int,
                reference: torch.Tensor) -> torch.Tensor:
        metadata = IlluminationMetadata.unknown(batch_size, frames, device=reference.device) if metadata is None else metadata
        if metadata.light_mask.shape[:2] != (batch_size, frames):
            raise ValueError("Light metadata must match [B,K]")
        with torch.autocast(device_type=reference.device.type, enabled=False):
            metadata = metadata.to(device=reference.device, dtype=torch.float32)
            shape = tuple(metadata.light_mask.shape)

            def safe_field(name: str, known: torch.Tensor, *, vector: bool) -> torch.Tensor:
                value = getattr(metadata, name)
                if value is None:
                    return torch.zeros((*shape, 3) if vector else shape, device=reference.device)
                return torch.where(known[..., None] if vector else known, value, torch.zeros_like(value))

            dk, ik, pk = metadata.direction_known, metadata.intensity_known, metadata.position_known
            direction = F.normalize(safe_field("directions", dk, vector=True), dim=-1)
            position = safe_field("positions", pk, vector=True) / self.position_scale
            intensity = safe_field("intensities", ik, vector=False)
            inputs = torch.cat((
                self._fourier(direction) * dk[..., None],
                self._fourier(position) * pk[..., None],
                torch.log1p(intensity / self.intensity_scale)[..., None],
                torch.stack((dk, ik, pk), dim=-1),
            ), dim=-1)
            present = metadata.light_mask
            count = present.sum(dim=2, keepdim=True)
            total_known = (count.squeeze(-1) > 0) & ((ik | ~present).all(dim=2))
            total = torch.log1p(intensity.sum(dim=2) / self.intensity_scale) * total_known
            power = torch.stack((total, total_known.to(total)), dim=-1)
        encoded = self.light_mlp(inputs.to(reference)) + (~dk)[..., None].to(reference) * self.unknown_light
        pooled = (encoded * present[..., None]).sum(dim=2) / count.clamp_min(1).to(encoded)
        unknown = self.light_mlp(reference.new_zeros(self.input_dim)) + self.unknown_light
        pooled = torch.where(count > 0, pooled, unknown)
        return pooled + self.total_strength(power.to(reference))


@dataclass(frozen=True)
class IlluminationSetOutput:
    visual: torch.Tensor
    polar: torch.Tensor
    latent: torch.Tensor
    frame_latents: torch.Tensor
    frame_weights: torch.Tensor
    patch_mask: torch.Tensor


class SpatialIlluminationAggregator(nn.Module):
    """Fixed queries attend along K independently at every 2D patch location.

    Shared appearance/polar patch embeddings are supplied by the encoder stem.
    There is no frame-index encoding or global spatial pooling. The fixed
    [B,Q*D,H',W'] latent is read into the polar stream; the visual stream keeps
    a convex patch mixture, preserving the exact K=1 visual fallback.
    """

    def __init__(self, visual_channels: int, polar_channels: int, *, width: int = 32,
                 num_queries: int = 4, num_heads: int = 4, context_channels: int = 25,
                 fourier_bands: int = 4, position_scale: float = 1.0,
                 intensity_scale: float = 1.0) -> None:
        super().__init__()
        if min(visual_channels, polar_channels, width, num_queries, num_heads, context_channels) < 1 or width % num_heads:
            raise ValueError("Set dimensions must be positive and attention width divisible by heads")
        self.visual_channels, self.polar_channels = visual_channels, polar_channels
        self.width, self.num_queries, self.num_heads = width, num_queries, num_heads
        self.context_channels = context_channels
        input_channels = visual_channels + polar_channels + context_channels
        self.key = nn.Linear(input_channels, width)
        self.value = nn.Linear(input_channels, width)
        self.queries = nn.Parameter(torch.empty(num_queries, width))
        nn.init.normal_(self.queries, std=0.02)
        self.light_encoder = LightMetadataEncoder(width, fourier_bands=fourier_bands,
                                                  position_scale=position_scale, intensity_scale=intensity_scale)
        self.polar_readout = nn.Conv2d(num_queries * width, polar_channels, 1, bias=False)

    def forward(self, visual: torch.Tensor, polar: torch.Tensor, context: torch.Tensor,
                appearance_support: torch.Tensor, polar_support: torch.Tensor,
                frame_mask: torch.Tensor, illumination: IlluminationMetadata | None = None) -> IlluminationSetOutput:
        if visual.ndim != 5 or visual.shape[2] != self.visual_channels:
            raise ValueError("Expected appearance patches [B,K,Cv,H',W']")
        batch, frames, _, height, width = visual.shape
        if polar.shape != (batch, frames, self.polar_channels, height, width):
            raise ValueError("Polar patches must match the registered appearance patch grid")
        if context.shape != (batch, frames, self.context_channels, height, width):
            raise ValueError("Measurement context must match the patch grid")
        support_shape = (batch, frames, 1, height, width)
        if appearance_support.shape != support_shape or polar_support.shape != support_shape:
            raise ValueError("Patch supports must have shape [B,K,1,H',W']")
        present = _binary_mask(frame_mask, (batch, frames), "Frame mask")
        visible = present[:, :, None, None] & (appearance_support[:, :, 0] > 0)
        valid = present[:, :, None, None] & ((appearance_support[:, :, 0] > 0) | (polar_support[:, :, 0] > 0))
        visual = torch.where(visible[:, :, None], visual, torch.zeros_like(visual))
        polar = torch.where(valid[:, :, None], polar, torch.zeros_like(polar))
        tokens = torch.cat((visual, polar, context), dim=2).permute(0, 1, 3, 4, 2)
        tokens = torch.where(valid[..., None], tokens, torch.zeros_like(tokens))
        light = self.light_encoder(illumination, batch, frames, visual)[:, :, None, None]
        keys, values = self.key(tokens) + light, self.value(tokens) + light
        keys = torch.where(valid[..., None], keys, torch.zeros_like(keys))
        values = torch.where(valid[..., None], values, torch.zeros_like(values))
        head_width = self.width // self.num_heads
        keys = keys.reshape(batch, frames, height, width, self.num_heads, head_width).permute(0, 2, 3, 4, 1, 5)
        head_values = values.reshape(batch, frames, height, width, self.num_heads, head_width).permute(0, 2, 3, 4, 1, 5)
        queries = self.queries.reshape(self.num_queries, self.num_heads, head_width).permute(1, 0, 2)
        with torch.autocast(device_type=visual.device.type, enabled=False):
            scores = torch.einsum("mqc,bhwmkc->bhwmqk", queries.float(), keys.float()) / sqrt(head_width)
            mask = valid.permute(0, 2, 3, 1)[:, :, :, None, None]
            scores = scores.masked_fill(~mask, torch.finfo(scores.dtype).min)
            attention = scores.softmax(dim=-1) * mask
            attention = attention / attention.sum(dim=-1, keepdim=True).clamp_min(1e-8)
        attended = torch.einsum("bhwmqk,bhwmkc->bhwmqc", attention.to(head_values), head_values)
        latent = attended.permute(0, 4, 3, 5, 1, 2).reshape(batch, self.num_queries * self.width, height, width)
        weights = attention.mean(dim=(3, 4)).permute(0, 3, 1, 2).unsqueeze(2)
        visible_weights = weights * visible[:, :, None]
        visible_weights = visible_weights / visible_weights.sum(dim=1, keepdim=True).clamp_min(1e-8)
        # Preserve the original numerical/identity path when every attended
        # frame has display data; otherwise renormalize just the visual readout.
        missing_display = (valid & ~visible).any(dim=1, keepdim=True)[:, :, None]
        visible_weights = torch.where(missing_display, visible_weights, weights)
        mixed_visual = (visual * visible_weights.to(visual)).sum(dim=1)
        mixed_polar = (polar * weights.to(polar)).sum(dim=1)
        support = (polar_support * valid[:, :, None]).amax(dim=1)
        mixed_polar = mixed_polar + support.to(mixed_polar) * self.polar_readout(latent)
        return IlluminationSetOutput(mixed_visual, mixed_polar, latent,
                                     values.permute(0, 1, 4, 2, 3), weights, valid[:, :, None])
