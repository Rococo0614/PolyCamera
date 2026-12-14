#!/usr/bin/env python3
"""Run the deterministic TSPOT4 assumption-range sensitivity screen."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import platform
from typing import Any

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path(__file__).parent / "speos" / "tspot4_sensitivity_config_v1.json"
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".py", ".svg", ".txt"}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def repository_relative(path: Path, label: str) -> str:
    try:
        relative = path.resolve().relative_to(REPO_ROOT)
    except ValueError as exc:
        raise ValueError(f"{label} must be inside the repository: {path}") from exc
    return str(relative).replace("\\", "/")


def spherical_position(radius_m: float, polar_deg: float, azimuth_deg: float) -> np.ndarray:
    polar = math.radians(polar_deg)
    azimuth = math.radians(azimuth_deg)
    return radius_m * np.array(
        [
            math.sin(polar) * math.cos(azimuth),
            math.sin(polar) * math.sin(azimuth),
            math.cos(polar),
        ],
        dtype=np.float64,
    )


def mode_a_light_positions(geometry: dict[str, Any]) -> np.ndarray:
    radius_m = geometry["light_effective_radius_mm"] / 1000.0
    return np.stack(
        [
            spherical_position(
                radius_m,
                geometry["light_polar_angle_deg"],
                azimuth,
            )
            for azimuth in geometry["light_azimuth_angles_deg"]
        ]
    )


def mode_b_light_positions(geometry: dict[str, Any]) -> np.ndarray:
    positions = mode_a_light_positions(geometry)
    positions[:, 2] = 0.0
    return positions


def mode_a_camera_position(geometry: dict[str, Any]) -> np.ndarray:
    return spherical_position(
        geometry["camera_effective_radius_mm"] / 1000.0,
        geometry["camera_polar_angle_deg"],
        geometry["camera_azimuth_deg"],
    )


def camera_visible(
    points: np.ndarray, normals: np.ndarray, camera_position: np.ndarray
) -> np.ndarray:
    to_camera = camera_position - points
    to_camera /= np.linalg.norm(to_camera, axis=1, keepdims=True)
    return np.sum(normals * to_camera, axis=1) > 0.0


def sample_mode_a_surfaces(
    geometry: dict[str, Any], scene: dict[str, Any]
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    camera = mode_a_camera_position(geometry)
    proxies = scene["surface_proxies"]
    envelope_radius_m = geometry["sample_envelope_diameter_mm"] / 2000.0
    envelope_height_m = geometry["sample_envelope_height_mm"] / 1000.0

    sphere = proxies["upper_hemisphere_envelope"]
    elevation_count = sphere["equal_area_elevation_samples"]
    azimuth_count = sphere["azimuth_samples"]
    z_normal = (np.arange(elevation_count, dtype=np.float64) + 0.5) / elevation_count
    azimuth = np.linspace(0.0, 2.0 * np.pi, azimuth_count, endpoint=False)
    zz, pp = np.meshgrid(z_normal, azimuth, indexing="ij")
    radial = np.sqrt(np.maximum(0.0, 1.0 - zz**2))
    sphere_normals = np.stack(
        (radial * np.cos(pp), radial * np.sin(pp), zz), axis=-1
    ).reshape(-1, 3)
    sphere_points = envelope_radius_m * sphere_normals
    sphere_visible = camera_visible(sphere_points, sphere_normals, camera)

    cylinder = proxies["cylinder_side_envelope"]
    height_count = cylinder["height_samples"]
    azimuth_count = cylinder["azimuth_samples"]
    z = (
        (np.arange(height_count, dtype=np.float64) + 0.5) / height_count - 0.5
    ) * envelope_height_m
    azimuth = np.linspace(0.0, 2.0 * np.pi, azimuth_count, endpoint=False)
    zz, pp = np.meshgrid(z, azimuth, indexing="ij")
    radius_m = envelope_radius_m
    cylinder_points = np.stack(
        (radius_m * np.cos(pp), radius_m * np.sin(pp), zz), axis=-1
    ).reshape(-1, 3)
    cylinder_normals = np.stack(
        (np.cos(pp), np.sin(pp), np.zeros_like(pp)), axis=-1
    ).reshape(-1, 3)
    visible = camera_visible(cylinder_points, cylinder_normals, camera)
    cylinder_points = cylinder_points[visible]
    cylinder_normals = cylinder_normals[visible]

    return {
        "upper_hemisphere_envelope": (
            sphere_points[sphere_visible],
            sphere_normals[sphere_visible],
        ),
        "cylinder_side_envelope": (cylinder_points, cylinder_normals),
    }


def sample_remote_field(scene: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    width_m, height_m = (value / 1000.0 for value in scene["field_mm"])
    count_x, count_y = scene["field_samples"]
    x = np.linspace(-width_m / 2.0, width_m / 2.0, count_x)
    y = np.linspace(-height_m / 2.0, height_m / 2.0, count_y)
    xx, yy = np.meshgrid(x, y, indexing="xy")
    z = np.full_like(xx, scene["target_distance_mm"] / 1000.0)
    points = np.stack((xx, yy, z), axis=-1).reshape(-1, 3)
    normals = np.tile(np.array([0.0, 0.0, -1.0]), (points.shape[0], 1))
    return points, normals


def cosine_power_exponent(half_power_half_angle_deg: float) -> float:
    cosine = math.cos(math.radians(half_power_half_angle_deg))
    if not 0.0 < cosine < 1.0:
        raise ValueError("beam half-power half-angle must be between 0 and 90 degrees")
    return math.log(0.5) / math.log(cosine)


def unit_lumen_contributions(
    points: np.ndarray,
    normals: np.ndarray,
    light_positions: np.ndarray,
    target_center: np.ndarray,
    half_power_half_angle_deg: float,
) -> np.ndarray:
    exponent = cosine_power_exponent(half_power_half_angle_deg)
    peak_intensity_cd_per_lm = (exponent + 1.0) / (2.0 * math.pi)
    rows = []
    for position in light_positions:
        source_axis = target_center - position
        source_axis /= np.linalg.norm(source_axis)
        ray = points - position
        distance = np.linalg.norm(ray, axis=1)
        ray_direction = ray / distance[:, None]
        emission_cosine = np.maximum(0.0, np.sum(ray_direction * source_axis, axis=1))
        incidence_cosine = np.maximum(0.0, np.sum(normals * -ray_direction, axis=1))
        rows.append(
            peak_intensity_cd_per_lm
            * emission_cosine**exponent
            * incidence_cosine
            / np.maximum(distance**2, 1e-15)
        )
    return np.stack(rows)


def medium_transmittance(
    baseline: dict[str, Any], medium_state_id: str, wavelength_nm: float
) -> tuple[float, float, float]:
    if medium_state_id == "AIR_CLEAR":
        return 0.0, 1.0, 1.0

    if medium_state_id.startswith("WATER_"):
        medium = baseline["media"]["water"]
        wavelengths = np.asarray(medium["wavelength_grid_nm"], dtype=np.float64)
        absorption = float(
            np.interp(wavelength_nm, wavelengths, medium["pure_water_absorption_m-1"])
        )
        molecular = float(
            np.interp(wavelength_nm, wavelengths, medium["molecular_scattering_m-1"])
        )
        state = next(
            item for item in medium["states"] if item["medium_scene_id"] == medium_state_id
        )
        particulate = state["particulate_b550_m-1"] * (wavelength_nm / 550.0) ** -1.0
        extinction = absorption + molecular + particulate
        path_m = medium["path_length_mm"] / 1000.0
    elif medium_state_id.startswith("FOG_"):
        medium = baseline["media"]["fog"]
        state = next(
            item for item in medium["states"] if item["medium_scene_id"] == medium_state_id
        )
        extinction = state["extinction_m-1"]
        path_m = medium["path_length_mm"] / 1000.0
    else:
        raise KeyError(f"unknown medium state: {medium_state_id}")

    return (
        float(extinction),
        math.exp(-extinction * path_m),
        math.exp(-2.0 * extinction * path_m),
    )


def percentile(values: np.ndarray, q: float) -> float:
    return float(np.percentile(values, q))


def result_metrics(
    intensity: np.ndarray,
    two_way_intensity: np.ndarray,
) -> dict[str, float]:
    peak = float(np.max(intensity))
    normalized = intensity / max(peak, 1e-300)
    positive = normalized > 1e-12
    positive_values = intensity[positive]
    if positive_values.size:
        uniformity_cv = float(np.std(positive_values) / np.mean(positive_values))
    else:
        uniformity_cv = 0.0

    return {
        "positive_coverage": float(np.mean(positive)),
        "coverage_above_10pct_peak": float(np.mean(normalized >= 0.1)),
        "coverage_above_25pct_peak": float(np.mean(normalized >= 0.25)),
        "normalized_p10": percentile(normalized, 10),
        "normalized_p50": percentile(normalized, 50),
        "normalized_p90": percentile(normalized, 90),
        "uniformity_cv_positive": uniformity_cv,
        "illuminance_lux_p10": percentile(intensity, 10),
        "illuminance_lux_p50": percentile(intensity, 50),
        "illuminance_lux_p90": percentile(intensity, 90),
        "illuminance_lux_peak": peak,
        "two_way_return_proxy_lux_p50": percentile(two_way_intensity, 50),
    }


def build_rows(
    config: dict[str, Any],
    baseline: dict[str, Any],
    mode_a_geometry: dict[str, Any],
    mode_b_geometry: dict[str, Any],
) -> list[dict[str, Any]]:
    source = config["source_model"]
    base_flux_lm = source["reference_luminous_flux_before_polarizer_lm"]
    rows: list[dict[str, Any]] = []

    for scene_id, scene in config["scenes"].items():
        if scene["scene_type"] == "camera_visible_surface":
            surfaces = sample_mode_a_surfaces(mode_a_geometry, scene)
            light_positions = mode_a_light_positions(mode_a_geometry)
            target_center = np.zeros(3, dtype=np.float64)
        elif scene["scene_type"] == "remote_field_plane":
            surfaces = {"field_plane": sample_remote_field(scene)}
            light_positions = mode_b_light_positions(mode_b_geometry)
            target_center = np.array(
                [0.0, 0.0, scene["target_distance_mm"] / 1000.0], dtype=np.float64
            )
        else:
            raise ValueError(f"unsupported scene type: {scene['scene_type']}")

        for surface_id, (points, normals) in surfaces.items():
            for beam_angle in source["beam_half_power_half_angles_deg"]:
                unit_contributions = unit_lumen_contributions(
                    points,
                    normals,
                    light_positions,
                    target_center,
                    beam_angle,
                )
                for light_state in config["light_states"]:
                    indices = np.asarray(light_state["light_indices"], dtype=int)
                    selected = unit_contributions[indices]
                    base_i = np.sum(selected, axis=0)

                    for medium_state_id in scene["medium_state_ids"]:
                        for wavelength_nm in scene["wavelengths_nm"]:
                            extinction, one_way, round_trip = medium_transmittance(
                                baseline, medium_state_id, wavelength_nm
                            )
                            for flux_scale in source["flux_scale_levels"]:
                                for transmission in source["polarizer_transmission_levels"]:
                                    post_flux = base_flux_lm * flux_scale * transmission
                                    unattenuated_i = base_i * post_flux
                                    intensity = unattenuated_i * one_way
                                    two_way_intensity = unattenuated_i * round_trip
                                    for source_dolp in source[
                                        "degree_of_linear_polarization_levels"
                                    ]:
                                        row: dict[str, Any] = {
                                            "scene_id": scene_id,
                                            "surface_id": surface_id,
                                            "sample_count": int(points.shape[0]),
                                            "medium_state_id": medium_state_id,
                                            "wavelength_nm": wavelength_nm,
                                            "light_state_id": light_state["state_id"],
                                            "light_count": len(indices),
                                            "axis_strategy": light_state["axis_strategy"],
                                            "beam_half_power_half_angle_deg": beam_angle,
                                            "cosine_power_exponent": cosine_power_exponent(beam_angle),
                                            "flux_scale": flux_scale,
                                            "polarizer_transmission": transmission,
                                            "source_dolp": source_dolp,
                                            "post_polarizer_flux_lm_per_head": post_flux,
                                            "extinction_m-1": extinction,
                                            "one_way_transmittance": one_way,
                                            "round_trip_transmittance": round_trip,
                                        }
                                        row.update(
                                            result_metrics(
                                                intensity,
                                                two_way_intensity,
                                            )
                                        )
                                        rows.append(row)
    return rows


def is_nominal_geometry_row(row: dict[str, Any]) -> bool:
    clear_state = row["medium_state_id"] in {"AIR_CLEAR", "WATER_CLEAR", "FOG_CLEAR"}
    return (
        row["flux_scale"] == 1.0
        and row["polarizer_transmission"] == 0.5
        and row["source_dolp"] == 0.99
        and row["wavelength_nm"] == 555.0
        and clear_state
    )


def gate_evaluations(
    config: dict[str, Any], nominal_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    same_axis_states = {
        "ONE_CAMERA_SIDE_0",
        "TWO_ADJACENT_SAME_AXIS",
        "THREE_CAMERA_BIASED_SAME_AXIS",
        "FOUR_SAME_AXIS",
    }
    evaluations = []
    groups: dict[tuple[str, str, float], list[dict[str, Any]]] = {}
    for row in nominal_rows:
        if row["light_state_id"] not in same_axis_states:
            continue
        key = (
            row["scene_id"],
            row["light_state_id"],
            row["beam_half_power_half_angle_deg"],
        )
        groups.setdefault(key, []).append(row)

    for (scene_id, state_id, beam_angle), group in sorted(groups.items()):
        if scene_id == "NEARFIELD_POLAR_3D":
            gate = config["screening_gates"]["near_field"]
            passed = (
                min(row["positive_coverage"] for row in group)
                >= gate["minimum_positive_coverage"]
                and min(row["coverage_above_10pct_peak"] for row in group)
                >= gate["minimum_coverage_above_10pct_peak"]
                and min(row["normalized_p10"] for row in group)
                >= gate["minimum_normalized_p10"]
                and max(row["uniformity_cv_positive"] for row in group)
                <= gate["maximum_uniformity_cv_positive"]
            )
        else:
            gate = config["screening_gates"]["remote_field"]
            passed = (
                min(row["positive_coverage"] for row in group)
                >= gate["minimum_positive_coverage"]
                and min(row["coverage_above_10pct_peak"] for row in group)
                >= gate["minimum_coverage_above_10pct_peak"]
                and min(row["normalized_p10"] for row in group)
                >= gate["minimum_normalized_p10"]
            )
        evaluations.append(
            {
                "scene_id": scene_id,
                "light_state_id": state_id,
                "light_count": group[0]["light_count"],
                "beam_half_power_half_angle_deg": beam_angle,
                "surface_ids": sorted(row["surface_id"] for row in group),
                "minimum_positive_coverage": min(
                    row["positive_coverage"] for row in group
                ),
                "minimum_coverage_above_10pct_peak": min(
                    row["coverage_above_10pct_peak"] for row in group
                ),
                "minimum_normalized_p10": min(row["normalized_p10"] for row in group),
                "maximum_uniformity_cv_positive": max(
                    row["uniformity_cv_positive"] for row in group
                ),
                "passes_assumed_geometry_gate": passed,
            }
        )
    return evaluations


def build_summary(
    config: dict[str, Any], baseline: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    source = config["source_model"]
    base_flux = source["reference_luminous_flux_before_polarizer_lm"]
    post_flux_values = [
        base_flux * scale * transmission
        for scale in source["flux_scale_levels"]
        for transmission in source["polarizer_transmission_levels"]
    ]
    nominal_rows = [row for row in rows if is_nominal_geometry_row(row)]
    evaluations = gate_evaluations(config, nominal_rows)

    two_light = [
        item for item in evaluations if item["light_state_id"] == "TWO_ADJACENT_SAME_AXIS"
    ]
    narrow_angle = min(source["beam_half_power_half_angles_deg"])
    broad_angle = max(source["beam_half_power_half_angles_deg"])

    def gate_pass(scene_id: str, angle: float) -> bool:
        return next(
            item["passes_assumed_geometry_gate"]
            for item in two_light
            if item["scene_id"] == scene_id
            and item["beam_half_power_half_angle_deg"] == angle
        )

    near_narrow = gate_pass("NEARFIELD_POLAR_3D", narrow_angle)
    near_broad = gate_pass("NEARFIELD_POLAR_3D", broad_angle)
    remote_all = all(
        item["passes_assumed_geometry_gate"]
        for item in two_light
        if item["scene_id"] != "NEARFIELD_POLAR_3D"
    )
    if near_narrow and near_broad and remote_all:
        geometry_interpretation = (
            "The adjacent two-head layout passes the assumed geometry gates across both beam bounds "
            "and all three scenes."
        )
    elif near_broad and remote_all:
        geometry_interpretation = (
            "The selected 9 degree candidate bound fails the near-field gate. A separate "
            "DS-derived 21 degree proxy passes the near-field gate, and both bounds pass the "
            "remote geometry gates; this does not validate the selected SKU or two-head sufficiency."
        )
    else:
        geometry_interpretation = (
            "The adjacent two-head layout is not robust across the assumed geometry gates; inspect "
            "the per-scene gate table before selecting the pilot count."
        )

    transmittance_table = []
    for scene_id, scene in config["scenes"].items():
        for medium_state_id in scene["medium_state_ids"]:
            for wavelength_nm in scene["wavelengths_nm"]:
                extinction, one_way, round_trip = medium_transmittance(
                    baseline, medium_state_id, wavelength_nm
                )
                transmittance_table.append(
                    {
                        "scene_id": scene_id,
                        "medium_state_id": medium_state_id,
                        "wavelength_nm": wavelength_nm,
                        "extinction_m-1": extinction,
                        "one_way_transmittance": one_way,
                        "round_trip_transmittance": round_trip,
                    }
                )

    geometry_reference = []
    for row in nominal_rows:
        geometry_reference.append(
            {
                "scene_id": row["scene_id"],
                "surface_id": row["surface_id"],
                "light_state_id": row["light_state_id"],
                "beam_half_power_half_angle_deg": row[
                    "beam_half_power_half_angle_deg"
                ],
                "positive_coverage": row["positive_coverage"],
                "coverage_above_10pct_peak": row["coverage_above_10pct_peak"],
                "normalized_p10": row["normalized_p10"],
                "uniformity_cv_positive": row["uniformity_cv_positive"],
                "illuminance_lux_p50": row["illuminance_lux_p50"],
            }
        )

    return {
        "row_count": len(rows),
        "post_polarizer_flux_lm_per_head_range": [
            min(post_flux_values),
            max(post_flux_values),
        ],
        "post_polarizer_flux_range_factor": max(post_flux_values) / min(post_flux_values),
        "linear_two_to_four_head_gain_db": 10.0 * math.log10(2.0),
        "geometry_gate_evaluations": evaluations,
        "two_head_screen": {
            "candidate_9deg_near_field_pass": near_narrow,
            "separate_ds_21deg_proxy_near_field_pass": near_broad,
            "all_remote_geometry_bounds_pass": remote_all,
            "interpretation": geometry_interpretation,
            "absolute_power_decision": "blocked: no released minimum target illuminance, camera-return or CNR threshold",
            "procurement_boundary": "This screen does not validate two-head sufficiency for TSPOT4-WHI-9-POL. Two heads may be used only as a characterization pilot while two expansion positions and channels remain available.",
        },
        "medium_transmittance": transmittance_table,
        "polarization_scope": {
            "input_dolp_levels": source["degree_of_linear_polarization_levels"],
            "axis_strategies_recorded": sorted(
                {state["axis_strategy"] for state in config["light_states"]}
            ),
            "propagation_status": "not_modeled",
            "decision_boundary": "DoLP and axis inputs are recorded but no analyzer, aggregate-DoLP or crossed-axis conclusion is computed without a common-frame Stokes/Mueller model.",
        },
        "nominal_geometry_reference": geometry_reference,
        "linearity_note": "Flux scale and polarizer transmission scale every scalar photometric proxy linearly and do not change normalized coverage. DoLP and source-axis strategy are recorded inputs only in this scalar model.",
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    output_path = (args.output or REPO_ROOT / config["outputs"]["json"]).resolve()
    csv_path = (args.csv or REPO_ROOT / config["outputs"]["csv"]).resolve()
    try:
        config_record = repository_relative(config_path, "config")
        output_record = repository_relative(output_path, "output")
        csv_record = repository_relative(csv_path, "CSV output")
    except ValueError as exc:
        parser.error(str(exc))

    baseline_path = REPO_ROOT / config["dependencies"]["optical_baseline"]
    baseline = load_json(baseline_path)
    mode_a_geometry = load_json(REPO_ROOT / config["dependencies"]["mode_a_geometry"])
    mode_b_geometry = load_json(REPO_ROOT / config["dependencies"]["mode_b_geometry"])
    rows = build_rows(config, baseline, mode_a_geometry, mode_b_geometry)
    summary = build_summary(config, baseline, rows)

    input_hashes = {
        "config": sha256(config_path),
        "script": sha256(Path(__file__).resolve()),
    }
    for key, relative_path in config["dependencies"].items():
        input_hashes[key] = sha256(REPO_ROOT / relative_path)

    if output_record != config["outputs"]["json"] and args.output is None:
        parser.error("default JSON output disagrees with the configuration")
    if csv_record != config["outputs"]["csv"] and args.csv is None:
        parser.error("default CSV output disagrees with the configuration")
    write_csv(csv_path, rows)

    result = {
        "experiment_id": "polycamera-tspot4-sensitivity-results-v1",
        "schema_version": 1,
        "date": config["date"],
        "execution_status": "analytic_proxy_completed",
        "speos_execution_status": "not_run",
        "model": "normalized cosine-power point sources, direct incident scalar illuminance and scalar Beer-Lambert attenuation",
        "config_path": config_record,
        "input_sha256": input_hashes,
        "hash_convention": "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions",
        "runtime": {
            "python": platform.python_version(),
            "numpy": np.__version__,
        },
        "claim_boundary": config["claim_boundary"],
        "row_table": {
            "path": csv_record,
            "sha256": sha256(csv_path),
            "row_count": len(rows),
            "columns": list(rows[0]),
        },
        "summary": summary,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")
    print(f"Wrote {len(rows)} sensitivity rows to {output_path}")
    print(f"Wrote tabular evidence to {csv_path}")
    print(summary["two_head_screen"]["interpretation"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
