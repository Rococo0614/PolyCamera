"""Canonical color-DoFP sampling and transparent reconstruction controls."""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from .sfp import stokes_from_angle_rgb


# A canonical 4x4 color-polarization superpixel.  The phase must be replaced by
# the purchased camera's documented layout before real RAW decoding.
COLOR_LAYOUT = np.array(
    [
        [0, 1, 0, 1],
        [1, 2, 1, 2],
        [0, 1, 0, 1],
        [1, 2, 1, 2],
    ],
    dtype=np.int64,
)
ANGLE_LAYOUT = np.array(
    [
        [0, 0, 1, 1],
        [2, 0, 3, 1],
        [2, 2, 3, 3],
        [0, 2, 1, 3],
    ],
    dtype=np.int64,
)


def tiled_layout(shape: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    height, width = shape
    if height % 4 or width % 4:
        raise ValueError("Canonical CPFA simulation requires dimensions divisible by four")
    repeats = (height // 4, width // 4)
    return np.tile(COLOR_LAYOUT, repeats), np.tile(ANGLE_LAYOUT, repeats)


def sample_color_dofp(angle_rgb: np.ndarray) -> np.ndarray:
    """Sample ``[H,W,4,3]`` angle/RGB data into a scalar CPFA mosaic."""

    values = np.asarray(angle_rgb, dtype=np.float64)
    if values.ndim != 4 or values.shape[-2:] != (4, 3):
        raise ValueError("Expected [H,W,4,3] angle/RGB data")
    colors, angles = tiled_layout(values.shape[:2])
    y, x = np.mgrid[: values.shape[0], : values.shape[1]]
    return values[y, x, angles, colors]


def reconstruct_angle_rgb_tent(mosaic: np.ndarray) -> np.ndarray:
    """Transparent normalized-convolution baseline for all twelve channels."""

    values = np.asarray(mosaic, dtype=np.float64)
    colors, angles = tiled_layout(values.shape)
    ramp = np.array([1, 2, 3, 4, 5, 4, 3, 2, 1], dtype=np.float64)
    kernel = np.outer(ramp, ramp)
    output = np.empty(values.shape + (4, 3), dtype=np.float64)
    for angle in range(4):
        for color in range(3):
            observed = (angles == angle) & (colors == color)
            numerator = ndimage.convolve(values * observed, kernel, mode="mirror")
            denominator = ndimage.convolve(observed.astype(np.float64), kernel, mode="mirror")
            output[..., angle, color] = numerator / np.maximum(denominator, 1e-12)
    return output


def native_superpixel_stokes(mosaic: np.ndarray) -> np.ndarray:
    """Estimate RGB Stokes independently in every native 4x4 superpixel."""

    values = np.asarray(mosaic, dtype=np.float64)
    height, width = values.shape
    tiled_layout((height, width))
    output = np.empty((height // 4, width // 4, 3, 3), dtype=np.float64)
    for by in range(height // 4):
        for bx in range(width // 4):
            block = values[4 * by : 4 * by + 4, 4 * bx : 4 * bx + 4]
            angle_rgb = np.empty((4, 3), dtype=np.float64)
            for angle in range(4):
                for color in range(3):
                    selected = (ANGLE_LAYOUT == angle) & (COLOR_LAYOUT == color)
                    angle_rgb[angle, color] = np.mean(block[selected])
            output[by, bx] = stokes_from_angle_rgb(angle_rgb)
    return output


def upsample_stokes(stokes: np.ndarray, output_shape: tuple[int, int]) -> np.ndarray:
    values = np.asarray(stokes, dtype=np.float64)
    zoom = (output_shape[0] / values.shape[0], output_shape[1] / values.shape[1], 1, 1)
    return ndimage.zoom(values, zoom, order=1, mode="nearest", prefilter=False)


def add_mosaic_noise(
    mosaic: np.ndarray,
    *,
    photon_scale: float,
    read_noise_electrons: float,
    bit_depth: int,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    values = np.asarray(mosaic, dtype=np.float64)
    expected = np.maximum(values, 0.0) * photon_scale
    noisy = rng.poisson(expected).astype(np.float64)
    noisy += rng.normal(0.0, read_noise_electrons, values.shape)
    normalized = noisy / photon_scale
    clipped = np.clip(normalized, 0.0, 1.0)
    levels = float((1 << bit_depth) - 1)
    quantized = np.round(clipped * levels) / levels
    invalid = (normalized <= 0.0) | (normalized >= 1.0)
    return quantized, invalid
