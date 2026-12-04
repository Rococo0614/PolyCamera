"""Analytic linear shape-from-polarization controls.

The utilities expose diffuse/specular candidate normals without pretending that
the inherent azimuth and reflection-type ambiguities have been solved.
"""

from __future__ import annotations

import numpy as np


ANALYZER_ANGLES_DEG = (0.0, 45.0, 90.0, 135.0)


def stokes_from_angle_rgb(angle_rgb: np.ndarray) -> np.ndarray:
    """Return ``[..., 3, C]`` linear Stokes from ``[..., 4, C]`` images."""

    values = np.asarray(angle_rgb, dtype=np.float64)
    if values.shape[-2] != 4:
        raise ValueError("Expected the penultimate dimension to contain four analyzers")
    i0, i45, i90, i135 = np.moveaxis(values, -2, 0)
    s0 = 0.5 * (i0 + i45 + i90 + i135)
    s1 = i0 - i90
    s2 = i45 - i135
    return np.stack((s0, s1, s2), axis=-2)


def angle_rgb_from_stokes(stokes: np.ndarray) -> np.ndarray:
    """Synthesize ``[..., 4, C]`` analyzer observations from linear Stokes."""

    values = np.asarray(stokes, dtype=np.float64)
    if values.shape[-2] != 3:
        raise ValueError("Expected the penultimate dimension to contain S0/S1/S2")
    theta = np.deg2rad(np.asarray(ANALYZER_ANGLES_DEG, dtype=np.float64))
    design = 0.5 * np.stack(
        (np.ones_like(theta), np.cos(2.0 * theta), np.sin(2.0 * theta)), axis=1
    )
    return np.einsum("as,...sc->...ac", design, values)


def polarization_from_angle_rgb(
    angle_rgb: np.ndarray, *, epsilon: float = 1e-8
) -> dict[str, np.ndarray]:
    """Return channel-averaged S0, q/u, DoLP and AoLP."""

    stokes_rgb = stokes_from_angle_rgb(angle_rgb)
    stokes = stokes_rgb.mean(axis=-1)
    s0, s1, s2 = np.moveaxis(stokes, -1, 0)
    denominator = np.maximum(s0, epsilon)
    q = s1 / denominator
    u = s2 / denominator
    return {
        "stokes_rgb": stokes_rgb,
        "stokes": stokes,
        "s0": s0,
        "q": q,
        "u": u,
        "dolp": np.sqrt(q * q + u * u),
        "aolp_rad": 0.5 * np.arctan2(u, q),
    }


def diffuse_dolp(theta_rad: np.ndarray, refractive_index: float = 1.5) -> np.ndarray:
    """Diffuse Fresnel DoLP for an unpolarized source."""

    theta = np.asarray(theta_rad, dtype=np.float64)
    n = float(refractive_index)
    sin2 = np.sin(theta) ** 2
    cos = np.cos(theta)
    root = np.sqrt(np.maximum(n * n - sin2, 0.0))
    numerator = (n - 1.0 / n) ** 2 * sin2
    denominator = (
        2.0
        + 2.0 * n * n
        - (n + 1.0 / n) ** 2 * sin2
        + 4.0 * cos * root
    )
    return numerator / np.maximum(denominator, 1e-12)


def specular_dolp(theta_rad: np.ndarray, refractive_index: float = 1.5) -> np.ndarray:
    """Specular Fresnel DoLP for a dielectric interface."""

    theta = np.asarray(theta_rad, dtype=np.float64)
    n = float(refractive_index)
    sin2 = np.sin(theta) ** 2
    cos = np.cos(theta)
    root = np.sqrt(np.maximum(n * n - sin2, 0.0))
    numerator = 2.0 * sin2 * cos * root
    denominator = n * n - sin2 - n * n * sin2 + 2.0 * sin2**2
    return numerator / np.maximum(np.abs(denominator), 1e-12)


def _nearest_lookup(values: np.ndarray, lookup: np.ndarray, theta: np.ndarray) -> np.ndarray:
    flat = np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0).reshape(-1)
    order = np.argsort(lookup, kind="stable")
    x = np.asarray(lookup)[order]
    y = np.asarray(theta)[order]
    unique, indices = np.unique(x, return_index=True)
    interpolated = np.interp(flat, unique, y[indices], left=y[indices][0], right=y[indices][-1])
    return interpolated.reshape(np.shape(values))


