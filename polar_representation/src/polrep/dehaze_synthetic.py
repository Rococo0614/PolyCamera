"""Historical deterministic Cityscapes synthetic raw3 formation model.

Restored for the shared-encoder K=1 comparison. Keep its random draw order and
image-unit convention identical to the archived attribution experiments.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter


@dataclass(frozen=True)
class SyntheticDehazeSample:
    clear: np.ndarray
    intensity: np.ndarray
    analyzer_images: np.ndarray
    delta_intensity: np.ndarray
    transmittance: np.ndarray


def synthesize_polarized_haze(
    clear: np.ndarray,
    segmentation: np.ndarray,
    reference_transmittance: np.ndarray,
    *,
    seed: int,
    noise_fraction: float = 0.02,
) -> SyntheticDehazeSample:
    """Use the archived 0/45/90-degree synthetic polarization formation model."""

    clear = np.asarray(clear, dtype=np.float32)
    segmentation = np.asarray(segmentation, dtype=np.int64)
    reference_transmittance = np.asarray(reference_transmittance, dtype=np.float32)
    if clear.ndim != 3 or clear.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 clear RGB, got {clear.shape}")
    if segmentation.shape != clear.shape[:2] or reference_transmittance.shape != clear.shape[:2]:
        raise ValueError("Clear, segmentation, and transmittance shapes must align")
    if not np.isfinite(clear).all() or not np.isfinite(reference_transmittance).all():
        raise ValueError("Synthetic inputs must be finite")
    if segmentation.min() < 0 or segmentation.max() >= 34 or noise_fraction < 0:
        raise ValueError("Expected label IDs in [0, 33] and nonnegative noise")

    rng = np.random.default_rng(seed)
    height, width, channels = clear.shape
    depth = -np.log(np.clip(reference_transmittance, 1.0 / 255.0, 1.0)) / 0.01
    airlight_base = rng.uniform(0.85, 0.95)
    airlight = rng.uniform(airlight_base * 0.95, airlight_base * 1.05,
                           (height, width, channels)).astype(np.float32)
    airlight = np.sort(airlight, axis=2)
    beta_base = rng.uniform(0.01, 0.02)
    beta = rng.uniform(beta_base * 0.95, beta_base * 1.05,
                       (height, width, channels)).astype(np.float32)
    beta = np.sort(beta, axis=2)
    p_airlight_base = rng.uniform(0.05, 0.4)
    p_airlight = rng.uniform(p_airlight_base * 0.98, p_airlight_base * 1.02,
                             (channels,)).astype(np.float32)
    p_airlight = np.clip(-np.sort(-p_airlight), 0, 1)
    p_transmission_values = rng.uniform(0.025, 0.2, (34,)).astype(np.float32)
    p_transmission_mean = p_transmission_values[segmentation]
    p_transmission_mean[segmentation == 23] = 0.0
    p_transmission_mean = gaussian_filter(p_transmission_mean, sigma=3)
    p_transmission_base = np.broadcast_to(p_transmission_mean[:, :, None],
                                          (height, width, channels))
    p_transmission = rng.normal(p_transmission_base,
                                np.maximum(p_transmission_base * 0.02, 1e-8)).astype(np.float32)
    p_transmission = np.clip(-np.sort(-p_transmission, axis=2), 0, 1)
    theta_mean = rng.uniform(-np.pi / 4, np.pi / 4)
    theta = rng.normal(theta_mean, max(abs(theta_mean) * 0.02, 1e-8),
                        (height, width, channels)).astype(np.float32)
    theta = np.clip(theta, -np.pi / 4, np.pi / 4)
    transmittance = np.exp(-beta * depth[:, :, None]).astype(np.float32)
    transmitted = clear * transmittance
    airlight_component = airlight * (1.0 - transmittance)
    intensity = transmitted + airlight_component
    delta = airlight_component * p_airlight + transmitted * p_transmission
    alpha = np.asarray([0.0, np.pi / 4, np.pi / 2], dtype=np.float32)
    cosine = np.cos(2.0 * (alpha[:, None, None, None] - theta[None])).astype(np.float32)
    analyzer = intensity[None] / 2.0 - delta[None] * cosine / 2.0
    if noise_fraction:
        analyzer = rng.normal(analyzer, np.maximum(analyzer * noise_fraction, 1e-8))
    analyzer = np.clip(analyzer, 0, 1).astype(np.float32)
    estimated_intensity = np.clip(analyzer[0] + analyzer[2], 0, 1)
    cosine_component = analyzer[2] - analyzer[0]
    sine_component = estimated_intensity - 2.0 * analyzer[1]
    estimated_dolp = np.clip(np.sqrt(cosine_component**2 + sine_component**2)
                             / (estimated_intensity + 1e-7), 0, 1)
    estimated_delta = (estimated_intensity * estimated_dolp).astype(np.float32)
    return SyntheticDehazeSample(
        np.clip(clear, 0, 1).astype(np.float32), estimated_intensity.astype(np.float32),
        analyzer, estimated_delta, transmittance,
    )


def adapter_input(mode: str, sample: SyntheticDehazeSample) -> np.ndarray:
    """Preserve the archived matched twelve-channel input convention."""

    zeros = np.zeros_like(sample.intensity, dtype=np.float32)
    if mode == "B0_intensity":
        values = [zeros, zeros, zeros, zeros]
    elif mode == "B1_repeat3":
        half = sample.intensity / 2.0
        values = [half, half, half, zeros]
    elif mode == "B2_synthetic_raw3":
        values = [*sample.analyzer_images, sample.delta_intensity]
    else:
        raise ValueError(f"Unknown mode: {mode}")
    return np.concatenate(values, axis=2).astype(np.float32)
