"""Calibrated linear-DoFP measurement and uncertainty utilities.

The functions in this module deliberately stop at linear Stokes (S0/S1/S2).
They do not claim full-Stokes or Mueller calibration.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np


def analyzer_matrix(
    angles_deg: Sequence[float] = (0.0, 45.0, 90.0, 135.0),
    *,
    gains: Sequence[float] | None = None,
    angle_offsets_deg: Sequence[float] | None = None,
) -> np.ndarray:
    """Return the N×3 linear analyzer response matrix."""

    angles = np.asarray(angles_deg, dtype=np.float64)
    gain = np.ones_like(angles) if gains is None else np.asarray(gains, dtype=np.float64)
    offsets = (
        np.zeros_like(angles)
        if angle_offsets_deg is None
        else np.asarray(angle_offsets_deg, dtype=np.float64)
    )
    if gain.shape != angles.shape or offsets.shape != angles.shape:
        raise ValueError("gains and angle offsets must match analyzer angles")
    theta = np.deg2rad(angles + offsets)
    return 0.5 * gain[:, None] * np.stack(
        [np.ones_like(theta), np.cos(2.0 * theta), np.sin(2.0 * theta)], axis=1
    )


def estimate_stokes_wls(
    measurements: np.ndarray,
    matrix: np.ndarray,
    *,
    variance: np.ndarray | None = None,
    offset: np.ndarray | None = None,
) -> np.ndarray:
    """Estimate S0/S1/S2 with weighted least squares.

    ``measurements`` is ``[..., N]``. ``variance`` may be ``[N]`` or
    ``[..., N]``. The latter supports signal-dependent shot noise.
    """

    values = np.asarray(measurements, dtype=np.float64)
    design = np.asarray(matrix, dtype=np.float64)
    if values.shape[-1] != design.shape[0] or design.shape[1] != 3:
        raise ValueError("measurement/analyzer dimensions do not agree")
    corrected = values - (0.0 if offset is None else np.asarray(offset, dtype=np.float64))
    if variance is None:
        return corrected @ np.linalg.pinv(design).T
    noise = np.asarray(variance, dtype=np.float64)
    if noise.shape == (design.shape[0],):
        precision = np.diag(1.0 / np.maximum(noise, 1e-18))
        operator = np.linalg.solve(design.T @ precision @ design, design.T @ precision)
        return corrected @ operator.T
    noise = np.broadcast_to(noise, corrected.shape)
    flat_values = corrected.reshape(-1, corrected.shape[-1])
    flat_noise = noise.reshape(-1, noise.shape[-1])
    output = np.empty((flat_values.shape[0], 3), dtype=np.float64)
    for index, (sample, sample_variance) in enumerate(zip(flat_values, flat_noise)):
        precision = np.diag(1.0 / np.maximum(sample_variance, 1e-18))
        output[index] = np.linalg.solve(
            design.T @ precision @ design, design.T @ precision @ sample
        )
    return output.reshape(corrected.shape[:-1] + (3,))


def stokes_covariance(matrix: np.ndarray, variance: np.ndarray) -> np.ndarray:
    """Return the WLS covariance for one or more per-channel variances."""

    design = np.asarray(matrix, dtype=np.float64)
    noise = np.asarray(variance, dtype=np.float64)
    if noise.shape == (design.shape[0],):
        precision = np.diag(1.0 / np.maximum(noise, 1e-18))
        return np.linalg.inv(design.T @ precision @ design)
    flat = noise.reshape(-1, noise.shape[-1])
    covariance = np.empty((flat.shape[0], 3, 3), dtype=np.float64)
    for index, sample_variance in enumerate(flat):
        precision = np.diag(1.0 / np.maximum(sample_variance, 1e-18))
        covariance[index] = np.linalg.inv(design.T @ precision @ design)
    return covariance.reshape(noise.shape[:-1] + (3, 3))


def polarization_from_stokes(stokes: np.ndarray, *, epsilon: float = 1e-8) -> dict[str, np.ndarray]:
    values = np.asarray(stokes, dtype=np.float64)
    s0, s1, s2 = np.moveaxis(values, -1, 0)
    denominator = np.maximum(s0, epsilon)
    q = s1 / denominator
    u = s2 / denominator
    dolp = np.sqrt(q * q + u * u)
    aolp = 0.5 * np.arctan2(u, q)
    return {"q": q, "u": u, "dolp": dolp, "aolp_rad": aolp}


def propagate_polarization_covariance(
    stokes: np.ndarray, covariance: np.ndarray, *, epsilon: float = 1e-8
) -> dict[str, np.ndarray]:
    """First-order covariance propagation from Stokes to q/u/DoLP/AoLP."""

    values = np.asarray(stokes, dtype=np.float64)
    cov = np.asarray(covariance, dtype=np.float64)
    s0, s1, s2 = np.moveaxis(values, -1, 0)
    denominator = np.maximum(s0, epsilon)
    jacobian_qu = np.zeros(values.shape[:-1] + (2, 3), dtype=np.float64)
    jacobian_qu[..., 0, 0] = -s1 / denominator**2
    jacobian_qu[..., 0, 1] = 1.0 / denominator
    jacobian_qu[..., 1, 0] = -s2 / denominator**2
    jacobian_qu[..., 1, 2] = 1.0 / denominator
    cov_qu = jacobian_qu @ cov @ np.swapaxes(jacobian_qu, -1, -2)
    metrics = polarization_from_stokes(values, epsilon=epsilon)
    q, u, dolp = metrics["q"], metrics["u"], metrics["dolp"]
    stable_dolp = np.maximum(dolp, epsilon)
    jacobian_da = np.zeros(values.shape[:-1] + (2, 2), dtype=np.float64)
    jacobian_da[..., 0, 0] = q / stable_dolp
    jacobian_da[..., 0, 1] = u / stable_dolp
    jacobian_da[..., 1, 0] = -0.5 * u / stable_dolp**2
    jacobian_da[..., 1, 1] = 0.5 * q / stable_dolp**2
    cov_da = jacobian_da @ cov_qu @ np.swapaxes(jacobian_da, -1, -2)
    return {
        **metrics,
        "cov_qu": cov_qu,
        "cov_dolp_aolp": cov_da,
        "q_std": np.sqrt(np.maximum(cov_qu[..., 0, 0], 0.0)),
        "u_std": np.sqrt(np.maximum(cov_qu[..., 1, 1], 0.0)),
        "dolp_std": np.sqrt(np.maximum(cov_da[..., 0, 0], 0.0)),
        "aolp_std_rad": np.sqrt(np.maximum(cov_da[..., 1, 1], 0.0)),
    }


def simulate_sensor_measurement(
    stokes: np.ndarray,
    matrix: np.ndarray,
    *,
    photon_scale: float,
    read_noise_electrons: float,
    bit_depth: int = 12,
    rng: np.random.Generator | None = None,
) -> dict[str, np.ndarray]:
    """Simulate shot/read noise, clipping and quantization in normalized units."""

    generator = rng or np.random.default_rng()
    ideal = np.asarray(stokes, dtype=np.float64) @ np.asarray(matrix, dtype=np.float64).T
    expected_electrons = np.maximum(ideal, 0.0) * photon_scale
    noisy_electrons = generator.poisson(expected_electrons).astype(np.float64)
    noisy_electrons += generator.normal(0.0, read_noise_electrons, ideal.shape)
    normalized = noisy_electrons / photon_scale
    clipped = np.clip(normalized, 0.0, 1.0)
    levels = float((1 << bit_depth) - 1)
    quantized = np.round(clipped * levels) / levels
    variance = np.maximum(expected_electrons + read_noise_electrons**2, 1e-12) / photon_scale**2
    return {
        "ideal": ideal,
        "measurement": quantized,
        "variance": variance,
        "saturated": normalized >= 1.0,
        "clipped_low": normalized <= 0.0,
    }
