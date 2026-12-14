"""Loss-only physical constraints for calibrated simulation ablations.

No task heads or inference inputs are expanded. Sensor-component labels used
by formation supervision must remain outside the encoder input contract.
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

from .polar_input import PolarimetricBatch, _masked_resize


def masked_average(values: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    values, mask = torch.broadcast_tensors(values, mask.to(values))
    return (values * mask).sum() / mask.sum().clamp_min(1.0)


def sample_average(values: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    values, mask = torch.broadcast_tensors(values, mask.to(values))
    return (values * mask).flatten(1).sum(dim=1) / mask.flatten(1).sum(dim=1).clamp_min(1.0)


def analyzer_residual(
    stokes: torch.Tensor, batch: PolarimetricBatch, *, noise_weighted: bool,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Use the same variance scale for local and spatially uniform controls."""

    if batch.analyzers is None or batch.analyzers.variance is None:
        raise ValueError("Calibrated observations and variance are required")
    with torch.autocast(device_type=stokes.device.type, enabled=False):
        stokes = stokes.float()
        size = tuple(stokes.shape[-2:])
        observation = batch.analyzers
        measured, mask = _masked_resize(observation.values, observation.mask, size)
        # Pool only observed pixels. This conservative spatial statistic is
        # deliberately not the variance of an independent-pixel mean.
        variance, _ = _masked_resize(observation.variance, observation.mask, size)
        if not noise_weighted:
            # One spatially uniform variance per sample/analyzer/band. Both
            # variants use known noise and the same coefficient; only locality
            # of the weighting differs.
            variance = (variance * mask).sum(dim=(-2, -1), keepdim=True) / mask.sum(
                dim=(-2, -1), keepdim=True
            ).clamp_min(1.0)
        residual = (observation.project(stokes) - measured) / variance.clamp_min(1e-8).sqrt()
        return residual, mask


def measurement_loss(
    physical_stokes: tuple[torch.Tensor, ...], batch: PolarimetricBatch, *, noise_weighted: bool,
) -> torch.Tensor:
    losses = []
    for stokes in physical_stokes:
        if stokes.ndim == 6:
            if stokes.shape[1] != 1:
                raise ValueError("This simulation protocol uses K=1")
            stokes = stokes[:, 0]
        residual, mask = analyzer_residual(stokes, batch, noise_weighted=noise_weighted)
        losses.append(masked_average(F.smooth_l1_loss(residual, torch.zeros_like(residual), reduction="none"), mask))
    if not losses:
        raise ValueError("At least one physical scale is required")
    return torch.stack(losses).mean()


def measurement_diagnostics(
    physical_stokes: tuple[torch.Tensor, ...], batch: PolarimetricBatch, *, per_sample: bool = False,
) -> dict[str, torch.Tensor]:
    rms, mae = [], []
    average = sample_average if per_sample else masked_average
    for stokes in physical_stokes:
        stokes = stokes[:, 0] if stokes.ndim == 6 else stokes
        residual, mask = analyzer_residual(stokes, batch, noise_weighted=True)
        observation = batch.analyzers
        measured, _ = _masked_resize(observation.values, observation.mask, tuple(stokes.shape[-2:]))
        rms.append(average(residual.square(), mask).sqrt())
        mae.append(average((observation.project(stokes.float()) - measured).abs(), mask))
    return {"probe_noise_normalized_rms": torch.stack(rms).mean(dim=0),
            "probe_analyzer_mae": torch.stack(mae).mean(dim=0)}


def perspective_curl(
    normal: torch.Tensor, intrinsics: torch.Tensor, mask: torch.Tensor,
    *, denominator_floor: float = 0.2,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Curl in normalized camera coordinates, not an orthographic surrogate.

    X=Z*(x,y,1), so d_u log Z=-n_x/(f_x*n.r). Central differences are
    used only where the centre and all four neighbours are valid. A signed
    denominator floor bounds grazing predictions without dropping their loss.
    """

    if normal.ndim != 4 or normal.shape[1] != 3 or intrinsics.shape != (normal.shape[0], 3, 3):
        raise ValueError("Expected normals [B,3,H,W] and K [B,3,3]")
    if min(normal.shape[-2:]) < 3 or denominator_floor <= 0:
        raise ValueError("Integrability requires a positive floor and at least 3x3 pixels")
    if mask.ndim == 3:
        mask = mask[:, None]
    if mask.shape != normal[:, :1].shape:
        raise ValueError("Expected normal validity [B,1,H,W]")
    with torch.autocast(device_type=normal.device.type, enabled=False):
        normal, intrinsics = normal.float(), intrinsics.float()
        height, width = normal.shape[-2:]
        v, u = torch.meshgrid(torch.arange(height, device=normal.device),
                              torch.arange(width, device=normal.device), indexing="ij")
        fx, fy = intrinsics[:, 0, 0, None, None], intrinsics[:, 1, 1, None, None]
        if bool(((fx <= 0) | (fy <= 0)).any()):
            raise ValueError("Focal lengths must be positive")
        x = (u - intrinsics[:, 0, 2, None, None]) / fx
        y = (v - intrinsics[:, 1, 2, None, None]) / fy
        denominator = normal[:, 0] * x + normal[:, 1] * y + normal[:, 2]
        sign = torch.where(denominator < 0, -1.0, 1.0)
        denominator = sign * denominator.abs().clamp_min(denominator_floor)
        gu, gv = -normal[:, 0] / (fx * denominator), -normal[:, 1] / (fy * denominator)
        curl = 0.5 * fx * fy * (
            gu[:, 2:, 1:-1] - gu[:, :-2, 1:-1]
            - gv[:, 1:-1, 2:] + gv[:, 1:-1, :-2]
        )
        mask = mask[:, 0].to(curl)
        support = (mask[:, 1:-1, 1:-1] * mask[:, 2:, 1:-1] * mask[:, :-2, 1:-1]
                   * mask[:, 1:-1, 2:] * mask[:, 1:-1, :-2])
        return curl, support


def integrability_loss(normal: torch.Tensor, intrinsics: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    curl, support = perspective_curl(normal, intrinsics, mask)
    return masked_average(F.smooth_l1_loss(curl, torch.zeros_like(curl), reduction="none"), support)


def formation_stokes(
    clear_rgb: torch.Tensor, clean_qu: torch.Tensor, transmission: torch.Tensor, backscatter: torch.Tensor,
) -> torch.Tensor:
    """Known synthetic component supervision; clear_rgb is the head output."""

    if clean_qu.shape != (clear_rgb.shape[0], 2, *clear_rgb.shape[1:]):
        raise ValueError("Expected known synthetic clean q/u [B,2,C,H,W]")
    if transmission.shape != clear_rgb.shape or backscatter.shape != (clear_rgb.shape[0], 3, *clear_rgb.shape[1:]):
        raise ValueError("Synthetic scattering component shapes differ")
    clean = torch.cat((clear_rgb[:, None], clear_rgb[:, None] * clean_qu), dim=1)
    return transmission[:, None] * clean + backscatter


def formation_loss(
    clear_rgb: torch.Tensor, batch: PolarimetricBatch, clean_qu: torch.Tensor,
    transmission: torch.Tensor, backscatter: torch.Tensor,
) -> torch.Tensor:
    with torch.autocast(device_type=clear_rgb.device.type, enabled=False):
        stokes = formation_stokes(clear_rgb.float(), clean_qu.float(), transmission.float(), backscatter.float())
        residual, mask = analyzer_residual(stokes, batch, noise_weighted=True)
        return masked_average(F.smooth_l1_loss(residual, torch.zeros_like(residual), reduction="none"), mask)
