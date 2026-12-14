"""Shared dual-stream pyramid with a physical bottleneck and adaptive fusion."""

from __future__ import annotations

from dataclasses import dataclass
from math import log
from typing import Sequence

import torch
from torch import nn
import torch.nn.functional as F

from .pilot import IMAGENET_MEAN, IMAGENET_STD, PolarPyramidAdapter, _group_norm
from .polar_constraints import polarimetric_consistency_loss, polarimetric_set_consistency_loss, stokes_from_latent
from .polar_input import PolarEvidence, PolarimetricBatch
from .polar_set import PolarimetricFrameSet, SpatialIlluminationAggregator


@dataclass(frozen=True)
class PolarEncoderOutput:
    features: tuple[torch.Tensor, ...]
    gates: tuple[torch.Tensor, ...]
    physical_stokes: tuple[torch.Tensor, ...]
    set_latent: torch.Tensor | None = None
    frame_weights: torch.Tensor | None = None
    frame_mask: torch.Tensor | None = None

    def physics_loss(self, batch: PolarimetricBatch | PolarimetricFrameSet, *, use_uncertainty: bool = True) -> torch.Tensor:
        consistency = polarimetric_set_consistency_loss if isinstance(batch, PolarimetricFrameSet) else polarimetric_consistency_loss
        losses = [
            consistency(stokes, batch, use_uncertainty=use_uncertainty)
            for stokes in self.physical_stokes
        ]
        return torch.stack(losses).mean()


