"""Controlled linear-polarization simulation with known sensor/scene physics.

These simulations are separate from the historical processed-image raw3
benchmark. Simulator truth is supervision/diagnostics, never encoder input.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import torch

from .polar_constraints import normal_polarization_candidates
from .polar_input import camera_rays


def sensor_response(sensor: dict[str, Any]) -> np.ndarray:
    angle = np.deg2rad(np.asarray(sensor["analyzer_angles_deg"]) + sensor["angle_offsets_deg"])
    efficiency = np.asarray(sensor["diattenuation"])
    design = 0.5 * np.stack((np.ones_like(angle), efficiency * np.cos(2 * angle),
                             efficiency * np.sin(2 * angle)), axis=1)
    gains = np.asarray(sensor["band_gains"])[:, None] * np.asarray(sensor["analyzer_gains"])[None]
    response = gains[:, :, None] * design[None]
    if response.shape != (3, 4, 3) or not np.isfinite(response).all() or np.any(gains <= 0):
        raise ValueError("Expected finite positive calibrated RGB/raw4 response")
    return response.astype(np.float32)


def linear_from_srgb(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    return np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4).astype(np.float32)


def srgb_from_linear(values: np.ndarray) -> np.ndarray:
    values = np.clip(values, 0, 1)
    return np.where(values <= 0.0031308, 12.92 * values,
                    1.055 * np.maximum(values, 0.0031308) ** (1 / 2.4) - 0.055).astype(np.float32)


def observe(stokes: np.ndarray, sensor: dict[str, Any], seed: int) -> dict[str, np.ndarray]:
    if stokes.ndim != 4 or stokes.shape[:2] != (3, 3) or not np.isfinite(stokes).all():
        raise ValueError("Expected finite linear Stokes [3,3,H,W]")
    if np.any(stokes[0] < 0) or np.any(np.linalg.norm(stokes[1:], axis=0) > stokes[0] + 1e-5):
        raise ValueError("Simulator Stokes leave the physical cone")
    response = sensor_response(sensor)
    ideal = np.einsum("cas,schw->achw", response, stokes)
    photons, read, levels = (float(sensor["photon_scale"]), float(sensor["read_noise_electrons"]),
                             int(sensor["quantization_levels"]))
    if photons <= 0 or read < 0 or levels < 1:
        raise ValueError("Invalid synthetic sensor parameters")
    rng = np.random.default_rng(seed)
    noisy = (rng.poisson(np.maximum(ideal, 0) * photons) + rng.normal(0, read, ideal.shape)) / photons
    angles = (np.round(np.clip(noisy, 0, 1) * levels) / levels).astype(np.float32)
    valid = ((noisy > 0) & (noisy < 1) & (angles > 0) & (angles < 1)).astype(np.float32)
    variance = (np.maximum(ideal, 0) / photons + (read / photons) ** 2 + 1 / (12 * levels**2)).astype(np.float32)
    # Display is estimated only from the actual noisy measurements. It never
    # uses ground-truth S0, even though the simulator has it available.
    estimated = np.einsum("csa,achw->schw", np.linalg.pinv(response), angles)
    return {"angles": angles, "variance": variance, "valid": valid,
            "estimated_s0": np.clip(estimated[0], 0, 1).astype(np.float32),
            "true_stokes": stokes.astype(np.float32)}


def geometry_scene(size: int, spec: dict[str, Any], sensor: dict[str, Any],
                   shape_seed: int, observation_seed: int, family: str) -> dict[str, np.ndarray]:
    if size < 16 or family not in spec["families"]:
        raise ValueError("Invalid geometry simulation size/family")
    rng = np.random.default_rng(shape_seed)
    focal = float(spec["focal_length_per_pixel_size"]) * size
    intrinsic = np.array([[focal, 0, (size - 1) / 2], [0, focal, (size - 1) / 2], [0, 0, 1]], dtype=np.float32)
    y, x = np.mgrid[:size, :size].astype(np.float32)
    x, y = (x - intrinsic[0, 2]) / focal, (y - intrinsic[1, 2]) / focal
    z0 = rng.uniform(*spec["central_depth_m_range"])
    ax, ay = rng.uniform(-0.7, 0.7, 2)
    log_depth = np.log(z0) + ax * x + ay * y
    gx, gy = np.full_like(x, ax), np.full_like(y, ay)
    if family == "plane":
        # n=(ax, ay, -1) and n.P=-z0, with P=Z*(x,y,1).
        # A linear log-depth field would be smooth but would not be a plane.
        denominator = 1 - ax * x - ay * y
        if np.any(denominator <= 0):
            raise ValueError("Synthetic plane crosses the camera horizon")
        log_depth = np.log(z0) - np.log(denominator)
        gx, gy = ax / denominator, ay / denominator
    elif family in ("quadratic", "bowl"):
        bx, by = rng.uniform(-2, 2, 2) if family == "quadratic" else rng.uniform(1, 3, 2)
        cross = rng.uniform(-1, 1) if family == "quadratic" else 0
        log_depth += 0.5 * bx * x**2 + 0.5 * by * y**2 + cross * x * y
        gx += bx * x + cross * y
        gy += by * y + cross * x
    elif family == "waves":
        amplitude, omega = rng.uniform(0.015, 0.035), rng.uniform(8, 16)
        px, py = rng.uniform(-np.pi, np.pi, 2)
        log_depth += amplitude * np.sin(omega * x + px) * np.cos(omega * y + py)
        gx += amplitude * omega * np.cos(omega * x + px) * np.cos(omega * y + py)
        gy -= amplitude * omega * np.sin(omega * x + px) * np.sin(omega * y + py)
    depth = np.exp(log_depth).astype(np.float32)
    normal = np.stack((gx, gy, -(1 + gx * x + gy * y))).astype(np.float32)
    normal /= np.linalg.norm(normal, axis=0, keepdims=True)
    rays = camera_rays(torch.from_numpy(intrinsic)[None], (size, size))[0]
    diffuse, _ = normal_polarization_candidates(torch.from_numpy(normal)[None], rays[None],
                                               refractive_index=float(spec["refractive_index"]))
    qu = diffuse[0].numpy()[:, None]
    texture = rng.uniform(0.25, 0.75, (3, 1, 1)).astype(np.float32)
    texture = texture * (1 + 0.12 * np.sin(rng.uniform(15, 40) * x + rng.uniform(-3, 3))
                         * np.cos(rng.uniform(15, 40) * y + rng.uniform(-3, 3)))
    light = np.array([0.15, -0.1, -1], dtype=np.float32)
    light /= np.linalg.norm(light)
    shading = np.maximum(np.einsum("chw,c->hw", normal, light), 0.05)
    exposure = rng.uniform(0.5, 1.1)
    s0 = (texture * shading * exposure).astype(np.float32)
    stokes = np.concatenate((s0[None], s0[None] * qu), axis=0)
    fields = observe(stokes, sensor, observation_seed)
    mask = np.ones((1, size, size), dtype=np.float32)
    mask[:, :2] = mask[:, -2:] = 0
    mask[:, :, :2] = mask[:, :, -2:] = 0
    fields.update(appearance=srgb_from_linear(0.5 * fields.pop("estimated_s0")), target=normal,
                  mask=mask, intrinsics=intrinsic, view_rays=rays.numpy(), depth=depth)
    return fields


def scattering_scene(clear_srgb: np.ndarray, reference_transmittance: np.ndarray,
                     sensor: dict[str, Any], seed: int, *, is_clean: bool) -> dict[str, np.ndarray]:
    if clear_srgb.ndim != 3 or clear_srgb.shape[2] != 3 or reference_transmittance.shape != clear_srgb.shape[:2]:
        raise ValueError("Expected aligned clear RGB and synthetic reference transmission")
    clear = linear_from_srgb(clear_srgb).transpose(2, 0, 1)
    height, width = clear.shape[-2:]
    rng = np.random.default_rng(seed)
    depth = -np.log(np.clip(reference_transmittance, 1 / 255, 1)) / 0.01
    beta = rng.uniform(0.006, 0.018, (3, 1, 1)).astype(np.float32)
    transmission = np.ones_like(clear) if is_clean else np.exp(-beta * depth[None]).astype(np.float32)
    transmission_back = np.ones_like(clear) if is_clean else np.exp(-beta * rng.uniform(0.8, 1.2) * depth[None])
    airlight = rng.uniform(0.65, 0.9, (3, 1, 1)).astype(np.float32)
    angle_clean, angle_back = rng.uniform(-np.pi / 2, np.pi / 2, 2)
    degree_clean = rng.uniform(0.02, 0.15, (3, 1, 1)).astype(np.float32)
    degree_back = rng.uniform(0.05, 0.4, (3, 1, 1)).astype(np.float32)
    clean_qu = np.broadcast_to(np.stack((degree_clean * np.cos(2 * angle_clean),
                                        degree_clean * np.sin(2 * angle_clean))), (2, 3, height, width)).copy()
    back_s0 = np.broadcast_to(airlight * (1 - transmission_back), clear.shape).astype(np.float32)
    back = np.stack((back_s0, back_s0 * degree_back * np.cos(2 * angle_back),
                     back_s0 * degree_back * np.sin(2 * angle_back))).astype(np.float32)
    clean_stokes = np.concatenate((clear[None], clear[None] * clean_qu), axis=0)
    stokes = transmission[None] * clean_stokes + back
    fields = observe(stokes, sensor, seed ^ 0x5A17)
    fields.update(appearance=fields.pop("estimated_s0"), target=clear.astype(np.float32),
                  clean_qu=clean_qu.astype(np.float32), transmission=transmission, backscatter=back)
    return fields
