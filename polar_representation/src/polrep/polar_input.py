"""Task-independent, linear-radiometric inputs for a shared polar encoder.

Stokes tensors use [B, S=3, C=1|3, H, W]; analyzer tensors use
[B, A, C=1|3, H, W]. Monochrome channels are repeated for backbone
compatibility, not treated as three independently measured colour bands.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Sequence

import torch
import torch.nn.functional as F

if TYPE_CHECKING:
    from .polar_set import IlluminationMetadata, PolarimetricFrameSet


def linear_to_srgb(values: torch.Tensor) -> torch.Tensor:
    values = values.clamp(0, 1)
    return torch.where(
        values <= 0.0031308,
        12.92 * values,
        1.055 * values.clamp_min(0.0031308).pow(1.0 / 2.4) - 0.055,
    )


def camera_rays(intrinsics: torch.Tensor, size: tuple[int, int]) -> torch.Tensor:
    """Unit camera-to-scene rays; pixel centres have integer coordinates.

    For refractive/non-central cameras supply calibrated rays directly instead.
    Cropping/resizing must update K before calling this function.
    """

    if intrinsics.ndim != 3 or intrinsics.shape[1:] != (3, 3):
        raise ValueError("Expected intrinsics [B,3,3]")
    height, width = size
    y, x = torch.meshgrid(
        torch.arange(height, dtype=intrinsics.dtype, device=intrinsics.device),
        torch.arange(width, dtype=intrinsics.dtype, device=intrinsics.device),
        indexing="ij",
    )
    pixels = torch.stack((x, y, torch.ones_like(x))).reshape(3, -1)
    rays = torch.linalg.solve(intrinsics, pixels.expand(intrinsics.shape[0], -1, -1))
    return F.normalize(rays.reshape(-1, 3, height, width), dim=1)


def _resize(values: torch.Tensor, size: tuple[int, int]) -> torch.Tensor:
    if values.shape[-2:] == size:
        return values
    shape = values.shape
    flat = values.reshape(shape[0], -1, *shape[-2:])
    if size[0] <= shape[-2] and size[1] <= shape[-1]:
        flat = F.interpolate(flat, size=size, mode="area")
    else:
        flat = F.interpolate(flat, size=size, mode="bilinear", align_corners=False)
    return flat.reshape(*shape[:-2], *size)


def _masked_resize(
    values: torch.Tensor, mask: torch.Tensor, size: tuple[int, int]
) -> tuple[torch.Tensor, torch.Tensor]:
    support = _resize(mask, size)
    pooled = _resize(values * mask, size) / support.clamp_min(1e-8)
    return torch.where(support > 0, pooled, torch.zeros_like(pooled)), support


def _masked_covariance_resize(
    covariance: torch.Tensor, stokes_mask: torch.Tensor, size: tuple[int, int]
) -> tuple[torch.Tensor, torch.Tensor]:
    component_mask = stokes_mask.permute(0, 2, 1, 3, 4)
    covariance_mask = component_mask.unsqueeze(3) * component_mask.unsqueeze(2)
    return _masked_resize(covariance, covariance_mask, size)


def _rgb(values: torch.Tensor, channel_axis: int) -> torch.Tensor:
    channels = values.shape[channel_axis]
    if channels not in (1, 3):
        raise ValueError("Only measured monochrome or RGB bands are supported")
    return values.repeat_interleave(3, dim=channel_axis) if channels == 1 else values


def _symmetric_pinv(matrices: torch.Tensor) -> torch.Tensor:
    """Bound cuSOLVER batch size for full-resolution, per-pixel 3x3 WLS."""

    flat = matrices.reshape(-1, 3, 3)
    blocks = [torch.linalg.pinv(block, hermitian=True, rtol=1e-6) for block in flat.split(16384)]
    return torch.cat(blocks, dim=0).reshape_as(matrices)


@dataclass(frozen=True)
class AnalyzerObservation:
    values: torch.Tensor
    response: torch.Tensor
    mask: torch.Tensor
    variance: torch.Tensor | None = None

    def project(self, stokes: torch.Tensor) -> torch.Tensor:
        return torch.einsum("cas,bschw->bachw", self.response.to(stokes), stokes)

    def to(self, *args, **kwargs) -> AnalyzerObservation:
        return AnalyzerObservation(
            self.values.to(*args, **kwargs),
            self.response.to(*args, **kwargs),
            self.mask.to(*args, **kwargs),
            None if self.variance is None else self.variance.to(*args, **kwargs),
        )


@dataclass(frozen=True)
class PolarEvidence:
    polar: torch.Tensor
    availability: torch.Tensor
    context: torch.Tensor
    support: torch.Tensor
    stokes: torch.Tensor
    stokes_mask: torch.Tensor
    degree: torch.Tensor
    degree_mask: torch.Tensor


@dataclass(frozen=True)
class PolarimetricBatch:
    appearance: torch.Tensor
    stokes: torch.Tensor
    stokes_mask: torch.Tensor
    degree: torch.Tensor
    degree_mask: torch.Tensor
    fit_residual: torch.Tensor
    native_channels: int
    covariance: torch.Tensor | None = None  # [B,C,Si,Sj,H,W]
    analyzers: AnalyzerObservation | None = None
    view_rays: torch.Tensor | None = None
    appearance_mask: torch.Tensor | None = None

    @property
    def intensity(self) -> torch.Tensor:
        """Linear analyzer-mean intensity S0/2, independent of display encoding."""

        return 0.5 * self.stokes[:, 0]

    def to(self, *args, **kwargs) -> PolarimetricBatch:
        names = ("appearance", "stokes", "stokes_mask", "degree", "degree_mask", "fit_residual")
        values = {name: getattr(self, name).to(*args, **kwargs) for name in names}
        for name in ("covariance", "analyzers", "view_rays", "appearance_mask"):
            value = getattr(self, name)
            values[name] = None if value is None else value.to(*args, **kwargs)
        return replace(self, **values)

    def appearance_support(self, size: tuple[int, int] | None = None) -> torch.Tensor:
        """Display-image availability, independent of polarization availability."""

        mask = torch.ones_like(self.appearance[:, :1]) if self.appearance_mask is None else self.appearance_mask
        size = tuple(self.appearance.shape[-2:]) if size is None else size
        return _resize(mask.amax(dim=1, keepdim=True), size)

    def evidence(self, size: tuple[int, int] | None = None, *, epsilon: float = 1e-4) -> PolarEvidence:
        """Pool Stokes BEFORE normalization; never average wrapped AoLP.

        Covariance is pooled as a conservative noise statistic, not advertised
        as the covariance of an IID spatial mean after DoFP interpolation.
        Availability records observations, not a hand-tuned quality threshold.
        """

        size = tuple(self.stokes.shape[-2:]) if size is None else size
        stokes, mask = _masked_resize(self.stokes, self.stokes_mask, size)
        s0, s1, s2 = stokes.unbind(dim=1)
        denominator = s0.clamp_min(epsilon)
        positive = (s0 > epsilon).to(s0.dtype)
        q_mask = mask[:, 0] * mask[:, 1] * positive
        u_mask = mask[:, 0] * mask[:, 2] * positive
        q = s1 / denominator
        u = s2 / denominator
        degree_qu = torch.linalg.vector_norm(torch.stack((q, u), dim=1), dim=1)
        scalar_degree, scalar_mask = _masked_resize(self.degree, self.degree_mask, size)
        complete = (q_mask > 0) & (u_mask > 0)
        degree = torch.where(complete, degree_qu, scalar_degree)
        degree_mask = torch.where(complete, torch.minimum(q_mask, u_mask), scalar_mask)

        # Only the network representation is bounded. The original noisy
        # Stokes and cone violations remain available to physical losses.
        radius = degree_qu.clamp_min(1.0)
        q_input = torch.where(q_mask > 0, q / radius, torch.zeros_like(q))
        u_input = torch.where(u_mask > 0, u / radius, torch.zeros_like(u))
        degree_input = torch.where(degree_mask > 0, degree.clamp(0, 1), torch.zeros_like(degree))
        uncertainty = torch.zeros_like(s0)
        noise_known = torch.zeros_like(s0)
        if self.covariance is not None:
            cov, covariance_support = _masked_covariance_resize(
                self.covariance, self.stokes_mask, size
            )
            var_q = (
                cov[:, :, 1, 1] / denominator.square()
                + s1.square() * cov[:, :, 0, 0] / denominator.pow(4)
                - 2.0 * s1 * cov[:, :, 0, 1] / denominator.pow(3)
            )
            var_u = (
                cov[:, :, 2, 2] / denominator.square()
                + s2.square() * cov[:, :, 0, 0] / denominator.pow(4)
                - 2.0 * s2 * cov[:, :, 0, 2] / denominator.pow(3)
            )
            noise_known = torch.stack(
                (
                    covariance_support[:, :, 0, 0],
                    covariance_support[:, :, 1, 1],
                    covariance_support[:, :, 0, 1],
                    covariance_support[:, :, 2, 2],
                    covariance_support[:, :, 0, 2],
                    q_mask,
                    u_mask,
                )
            ).amin(dim=0)
            uncertainty = torch.where(
                noise_known > 0,
                torch.log1p((var_q + var_u).clamp(0, 1e6)),
                torch.zeros_like(var_q),
            )

        availability = torch.cat((q_mask, u_mask, degree_mask), dim=1)
        polar = torch.cat((q_input, u_input, degree_input, uncertainty), dim=1)
        cone_violation = (degree - 1.0).clamp_min(0) * degree_mask
        rays = torch.zeros_like(s0)
        ray_known = torch.zeros_like(s0[:, :1])
        if self.view_rays is not None:
            rays = F.normalize(_resize(self.view_rays, size), dim=1)
            ray_known = torch.ones_like(ray_known)
        context = torch.cat(
            (
                availability,
                torch.log1p(s0.clamp_min(0)),
                _resize(self.fit_residual, size),
                cone_violation,
                noise_known,
                rays,
                ray_known,
            ),
            dim=1,
        )
        return PolarEvidence(
            polar, availability, context, availability.amax(dim=1, keepdim=True),
            stokes, mask, degree, degree_mask,
        )


class PolarInputAdapter:
    """Canonicalize calibrated observations without task-specific input slots.

    Inputs must already be black-level corrected, gain/exposure compatible and
    linear. An explicit display image may be supplied for a pretrained visual
    backbone; it is never substituted for linear measurements in physics.
    """

    def __init__(self, *, appearance_encoding: str = "linear", epsilon: float = 1e-4) -> None:
        if appearance_encoding not in ("linear", "srgb"):
            raise ValueError("appearance_encoding must be linear or srgb")
        if epsilon <= 0:
            raise ValueError("epsilon must be positive")
        self.appearance_encoding = appearance_encoding
        self.epsilon = float(epsilon)

    def from_stokes(
        self,
        stokes: torch.Tensor,
        *,
        stokes_mask: torch.Tensor | None = None,
        covariance: torch.Tensor | None = None,
        degree: torch.Tensor | None = None,
        degree_mask: torch.Tensor | None = None,
        appearance: torch.Tensor | None = None,
        appearance_mask: torch.Tensor | None = None,
        view_rays: torch.Tensor | None = None,
    ) -> PolarimetricBatch:
        if stokes.ndim != 5 or stokes.shape[1] != 3 or not stokes.is_floating_point():
            raise ValueError("Expected floating-point Stokes [B,3,C,H,W]")
        channels = stokes.shape[2]
        finite = torch.isfinite(stokes)
        mask = finite.to(stokes.dtype)
        if stokes_mask is not None:
            supplied = torch.broadcast_to(stokes_mask.to(stokes), stokes.shape)
            if not bool(torch.isfinite(supplied).all()) or bool(((supplied < 0) | (supplied > 1)).any()):
                raise ValueError("Stokes observation masks must lie in [0,1]")
            mask = mask * supplied
        values = torch.where((mask > 0) & finite, stokes, torch.zeros_like(stokes))
        s0, s1, s2 = values.unbind(dim=1)
        denominator = s0.clamp_min(self.epsilon)
        inferred_degree = torch.linalg.vector_norm(torch.stack((s1, s2), dim=1), dim=1) / denominator
        inferred_mask = mask.prod(dim=1) * (s0 > self.epsilon).to(stokes.dtype)
        if degree is None:
            degree, degree_mask = inferred_degree, inferred_mask
        else:
            degree = torch.broadcast_to(degree.to(stokes), s0.shape)
            valid_degree = torch.isfinite(degree) & (degree >= 0) & (s0 > self.epsilon)
            degree_mask = valid_degree.to(stokes.dtype) * (
                1.0 if degree_mask is None else torch.broadcast_to(degree_mask.to(stokes), s0.shape)
            )
            if not bool(torch.isfinite(degree_mask).all()) or bool(((degree_mask < 0) | (degree_mask > 1)).any()):
                raise ValueError("Degree observation masks must lie in [0,1]")
            degree = torch.where(valid_degree, degree, torch.zeros_like(degree))

        if covariance is not None:
            expected = (stokes.shape[0], channels, 3, 3, *stokes.shape[-2:])
            covariance = torch.broadcast_to(covariance.to(stokes), expected)
            if not bool(torch.isfinite(covariance).all()):
                raise ValueError("Stokes covariance must be finite")
            if not torch.allclose(covariance, covariance.transpose(2, 3), atol=1e-7, rtol=1e-5):
                raise ValueError("Stokes covariance must be symmetric")
            matrices = covariance.permute(0, 1, 4, 5, 2, 3).reshape(-1, 3, 3)
            with torch.no_grad():
                for block in matrices.split(16384):
                    if bool((torch.linalg.eigvalsh(block.float()) < -1e-7).any()):
                        raise ValueError("Stokes covariance must be positive semidefinite")
            covariance = _rgb(covariance, 1)

        display_supplied = appearance is not None
        if appearance is None:
            appearance = 0.5 * s0
            if self.appearance_encoding == "srgb":
                appearance = linear_to_srgb(appearance)
            else:
                appearance = appearance.clamp(0, 1)
        elif appearance.shape != s0.shape:
            raise ValueError("Display appearance must match the measured spectral/spatial shape")
        if not bool(torch.isfinite(appearance).all()):
            raise ValueError("Display appearance must be finite")
        display_mask = torch.ones_like(s0) if display_supplied else mask[:, 0]
        if appearance_mask is not None:
            supplied = torch.broadcast_to(appearance_mask.to(stokes), s0.shape)
            if not bool(torch.isfinite(supplied).all()) or bool(((supplied < 0) | (supplied > 1)).any()):
                raise ValueError("Display observation masks must lie in [0,1]")
            display_mask = display_mask * supplied
        appearance = torch.where(display_mask > 0, appearance, torch.zeros_like(appearance))
        if view_rays is not None:
            if view_rays.shape != (stokes.shape[0], 3, *stokes.shape[-2:]):
                raise ValueError("Expected calibrated view rays [B,3,H,W]")
            if not bool(torch.isfinite(view_rays).all()) or bool((view_rays.norm(dim=1) < self.epsilon).any()):
                raise ValueError("Calibrated view rays must be finite and nonzero")
            view_rays = F.normalize(view_rays.to(stokes), dim=1)
        values = _rgb(values, 2)
        return PolarimetricBatch(
            _rgb(appearance, 1), values, _rgb(mask, 2), _rgb(degree, 1),
            _rgb(degree_mask, 1), torch.zeros_like(values[:, 0]), channels,
            covariance=covariance, view_rays=view_rays, appearance_mask=_rgb(display_mask, 1),
        )

    def from_intensity(self, intensity: torch.Tensor, **kwargs) -> PolarimetricBatch:
        """S0-only fallback. Missing polarization is distinct from true Q=U=0."""

        if intensity.ndim != 4:
            raise ValueError("Expected linear analyzer-mean intensity [B,C,H,W]")
        stokes = torch.stack((2.0 * intensity, torch.zeros_like(intensity), torch.zeros_like(intensity)), dim=1)
        mask = torch.zeros_like(stokes)
        mask[:, 0] = 1.0
        return self.from_stokes(stokes, stokes_mask=mask, **kwargs)

    def from_extrema(self, minimum: torch.Tensor, maximum: torch.Tensor, **kwargs) -> PolarimetricBatch:
        """Measured virtual extrema supply DoLP, but do not supply AoLP/Q/U.

        Two fixed parallel/crossed analyzer images are NOT virtual extrema.
        """

        if minimum.shape != maximum.shape or minimum.ndim != 4:
            raise ValueError("Expected matching measured extrema [B,C,H,W]")
        s0 = minimum + maximum
        valid = torch.isfinite(minimum) & torch.isfinite(maximum) & (minimum >= 0) & (maximum >= minimum)
        degree = (maximum - minimum) / s0.clamp_min(self.epsilon)
        stokes = torch.stack((s0, torch.zeros_like(s0), torch.zeros_like(s0)), dim=1)
        mask = torch.zeros_like(stokes)
        mask[:, 0] = valid.to(s0.dtype)
        return self.from_stokes(stokes, stokes_mask=mask, degree=degree, degree_mask=valid.to(s0.dtype), **kwargs)

    def from_analyzers(
        self,
        measurements: torch.Tensor,
        *,
        angles_deg: Sequence[float] = (0.0, 45.0, 90.0, 135.0),
        response: torch.Tensor | None = None,
        offsets: torch.Tensor | None = None,
        variance: torch.Tensor | None = None,
        valid: torch.Tensor | None = None,
        reference_rotation_deg: float = 0.0,
        **kwargs,
    ) -> PolarimetricBatch:
        """Differentiable WLS, calibrated response and covariance propagation.

        Response is [A,3] or [C,A,3]. Offset/variance/valid accept [A],
        [A,C], or tensors broadcastable to [B,A,C,H,W]. Rank-deficient
        pixels retain only individually identifiable Stokes components.
        The reference rotation uses the same convention as rotate_reference.
        """

        if measurements.ndim != 5 or not measurements.is_floating_point():
            raise ValueError("Expected floating-point analyzers [B,A,C,H,W]")
        _, states, channels, _, _ = measurements.shape
        if states < 3:
            raise ValueError("At least three analyzer states are required; use masked Stokes for partial observations")
        # Linear algebra and uncertainty normalization must not run in bf16/fp16.
        dtype = torch.float64 if measurements.dtype == torch.float64 else torch.float32
        with torch.autocast(device_type=measurements.device.type, enabled=False):
            values = measurements.to(dtype=dtype)
            if response is None:
                theta = torch.as_tensor(tuple(angles_deg), device=values.device, dtype=dtype).deg2rad()
                if theta.numel() != states:
                    raise ValueError("Analyzer angles and measurement states differ")
                response = 0.5 * torch.stack((torch.ones_like(theta), torch.cos(2 * theta), torch.sin(2 * theta)), dim=1)
            design = response.to(values)
            if design.ndim == 2:
                design = design.unsqueeze(0).expand(channels, -1, -1)
            if design.shape != (channels, states, 3) or not bool(torch.isfinite(design).all()):
                raise ValueError("Expected a finite response [A,3] or [C,A,3]")
            if bool((torch.linalg.matrix_rank(design) < 3).any()):
                raise ValueError("The calibrated analyzer response must identify all three linear Stokes components")
            alpha = torch.as_tensor(2.0 * reference_rotation_deg, device=values.device, dtype=dtype).deg2rad()
            rotation = torch.eye(3, device=values.device, dtype=dtype)
            rotation[1, 1] = rotation[2, 2] = alpha.cos()
            rotation[1, 2], rotation[2, 1] = alpha.sin(), -alpha.sin()
            design = design @ rotation.T

            def parameter(value: torch.Tensor) -> torch.Tensor:
                value = value.to(values)
                if value.shape == (states,):
                    value = value.reshape(1, states, 1, 1, 1)
                elif value.shape == (states, channels):
                    value = value.reshape(1, states, channels, 1, 1)
                return torch.broadcast_to(value, values.shape)

            corrected = values if offsets is None else values - parameter(offsets)
            mask = torch.isfinite(corrected).to(values.dtype)
            if valid is not None:
                supplied = parameter(valid)
                if not bool(torch.isfinite(supplied).all()) or bool(((supplied < 0) | (supplied > 1)).any()):
                    raise ValueError("Analyzer observation masks must lie in [0,1]")
                mask = mask * supplied
            corrected = torch.where(mask > 0, corrected, torch.zeros_like(corrected))
            noise = None if variance is None else parameter(variance)
            if noise is not None and (not bool(torch.isfinite(noise).all()) or bool((noise <= 0).any())):
                raise ValueError("Calibrated analyzer variances must be finite and positive")
            identity = torch.eye(3, device=values.device, dtype=dtype)
            if noise is None and bool((mask == 1).all()):
                # Complete observations share one normal matrix per spectral
                # band. Factor it once rather than once per spatial pixel.
                normal = torch.einsum("cas,cat->cst", design, design)
                inverse = _symmetric_pinv(normal)
                operator = torch.einsum("cst,cat->csa", inverse, design)
                stokes = torch.einsum("csa,bachw->bschw", operator, corrected)
                identifiable = ((inverse @ normal) - identity).norm(dim=-1) < 1e-3
                stokes_mask = identifiable.T[None, :, :, None, None].expand_as(stokes).to(values.dtype)
                covariance = None
            else:
                weights = mask if noise is None else mask / noise.clamp_min(1e-12)
                normal = torch.einsum("cas,bachw,cat->bchwst", design, weights, design)
                inverse = _symmetric_pinv(normal)
                rhs = torch.einsum("cas,bachw->bchws", design, weights * corrected)
                stokes = (inverse @ rhs.unsqueeze(-1)).squeeze(-1).permute(0, 4, 1, 2, 3)
                projector = inverse @ normal
                identifiable = (projector - identity).norm(dim=-1) < 1e-3
                stokes_mask = identifiable.permute(0, 4, 1, 2, 3).to(values.dtype)
                covariance = None if noise is None else inverse.permute(0, 1, 4, 5, 2, 3)
            batch = self.from_stokes(stokes, stokes_mask=stokes_mask, covariance=covariance, **kwargs)
            observation = AnalyzerObservation(
                _rgb(corrected, 2), _rgb(design, 0), _rgb(mask, 2),
                None if noise is None else _rgb(noise, 2),
            )
            residual = (observation.project(batch.stokes) - observation.values) * observation.mask.sqrt()
            residual = torch.linalg.vector_norm(residual, dim=1) / observation.mask.sum(dim=1).clamp_min(1.0).sqrt()
            fit = residual / batch.stokes[:, 0].clamp_min(self.epsilon)
            return replace(batch, analyzers=observation, fit_residual=fit)

    def from_analyzer_set(
        self,
        measurements: torch.Tensor,
        *,
        frame_mask: torch.Tensor | None = None,
        illumination: IlluminationMetadata | None = None,
        angles_deg: Sequence[float] = (0.0, 45.0, 90.0, 135.0),
        response: torch.Tensor | None = None,
        offsets: torch.Tensor | None = None,
        variance: torch.Tensor | None = None,
        valid: torch.Tensor | None = None,
        reference_rotation_deg: float = 0.0,
        appearance: torch.Tensor | None = None,
        appearance_mask: torch.Tensor | None = None,
        view_rays: torch.Tensor | None = None,
    ) -> PolarimetricFrameSet:
        """Canonicalize [B,K,A,C,H,W] with a shared analyzer response.

        Offset/variance/valid accept [A], [A,C] or tensors broadcastable to
        [B,K,A,C,H,W]. Display images and rays, when supplied, are [B,K,C,H,W]
        and [B,K,3,H,W]. For differing per-frame analyzer responses/reference
        axes, construct individual batches and then a PolarimetricFrameSet.
        """

        from .polar_set import PolarimetricFrameSet

        if measurements.ndim != 6 or measurements.shape[1] < 1:
            raise ValueError("Expected a nonempty analyzer frame set [B,K,A,C,H,W]")
        batch, frames, states, channels, height, width = measurements.shape

        def parameter(value: torch.Tensor | None) -> torch.Tensor | None:
            if value is None:
                return None
            value = value.to(measurements)
            if value.shape == (states,):
                value = value.reshape(1, 1, states, 1, 1, 1)
            elif value.shape == (states, channels):
                value = value.reshape(1, 1, states, channels, 1, 1)
            return torch.broadcast_to(value, measurements.shape)

        offsets, variance, valid = (parameter(value) for value in (offsets, variance, valid))
        if appearance is not None and appearance.shape != (batch, frames, channels, height, width):
            raise ValueError("Set display appearance must match [B,K,C,H,W]")
        if appearance_mask is not None:
            appearance_mask = torch.broadcast_to(appearance_mask.to(measurements), (batch, frames, channels, height, width))
        if view_rays is not None and view_rays.shape != (batch, frames, 3, height, width):
            raise ValueError("Set view rays must match [B,K,3,H,W]")
        observations = tuple(self.from_analyzers(
            measurements[:, index], angles_deg=angles_deg, response=response,
            offsets=None if offsets is None else offsets[:, index],
            variance=None if variance is None else variance[:, index],
            valid=None if valid is None else valid[:, index],
            reference_rotation_deg=reference_rotation_deg,
            appearance=None if appearance is None else appearance[:, index],
            appearance_mask=None if appearance_mask is None else appearance_mask[:, index],
            view_rays=None if view_rays is None else view_rays[:, index],
        ) for index in range(frames))
        return PolarimetricFrameSet(observations, frame_mask, illumination)