class PhysicsGuidedFusion(nn.Module):
    """Compact bidirectional interaction; physical evidence controls injection.

    Every scale predicts constrained Stokes from the joint feature bottleneck.
    Its observation residuals and sensor covariance inform a learned spatial/
    channel gate. Only missing observation support is a hard mask.
    """

    def __init__(self, channels: int, *, width: int = 32, condition_dim: int = 0,
                 frame_context_dim: int = 0, fusion_mode: str = "physics_gate") -> None:
        super().__init__()
        if fusion_mode not in ("additive", "learned_gate", "physics_gate"):
            raise ValueError("fusion_mode must be additive, learned_gate or physics_gate")
        self.fusion_mode = fusion_mode
        self.visual_projection = nn.Sequential(nn.Conv2d(channels, width, 1), _group_norm(width), nn.GELU())
        self.polar_projection = nn.Sequential(nn.Conv2d(channels, width, 1), _group_norm(width), nn.GELU())
        self.visual_to_polar = nn.Conv2d(width, width, 1)
        self.polar_to_visual = nn.Conv2d(width, width, 1)
        self.interaction = nn.Sequential(
            nn.Conv2d(2 * width, width, 3, padding=1, bias=False),
            _group_norm(width), nn.GELU(),
        )
        self.physical_probe = nn.Conv2d(width, 9, 1)
        self.frame_projection = nn.Conv2d(frame_context_dim, width, 1) if frame_context_dim else None
        self.correction = nn.Conv2d(width, channels, 1)
        # 25 measurement-context + 3 variance-statistic + 12 closure channels.
        self.gate = nn.Sequential(
            nn.Conv2d(2 * width + 40, width, 1), nn.GELU(),
            nn.Conv2d(width, channels, 1),
        )
        self.affine = nn.Linear(condition_dim, 2 * channels) if condition_dim else None
        if self.affine is not None:
            nn.init.zeros_(self.affine.weight)
            nn.init.zeros_(self.affine.bias)

    def _interact(self, visual: torch.Tensor, polar: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        if polar.shape[-2:] != visual.shape[-2:]:
            polar = F.interpolate(polar, size=visual.shape[-2:], mode="bilinear", align_corners=False)
        v = self.visual_projection(visual)
        p = self.polar_projection(polar)
        v_cross = v + torch.sigmoid(self.polar_to_visual(p)) * p
        p_cross = p + torch.sigmoid(self.visual_to_polar(v)) * v
        joint = self.interaction(torch.cat((v_cross, p_cross), dim=1))
        return v, p, joint

    @staticmethod
    def _closure(physical: torch.Tensor, evidence: PolarEvidence) -> torch.Tensor:
        with torch.autocast(device_type=physical.device.type, enabled=False):
            predicted_qu = physical[:, 1:] / physical[:, :1].clamp_min(1e-4)
            observed_qu = evidence.stokes[:, 1:] / evidence.stokes[:, :1].clamp_min(1e-4)
            qu_mask = evidence.availability[:, :6].reshape_as(observed_qu)
            qu_error = ((predicted_qu - observed_qu).abs() * qu_mask).flatten(1, 2)
            degree = torch.linalg.vector_norm(predicted_qu, dim=1)
            degree_error = (degree - evidence.degree).abs() * evidence.degree_mask
            intensity_error = (
                torch.log1p(physical[:, 0]) - torch.log1p(evidence.stokes[:, 0].clamp_min(0))
            ).abs() * evidence.stokes_mask[:, 0]
            return torch.cat((qu_error, degree_error, intensity_error), dim=1)

    def _correction(self, joint: torch.Tensor, condition: torch.Tensor | None) -> torch.Tensor:
        correction = self.correction(joint)
        if self.affine is not None:
            scale, shift = self.affine(condition).chunk(2, dim=1)
            correction = correction * (1.0 + scale.tanh()[:, :, None, None]) + shift[:, :, None, None]
        return correction

    def forward(
        self,
        visual: torch.Tensor,
        polar: torch.Tensor,
        evidence: PolarEvidence,
        condition: torch.Tensor | None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        v, p, joint = self._interact(visual, polar)
        latent = self.physical_probe(joint)
        with torch.autocast(device_type=visual.device.type, enabled=False):
            physical = stokes_from_latent(latent.float())
        closure = self._closure(physical, evidence)
        if self.fusion_mode == "additive":
            return polar, evidence.support.expand_as(visual), physical
        physical_context = torch.cat((evidence.context, evidence.polar[:, 9:], closure), dim=1)
        if self.fusion_mode == "learned_gate":
            physical_context = torch.zeros_like(physical_context)
        gate = torch.sigmoid(self.gate(torch.cat((v, p, physical_context), dim=1)))
        gate = gate * evidence.support.to(gate)
        return self._correction(joint, condition), gate, physical

    def forward_set(
        self,
        visual: torch.Tensor,
        polar: torch.Tensor,
        evidence: Sequence[PolarEvidence],
        frame_latents: torch.Tensor,
        frame_weights: torch.Tensor,
        condition: torch.Tensor | None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Condition probes per frame, then pool residual evidence for the gate."""

        if self.frame_projection is None:
            raise ValueError("Set fusion requires a configured per-frame context projection")
        v, p, joint = self._interact(visual, polar)
        batch, frames, channels, height, width = frame_latents.shape
        size = tuple(visual.shape[-2:])
        local = F.interpolate(frame_latents.reshape(batch * frames, channels, height, width),
                              size=size, mode="bilinear", align_corners=False)
        local = self.frame_projection(local).reshape(batch, frames, -1, *size)
        latent = self.physical_probe((joint[:, None] + local).flatten(0, 1))
        with torch.autocast(device_type=visual.device.type, enabled=False):
            physical = stokes_from_latent(latent.float()).reshape(batch, frames, 3, 3, *size)
        contexts = torch.stack([
            torch.cat((observed.context, observed.polar[:, 9:], self._closure(physical[:, index], observed)), dim=1)
            for index, observed in enumerate(evidence)
        ], dim=1)
        support = torch.stack([observed.support for observed in evidence], dim=1)
        weights = F.interpolate(frame_weights.flatten(0, 1), size=size, mode="bilinear", align_corners=False)
        weights = weights.reshape(batch, frames, 1, *size) * support
        weights = weights / weights.sum(dim=1, keepdim=True).clamp_min(1e-8)
        available = support.amax(dim=1)
        if self.fusion_mode == "additive":
            return polar, available.expand_as(visual), physical
        context = (contexts * weights).sum(dim=1)
        if self.fusion_mode == "learned_gate":
            context = torch.zeros_like(context)
        gate = torch.sigmoid(self.gate(torch.cat((v, p, context), dim=1))) * available.to(v)
        return self._correction(joint, condition), gate, physical


class _MitFeatureBackbone(nn.Module):
    def __init__(self, model: nn.Module) -> None:
        super().__init__()
        self.model = model

    def forward(self, appearance: torch.Tensor) -> tuple[torch.Tensor, ...]:
        return self.forward_from_patches(self.embed_patches(appearance))

    def embed_patches(self, appearance: torch.Tensor) -> torch.Tensor:
        tokens, height, width = self.model.encoder.patch_embeddings[0](appearance)
        return tokens.transpose(1, 2).reshape(appearance.shape[0], -1, height, width)

    def forward_from_patches(self, patches: torch.Tensor) -> tuple[torch.Tensor, ...]:
        """Run original MiT blocks after the shared first patch embedding."""

        encoder = self.model.encoder
        batch, _, height, width = patches.shape
        hidden = patches.flatten(2).transpose(1, 2)
        outputs = []
        for index, (embedding, blocks, norm) in enumerate(zip(encoder.patch_embeddings, encoder.block, encoder.layer_norm)):
            if index:
                hidden, height, width = embedding(hidden)
            for block in blocks:
                hidden = block(hidden, height, width, False)[0]
            hidden = norm(hidden)
            hidden = hidden.reshape(batch, height, width, -1).permute(0, 3, 1, 2).contiguous()
            outputs.append(hidden)
        return tuple(outputs)


class PhysicsGuidedPolarEncoder(nn.Module):
    """Head-independent shared backbone returning the original feature contract.

    ``backbone`` consumes normalized three-channel appearance and returns a
    tuple of spatial features. ``encode``/``forward`` return that same tuple
    shape/channel contract, compatible with existing multi-scale heads.

    The default single shared condition is suitable for source-first frozen
    transfer. Optional task embeddings are for explicitly trained multi-task
    experiments; they do not create trained adapters for unseen tasks.

    Backbones exposing ``embed_patches`` and ``forward_from_patches`` also
    accept registered PolarimetricFrameSet inputs. Their visual/polar stems
    embed all frames with shared weights, aggregate once on the patch grid,
    then run the original pyramid. MiT-B0 implements this split by default.
    """

    def __init__(
        self,
        backbone: nn.Module,
        feature_channels: Sequence[int] = (32, 64, 160, 256),
        *,
        adapter_internal_channels: Sequence[int] | None = None,
        fusion_width: int = 32,
        fusion_mode: str = "physics_gate",
        initial_injection: float = 0.1,
        freeze_backbone: bool = True,
        normalize_appearance: bool = True,
        capture_context_dim: int = 0,
        num_tasks: int = 1,
        task_embedding_dim: int = 16,
        set_attention_width: int = 32,
        set_num_queries: int = 4,
        set_num_heads: int = 4,
        light_fourier_bands: int = 4,
        light_position_scale: float = 1.0,
        light_intensity_scale: float = 1.0,
    ) -> None:
        super().__init__()
        self.feature_channels = tuple(int(value) for value in feature_channels)
        if not self.feature_channels or min(self.feature_channels) <= 0 or fusion_width < 8:
            raise ValueError("Feature channels must be positive and fusion_width >= 8")
        if not 0 < initial_injection < 1 or capture_context_dim < 0 or num_tasks < 1 or task_embedding_dim < 1:
            raise ValueError("Invalid injection, context or task configuration")
        self.backbone = backbone
        self.backbone_frozen = bool(freeze_backbone)
        self.normalize_appearance = bool(normalize_appearance)
        self.capture_context_dim = int(capture_context_dim)
        self.num_tasks = int(num_tasks)
        self.task_embedding = nn.Embedding(num_tasks, task_embedding_dim) if num_tasks > 1 else None
        condition_dim = 2 * capture_context_dim + (task_embedding_dim if num_tasks > 1 else 0)
        self.adapter = PolarPyramidAdapter(
            in_channels=21, channels=self.feature_channels,
            internal_channels=adapter_internal_channels,
        )
        split_backbone = callable(getattr(backbone, "embed_patches", None)) and callable(getattr(backbone, "forward_from_patches", None))
        self.set_frontend = SpatialIlluminationAggregator(
            self.feature_channels[0], self.adapter.blocks[0][0].out_channels,
            width=set_attention_width, num_queries=set_num_queries, num_heads=set_num_heads,
            fourier_bands=light_fourier_bands, position_scale=light_position_scale,
            intensity_scale=light_intensity_scale,
        ) if split_backbone else None
        self.fusions = nn.ModuleList([
            PhysicsGuidedFusion(channels, width=fusion_width, condition_dim=condition_dim,
                                frame_context_dim=set_attention_width if split_backbone else 0, fusion_mode=fusion_mode)
            for channels in self.feature_channels
        ])
        self.injection_logits = nn.Parameter(torch.full((len(self.feature_channels),), log(initial_injection / (1 - initial_injection))))
        self.register_buffer("image_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("image_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1), persistent=False)
        if self.backbone_frozen:
            self.backbone.eval()
            for parameter in self.backbone.parameters():
                parameter.requires_grad = False

    @classmethod
    def from_mit_b0(
        cls, *, pretrained: bool = True, pretrained_name: str = "nvidia/mit-b0", **kwargs
    ) -> PhysicsGuidedPolarEncoder:
        from transformers import SegformerConfig, SegformerModel

        # The untrained constructor is genuinely offline (no config download).
        model = SegformerModel.from_pretrained(pretrained_name) if pretrained else SegformerModel(SegformerConfig())
        channels = tuple(int(value) for value in model.config.hidden_sizes)
        return cls(_MitFeatureBackbone(model), channels, **kwargs)

    def train(self, mode: bool = True) -> PhysicsGuidedPolarEncoder:
        super().train(mode)
        if self.backbone_frozen:
            self.backbone.eval()
        return self

    def _condition(
        self,
        batch: PolarimetricBatch,
        task: int | torch.Tensor,
        capture_context: torch.Tensor | None,
        capture_mask: torch.Tensor | None,
    ) -> torch.Tensor | None:
        batch_size = batch.appearance.shape[0]
        task_ids = torch.as_tensor(task, device=batch.appearance.device)
        if task_ids.is_floating_point() or task_ids.dtype == torch.bool:
            raise ValueError("Task IDs must be integers")
        if task_ids.ndim == 0:
            task_ids = task_ids.expand(batch_size)
        if task_ids.shape != (batch_size,) or bool(((task_ids < 0) | (task_ids >= self.num_tasks)).any()):
            raise ValueError("Task IDs must have shape [B] and refer to configured tasks")
        parts = []
        if self.task_embedding is not None:
            parts.append(self.task_embedding(task_ids.long()))
        if self.capture_context_dim:
            shape = (batch_size, self.capture_context_dim)
            context = batch.appearance.new_zeros(shape) if capture_context is None else capture_context.to(batch.appearance)
            if context.shape != shape:
                raise ValueError("Capture context must have the configured [B,D] shape")
            mask = torch.zeros_like(context) if capture_context is None else torch.ones_like(context)
            if capture_mask is not None:
                if capture_mask.shape != shape:
                    raise ValueError("Capture context mask must have shape [B,D]")
                mask = capture_mask.to(context)
                if not bool(torch.isfinite(mask).all()) or bool(((mask < 0) | (mask > 1)).any()):
                    raise ValueError("Capture context masks must lie in [0,1]")
                if capture_context is None and bool((mask > 0).any()):
                    raise ValueError("Known capture metadata needs supplied values")
            mask = mask * torch.isfinite(context).to(mask.dtype)
            context = torch.where(mask > 0, context, torch.zeros_like(context))
            parts.extend((context, mask))
        elif capture_context is not None or capture_mask is not None:
            raise ValueError("Configure capture_context_dim before passing capture metadata")
        return torch.cat(parts, dim=1) if parts else None

    def forward_with_physics(
        self,
        batch: PolarimetricBatch | PolarimetricFrameSet,
        *,
        task: int | torch.Tensor = 0,
        capture_context: torch.Tensor | None = None,
        capture_mask: torch.Tensor | None = None,
    ) -> PolarEncoderOutput:
        if isinstance(batch, PolarimetricFrameSet):
            return self._forward_set(batch, task, capture_context, capture_mask)
        if self.set_frontend is not None:
            output = self._forward_set(PolarimetricFrameSet((batch,)), task, capture_context, capture_mask)
            return PolarEncoderOutput(output.features, output.gates, tuple(stokes[:, 0] for stokes in output.physical_stokes),
                                      output.set_latent, output.frame_weights, output.frame_mask)
        condition = self._condition(batch, task, capture_context, capture_mask)
        appearance = batch.appearance
        if self.normalize_appearance:
            appearance = (appearance - self.image_mean) / self.image_std
        hidden = tuple(self.backbone(appearance))
        if len(hidden) != len(self.feature_channels):
            raise ValueError("Backbone pyramid depth and configured channels differ")
        for feature, channels in zip(hidden, self.feature_channels):
            if feature.ndim != 4 or feature.shape[:2] != (appearance.shape[0], channels):
                raise ValueError("Backbone features must match configured [B,C,H,W] shapes")
        evidence = batch.evidence()
        adapted = self.adapter(torch.cat((evidence.polar, evidence.availability), dim=1))
        outputs, gates, physical_stokes = [], [], []
        for base, extra, fusion, strength in zip(hidden, adapted, self.fusions, self.injection_logits.sigmoid()):
            local = batch.evidence(tuple(base.shape[-2:]))
            correction, gate, stokes = fusion(base, extra, local, condition)
            outputs.append(base + strength * gate * correction)
            gates.append(gate)
            physical_stokes.append(stokes)
        return PolarEncoderOutput(tuple(outputs), tuple(gates), tuple(physical_stokes))

    def _forward_set(
        self,
        batch: PolarimetricFrameSet,
        task: int | torch.Tensor,
        capture_context: torch.Tensor | None,
        capture_mask: torch.Tensor | None,
    ) -> PolarEncoderOutput:
        if self.set_frontend is None:
            raise ValueError("Multi-frame inputs require backbone embed_patches/forward_from_patches methods")
        condition = self._condition(batch.frames[0], task, capture_context, capture_mask)
        observed = tuple(batch.observed_frame(index) for index in range(batch.num_frames))
        appearance = torch.stack([frame.appearance for frame in observed], dim=1).flatten(0, 1)
        if self.normalize_appearance:
            appearance = (appearance - self.image_mean) / self.image_std
        visual_patches = self.backbone.embed_patches(appearance)
        full_evidence = [frame.evidence() for frame in observed]
        polar_input = torch.stack([torch.cat((item.polar, item.availability), dim=1) for item in full_evidence], dim=1).flatten(0, 1)
        polar_patches = self.adapter.embed_patches(polar_input)
        size = tuple(visual_patches.shape[-2:])
        if polar_patches.shape[-2:] != size:
            polar_patches = F.interpolate(polar_patches, size=size, mode="bilinear", align_corners=False)
        local_evidence = [frame.evidence(size) for frame in observed]
        aggregated = self.set_frontend(
            visual_patches.reshape(batch.batch_size, batch.num_frames, -1, *size),
            polar_patches.reshape(batch.batch_size, batch.num_frames, -1, *size),
            torch.stack([item.context for item in local_evidence], dim=1),
            torch.stack([frame.appearance_support(size) for frame in observed], dim=1),
            torch.stack([item.support for item in local_evidence], dim=1),
            batch.frame_mask, batch.illumination,
        )
        hidden = tuple(self.backbone.forward_from_patches(aggregated.visual))
        adapted = self.adapter.forward_from_patches(aggregated.polar)
        if len(hidden) != len(self.feature_channels):
            raise ValueError("Backbone pyramid depth and configured channels differ")
        outputs, gates, physical_stokes = [], [], []
        for base, extra, fusion, strength, channels in zip(hidden, adapted, self.fusions, self.injection_logits.sigmoid(), self.feature_channels):
            if base.ndim != 4 or base.shape[:2] != (batch.batch_size, channels):
                raise ValueError("Backbone features must match configured [B,C,H,W] shapes")
            evidence = [frame.evidence(tuple(base.shape[-2:])) for frame in observed]
            correction, gate, stokes = fusion.forward_set(base, extra, evidence, aggregated.frame_latents,
                                                         aggregated.frame_weights, condition)
            outputs.append(base + strength * gate * correction)
            gates.append(gate)
            physical_stokes.append(stokes)
        return PolarEncoderOutput(tuple(outputs), tuple(gates), tuple(physical_stokes), aggregated.latent,
                                  aggregated.frame_weights, batch.frame_mask)

    def encode(self, batch: PolarimetricBatch | PolarimetricFrameSet, **kwargs) -> tuple[torch.Tensor, ...]:
        return self.forward_with_physics(batch, **kwargs).features

    def forward(self, batch: PolarimetricBatch | PolarimetricFrameSet, **kwargs) -> tuple[torch.Tensor, ...]:
        return self.encode(batch, **kwargs)
