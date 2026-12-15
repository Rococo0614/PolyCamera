"""Differentiable measurement and task-specific linear-polarization constraints."""

from __future__ import annotations

import torch
import torch.nn.functional as F

from .polar_input import (
    PolarimetricBatch,
    _masked_covariance_resize,
    _masked_resize,
    _resize,
    _rgb,
)
from .polar_set import PolarimetricFrameSet


def _check_stokes(stokes: torch.Tensor) -> None:
    if stokes.ndim != 5 or stokes.shape[1] != 3 or stokes.shape[2] not in (1, 3):
        raise ValueError("Expected linear Stokes [B,3,C=1|3,H,W]")


def stokes_from_latent(latent: torch.Tensor) -> torch.Tensor:
    """Nine unconstrained channels -> RGB Stokes inside the physical cone.

    S0=softplus(a), (q,u)=(b,c)/sqrt(1+b²+c²). This avoids an AoLP
    discontinuity and has finite gradients at zero polarization.
    """

    if latent.ndim != 4 or latent.shape[1] != 9:
        raise ValueError("Expected a nine-channel physical bottleneck [B,9,H,W]")
    a, b, c = latent.reshape(latent.shape[0], 3, 3, *latent.shape[-2:]).unbind(dim=1)
    s0 = F.softplus(a)
    radius = torch.sqrt(1.0 + b.square() + c.square())
    return torch.stack((s0, s0 * b / radius, s0 * c / radius), dim=1)


def stokes_cone_penalty(stokes: torch.Tensor) -> torch.Tensor:
    _check_stokes(stokes)
    s0 = stokes[:, 0]
    amplitude = torch.linalg.vector_norm(stokes[:, 1:], dim=1)
    return (F.relu(-s0) + F.relu(amplitude - s0)).mean()


def _masked_mean(values: torch.Tensor, mask: torch.Tensor, *, reduction: str = "mean") -> torch.Tensor:
    if reduction == "none":
        return (values * mask).flatten(1).sum(dim=1) / mask.flatten(1).sum(dim=1).clamp_min(1.0)
    return (values * mask).sum() / mask.sum().clamp_min(1.0)


def polarimetric_consistency_loss(
    prediction: torch.Tensor,
    batch: PolarimetricBatch,
    *,
    use_uncertainty: bool = True,
    intensity_floor: float = 0.05,
    reduction: str = "mean",
) -> torch.Tensor:
    """Robust analyzer re-projection, or observed-Stokes consistency.

    Known sensor variances whiten residuals. Without calibration, residuals
    are intensity-normalized; missing covariance never means zero noise.
    Virtual-extrema-only observations additionally supervise DoLP, not AoLP.
    """

    _check_stokes(prediction)
    if reduction not in ("mean", "none"):
        raise ValueError("Measurement loss reduction must be mean or none (per sample)")
    if prediction.shape[0] != batch.stokes.shape[0] or intensity_floor <= 0:
        raise ValueError("Batch sizes must agree and intensity_floor must be positive")
    with torch.autocast(device_type=prediction.device.type, enabled=False):
        prediction = _rgb(prediction.float(), 2)
        evidence = batch.evidence(tuple(prediction.shape[-2:]))
        if batch.analyzers is not None:
            observed, mask = _masked_resize(
                batch.analyzers.values, batch.analyzers.mask, tuple(prediction.shape[-2:])
            )
            projected = batch.analyzers.project(prediction)
            scale = 0.5 * evidence.stokes[:, 0].clamp_min(intensity_floor).unsqueeze(1)
            if use_uncertainty and batch.analyzers.variance is not None:
                variance, variance_support = _masked_resize(
                    batch.analyzers.variance,
                    batch.analyzers.mask,
                    tuple(prediction.shape[-2:]),
                )
                scale = torch.where(
                    variance_support > 0,
                    variance.clamp_min(1e-8).sqrt(),
                    scale,
                )
            residual = (projected - observed) / scale
        else:
            mask = evidence.stokes_mask
            scale = evidence.stokes[:, :1].clamp_min(intensity_floor)
            if use_uncertainty and batch.covariance is not None:
                covariance, covariance_support = _masked_covariance_resize(
                    batch.covariance,
                    batch.stokes_mask,
                    tuple(prediction.shape[-2:]),
                )
                variance = torch.stack(
                    [covariance[:, :, index, index] for index in range(3)], dim=1
                )
                variance_support = torch.stack(
                    [covariance_support[:, :, index, index] for index in range(3)], dim=1
                )
                scale = torch.where(
                    variance_support > 0,
                    variance.clamp_min(1e-8).sqrt(),
                    scale,
                )
            residual = (prediction - evidence.stokes) / scale
        loss = _masked_mean(F.smooth_l1_loss(residual, torch.zeros_like(residual), reduction="none"), mask, reduction=reduction)
        amplitude = torch.linalg.vector_norm(prediction[:, 1:], dim=1)
        degree = amplitude / prediction[:, 0].clamp_min(1e-4)
        qu_mask = torch.minimum(evidence.availability[:, :3], evidence.availability[:, 3:6])
        scalar_only = evidence.degree_mask * (1.0 - qu_mask)
        degree_error = F.smooth_l1_loss(degree, evidence.degree, reduction="none")
        return loss + _masked_mean(degree_error, scalar_only, reduction=reduction)