def invert_diffuse_dolp(
    dolp: np.ndarray, refractive_index: float = 1.5, *, samples: int = 4096
) -> np.ndarray:
    theta = np.linspace(0.0, np.pi / 2.0 - 1e-5, samples)
    return _nearest_lookup(dolp, diffuse_dolp(theta, refractive_index), theta)


def invert_specular_dolp(
    dolp: np.ndarray, refractive_index: float = 1.5, *, samples: int = 4096
) -> tuple[np.ndarray, np.ndarray]:
    theta = np.linspace(0.0, np.pi / 2.0 - 1e-5, samples)
    lookup = specular_dolp(theta, refractive_index)
    peak = int(np.argmax(lookup))
    low = _nearest_lookup(dolp, lookup[: peak + 1], theta[: peak + 1])
    high = _nearest_lookup(dolp, lookup[peak:], theta[peak:])
    return low, high


def normal_from_zenith_azimuth(theta: np.ndarray, phi: np.ndarray) -> np.ndarray:
    sin_theta = np.sin(theta)
    return np.stack(
        (sin_theta * np.cos(phi), sin_theta * np.sin(phi), np.cos(theta)), axis=-1
    )


def analytic_normal_candidates(
    dolp: np.ndarray, aolp_rad: np.ndarray, *, refractive_index: float = 1.5
) -> np.ndarray:
    """Return two diffuse and four specular normal candidates per pixel."""

    rho = np.clip(np.asarray(dolp, dtype=np.float64), 0.0, 1.0)
    phi = np.asarray(aolp_rad, dtype=np.float64)
    diffuse_theta = invert_diffuse_dolp(rho, refractive_index)
    specular_low, specular_high = invert_specular_dolp(rho, refractive_index)
    candidates = [
        normal_from_zenith_azimuth(diffuse_theta, phi),
        normal_from_zenith_azimuth(diffuse_theta, phi + np.pi),
    ]
    for theta in (specular_low, specular_high):
        candidates.extend(
            (
                normal_from_zenith_azimuth(theta, phi + np.pi / 2.0),
                normal_from_zenith_azimuth(theta, phi - np.pi / 2.0),
            )
        )
    return np.stack(candidates, axis=-2)


def select_diffuse_convex_candidate(candidates: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Resolve only the diffuse pi ambiguity using a fixed mask-centroid prior."""

    values = np.asarray(candidates, dtype=np.float64)
    if values.shape[-2] < 2:
        raise ValueError("At least two diffuse candidates are required")
    valid = np.asarray(mask, dtype=bool)
    y, x = np.mgrid[: valid.shape[0], : valid.shape[1]]
    if valid.any():
        cy, cx = np.mean(np.argwhere(valid), axis=0)
    else:
        cy, cx = (valid.shape[0] - 1) / 2.0, (valid.shape[1] - 1) / 2.0
    radial = np.stack((x - cx, y - cy), axis=-1)
    radial /= np.maximum(np.linalg.norm(radial, axis=-1, keepdims=True), 1e-8)
    diffuse = values[..., :2, :]
    score = np.sum(diffuse[..., :2] * radial[..., None, :], axis=-1)
    choice = np.argmax(score, axis=-1)
    return np.take_along_axis(diffuse, choice[..., None, None], axis=-2)[..., 0, :]


def oracle_candidate_error_degrees(
    candidates: np.ndarray, target: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    values = np.asarray(candidates, dtype=np.float64)
    truth = np.asarray(target, dtype=np.float64)
    truth = truth / np.maximum(np.linalg.norm(truth, axis=-1, keepdims=True), 1e-12)
    dot = np.sum(values * truth[..., None, :], axis=-1)
    errors = np.rad2deg(np.arccos(np.clip(dot, -1.0, 1.0)))
    choice = np.argmin(errors, axis=-1)
    selected = np.take_along_axis(values, choice[..., None, None], axis=-2)[..., 0, :]
    return np.min(errors, axis=-1), selected


def periodic_angle_error_degrees(prediction_rad: np.ndarray, target_rad: np.ndarray) -> np.ndarray:
    difference = np.asarray(prediction_rad) - np.asarray(target_rad)
    return np.abs((difference + np.pi / 2.0) % np.pi - np.pi / 2.0) * 180.0 / np.pi