def polarimetric_set_consistency_loss(
    prediction: torch.Tensor,
    batch: PolarimetricFrameSet,
    *,
    use_uncertainty: bool = True,
    intensity_floor: float = 0.05,
) -> torch.Tensor:
    """Re-project each frame's own [B,K,3,C,H,W] Stokes to its observations.

    Average captured frames within each sample, then average samples. Padding
    neither contributes a loss nor dilutes it; a longer illumination sequence
    does not automatically outweigh a single-frame sample. Fused Stokes are
    deliberately not broadcast across different illumination states.
    """

    if prediction.ndim != 6 or prediction.shape[:3] != (batch.batch_size, batch.num_frames, 3):
        raise ValueError("Expected per-frame Stokes [B,K,3,C,H,W] matching the frame set")
    losses = torch.stack([
        polarimetric_consistency_loss(
            prediction[:, index], batch.observed_frame(index), use_uncertainty=use_uncertainty,
            intensity_floor=intensity_floor, reduction="none",
        ) for index in range(batch.num_frames)
    ], dim=1)
    mask = batch.frame_mask.to(losses)
    return ((losses * mask).sum(dim=1) / mask.sum(dim=1).clamp_min(1.0)).mean()


def normal_polarization_candidates(
    normal: torch.Tensor, view_rays: torch.Tensor, *, refractive_index: float = 1.5
) -> tuple[torch.Tensor, torch.Tensor]:
    """Diffuse/specular normalized Q/U under unpolarized dielectric illumination.

    Normal and rays are in the camera frame (+X image-right, +Y image-down).
    The tangent reference is camera +X projected onto each ray plane. Signed
    normal reversal and the pi azimuth ambiguity remain unresolved.
    This model does not describe a polarized source, metals or a full pBRDF.
    """

    if normal.ndim != 4 or normal.shape[1] != 3 or view_rays.shape != normal.shape:
        raise ValueError("Expected matching normal/ray tensors [B,3,H,W]")
    if refractive_index <= 1.0:
        raise ValueError("This dielectric model requires refractive_index > 1")
    with torch.autocast(device_type=normal.device.type, enabled=False):
        normal = F.normalize(normal.float(), dim=1)
        ray = F.normalize(view_rays.float(), dim=1)
        axis_x = torch.zeros_like(ray)
        axis_x[:, 0] = 1.0
        tangent = axis_x - (axis_x * ray).sum(dim=1, keepdim=True) * ray
        axis_y = torch.zeros_like(ray)
        axis_y[:, 1] = 1.0
        fallback = axis_y - (axis_y * ray).sum(dim=1, keepdim=True) * ray
        tangent = torch.where(tangent.norm(dim=1, keepdim=True) > 1e-4, tangent, fallback)
        tangent_x = F.normalize(tangent, dim=1)
        tangent_y = torch.linalg.cross(ray, tangent_x, dim=1)
        x = (normal * tangent_x).sum(dim=1)
        y = (normal * tangent_y).sum(dim=1)
        planar = (x.square() + y.square()).clamp_min(1e-8)
        cos2 = (x.square() - y.square()) / planar
        sin2 = 2.0 * x * y / planar
        cosine = (normal * ray).sum(dim=1).abs().clamp(0, 1)
        sin2_theta = (1.0 - cosine.square()).clamp(0, 1)
        n = float(refractive_index)
        root = (n * n - sin2_theta).sqrt()
        diffuse = (n - 1.0 / n) ** 2 * sin2_theta / (
            2.0 + 2.0 * n * n - (n + 1.0 / n) ** 2 * sin2_theta + 4.0 * cosine * root
        ).clamp_min(1e-8)
        specular = 2.0 * sin2_theta * cosine * root / (
            n * n - sin2_theta - n * n * sin2_theta + 2.0 * sin2_theta.square()
        ).abs().clamp_min(1e-8)
        direction = torch.stack((cos2, sin2), dim=1)
        return diffuse.unsqueeze(1) * direction, -specular.unsqueeze(1) * direction


def normal_polarization_loss(
    normal: torch.Tensor,
    batch: PolarimetricBatch,
    *,
    refractive_index: float = 1.5,
    reflection: str = "ambiguous",
) -> torch.Tensor:
    """A branch-aware geometric constraint; never forces one Fresnel solution."""

    if batch.view_rays is None:
        raise ValueError("Geometry physics requires calibrated view rays")
    if reflection not in ("diffuse", "specular", "ambiguous"):
        raise ValueError("reflection must be diffuse, specular or ambiguous")
    rays = _resize(batch.view_rays, tuple(normal.shape[-2:]))
    candidates = normal_polarization_candidates(normal, rays, refractive_index=refractive_index)
    if reflection != "ambiguous":
        candidates = (candidates[0 if reflection == "diffuse" else 1],)
    evidence = batch.evidence(tuple(normal.shape[-2:]))
    observed = evidence.stokes[:, 1:] / evidence.stokes[:, :1].clamp_min(1e-4)
    qu_mask = evidence.availability[:, :6].reshape(normal.shape[0], 2, 3, *normal.shape[-2:])
    scalar_only = evidence.degree_mask * (1.0 - torch.minimum(qu_mask[:, 0], qu_mask[:, 1]))
    count = qu_mask.sum(dim=(1, 2)) + scalar_only.sum(dim=1)
    errors = []
    for candidate in candidates:
        residual = F.smooth_l1_loss(candidate.unsqueeze(2).expand_as(observed), observed, reduction="none")
        degree = candidate.norm(dim=1, keepdim=True).expand_as(evidence.degree)
        degree_error = F.smooth_l1_loss(degree, evidence.degree, reduction="none")
        errors.append(((residual * qu_mask).sum(dim=(1, 2)) + (degree_error * scalar_only).sum(dim=1)) / count.clamp_min(1.0))
    error = torch.stack(errors, dim=1).amin(dim=1)
    return _masked_mean(error, (count > 0).to(error.dtype))


def scattering_forward(
    clean_stokes: torch.Tensor,
    direct_transmission: torch.Tensor,
    accumulated_backscatter: torch.Tensor,
) -> torch.Tensor:
    """S_observed = t_direct * S_clean + S_backscatter (per measured band).

    Backscatter here is already accumulated along the path. For a homogeneous
    fog model it may be (1-t_back)*S_infinity. Water/active illumination need
    not share t_direct and t_back, nor is clean light assumed unpolarized.
    """

    _check_stokes(clean_stokes)
    _check_stokes(accumulated_backscatter)
    if clean_stokes.shape != accumulated_backscatter.shape:
        raise ValueError("Clean and backscatter Stokes must have matching shapes")
    if direct_transmission.ndim != 4:
        raise ValueError("Expected transmission [B,C=1|3,H,W]")
    transmission = torch.broadcast_to(direct_transmission, clean_stokes[:, 0].shape)
    if not bool(torch.isfinite(transmission).all()) or bool(((transmission < 0) | (transmission > 1)).any()):
        raise ValueError("Direct transmission must lie in [0,1]")
    return transmission.unsqueeze(1) * clean_stokes + accumulated_backscatter


def scattering_consistency_loss(
    clean_stokes: torch.Tensor,
    direct_transmission: torch.Tensor,
    accumulated_backscatter: torch.Tensor,
    batch: PolarimetricBatch,
) -> torch.Tensor:
    """Observation closure plus physical component constraints for a task head.

    Closure alone cannot identify clean radiance, transmission and backscatter
    from one frame; task supervision/calibrated references remain necessary.
    """

    observed = scattering_forward(clean_stokes, direct_transmission, accumulated_backscatter)
    return (
        polarimetric_consistency_loss(observed, batch)
        + stokes_cone_penalty(clean_stokes)
        + stokes_cone_penalty(accumulated_backscatter)
    )
