#!/usr/bin/env python3
"""Run the five-state 4096-pass TT03 camera source-layer anchor."""

from __future__ import annotations

import argparse
import hashlib
import html as html_module
import json
import math
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from typing import Any

import numpy as np

from run_pyspeos_v7_camera_glass_bridge import (
    merged_config as merged_glass_config,
    validate_config as validate_glass_config,
)
from run_pyspeos_v7_camera_imaging_smoke import (
    png_header,
    png_rgb16,
    radiance_hdr_rgb,
    target_projection_bounds_px,
)
from run_pyspeos_v7_camera_source_layer_probe import copy_case_results
from run_pyspeos_v7_l0_matrix import (
    add_mesh_body,
    add_rectangle_source_face,
    artifact_metadata,
    imported_context,
    load_json,
    normalized,
    orthogonal_face_axes,
    repository_relative,
    sha256,
    target_geometry,
    target_records,
    write_json,
)
from run_pyspeos_v7_tt03_dual_spot_polarization import (
    add_oriented_rectangle,
    configure_polarizer,
    merged_config as merged_polarization_config,
)
from validate_v7_camera_source_layer_anchor_results import (
    EXPECTED_CONFIG_SHA256,
    EXPECTED_EXTRACTOR_SHA256,
    EXPECTED_RUNNER_SHA256,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATION_ROOT = Path(__file__).resolve().parent
SPEOS_ROOT = SIMULATION_ROOT / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_source_layer_anchor_config_v1.json"
DEFAULT_AUDIT = SPEOS_ROOT / "v7_camera_source_layer_anchor_results_v1.json"
DEFAULT_ARTIFACT_DIRECTORY = RESULTS_ROOT / "v7_camera_source_layer_anchor_v1"
DETECTOR_IDS = ("NONE", "DA000", "DA045", "DA090", "DA135")
BASE_SOURCE_IDS = ("SOURCE_SPOT_0", "SOURCE_SPOT_90")
SOURCE_FEATURE_NAMES = (
    "SOURCE_SPOT_0_POLARIZED",
    "SOURCE_SPOT_90_POLARIZED",
)
CANONICAL_ANGLES = (0, 45, 90, 135)
HASH_CONVENTION = (
    "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions"
)
EXTRACTOR_FIELDS = {
    "detector_state_ids",
    "source_feature_names",
    "native_layer_names",
    "maps_w_m2",
    "bounds_mm",
    "pixel_size_mm",
    "integrated_flux_w",
    "native_radiometric_flux_w",
    "separation_modes",
    "source_paths",
}
REFERENCE_FIELDS = {
    "maps",
    "source_paths",
    "layer_names",
    "bounds_mm",
    "pixel_size_mm",
    "integrated_flux_w",
    "native_radiometric_flux_w",
}
CONTEXT_MATERIAL_BYTES = (
    b"OPTIS - Simple scattering surface file v2.0\r\n"
    b"PolyCamera source-layer anchor context black absorber\r\n"
    b"Reflection\r\n"
    b"100 0 0 25\r\n"
)
CONTEXT_MATERIAL_SHA256 = hashlib.sha256(CONTEXT_MATERIAL_BYTES).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def repository_path(relative: str, label: str) -> Path:
    path = (REPO_ROOT / relative).resolve()
    repository_relative(path, label)
    return path


def inverse_solver_report_metrics(path: Path) -> dict[str, Any]:
    """Parse the CPU inverse report, including hour-scale durations."""

    report = path.read_text(encoding="utf-8")

    def plain_html(fragment: str) -> str:
        return " ".join(html_module.unescape(re.sub(r"<[^>]*>", "", fragment)).split())

    def table_text(label: str) -> str:
        match = re.search(
            rf"<th\b[^>]*>\s*{re.escape(label)}\s*</th>\s*<td\b[^>]*>(.*?)</td>",
            report,
            re.I | re.S,
        )
        require(match is not None, f"solver HTML omits {label}: {path}")
        return plain_html(match.group(1))

    def table_integer(label: str) -> int:
        text = table_text(label)
        match = re.fullmatch(r"([\d,]+)", text)
        require(match is not None, f"solver HTML {label} is not an integer: {text!r}")
        return int(match.group(1).replace(",", ""))

    def optional_table_integer(label: str) -> int | None:
        match = re.search(
            rf"<th\b[^>]*>\s*{re.escape(label)}\s*</th>\s*<td\b[^>]*>(.*?)</td>",
            report,
            re.I | re.S,
        )
        if match is None:
            return None
        text = plain_html(match.group(1))
        integer = re.fullmatch(r"([\d,]+)", text)
        require(integer is not None, f"solver HTML {label} is not an integer: {text!r}")
        return int(integer.group(1).replace(",", ""))

    def list_integer(label: str) -> int:
        match = re.search(
            rf"<li\b[^>]*>\s*{re.escape(label)}\s*:\s*([\d,]+)\s*</li>",
            report,
            re.I,
        )
        require(match is not None, f"solver HTML omits {label}: {path}")
        return int(match.group(1).replace(",", ""))

    seed = re.search(r"Main\s+Seed\s*:\s*(0x[0-9a-fA-F]+)LL", report, re.I)
    require(seed is not None, f"solver HTML omits its main seed: {path}")
    duration_text = table_text("Total duration")
    duration = re.fullmatch(
        r"\s*(?:(?P<hours>[\d,]+)\s*(?:h|hrs?|hours?)\s*)?"
        r"(?:(?P<minutes>[\d,]+)\s*(?:m|min(?:ute)?s?)\s*)?"
        r"(?P<seconds>[\d,]+)\s*(?:s|sec(?:ond)?s?)\s*",
        duration_text,
        re.I,
    )
    require(duration is not None, f"solver HTML duration format differs: {duration_text!r}")
    hours = int((duration.group("hours") or "0").replace(",", ""))
    minutes = int((duration.group("minutes") or "0").replace(",", ""))
    seconds = int(duration.group("seconds").replace(",", ""))
    require(minutes < 60 or hours == 0, f"solver duration minutes are invalid: {duration_text!r}")
    require(
        seconds < 60 or (hours == 0 and minutes == 0),
        f"solver duration seconds are invalid: {duration_text!r}",
    )

    errors_text = table_text("Total number of errors")
    errors = re.fullmatch(r"([\d,]+)\s*\(([\d.eE+-]+)%\)", errors_text)
    require(errors is not None, f"solver HTML error metric differs: {errors_text!r}")
    pixel_block = re.search(
        r"Pixels\s+per\s+body\s*</button>\s*"
        r"<div\b[^>]*class=[\"'][^\"']*\bcontent\b[^\"']*[\"'][^>]*>\s*"
        r"<ul\b[^>]*>(.*?)</ul>",
        report,
        re.I | re.S,
    )
    require(pixel_block is not None, f"solver HTML omits pixels per body: {path}")
    pixels_per_body = {
        html_module.unescape(name).strip(): float(count.replace(",", ""))
        for name, count in re.findall(
            r"<li\b[^>]*>\s*([^<:]+?)\s*:\s*([\d,.]+)\s*</li>",
            pixel_block.group(1),
            re.I,
        )
    }
    require(pixels_per_body, f"solver HTML pixels-per-body list is empty: {path}")
    splitting_text = table_text("Splitting")
    if "\u2714" in splitting_text:
        splitting = True
    elif "\u2716" in splitting_text:
        splitting = False
    elif splitting_text.casefold() in {"true", "yes", "enabled", "on"}:
        splitting = True
    elif splitting_text.casefold() in {"false", "no", "disabled", "off"}:
        splitting = False
    else:
        raise RuntimeError(f"solver HTML splitting value differs: {splitting_text!r}")
    require("GPU informations" not in report, f"solver HTML identifies a GPU computation: {path}")
    return {
        "compute_backend": "cpu",
        "passes": list_integer("Number of passes"),
        "equivalent_cpu_passes": optional_table_integer("Equivalent CPU passes"),
        "emitted_photons": optional_table_integer("Number of emitted photons"),
        "total_errors": int(errors.group(1).replace(",", "")),
        "total_error_fraction": float(errors.group(2)) / 100.0,
        "source_count": table_integer("Number of sources"),
        "geometry_body_count": table_integer("Number of bodies"),
        "geometry_face_count": table_integer("Number of faces"),
        "geometry_triangle_count": table_integer("Number of triangles"),
        "gathering_rays_per_source": table_integer("Number of gathering rays per source"),
        "simulation_threads": table_integer("Total number of simulation threads"),
        "total_duration_seconds": 3600 * hours + 60 * minutes + seconds,
        "pixels_per_body": pixels_per_body,
        "main_seed_hex": seed.group(1).lower(),
        "ray_tracer_precision": table_text("Ray tracer precision"),
        "splitting": splitting,
        "maximum_surface_interactions": table_integer(
            "Maximum number of surface interactions"
        ),
    }


def viewer_import_smoke(viewer_python: Path, viewer_directory: Path) -> dict[str, Any]:
    code = """
import json
import os
import platform
import sys

viewer_directory = sys.argv[1]
sys.path.insert(0, viewer_directory)
dll_directory = os.add_dll_directory(viewer_directory)
try:
    import IllumineCore_pywrap as illumine_core
    import IllumineSpeos_pywrap as illumine_speos
    print(json.dumps({
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "architecture_bits": 64 if sys.maxsize > 2**32 else 32,
        "core_wrapper": str(illumine_core.__file__),
        "speos_wrapper": str(illumine_speos.__file__),
    }, sort_keys=True))
finally:
    dll_directory.close()
"""
    completed = subprocess.run(
        [str(viewer_python), "-c", code, str(viewer_directory)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    require(
        completed.returncode == 0,
        "Viewer wrapper import smoke failed: "
        + (completed.stderr.strip() or completed.stdout.strip()),
    )
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    require(lines, "Viewer wrapper import smoke emitted no result")
    payload = json.loads(lines[-1])
    require(
        payload["implementation"] == "CPython"
        and re.fullmatch(r"3\.10(?:\.\d+)?", payload["python"]) is not None
        and payload["architecture_bits"] == 64,
        f"Viewer wrapper Python runtime differs: {payload}",
    )
    for key in ("core_wrapper", "speos_wrapper"):
        wrapper = Path(payload[key]).resolve()
        require(wrapper.parent == viewer_directory, f"Viewer wrapper path differs: {wrapper}")
    return payload


def load_v8_reference(
    path: Path,
    glass_audit: dict[str, Any],
    acceptance: dict[str, Any],
) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as payload:
        require(set(payload.files) == REFERENCE_FIELDS, "v8 reference NPZ field set differs")
        reference = {name: payload[name].copy() for name in payload.files}
    require(
        all(not array.dtype.hasobject for array in reference.values()),
        "v8 reference NPZ contains an object array",
    )
    maps = reference["maps"]
    bounds = reference["bounds_mm"]
    pixel_size = reference["pixel_size_mm"]
    integrated = reference["integrated_flux_w"]
    native = reference["native_radiometric_flux_w"]
    require(
        maps.shape == (5, acceptance["expected_height_px"], acceptance["expected_width_px"])
        and maps.dtype == np.float32
        and bounds.shape == (5, 4)
        and bounds.dtype == np.float64
        and pixel_size.shape == (5, 2)
        and pixel_size.dtype == np.float64
        and integrated.shape == native.shape == (5,)
        and integrated.dtype == native.dtype == np.float64,
        "v8 reference NPZ shape or dtype differs",
    )
    require(
        np.all(np.isfinite(maps))
        and np.all(maps >= 0.0)
        and np.all(np.isfinite(bounds))
        and np.all(np.isfinite(pixel_size))
        and np.all(pixel_size > 0.0)
        and np.all(np.isfinite(integrated))
        and np.all(integrated > 0.0)
        and np.all(np.isfinite(native))
        and np.all(native > 0.0),
        "v8 reference NPZ contains non-physical values",
    )
    expected_paths = [
        str(repository_path(case["irradiance_xmp"]["path"], "v8 reference XMP"))
        for case in glass_audit["case_results"]
    ]
    require(
        reference["source_paths"].dtype.kind == "U"
        and [str(Path(value).resolve()) for value in reference["source_paths"].astype(str)]
        == expected_paths
        and reference["layer_names"].dtype.kind == "U"
        and reference["layer_names"].astype(str).tolist() == ["All Sources"] * 5,
        "v8 reference NPZ path or layer order differs",
    )
    pixel_area_m2 = np.prod(pixel_size, axis=1, dtype=np.float64) * 1e-6
    reintegrated = maps.sum(axis=(1, 2), dtype=np.float64) * pixel_area_m2
    rtol = acceptance["map_native_flux_relative_tolerance"]
    atol = acceptance["map_native_flux_absolute_tolerance_w"]
    require(
        np.allclose(reintegrated, integrated, rtol=rtol, atol=atol)
        and np.allclose(integrated, native, rtol=rtol, atol=atol),
        "v8 reference NPZ map/native integration differs",
    )
    require(
        np.allclose(
            integrated,
            np.asarray(
                glass_audit["quantitative_validation"]["raw_integrated_flux_w"],
                dtype=np.float64,
            ),
            rtol=1e-13,
            atol=1e-15,
        ),
        "v8 reference NPZ flux differs from its audit",
    )
    return reference


def load_resume_checkpoints(
    audit_path: Path,
    artifact_directory: Path,
    config: dict[str, Any],
    v8_seeds: list[str],
    current_report: dict[str, Any],
    plugin_path: Path,
) -> tuple[list[dict[str, Any]], list[Path], dict[str, Any]]:
    prior_hash = sha256(audit_path)
    prior = load_json(audit_path)
    require(
        prior.get("execution_status") in {"not_run", "running", "failed"},
        "only an incomplete anchor audit can be resumed",
    )
    require(
        prior.get("input_sha256", {}).get("config") == EXPECTED_CONFIG_SHA256,
        "resume audit was produced from a different config",
    )
    require(
        prior.get("input_sha256") == current_report["input_sha256"],
        "resume audit implementation, dependency, or installed-asset bindings differ",
    )
    for key in (
        "config_path",
        "hash_convention",
        "date",
        "engineering_status",
        "claim_boundary",
        "scene",
        "detector_states",
        "expected_detector_state_to_camera_angle_deg",
        "camera_frame_dofp_tile_deg",
        "layer_mode",
        "solver",
        "acceptance",
        "extractor_contract",
        "bound_evidence",
        "detector_state_to_camera_angle_deg",
        "camera",
        "preflight",
        "software",
        "analytic_target_bounds_px",
        "resolved_inputs",
    ):
        require(
            prior.get(key) == current_report.get(key),
            f"resume audit {key} differs from the current preregistration",
        )
    prior_cases = prior.get("case_results")
    require(isinstance(prior_cases, list), "resume audit case_results is not an array")
    require(len(prior_cases) <= len(DETECTOR_IDS), "resume audit has too many cases")

    completed: list[dict[str, Any]] = []
    irradiance_paths: list[Path] = []
    seeds: list[str] = []
    filenames = (
        ("camera.Irradiance.xmp", "irradiance_xmp"),
        ("camera.xmp", "camera_xmp"),
        ("camera.hdr", "hdr"),
        ("camera.png", "png"),
        ("solver_report.html", "solver_html"),
    )
    for ordinal, detector_id in enumerate(DETECTOR_IDS, start=1):
        if ordinal > len(prior_cases):
            break
        case = prior_cases[ordinal - 1]
        if case.get("execution_status") != "completed":
            require(
                not any(
                    later.get("execution_status") == "completed"
                    for later in prior_cases[ordinal:]
                ),
                "resume audit completed cases are not a contiguous prefix",
            )
            break
        require(
            case.get("solve_ordinal") == ordinal
            and case.get("detector_state_id") == detector_id
            and case.get("solver_job_state") == "FINISHED"
            and case.get("source_feature_names") == list(SOURCE_FEATURE_NAMES)
            and case.get("camera_layer_configuration")
            == {"mode_id": "BY_SOURCE", "sensor_api_method": "set_layer_type_source"},
            f"resume checkpoint {detector_id} identity differs",
        )
        require(
            "error" not in case and "project_cleanup_error" not in case,
            f"resume checkpoint {detector_id} contains an error",
        )
        expected_angle = (
            None
            if detector_id == "NONE"
            else config["expected_detector_state_to_camera_angle_deg"][detector_id]
        )
        require(
            case.get("camera_angle_deg") == expected_angle,
            f"resume checkpoint {detector_id} camera angle differs",
        )
        case_directory = artifact_directory / "cases" / detector_id
        expected_artifacts = [
            artifact_metadata(
                case_directory / filename,
                f"source_layer_anchor_{detector_id.lower()}_{role_suffix}",
            )
            for filename, role_suffix in filenames
        ]
        require(
            case.get("artifacts") == expected_artifacts,
            f"resume checkpoint {detector_id} artifact binding differs",
        )
        metrics = inverse_solver_report_metrics(case_directory / "solver_report.html")
        topology_prefix = "baseline" if detector_id == "NONE" else "analyzer"
        expected_scene = {
            "source_count": 2,
            "geometry_body_count": config["acceptance"][
                f"expected_{topology_prefix}_scene_body_count"
            ],
            "geometry_face_count": config["acceptance"][
                f"expected_{topology_prefix}_scene_face_count"
            ],
            "geometry_triangle_count": config["acceptance"][
                f"expected_{topology_prefix}_scene_triangle_count"
            ],
        }
        require(
            case.get("solver_report") == metrics
            and metrics["compute_backend"] == "cpu"
            and metrics["passes"] == config["solver"]["stop_condition_passes"]
            and metrics["gathering_rays_per_source"]
            == config["solver"]["number_of_gathering_rays_per_source"]
            and metrics["simulation_threads"] == config["solver"]["threads"]
            and metrics["splitting"] == config["solver"]["splitting"]
            and metrics["maximum_surface_interactions"]
            == config["solver"]["max_impacts"]
            and metrics["ray_tracer_precision"]
            == config["solver"]["expected_ray_tracer_precision"]
            and metrics["total_errors"]
            <= config["acceptance"]["maximum_solver_errors"]
            and metrics["total_error_fraction"]
            <= config["acceptance"]["maximum_solver_error_fraction"]
            and all(metrics[key] == value for key, value in expected_scene.items()),
            f"resume checkpoint {detector_id} solver report differs",
        )
        expected_context = {
            "body_count": config["acceptance"]["expected_context_body_count"],
            "face_count": config["acceptance"]["expected_context_face_count"],
            "triangle_count": config["acceptance"]["expected_context_triangle_count"],
        }
        require(
            all(case.get("context_import", {}).get(key) == value for key, value in expected_context.items()),
            f"resume checkpoint {detector_id} context topology differs",
        )
        html = (case_directory / "solver_report.html").read_text(encoding="utf-8")
        required_tokens = [
            "TARGET_PROCEDURAL_NBK7",
            *SOURCE_FEATURE_NAMES,
            "SOP: Optical Polished",
            "VOP: Optic",
            plugin_path.stem,
        ]
        if detector_id != "NONE":
            required_tokens.append(f"DETECTOR_ANALYZER_{detector_id}")
        require(
            all(token in html for token in required_tokens),
            f"resume checkpoint {detector_id} solver report omits a scene token",
        )
        camera = current_report["camera"]
        expected_shape = (
            int(camera["render_resolution_px"][1]),
            int(camera["render_resolution_px"][0]),
            3,
        )
        png_path = case_directory / "camera.png"
        header = png_header(png_path)
        png_pixels = png_rgb16(png_path)
        expected_png = {
            "path": repository_relative(png_path, f"{detector_id} resume PNG"),
            "nonzero_pixel_count": int(np.count_nonzero(np.max(png_pixels, axis=2) > 0)),
            **header,
        }
        require(
            header["width_px"] == expected_shape[1]
            and header["height_px"] == expected_shape[0]
            and header["bit_depth"] == 16
            and case.get("png") == expected_png,
            f"resume checkpoint {detector_id} PNG differs",
        )
        hdr_path = case_directory / "camera.hdr"
        hdr_pixels = radiance_hdr_rgb(hdr_path)
        channel_delta = float(np.ptp(hdr_pixels.astype(np.float64), axis=2).max())
        expected_hdr = {
            "path": repository_relative(hdr_path, f"{detector_id} resume HDR"),
            "integrated_signal": float(hdr_pixels[:, :, 0].sum(dtype=np.float64)),
            "maximum_channel_delta": channel_delta,
        }
        require(
            hdr_pixels.shape == expected_shape
            and np.all(np.isfinite(hdr_pixels))
            and channel_delta
            <= config["acceptance"]["maximum_monochromatic_hdr_channel_delta"]
            and case.get("hdr_preview") == expected_hdr,
            f"resume checkpoint {detector_id} HDR differs",
        )
        seed = metrics["main_seed_hex"]
        require(
            seed not in seeds and seed not in v8_seeds,
            f"resume checkpoint {detector_id} seed is not independent",
        )
        xmp_path = case_directory / "camera.Irradiance.xmp"
        require(
            case.get("irradiance_xmp")
            == {
                "path": repository_relative(xmp_path, f"{detector_id} resume XMP"),
                "sha256": sha256(xmp_path),
            },
            f"resume checkpoint {detector_id} XMP binding differs",
        )
        completed.append(case)
        irradiance_paths.append(xmp_path)
        seeds.append(seed)

    return (
        completed,
        irradiance_paths,
        {
            "prior_audit_sha256": prior_hash,
            "prior_execution_status": prior.get("execution_status"),
            "reused_completed_case_count": len(completed),
            "reused_detector_state_ids": [
                case["detector_state_id"] for case in completed
            ],
        },
    )


def validate_preregistered_config(config: dict[str, Any]) -> None:
    require(config.get("schema_version") == 1, "anchor config schema version differs")
    require(
        config.get("manifest_id")
        == "polycamera-v7-camera-source-layer-anchor-config-v1",
        "anchor manifest ID differs",
    )
    require(
        config.get("audit_id")
        == "polycamera-v7-camera-source-layer-anchor-results-v1",
        "anchor audit ID differs",
    )
    require(
        config["scene"]
        == {
            "polarization_case_id": "TT03_S0_A135_S1_A045",
            "turntable_station_id": "TT03",
            "commanded_angle_deg": 135.0,
            "target_geometry_id": "near_sphere_80",
            "material_id": "MAT_GLASS_NBK7_SMOOTH",
            "target_surface_finish": "optical_polished",
            "wavelength_nm": 500.0,
            "source_feature_names": list(SOURCE_FEATURE_NAMES),
            "source_polarizer_angles_deg": [135, 45],
        },
        "anchor scene differs from the preregistered TT03 state",
    )
    expected_detector_states = [
        {
            "state_id": "NONE",
            "parameter_file_key": None,
            "mapping_rotation_deg": None,
        },
        {
            "state_id": "DA000",
            "parameter_file_key": "linear_x_polarizer",
            "mapping_rotation_deg": 0.0,
        },
        {
            "state_id": "DA045",
            "parameter_file_key": "linear_45_degree_polarizer",
            "mapping_rotation_deg": 0.0,
        },
        {
            "state_id": "DA090",
            "parameter_file_key": "linear_y_polarizer",
            "mapping_rotation_deg": 0.0,
        },
        {
            "state_id": "DA135",
            "parameter_file_key": "linear_45_degree_polarizer",
            "mapping_rotation_deg": 90.0,
        },
    ]
    require(
        config["detector_states"] == expected_detector_states,
        "detector states must be exactly NONE/DA000/DA045/DA090/DA135",
    )
    require(
        config["expected_detector_state_to_camera_angle_deg"]
        == {"DA000": 90, "DA045": 45, "DA090": 0, "DA135": 135},
        "calibrated detector mapping preregistration differs",
    )
    require(
        config["camera_frame_dofp_tile_deg"] == [[90, 45], [135, 0]],
        "camera-frame DoFP tile differs",
    )
    require(
        config["layer_mode"]
        == {
            "mode_id": "BY_SOURCE",
            "sensor_api_method": "set_layer_type_source",
            "expected_xmp_separation_mode": "Source",
            "expected_layer_name_set": list(SOURCE_FEATURE_NAMES),
        },
        "camera source-layer mode differs",
    )
    require(
        config["solver"]
        == {
            "simulation_type": "inverse",
            "compute_backend": "cpu",
            "stop_condition_passes": 4096,
            "number_of_gathering_rays_per_source": 16,
            "threads": 16,
            "splitting": False,
            "max_impacts": 20,
            "expected_ray_tracer_precision": "Double",
        },
        "anchor solver differs from the 4096-pass CPU contract",
    )
    acceptance = config["acceptance"]
    require(
        acceptance["expected_solve_count"] == 5
        and acceptance["expected_source_layer_count"] == 10,
        "solve or source-layer count differs",
    )
    require(
        acceptance["strong_state_ids"] == ["NONE", "DA000", "DA045", "DA135"]
        and acceptance["weak_state_id"] == "DA090",
        "strong/weak state declaration differs",
    )
    require(
        acceptance["maximum_strong_integrated_flux_relative_difference"] == 0.05
        and acceptance["maximum_weak_integrated_flux_relative_difference"] == 0.20
        and acceptance["maximum_integrated_dolp_absolute_difference"] == 0.03
        and acceptance[
            "maximum_physicality_violation_fraction_absolute_difference"
        ]
        == 0.10,
        "anchor comparison thresholds differ",
    )
    require(
        acceptance["map_native_flux_relative_tolerance"] == 1e-6
        and acceptance["map_native_flux_absolute_tolerance_w"] == 1e-15,
        "map/native integration tolerances differ",
    )
    require(
        acceptance["expected_xmp_is_irradiance"] is True
        and acceptance["expected_xmp_is_radiometric_flag"] is False
        and acceptance["expected_xmp_measure_type"] == 0
        and acceptance["expected_xmp_sensor_type"] == 3,
        "empirical XMP type metadata contract differs",
    )
    require(
        acceptance["require_all_ten_layers_positive"] is True
        and acceptance["require_unique_new_seeds"] is True
        and acceptance["require_new_seeds_disjoint_from_v8"] is True,
        "positive-layer or seed requirements were disabled",
    )
    require(
        acceptance["map_symmetric_normalized_l1_is_diagnostic_only"] is True
        and acceptance["map_union_pearson_correlation_is_diagnostic_only"] is True,
        "map diagnostics must remain non-gating",
    )
    require(
        set(config["frozen_sha256"]).issubset(config["dependencies"]),
        "frozen hash key is not a dependency",
    )
    require(
        set(config["frozen_sha256"]) == set(config["dependencies"]),
        "every evidence dependency must have a preregistered hash",
    )
    require(
        config["implementation_files"]
        == {
            "runner": "hardware/simulation/run_pyspeos_v7_camera_source_layer_anchor.py",
            "source_layer_stack_extractor": (
                "hardware/simulation/extract_speos_camera_source_layer_stack.py"
            ),
            "validator": (
                "hardware/simulation/validate_v7_camera_source_layer_anchor_results.py"
            ),
        },
        "implementation file declaration differs",
    )
    require(
        set(config["extractor_contract"]["expected_npz_fields"])
        == EXTRACTOR_FIELDS,
        "source-layer stack extractor field contract differs",
    )
    require(
        config["extractor_contract"]["native_xmp_to_camera_raster_transform"]
        == "horizontal_flip",
        "native XMP transform differs",
    )

    output = config["outputs"]
    require(
        output["audit"]
        == "hardware/simulation/speos/v7_camera_source_layer_anchor_results_v1.json"
        and output["artifact_directory"]
        == "hardware/simulation/speos/results/v7_camera_source_layer_anchor_v1",
        "dedicated anchor output paths differ",
    )
    inventory = output["package_inventory"]
    paths = [record["path"] for record in inventory]
    roles = [record["role"] for record in inventory]
    require(
        len(paths) == len(set(paths)) == 29,
        "package inventory must contain exactly 29 unique files",
    )
    require(len(roles) == len(set(roles)), "package inventory roles must be unique")
    for relative in paths:
        candidate = Path(relative)
        require(
            not candidate.is_absolute()
            and ".." not in candidate.parts
            and "\\" not in relative,
            f"unsafe package inventory path: {relative}",
        )
    expected_case_paths = {
        f"cases/{state_id}/{name}"
        for state_id in DETECTOR_IDS
        for name in (
            "camera.Irradiance.xmp",
            "camera.xmp",
            "camera.hdr",
            "camera.png",
            "solver_report.html",
        )
    }
    require(
        set(paths[1:26]) == expected_case_paths,
        "five-state case inventory differs",
    )


def validate_bound_evidence(
    config: dict[str, Any], dependencies: dict[str, Path]
) -> dict[str, Any]:
    for name, expected_hash in config["frozen_sha256"].items():
        require(
            sha256(dependencies[name]) == expected_hash,
            f"frozen evidence dependency hash changed: {name}",
        )

    glass_config = merged_glass_config(dependencies["glass_bridge_config_v8"])
    glass_audit = load_json(dependencies["glass_bridge_audit_v8"])
    glass_validation = load_json(dependencies["glass_bridge_validation_v1"])
    require(
        glass_audit.get("execution_status") == "passed",
        "v8 glass bridge audit did not pass",
    )
    require(
        glass_validation.get("status") == "passed",
        "v8 glass bridge validation did not pass",
    )
    require(
        glass_validation["inputs"]["config"]["sha256"]
        == sha256(dependencies["glass_bridge_config_v8"]),
        "v8 validation config binding is stale",
    )
    require(
        glass_validation["inputs"]["audit"]["sha256"]
        == sha256(dependencies["glass_bridge_audit_v8"]),
        "v8 validation audit binding is stale",
    )
    require(
        glass_validation["inputs"]["runner"]["sha256"]
        == sha256(dependencies["glass_bridge_runner"]),
        "v8 validation runner binding is stale",
    )
    require(
        glass_validation["validator"]["sha256"]
        == sha256(dependencies["glass_bridge_validator"]),
        "v8 validator binding is stale",
    )
    require(
        glass_audit["input_sha256"]["config"]
        == sha256(dependencies["glass_bridge_config_v8"])
        and glass_audit["input_sha256"]["runner"]
        == sha256(dependencies["glass_bridge_runner"]),
        "v8 audit implementation binding is stale",
    )
    require(
        glass_config["claim_boundary"] == glass_audit["claim_boundary"],
        "merged v8 claim boundary differs from its audit",
    )

    glass_scene_dependencies = {
        name: repository_path(relative, f"merged v8 dependency {name}")
        for name, relative in glass_config["dependencies"].items()
    }
    for name, path in glass_scene_dependencies.items():
        require(path.is_file(), f"missing merged v8 dependency {name}: {path}")
        current_hash = sha256(path)
        if name in glass_config["frozen_sha256"]:
            require(
                current_hash == glass_config["frozen_sha256"][name],
                f"merged v8 frozen dependency changed: {name}",
            )
        require(
            glass_audit["input_sha256"].get(name) == current_hash,
            f"v8 audit dependency binding is stale: {name}",
        )

    installed = glass_config["installed_assets"]
    installed_paths = {
        "plugin_sop": Path(installed["plugin_sop"]).resolve(),
        "viewer_python": Path(installed["viewer_python"]).resolve(),
        **{
            f"parameter_{name}": Path(path).resolve()
            for name, path in installed["parameter_files"].items()
        },
    }
    for name, path in installed_paths.items():
        require(path.is_file(), f"missing installed v8 asset {name}: {path}")
        require(
            glass_audit["input_sha256"].get(name) == sha256(path),
            f"v8 installed-asset binding is stale: {name}",
        )
    viewer_directory = Path(installed["viewer_directory"]).resolve()
    require(viewer_directory.is_dir(), f"Viewer directory is missing: {viewer_directory}")

    camera_contract = load_json(glass_scene_dependencies["camera_smoke_config"])
    validate_glass_config(glass_config, camera_contract)
    camera_config = camera_contract["camera"]
    bridge = glass_config["bridge_case"]
    scene = config["scene"]
    require(
        bridge["polarization_case_id"] == scene["polarization_case_id"]
        and bridge["turntable_station_id"] == scene["turntable_station_id"]
        and float(bridge["commanded_angle_deg"]) == scene["commanded_angle_deg"]
        and bridge["target_geometry_id"] == scene["target_geometry_id"]
        and bridge["material_id"] == scene["material_id"]
        and [bridge["spot_0_angle_deg"], bridge["spot_1_angle_deg"]]
        == scene["source_polarizer_angles_deg"],
        "merged v8 scene anchor differs from the new preregistration",
    )
    require(
        glass_config["detector_states"] == config["detector_states"],
        "merged v8 physical detector analyzers differ",
    )
    require(
        glass_config["camera_frame_dofp_tile_deg"]
        == config["camera_frame_dofp_tile_deg"],
        "merged v8 DoFP tile differs",
    )
    for key in (
        "simulation_type",
        "compute_backend",
        "stop_condition_passes",
        "number_of_gathering_rays_per_source",
        "threads",
        "splitting",
        "max_impacts",
    ):
        require(
            glass_config["solver"].get(key) == config["solver"].get(key),
            f"merged v8 solver differs: {key}",
        )
    require(
        glass_audit["bridge_case"] == bridge
        and glass_audit["camera"] == camera_config
        and glass_audit["detector_states"] == config["detector_states"],
        "v8 audited scene contract differs",
    )
    require(
        glass_audit["quantitative_validation"]["raw_detector_state_order"]
        == list(DETECTOR_IDS),
        "v8 reference detector-state order differs",
    )

    reference_path = dependencies["glass_bridge_reference_npz_v8"]
    expected_reference_path = repository_path(
        glass_config["outputs"]["artifact_directory"]
        + "/"
        + glass_config["outputs"]["irradiance_extractor_npz"],
        "merged v8 reference NPZ",
    )
    require(
        reference_path == expected_reference_path,
        "configured v8 reference NPZ is not the merged v8 extractor output",
    )
    reference_artifacts = [
        artifact
        for artifact in glass_audit["artifacts"]
        if artifact["role"] == "glass_bridge_irradiance_extractor_npz"
    ]
    require(len(reference_artifacts) == 1, "v8 audit reference NPZ artifact differs")
    require(
        reference_artifacts[0]["path"]
        == repository_relative(reference_path, "v8 reference NPZ")
        and reference_artifacts[0]["sha256"] == sha256(reference_path),
        "v8 reference NPZ audit binding is stale",
    )

    calibration_validation = load_json(
        glass_scene_dependencies["analyzer_calibration_validation"]
    )
    require(
        calibration_validation.get("status") == "passed",
        "analyzer calibration validation did not pass",
    )
    calibrated_mapping = calibration_validation["calibration_validation"][
        "detector_state_to_canonical_camera_axis_angle_deg"
    ]
    require(
        calibrated_mapping
        == config["expected_detector_state_to_camera_angle_deg"]
        == glass_audit["detector_state_to_camera_angle_deg"],
        "calibrated detector mapping differs from v8 or the preregistration",
    )

    v8_seeds = [
        case["solver_report"]["main_seed_hex"] for case in glass_audit["case_results"]
    ]
    require(
        [case["detector_state_id"] for case in glass_audit["case_results"]]
        == list(DETECTOR_IDS)
        and len(v8_seeds) == len(set(v8_seeds)) == 5,
        "v8 reference seed set differs",
    )

    probe_config = load_json(dependencies["source_layer_probe_config_v1"])
    probe_audit = load_json(dependencies["source_layer_probe_audit_v1"])
    probe_validation = load_json(dependencies["source_layer_probe_validation_v1"])
    require(
        probe_audit.get("execution_status") == "passed",
        "source-layer probe audit did not pass",
    )
    require(
        probe_validation.get("status") == "passed"
        and probe_validation.get("failures") == [],
        "source-layer probe validation did not pass",
    )
    probe_validation_inputs = probe_validation["inputs"]
    for validation_key, dependency_key in (
        ("config", "source_layer_probe_config_v1"),
        ("audit", "source_layer_probe_audit_v1"),
        ("runner", "source_layer_probe_runner"),
        ("extractor", "source_layer_probe_extractor"),
    ):
        require(
            probe_validation_inputs[validation_key]["sha256"]
            == sha256(dependencies[dependency_key]),
            f"source-layer probe validation binding is stale: {validation_key}",
        )
    require(
        probe_validation["validator"]["sha256"]
        == sha256(dependencies["source_layer_probe_validator"]),
        "source-layer probe validator binding is stale",
    )
    for audit_key, dependency_key in (
        ("config", "source_layer_probe_config_v1"),
        ("runner", "source_layer_probe_runner"),
        ("extractor", "source_layer_probe_extractor"),
        ("validator", "source_layer_probe_validator"),
    ):
        require(
            probe_audit["input_sha256"][audit_key]
            == sha256(dependencies[dependency_key]),
            f"source-layer probe audit binding is stale: {audit_key}",
        )
    require(
        probe_config["scene"]["polarization_case_id"] == scene["polarization_case_id"]
        and probe_config["scene"]["turntable_station_id"]
        == scene["turntable_station_id"]
        and probe_config["scene"]["target_geometry_id"]
        == scene["target_geometry_id"]
        and probe_config["scene"]["material_id"] == scene["material_id"],
        "source-layer probe anchor differs",
    )
    by_source_mode = next(
        mode for mode in probe_config["layer_modes"] if mode["mode_id"] == "BY_SOURCE"
    )
    require(
        by_source_mode["sensor_api_method"] == "set_layer_type_source"
        and probe_audit["observed_layer_semantics"]["BY_SOURCE"]["separation_mode"]
        == "Source"
        and probe_audit["observed_layer_semantics"]["BY_SOURCE"]["layer_count"] == 2,
        "passed probe does not bind the two-layer BY_SOURCE contract",
    )
    require(
        probe_validation["package"]["file_count"] == 14,
        "source-layer probe package validation differs",
    )
    require(
        config["acceptance"]["expected_xmp_is_irradiance"]
        == probe_config["acceptance"]["expected_xmp_is_irradiance"]
        and config["acceptance"]["expected_xmp_is_radiometric_flag"]
        == probe_config["acceptance"]["expected_xmp_is_radiometric_flag"],
        "anchor XMP type flags differ from the passed source-layer probe",
    )
    probe_reference = dependencies["source_layer_probe_reference_npz_v1"]
    probe_reference_artifacts = [
        artifact
        for artifact in probe_audit["artifacts"]
        if artifact["role"] == "camera_source_layer_probe_npz"
    ]
    require(
        len(probe_reference_artifacts) == 1
        and probe_reference_artifacts[0]["path"]
        == repository_relative(probe_reference, "source-layer probe reference")
        and probe_reference_artifacts[0]["sha256"] == sha256(probe_reference),
        "source-layer probe reference NPZ binding is stale",
    )
    probe_summary_artifacts = [
        artifact
        for artifact in probe_audit["artifacts"]
        if artifact["role"] == "source_layer_extractor_summary"
    ]
    require(len(probe_summary_artifacts) == 1, "probe extractor summary artifact differs")
    probe_summary_path = repository_path(
        probe_summary_artifacts[0]["path"], "probe extractor summary"
    )
    require(
        probe_summary_artifacts[0] == artifact_metadata(
            probe_summary_path, "source_layer_extractor_summary"
        ),
        "probe extractor summary binding is stale",
    )
    probe_summary = load_json(probe_summary_path)
    require(
        len(probe_summary.get("files", [])) == 2
        and all(record["is_irradiance"] is True for record in probe_summary["files"])
        and all(record["is_radiometric"] is False for record in probe_summary["files"])
        and all(record["measure_type"] == 0 for record in probe_summary["files"])
        and all(record["sensor_type"] == 3 for record in probe_summary["files"]),
        "probe extractor summary does not establish the expected XMP type metadata",
    )

    for name, relative in probe_config["dependencies"].items():
        path = repository_path(relative, f"source-layer probe dependency {name}")
        require(path.is_file(), f"missing source-layer probe dependency {name}")
        current_hash = sha256(path)
        require(
            current_hash == probe_config["frozen_sha256"][name]
            and probe_audit["input_sha256"][name] == current_hash,
            f"source-layer probe frozen binding is stale: {name}",
        )

    polarization_config = merged_polarization_config(
        glass_scene_dependencies["polarization_config_v2"]
    )
    l0_config = load_json(glass_scene_dependencies["l0_config"])
    require(
        polarization_config["experiment"]["source_ids"] == list(BASE_SOURCE_IDS),
        "v8 base source IDs differ",
    )
    return {
        "glass_config": glass_config,
        "glass_audit": glass_audit,
        "glass_validation": glass_validation,
        "glass_scene_dependencies": glass_scene_dependencies,
        "installed_paths": installed_paths,
        "viewer_directory": viewer_directory,
        "camera_config": camera_config,
        "polarization_config": polarization_config,
        "l0_config": l0_config,
        "calibrated_mapping": calibrated_mapping,
        "v8_seeds": v8_seeds,
        "bound_evidence": {
            "camera_glass_bridge_v8": {
                "engineering_status": glass_audit["engineering_status"],
                "execution_status": glass_audit["execution_status"],
                "validation_status": glass_validation["status"],
                "reference_npz": repository_relative(
                    reference_path, "v8 reference NPZ"
                ),
            },
            "camera_source_layer_probe_v1": {
                "engineering_status": probe_audit["engineering_status"],
                "execution_status": probe_audit["execution_status"],
                "validation_status": probe_validation["status"],
                "observed_by_source_layer_semantics": probe_audit[
                    "observed_layer_semantics"
                ]["BY_SOURCE"],
            },
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an incomplete dedicated anchor attempt",
    )
    mode.add_argument(
        "--resume",
        action="store_true",
        help="reuse the verified completed-case prefix from an incomplete attempt",
    )
    mode.add_argument(
        "--preflight-only",
        action="store_true",
        help="validate all static inputs and Viewer imports without writing or solving",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    audit_path = DEFAULT_AUDIT.resolve()
    artifact_path = DEFAULT_ARTIFACT_DIRECTORY.resolve()
    if config_path != DEFAULT_CONFIG.resolve():
        parser.error("this preregistered runner accepts only its dedicated v1 config")
    if not args.preflight_only:
        existing_audit: dict[str, Any] | None = None
        if audit_path.is_file():
            try:
                existing_audit = load_json(audit_path)
            except Exception as error:
                parser.error(f"existing anchor audit is unreadable: {error}")
        if existing_audit is not None and existing_audit.get("execution_status") == "passed":
            parser.error("passed anchor evidence exists and cannot be overwritten by this runner")
        if args.resume:
            if existing_audit is None or not artifact_path.is_dir():
                parser.error("--resume requires an incomplete audit and its artifact directory")
        elif not args.overwrite and (existing_audit is not None or artifact_path.exists()):
            parser.error("an incomplete anchor attempt exists; use --resume or --overwrite")

    write_audit = not args.preflight_only
    started = time.time()
    report: dict[str, Any] = {
        "audit_id": "polycamera-v7-camera-source-layer-anchor-results-v1",
        "schema_version": 1,
        "config_path": (
            repository_relative(config_path, "config")
            if config_path.is_relative_to(REPO_ROOT)
            else str(config_path)
        ),
        "hash_convention": HASH_CONVENTION,
        "execution_status": "not_run",
        "last_completed_stage": "initializing",
        "input_sha256": {},
        "case_results": [],
        "artifacts": [],
        "failures": [],
    }
    speos = None
    project = None
    caught: BaseException | None = None
    resume_checkpoints_loaded = not args.resume
    try:
        require(config_path.is_file(), f"config is missing: {config_path}")
        config = load_json(config_path)
        validate_preregistered_config(config)
        output = config["outputs"]
        configured_audit = repository_path(output["audit"], "audit")
        require(
            configured_audit == DEFAULT_AUDIT.resolve(),
            "audit is not the dedicated v1 source-layer anchor audit",
        )
        audit_path = configured_audit
        artifact_dir = repository_path(output["artifact_directory"], "artifact directory")
        require(
            artifact_dir.parent == RESULTS_ROOT.resolve()
            and artifact_dir.name == "v7_camera_source_layer_anchor_v1",
            "artifact directory is not the dedicated v1 source-layer anchor package",
        )

        report.update(
            {
                "date": config["date"],
                "engineering_status": config["engineering_status"],
                "claim_boundary": config["claim_boundary"],
                "scene": config["scene"],
                "detector_states": config["detector_states"],
                "expected_detector_state_to_camera_angle_deg": config[
                    "expected_detector_state_to_camera_angle_deg"
                ],
                "camera_frame_dofp_tile_deg": config[
                    "camera_frame_dofp_tile_deg"
                ],
                "layer_mode": config["layer_mode"],
                "solver": config["solver"],
                "acceptance": config["acceptance"],
                "extractor_contract": config["extractor_contract"],
            }
        )
        report["input_sha256"]["config"] = sha256(config_path)

        dependencies = {
            name: repository_path(relative, f"dependency {name}")
            for name, relative in config["dependencies"].items()
        }
        report["input_sha256"]["dependencies"] = {
            name: sha256(path) if path.is_file() else None
            for name, path in dependencies.items()
        }
        missing_dependencies = [
            name for name, path in dependencies.items() if not path.is_file()
        ]
        report["missing_dependencies"] = missing_dependencies
        require(
            not missing_dependencies,
            "missing dependencies: " + ", ".join(missing_dependencies),
        )

        implementations = {
            name: repository_path(relative, f"implementation {name}")
            for name, relative in config["implementation_files"].items()
        }
        report["input_sha256"]["implementation_files"] = {
            name: sha256(path) if path.is_file() else None
            for name, path in implementations.items()
        }
        missing_implementations = [
            name for name, path in implementations.items() if not path.is_file()
        ]
        report["missing_implementation_files"] = missing_implementations
        require(
            not missing_implementations,
            "missing implementation files: " + ", ".join(missing_implementations),
        )
        require(
            implementations["runner"] == Path(__file__).resolve(),
            "configured runner path does not identify this implementation",
        )
        require(
            implementations["validator"].name
            == "validate_v7_camera_source_layer_anchor_results.py",
            "configured validator path differs",
        )
        require(
            sha256(config_path) == EXPECTED_CONFIG_SHA256,
            "config hash differs from the independent validator binding",
        )
        require(
            sha256(implementations["runner"]) == EXPECTED_RUNNER_SHA256,
            "runner hash differs from the independent validator binding",
        )
        require(
            sha256(implementations["source_layer_stack_extractor"])
            == EXPECTED_EXTRACTOR_SHA256,
            "extractor hash differs from the independent validator binding",
        )

        evidence = validate_bound_evidence(config, dependencies)
        glass_config = evidence["glass_config"]
        glass_audit = evidence["glass_audit"]
        glass_dependencies = evidence["glass_scene_dependencies"]
        installed_paths = evidence["installed_paths"]
        camera_config = evidence["camera_config"]
        polarization_config = evidence["polarization_config"]
        l0_config = evidence["l0_config"]
        calibrated_mapping = evidence["calibrated_mapping"]
        v8_seeds = evidence["v8_seeds"]
        report["bound_evidence"] = evidence["bound_evidence"]
        report["detector_state_to_camera_angle_deg"] = calibrated_mapping
        report["camera"] = camera_config
        report["input_sha256"]["merged_v8_scene_dependencies"] = {
            name: sha256(path) for name, path in glass_dependencies.items()
        }
        report["input_sha256"]["installed_assets"] = {
            name: sha256(path) for name, path in installed_paths.items()
        }
        reference = load_v8_reference(
            dependencies["glass_bridge_reference_npz_v8"],
            glass_audit,
            config["acceptance"],
        )
        viewer_smoke = viewer_import_smoke(
            installed_paths["viewer_python"], evidence["viewer_directory"]
        )
        report["preflight"] = {
            "static_implementation_hashes_match_validator": True,
            "frozen_evidence_validated": True,
            "v8_reference_npz_validated": True,
            "expected_context_material_sha256": CONTEXT_MATERIAL_SHA256,
            "viewer_wrapper_import": viewer_smoke,
        }
        report["last_completed_stage"] = "inputs_evidence_and_implementations_bound"

        bridge = glass_config["bridge_case"]
        partition = load_json(glass_dependencies["partition_manifest"])
        pose = next(
            item
            for item in partition["pose_contexts"]
            if item["turntable_station_id"] == bridge["turntable_station_id"]
        )
        context_glb = glass_dependencies["tt03_context_glb"]
        require(
            context_glb.stat().st_size == pose["file_size"]
            and sha256(context_glb) == pose["sha256"],
            "TT03 context GLB differs from the partition manifest",
        )
        target = target_records(
            bridge["target_geometry_id"],
            l0_config["target_mesh"],
            float(bridge["commanded_angle_deg"]),
        )
        target_speos_geometry = target_geometry(target, bridge["target_geometry_id"])
        expected_bounds = np.asarray(
            target_projection_bounds_px(
                target_speos_geometry["vertices"], camera_config
            ),
            dtype=np.float64,
        )
        experiment = polarization_config["experiment"]
        spots = l0_config["sources"]["spot_pair"]
        source_angles = config["scene"]["source_polarizer_angles_deg"]
        source_frames = []
        for base_source_id, feature_name, center_values, axis_values in zip(
            BASE_SOURCE_IDS,
            SOURCE_FEATURE_NAMES,
            spots["centers_world_mm"],
            spots["emission_axes_world"],
            strict=True,
        ):
            normal = normalized(axis_values)
            x_axis, y_axis = orthogonal_face_axes(normal)
            source_frames.append(
                {
                    "base_source_id": base_source_id,
                    "feature_name": feature_name,
                    "center": np.asarray(center_values, dtype=float),
                    "normal": normal,
                    "x_axis": x_axis,
                    "y_axis": y_axis,
                }
            )
        source_exponent = math.log(0.5) / math.log(
            math.cos(math.radians(float(spots["half_power_half_angle_deg"])))
        )
        report["analytic_target_bounds_px"] = expected_bounds.tolist()
        report["resolved_inputs"] = {
            "context_glb": pose,
            "target_geometry": {
                "triangle_count": len(target),
                "vertex_count": len(target_speos_geometry["vertices"]),
                "face_count": len(target_speos_geometry["faces"]),
                "closed_mesh_topology": target_speos_geometry[
                    "closed_mesh_topology"
                ],
            },
            "material": {
                "surface_finish": "optical_polished",
                "refractive_index": float(experiment["nbk7_refractive_index"]),
                "bulk_absorption_per_mm": float(
                    experiment["nbk7_bulk_absorption_per_mm"]
                ),
            },
            "source_feature_names": list(SOURCE_FEATURE_NAMES),
            "source_frames": [
                {
                    "base_source_id": frame["base_source_id"],
                    "source_feature_name": frame["feature_name"],
                    "center_world_mm": frame["center"].tolist(),
                    "axis_x_world": frame["x_axis"].tolist(),
                    "axis_y_world": frame["y_axis"].tolist(),
                    "emission_axis_world": frame["normal"].tolist(),
                    "polarizer_plugin_label_deg": angle,
                }
                for frame, angle in zip(source_frames, source_angles, strict=True)
            ],
            "source_cosine_exponent": source_exponent,
        }
        report["last_completed_stage"] = "v8_scene_inputs_resolved"

        if args.preflight_only:
            report["execution_status"] = "preflight_passed"
            report["last_completed_stage"] = "static_preflight_passed"
            print(
                json.dumps(
                    {
                        "status": report["execution_status"],
                        "stage": report["last_completed_stage"],
                    },
                    sort_keys=True,
                )
            )
            return 0

        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.simple_scattering_surface import (
            SimpleScatteringMode,
            SimpleScatteringSurfaceFile,
        )
        from ansys.speos.core.kernel.job import ProtoJob
        from ansys.speos.core.sensor import SensorCamera
        from ansys.speos.core.simulation import SimulationInverse
        from ansys.speos.core.source import SourceSurface
        from google.protobuf.json_format import MessageToDict

        report["software"] = {
            "ansys_release": config["ansys_release"],
            "ansys_speos_core_version": core.__version__,
            "solver_python": platform.python_version(),
            "solver_python_executable": sys.executable,
            "viewer_python": str(installed_paths["viewer_python"]),
        }

        if artifact_dir.exists() and not args.resume:
            shutil.rmtree(artifact_dir)
        if not artifact_dir.exists():
            artifact_dir.mkdir()
        materials_dir = artifact_dir / "materials"
        materials_dir.mkdir(exist_ok=True)
        cases_dir = artifact_dir / "cases"
        cases_dir.mkdir(exist_ok=True)
        for detector_id in DETECTOR_IDS:
            (cases_dir / detector_id).mkdir(exist_ok=True)
        context_material_path = artifact_dir / output["context_material"]
        if args.resume:
            require(
                context_material_path.is_file()
                and context_material_path.read_bytes() == CONTEXT_MATERIAL_BYTES,
                "resume context material differs from the exact material contract",
            )
        irradiance_paths: list[Path] = []
        if args.resume:
            resumed_cases, irradiance_paths, resume_record = load_resume_checkpoints(
                audit_path,
                artifact_dir,
                config,
                v8_seeds,
                report,
                installed_paths["plugin_sop"],
            )
            report["case_results"] = resumed_cases
            report["resume"] = resume_record
            resume_checkpoints_loaded = True
        completed_detector_ids = {
            case["detector_state_id"] for case in report["case_results"]
        }
        pending_detector_ids = [
            detector_id
            for detector_id in DETECTOR_IDS
            if detector_id not in completed_detector_ids
        ]

        if not context_material_path.is_file():
            SimpleScatteringSurfaceFile(
                description="PolyCamera source-layer anchor context black absorber",
                mode=SimpleScatteringMode.reflection,
                absorption=100.0,
                lambertian=0.0,
                gaussian=0.0,
            ).save(context_material_path)
        require(
            context_material_path.read_bytes() == CONTEXT_MATERIAL_BYTES,
            "generated context material differs from the exact material contract",
        )
        report["last_completed_stage"] = "context_material_written"

        plugin_path = installed_paths["plugin_sop"]
        parameter_paths = {
            name.removeprefix("parameter_"): path
            for name, path in installed_paths.items()
            if name.startswith("parameter_")
        }
        camera_origin = np.asarray(camera_config["origin_world_mm"], dtype=float)
        camera_x = normalized(camera_config["axis_x_world"])
        camera_y = normalized(camera_config["axis_y_world"])
        camera_z = normalized(camera_config["axis_z_world"])
        analyzer_center = camera_origin + float(
            glass_config["detector_analyzer"][
                "plane_center_offset_scene_side_mm"
            ]
        ) * camera_z
        expected_camera_shape = (
            int(camera_config["render_resolution_px"][1]),
            int(camera_config["render_resolution_px"][0]),
            3,
        )
        report["execution_status"] = "running"
        if pending_detector_ids:
            speos = launcher.launch_local_speos_rpc_server(
                version=config["ansys_release"]
            )
            report["last_completed_stage"] = "rpc_launched"
        else:
            report["last_completed_stage"] = "all_solve_checkpoints_resumed"
        if write_audit and resume_checkpoints_loaded:
            write_json(audit_path, report)

        for solve_index, detector_state in enumerate(
            config["detector_states"], start=1
        ):
            detector_id = detector_state["state_id"]
            if detector_id in completed_detector_ids:
                print(f"[{detector_id}] resumed", flush=True)
                continue
            case_started = time.time()
            case_dir = cases_dir / detector_id
            if case_dir.exists():
                shutil.rmtree(case_dir)
            case_dir.mkdir()
            case_result: dict[str, Any] = {
                "solve_ordinal": solve_index,
                "detector_state_id": detector_id,
                "camera_angle_deg": calibrated_mapping.get(detector_id),
                "execution_status": "not_run",
                "source_feature_names": list(SOURCE_FEATURE_NAMES),
                "camera_layer_configuration": {
                    "mode_id": "BY_SOURCE",
                    "sensor_api_method": "set_layer_type_source",
                },
                "artifacts": [],
            }
            cleanup_error: Exception | None = None
            try:
                project = Project(speos=speos, path=context_glb)
                require(
                    project.root_part is not None,
                    "TT03 context GLB import produced no root part",
                )
                context_bodies, context_summary = imported_context(project.root_part)
                expected_context = {
                    "body_count": config["acceptance"][
                        "expected_context_body_count"
                    ],
                    "face_count": config["acceptance"][
                        "expected_context_face_count"
                    ],
                    "triangle_count": config["acceptance"][
                        "expected_context_triangle_count"
                    ],
                }
                require(
                    all(
                        context_summary[key] == value
                        for key, value in expected_context.items()
                    ),
                    f"{detector_id} TT03 context topology differs: {context_summary}",
                )
                context_property = project.create_optical_property(
                    name="OP_CONTEXT_BLACK"
                )
                context_property.set_volume_none()
                context_property.set_surface_library().file_uri = context_material_path
                context_property.geometries = context_bodies
                context_property.commit()

                target_body = add_mesh_body(
                    project.root_part,
                    "TARGET_PROCEDURAL_NBK7",
                    target_speos_geometry,
                )
                source_faces = []
                source_polarizer_faces = []
                source_polarizer_centers = []
                for frame in source_frames:
                    launch_center = frame["center"] + float(
                        spots["numerical_launch_offset_mm"]
                    ) * frame["normal"]
                    source_faces.append(
                        add_rectangle_source_face(
                            project.root_part,
                            frame["feature_name"],
                            launch_center,
                            frame["normal"],
                            spots["emitting_face_mm"],
                        )
                    )
                    polarizer_center = frame["center"] + float(
                        experiment["polarizer_center_offset_from_source_datum_mm"]
                    ) * frame["normal"]
                    source_polarizer_centers.append(polarizer_center)
                    source_polarizer_faces.append(
                        add_oriented_rectangle(
                            project.root_part,
                            f"POLARIZER_{frame['base_source_id']}",
                            polarizer_center,
                            frame["x_axis"],
                            frame["y_axis"],
                            frame["normal"],
                            experiment["polarizer_size_mm"],
                        )
                    )
                detector_face = None
                if detector_id != "NONE":
                    detector_face = add_oriented_rectangle(
                        project.root_part,
                        f"DETECTOR_ANALYZER_{detector_id}",
                        analyzer_center,
                        camera_x,
                        camera_y,
                        camera_z,
                        glass_config["detector_analyzer"]["plane_size_mm"],
                    )
                project.root_part.commit()

                target_property = project.create_optical_property(
                    name="OP_MAT_GLASS_NBK7_500NM"
                )
                target_property.set_surface_opticalpolished()
                target_volume = target_property.set_volume_optic()
                target_volume.index = float(experiment["nbk7_refractive_index"])
                target_volume.absorption = float(
                    experiment["nbk7_bulk_absorption_per_mm"]
                )
                target_property.geometries = [target_body]
                target_property.commit()

                for frame, face, center, angle in zip(
                    source_frames,
                    source_polarizer_faces,
                    source_polarizer_centers,
                    source_angles,
                    strict=True,
                ):
                    definition = polarization_config["polarizer_definitions"][
                        str(angle)
                    ]
                    configure_polarizer(
                        project=project,
                        face=face,
                        name=(
                            f"OP_POLARIZER_{frame['base_source_id']}_A{angle:03d}"
                        ),
                        center=center,
                        x_axis=frame["x_axis"],
                        y_axis=frame["y_axis"],
                        normal=frame["normal"],
                        size_mm=experiment["polarizer_size_mm"],
                        plugin_path=plugin_path,
                        parameter_path=parameter_paths[
                            definition["parameter_file_key"]
                        ],
                        mapping_rotation_deg=float(
                            definition["mapping_rotation_deg"]
                        ),
                    )
                if detector_face is not None:
                    configure_polarizer(
                        project=project,
                        face=detector_face,
                        name=f"OP_DETECTOR_ANALYZER_{detector_id}",
                        center=analyzer_center,
                        x_axis=camera_x,
                        y_axis=camera_y,
                        normal=camera_z,
                        size_mm=glass_config["detector_analyzer"]["plane_size_mm"],
                        plugin_path=plugin_path,
                        parameter_path=parameter_paths[
                            detector_state["parameter_file_key"]
                        ],
                        mapping_rotation_deg=float(
                            detector_state["mapping_rotation_deg"]
                        ),
                    )

                sources = []
                for frame, source_face in zip(
                    source_frames, source_faces, strict=True
                ):
                    source = project.create_source(
                        name=frame["feature_name"], feature_type=SourceSurface
                    )
                    source.set_exitance_constant().geometries = [
                        (source_face, False)
                    ]
                    source.flux.set_radiant()
                    source.flux.value = float(
                        experiment["source_radiant_flux_each_w"]
                    )
                    source.spectrum.set_library().file_uri = glass_dependencies[
                        "source_spectrum"
                    ]
                    intensity = source.intensity.set_cos()
                    intensity.n = source_exponent
                    intensity.total_angle = float(spots["total_angle_deg"])
                    source.commit()
                    sources.append(source)

                result_name = f"CAMERA_SOURCE_LAYER_ANCHOR_{detector_id}"
                camera = project.create_sensor(
                    name=result_name, feature_type=SensorCamera
                )
                camera.distortion_file_uri = glass_dependencies["camera_distortion"]
                camera.focal_length = float(
                    camera_config["field_matched_focal_length_mm"]
                )
                camera.imager_distance = float(
                    camera_config["field_matched_focal_length_mm"]
                )
                camera.f_number = float(camera_config["f_number"])
                camera.horz_pixel = int(camera_config["render_resolution_px"][0])
                camera.vert_pixel = int(camera_config["render_resolution_px"][1])
                camera.width = float(camera_config["active_raster_mm"][0])
                camera.height = float(camera_config["active_raster_mm"][1])
                camera.axis_system = [
                    *camera_origin.tolist(),
                    *camera_x.tolist(),
                    *(-camera_y).tolist(),
                    *(-camera_z).tolist(),
                ]
                photometric = camera.set_mode_photometric()
                photometric.acquisition_integration = float(
                    camera_config["acquisition_integration_s"]
                )
                photometric.gamma_correction = float(camera_config["gamma"])
                photometric.set_png_bits_16()
                photometric.set_layer_type_source()
                photometric.set_mode_monochromatic(
                    glass_dependencies["camera_sensitivity"]
                )
                wavelength_range = photometric.set_wavelengths_range()
                wavelength_range.start = 499.0
                wavelength_range.end = 501.0
                wavelength_range.sampling = 3
                camera.result_file_name = result_name
                camera.commit()

                simulation = project.create_simulation(
                    name=f"V7_CAMERA_SOURCE_LAYER_ANCHOR_{detector_id}",
                    feature_type=SimulationInverse,
                )
                simulation.source_paths = sources
                simulation.sensor_paths = [camera]
                simulation.stop_condition_passes_number = int(
                    config["solver"]["stop_condition_passes"]
                )
                simulation.number_of_gathering_rays_per_source = int(
                    config["solver"]["number_of_gathering_rays_per_source"]
                )
                simulation.splitting = bool(config["solver"]["splitting"])
                simulation.max_impact = int(config["solver"]["max_impacts"])
                simulation.commit()
                results = simulation.compute_CPU(
                    threads_number=int(config["solver"]["threads"])
                )
                require(
                    simulation.job_link is not None,
                    f"{detector_id} returned without a job link",
                )
                state = ProtoJob.State.Name(simulation.job_link.get_state().state)
                case_result["solver_job_state"] = state
                if state != "FINISHED":
                    case_result["solver_job_error"] = MessageToDict(
                        simulation.job_link.get_error(),
                        preserving_proto_field_name=True,
                    )
                    raise RuntimeError(f"{detector_id} ended in state {state}")

                paths = copy_case_results(results, case_dir)
                metrics = inverse_solver_report_metrics(paths["html"])
                topology_prefix = (
                    "baseline" if detector_id == "NONE" else "analyzer"
                )
                expected_scene = {
                    "source_count": 2,
                    "geometry_body_count": config["acceptance"][
                        f"expected_{topology_prefix}_scene_body_count"
                    ],
                    "geometry_face_count": config["acceptance"][
                        f"expected_{topology_prefix}_scene_face_count"
                    ],
                    "geometry_triangle_count": config["acceptance"][
                        f"expected_{topology_prefix}_scene_triangle_count"
                    ],
                }
                report_differs = (
                    metrics["compute_backend"] != "cpu"
                    or metrics["passes"]
                    != config["solver"]["stop_condition_passes"]
                    or metrics["gathering_rays_per_source"]
                    != config["solver"]["number_of_gathering_rays_per_source"]
                    or metrics["simulation_threads"] != config["solver"]["threads"]
                    or metrics["splitting"] != config["solver"]["splitting"]
                    or metrics["maximum_surface_interactions"]
                    != config["solver"]["max_impacts"]
                    or metrics["ray_tracer_precision"]
                    != config["solver"]["expected_ray_tracer_precision"]
                    or metrics["total_errors"]
                    > config["acceptance"]["maximum_solver_errors"]
                    or metrics["total_error_fraction"]
                    > config["acceptance"]["maximum_solver_error_fraction"]
                    or any(
                        metrics[key] != value
                        for key, value in expected_scene.items()
                    )
                )
                require(
                    not report_differs,
                    f"{detector_id} solver report differs: {metrics}",
                )
                prior_seeds = [
                    case["solver_report"]["main_seed_hex"]
                    for case in report["case_results"]
                ]
                require(
                    metrics["main_seed_hex"] not in prior_seeds,
                    f"{detector_id} reused an earlier anchor seed",
                )
                require(
                    metrics["main_seed_hex"] not in v8_seeds,
                    f"{detector_id} seed overlaps the v8 aggregate reference",
                )
                header = png_header(paths["png"])
                require(
                    header["width_px"] == expected_camera_shape[1]
                    and header["height_px"] == expected_camera_shape[0]
                    and header["bit_depth"] == 16,
                    f"{detector_id} PNG header differs: {header}",
                )
                png_pixels = png_rgb16(paths["png"])
                hdr_pixels = radiance_hdr_rgb(paths["hdr"])
                channel_delta = float(
                    np.ptp(hdr_pixels.astype(np.float64), axis=2).max()
                )
                require(
                    hdr_pixels.shape == expected_camera_shape
                    and np.all(np.isfinite(hdr_pixels))
                    and channel_delta
                    <= config["acceptance"][
                        "maximum_monochromatic_hdr_channel_delta"
                    ],
                    f"{detector_id} monochromatic camera preview differs",
                )
                html = paths["html"].read_text(encoding="utf-8")
                required_tokens = [
                    "TARGET_PROCEDURAL_NBK7",
                    *SOURCE_FEATURE_NAMES,
                    "SOP: Optical Polished",
                    "VOP: Optic",
                    plugin_path.stem,
                ]
                if detector_id != "NONE":
                    required_tokens.append(f"DETECTOR_ANALYZER_{detector_id}")
                require(
                    all(token in html for token in required_tokens),
                    f"{detector_id} solver report omits a required v8 scene token",
                )
                role_prefix = f"source_layer_anchor_{detector_id.lower()}"
                ordered_kinds = (
                    "irradiance_xmp",
                    "camera_xmp",
                    "hdr",
                    "png",
                    "html",
                )
                kind_suffix = {
                    "irradiance_xmp": "irradiance_xmp",
                    "camera_xmp": "camera_xmp",
                    "hdr": "hdr",
                    "png": "png",
                    "html": "solver_html",
                }
                artifacts = [
                    artifact_metadata(
                        paths[kind], f"{role_prefix}_{kind_suffix[kind]}"
                    )
                    for kind in ordered_kinds
                ]
                case_result.update(
                    {
                        "execution_status": "completed",
                        "context_import": context_summary,
                        "png": {
                            "path": repository_relative(
                                paths["png"], f"{detector_id} PNG"
                            ),
                            "nonzero_pixel_count": int(
                                np.count_nonzero(np.max(png_pixels, axis=2) > 0)
                            ),
                            **header,
                        },
                        "hdr_preview": {
                            "path": repository_relative(
                                paths["hdr"], f"{detector_id} HDR"
                            ),
                            "integrated_signal": float(
                                hdr_pixels[:, :, 0].sum(dtype=np.float64)
                            ),
                            "maximum_channel_delta": channel_delta,
                        },
                        "irradiance_xmp": {
                            "path": repository_relative(
                                paths["irradiance_xmp"],
                                f"{detector_id} irradiance XMP",
                            ),
                            "sha256": sha256(paths["irradiance_xmp"]),
                        },
                        "solver_report": metrics,
                        "artifacts": artifacts,
                    }
                )
                irradiance_paths.append(paths["irradiance_xmp"])
            except Exception as case_error:
                case_result["execution_status"] = "failed"
                case_result["error"] = (
                    f"{type(case_error).__name__}: {case_error}"
                )
                raise
            finally:
                case_result["duration_seconds"] = round(
                    time.time() - case_started, 3
                )
                if project is not None:
                    try:
                        project.delete()
                    except Exception as error:
                        cleanup_error = error
                        case_result["project_cleanup_error"] = (
                            f"{type(error).__name__}: {error}"
                        )
                    project = None
                if cleanup_error is not None:
                    case_result["execution_status"] = "failed"
                    case_result["error"] = case_result["project_cleanup_error"]
                report["case_results"].append(case_result)
            if case_result["execution_status"] == "completed":
                report["last_completed_stage"] = (
                    f"{detector_id.lower()}_solve_checkpointed"
                )
                write_json(audit_path, report)
            if cleanup_error is not None:
                raise cleanup_error
            print(f"[{detector_id}] {case_result['execution_status']}", flush=True)

        require(
            len(report["case_results"])
            == config["acceptance"]["expected_solve_count"]
            and len(irradiance_paths) == len(DETECTOR_IDS),
            "exactly five source-layer solves did not complete",
        )
        new_seeds = [
            case["solver_report"]["main_seed_hex"]
            for case in report["case_results"]
        ]
        require(
            len(set(new_seeds)) == 5,
            "the five new source-layer solver seeds are not unique",
        )
        require(
            set(new_seeds).isdisjoint(v8_seeds),
            "a new source-layer solver seed overlaps the v8 aggregate reference",
        )
        report["solver_seed_validation"] = {
            "new_seed_by_detector_state": dict(
                zip(DETECTOR_IDS, new_seeds, strict=True)
            ),
            "v8_reference_seed_by_detector_state": dict(
                zip(DETECTOR_IDS, v8_seeds, strict=True)
            ),
            "new_seeds_unique": True,
            "new_seeds_disjoint_from_v8": True,
        }
        report["last_completed_stage"] = "five_unique_source_layer_solves_completed"
        if speos is not None:
            speos.close()
            speos = None

        extractor_npz_path = artifact_dir / output["extractor_npz"]
        extractor_summary_path = artifact_dir / output["extractor_summary"]
        extraction = subprocess.run(
            [
                str(installed_paths["viewer_python"]),
                str(implementations["source_layer_stack_extractor"]),
                *[str(path) for path in irradiance_paths],
                "--npz-output",
                str(extractor_npz_path),
                "--summary-output",
                str(extractor_summary_path),
                "--viewer-directory",
                str(evidence["viewer_directory"]),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=1200,
            check=False,
        )
        report["source_layer_stack_extraction"] = {
            "viewer_python": str(installed_paths["viewer_python"]),
            "implementation": repository_relative(
                implementations["source_layer_stack_extractor"],
                "source-layer stack extractor",
            ),
            "return_code": extraction.returncode,
            "stdout": extraction.stdout.strip(),
            "stderr": extraction.stderr.strip(),
        }
        require(
            extraction.returncode == 0
            and extractor_npz_path.is_file()
            and extractor_summary_path.is_file(),
            "source-layer stack extraction failed: "
            + (extraction.stderr.strip() or extraction.stdout.strip()),
        )
        extraction_summary = load_json(extractor_summary_path)
        require(
            extraction_summary.get("status") == "passed",
            "source-layer stack extractor contract did not pass",
        )
        require(
            extraction_summary.get("native_xmp_to_camera_raster_transform")
            == "horizontal_flip",
            "source-layer stack extractor orientation differs",
        )
        summary_files = extraction_summary.get("files", [])
        require(len(summary_files) == 5, "extractor summary must describe five XMPs")
        observed_layer_semantics: dict[str, Any] = {}
        for state_index, (detector_id, xmp_path, file_record) in enumerate(
            zip(DETECTOR_IDS, irradiance_paths, summary_files, strict=True)
        ):
            names = file_record["observed_layer_names_in_native_order"]
            require(
                file_record["state_index"] == state_index
                and file_record["detector_state_id"] == detector_id
                and Path(file_record["path"]).resolve() == xmp_path.resolve()
                and file_record["sha256"] == sha256(xmp_path)
                and file_record["separation_mode"] == "Source"
                and file_record["layer_count"] == 2
                and file_record["is_irradiance"]
                is config["acceptance"]["expected_xmp_is_irradiance"]
                and file_record["is_radiometric"]
                is config["acceptance"]["expected_xmp_is_radiometric_flag"]
                and file_record["measure_type"]
                == config["acceptance"]["expected_xmp_measure_type"]
                and file_record["sensor_type"]
                == config["acceptance"]["expected_xmp_sensor_type"]
                and len(set(names)) == 2
                and set(names) == set(SOURCE_FEATURE_NAMES),
                f"{detector_id} extracted source-layer semantics differ",
            )
            observed_layer_semantics[detector_id] = {
                "separation_mode": file_record["separation_mode"],
                "layer_count": file_record["layer_count"],
                "raw_names_in_native_order": names,
            }
        report["observed_layer_semantics"] = observed_layer_semantics

        with np.load(extractor_npz_path, allow_pickle=False) as payload:
            require(
                set(payload.files) == EXTRACTOR_FIELDS,
                "source-layer stack extractor NPZ field set differs",
            )
            extracted = {name: payload[name].copy() for name in payload.files}
        detector_state_ids = extracted["detector_state_ids"].astype(str).tolist()
        source_feature_names = extracted["source_feature_names"].astype(str).tolist()
        native_layer_names = extracted["native_layer_names"].astype(str)
        source_paths = extracted["source_paths"].astype(str).tolist()
        separation_modes = extracted["separation_modes"].astype(str).tolist()
        source_maps = extracted["maps_w_m2"]
        bounds_mm = extracted["bounds_mm"].astype(np.float64, copy=False)
        pixel_size_mm = extracted["pixel_size_mm"].astype(
            np.float64, copy=False
        )
        source_flux_w = extracted["integrated_flux_w"].astype(
            np.float64, copy=False
        )
        source_native_flux_w = extracted[
            "native_radiometric_flux_w"
        ].astype(np.float64, copy=False)
        expected_source_shape = (
            5,
            2,
            config["acceptance"]["expected_height_px"],
            config["acceptance"]["expected_width_px"],
        )
        require(
            extracted["detector_state_ids"].dtype.kind == "U"
            and extracted["source_feature_names"].dtype.kind == "U"
            and extracted["native_layer_names"].dtype.kind == "U"
            and extracted["separation_modes"].dtype.kind == "U"
            and extracted["source_paths"].dtype.kind == "U"
            and source_maps.dtype == np.float32
            and bounds_mm.dtype == np.float64
            and pixel_size_mm.dtype == np.float64
            and source_flux_w.dtype == np.float64
            and source_native_flux_w.dtype == np.float64,
            "extractor dtypes differ",
        )
        require(
            source_maps.shape == expected_source_shape
            and bounds_mm.shape == (5, 2, 4)
            and pixel_size_mm.shape == (5, 2, 2)
            and source_flux_w.shape == (5, 2)
            and source_native_flux_w.shape == (5, 2)
            and native_layer_names.shape == (5, 2),
            "extractor source-layer array shapes differ",
        )
        require(
            detector_state_ids == list(DETECTOR_IDS)
            and source_feature_names == list(SOURCE_FEATURE_NAMES)
            and np.all(native_layer_names == np.asarray(SOURCE_FEATURE_NAMES)[None, :])
            and separation_modes == ["Source"] * 5
            and [str(Path(path).resolve()) for path in source_paths]
            == [str(path.resolve()) for path in irradiance_paths],
            "extractor state, source, layer, separation, or path order differs",
        )
        require(
            np.all(np.isfinite(source_maps))
            and np.all(source_maps >= 0.0)
            and np.all(np.isfinite(bounds_mm))
            and np.all(np.isfinite(pixel_size_mm))
            and np.all(pixel_size_mm > 0.0),
            "extractor source-layer arrays are non-physical",
        )
        require(
            np.all(bounds_mm == bounds_mm[0, 0])
            and np.all(pixel_size_mm == pixel_size_mm[0, 0]),
            "source-layer raster geometry differs",
        )
        pixel_area_m2 = float(
            np.prod(pixel_size_mm[0, 0], dtype=np.float64) * 1e-6
        )
        reintegrated_flux_w = (
            source_maps.sum(axis=(2, 3), dtype=np.float64) * pixel_area_m2
        )
        rtol = config["acceptance"]["map_native_flux_relative_tolerance"]
        atol = config["acceptance"]["map_native_flux_absolute_tolerance_w"]
        require(
            np.allclose(reintegrated_flux_w, source_flux_w, rtol=rtol, atol=atol)
            and np.allclose(
                source_flux_w, source_native_flux_w, rtol=rtol, atol=atol
            ),
            "one or more source-layer map/native integrations differ",
        )
        require(
            np.all(source_flux_w > 0.0)
            and np.all(source_native_flux_w > 0.0),
            "all ten source layers must have positive integrated signal",
        )
        canonical_source_indices = np.tile(
            np.arange(len(SOURCE_FEATURE_NAMES), dtype=np.int32), (5, 1)
        )
        source_sum_maps = source_maps.sum(axis=1, dtype=np.float64).astype(
            np.float32
        )
        source_sum_flux_w = source_flux_w.sum(axis=1, dtype=np.float64)
        source_sum_native_flux_w = source_native_flux_w.sum(
            axis=1, dtype=np.float64
        )
        source_sum_map_flux_w = (
            source_sum_maps.sum(axis=(1, 2), dtype=np.float64) * pixel_area_m2
        )
        require(
            np.allclose(
                source_sum_map_flux_w, source_sum_flux_w, rtol=rtol, atol=atol
            )
            and np.allclose(
                source_sum_flux_w,
                source_sum_native_flux_w,
                rtol=rtol,
                atol=atol,
            ),
            "source-summed map/native integration differs",
        )

        reference_maps = reference["maps"]
        reference_bounds_mm = reference["bounds_mm"]
        reference_pixel_size_mm = reference["pixel_size_mm"]
        reference_flux_w = reference["integrated_flux_w"]
        reference_native_flux_w = reference["native_radiometric_flux_w"]
        require(
            np.all(reference_bounds_mm == bounds_mm[0, 0])
            and np.all(reference_pixel_size_mm == pixel_size_mm[0, 0]),
            "new source-layer and v8 reference raster geometry differ",
        )

        difference_maps = (source_sum_maps - reference_maps).astype(np.float32)
        difference_flux_w = source_sum_flux_w - reference_flux_w
        flux_relative_difference = np.abs(difference_flux_w) / np.maximum(
            np.abs(reference_flux_w), np.finfo(np.float64).tiny
        )
        map_symmetric_l1 = []
        map_union_correlation = []
        map_union_correlation_defined = []
        map_union_pixel_count = []
        for image, reference_image in zip(
            source_sum_maps.astype(np.float64),
            reference_maps.astype(np.float64),
            strict=True,
        ):
            denominator = 0.5 * float(
                np.abs(image).sum(dtype=np.float64)
                + np.abs(reference_image).sum(dtype=np.float64)
            )
            require(denominator > 0.0, "map L1 diagnostic denominator is zero")
            map_symmetric_l1.append(
                float(
                    np.abs(image - reference_image).sum(dtype=np.float64)
                    / denominator
                )
            )
            union = (image > 0.0) | (reference_image > 0.0)
            union_count = int(np.count_nonzero(union))
            correlation = 0.0
            correlation_defined = False
            if union_count >= 2:
                image_union = image[union]
                reference_union = reference_image[union]
                if float(np.ptp(image_union)) > 0.0 and float(np.ptp(reference_union)) > 0.0:
                    candidate = float(np.corrcoef(image_union, reference_union)[0, 1])
                    if math.isfinite(candidate):
                        correlation = candidate
                        correlation_defined = True
            map_union_correlation.append(correlation)
            map_union_correlation_defined.append(correlation_defined)
            map_union_pixel_count.append(union_count)
        map_symmetric_l1_array = np.asarray(map_symmetric_l1, dtype=np.float64)
        map_union_correlation_array = np.asarray(
            map_union_correlation, dtype=np.float64
        )
        map_union_correlation_defined_array = np.asarray(
            map_union_correlation_defined, dtype=np.bool_
        )

        state_index = {state_id: index for index, state_id in enumerate(DETECTOR_IDS)}
        angle_to_state = {
            int(angle): state_id for state_id, angle in calibrated_mapping.items()
        }
        canonical_state_ids = [angle_to_state[angle] for angle in CANONICAL_ANGLES]
        canonical_stack = np.stack(
            [source_sum_maps[state_index[state_id]] for state_id in canonical_state_ids]
        ).astype(np.float32, copy=False)
        canonical_flux_w = np.asarray(
            [source_sum_flux_w[state_index[state_id]] for state_id in canonical_state_ids],
            dtype=np.float64,
        )
        i0, i45, i90, i135 = canonical_stack
        pair_0_90 = i0 + i90
        pair_45_135 = i45 + i135
        stokes_s0 = (0.5 * (pair_0_90 + pair_45_135)).astype(np.float32)
        stokes_s1 = (i0 - i90).astype(np.float32)
        stokes_s2 = (i45 - i135).astype(np.float32)
        integrated_stokes_w = np.asarray(
            [
                stokes_s0.sum(dtype=np.float64) * pixel_area_m2,
                stokes_s1.sum(dtype=np.float64) * pixel_area_m2,
                stokes_s2.sum(dtype=np.float64) * pixel_area_m2,
            ],
            dtype=np.float64,
        )
        require(
            integrated_stokes_w[0] > 0.0
            and np.all(np.isfinite(integrated_stokes_w)),
            "source-summed integrated Stokes values are invalid",
        )
        integrated_dolp = float(
            math.hypot(integrated_stokes_w[1], integrated_stokes_w[2])
            / integrated_stokes_w[0]
        )
        positive_s0 = stokes_s0 > 0.0
        positive_s0_count = int(np.count_nonzero(positive_s0))
        require(positive_s0_count > 0, "source-summed Stokes S0 has no support")
        linear_magnitude = np.hypot(stokes_s1, stokes_s2)
        physicality_violations = positive_s0 & (
            linear_magnitude
            > stokes_s0
            * (
                1.0
                + config["acceptance"][
                    "pixel_linear_physicality_relative_tolerance"
                ]
            )
        )
        violation_count = int(np.count_nonzero(physicality_violations))
        violation_fraction = violation_count / positive_s0_count
        reference_quantitative = glass_audit["quantitative_validation"]
        reference_dolp = float(reference_quantitative["integrated_linear_dop"])
        reference_violation_fraction = float(
            reference_quantitative["linear_physicality_violation_fraction"]
        )
        dolp_absolute_difference = abs(integrated_dolp - reference_dolp)
        violation_fraction_absolute_difference = abs(
            violation_fraction - reference_violation_fraction
        )

        strong_indices = [
            state_index[state_id]
            for state_id in config["acceptance"]["strong_state_ids"]
        ]
        weak_index = state_index[config["acceptance"]["weak_state_id"]]
        maximum_native_relative_difference = float(
            np.max(
                np.abs(source_flux_w - source_native_flux_w)
                / source_native_flux_w
            )
        )
        maximum_native_absolute_difference_w = float(
            np.max(np.abs(source_flux_w - source_native_flux_w))
        )
        acceptance_gates = [
            {
                "gate": "all_ten_source_layers_positive",
                "observed": bool(
                    np.all(source_flux_w > 0.0)
                    and np.all(source_native_flux_w > 0.0)
                ),
                "comparator": "eq",
                "threshold": True,
            },
            {
                "gate": "map_to_native_flux_integration",
                "observed_maximum_relative_difference": (
                    maximum_native_relative_difference
                ),
                "observed_maximum_absolute_difference_w": (
                    maximum_native_absolute_difference_w
                ),
                "relative_tolerance": rtol,
                "absolute_tolerance_w": atol,
            },
            {
                "gate": "five_new_seeds_unique",
                "observed": len(set(new_seeds)) == 5,
                "comparator": "eq",
                "threshold": True,
            },
            {
                "gate": "five_new_seeds_disjoint_from_v8",
                "observed": set(new_seeds).isdisjoint(v8_seeds),
                "comparator": "eq",
                "threshold": True,
            },
            {
                "gate": "strong_state_integrated_flux_relative_difference",
                "state_ids": config["acceptance"]["strong_state_ids"],
                "observed_maximum": float(
                    flux_relative_difference[strong_indices].max()
                ),
                "comparator": "lte",
                "threshold": config["acceptance"][
                    "maximum_strong_integrated_flux_relative_difference"
                ],
            },
            {
                "gate": "weak_state_integrated_flux_relative_difference",
                "state_id": config["acceptance"]["weak_state_id"],
                "observed": float(flux_relative_difference[weak_index]),
                "comparator": "lte",
                "threshold": config["acceptance"][
                    "maximum_weak_integrated_flux_relative_difference"
                ],
            },
            {
                "gate": "integrated_dolp_absolute_difference",
                "observed": dolp_absolute_difference,
                "comparator": "lte",
                "threshold": config["acceptance"][
                    "maximum_integrated_dolp_absolute_difference"
                ],
            },
            {
                "gate": "physicality_violation_fraction_absolute_difference",
                "observed": violation_fraction_absolute_difference,
                "comparator": "lte",
                "threshold": config["acceptance"][
                    "maximum_physicality_violation_fraction_absolute_difference"
                ],
            },
        ]
        for gate in acceptance_gates:
            if gate["gate"] == "map_to_native_flux_integration":
                gate["status"] = (
                    "passed"
                    if np.allclose(
                        reintegrated_flux_w,
                        source_native_flux_w,
                        rtol=rtol,
                        atol=atol,
                    )
                    else "failed"
                )
            elif gate["comparator"] == "eq":
                gate["status"] = (
                    "passed" if gate["observed"] == gate["threshold"] else "failed"
                )
            else:
                observed = gate.get("observed", gate.get("observed_maximum"))
                gate["status"] = (
                    "passed" if observed <= gate["threshold"] else "failed"
                )

        report["quantitative_validation"] = {
            "units": "W/m^2",
            "integrated_flux_units": "W",
            "raw_detector_state_order": list(DETECTOR_IDS),
            "canonical_source_order": list(SOURCE_FEATURE_NAMES),
            "canonical_source_indices": canonical_source_indices.tolist(),
            "source_integrated_flux_w": source_flux_w.tolist(),
            "source_native_flux_w": source_native_flux_w.tolist(),
            "source_sum_integrated_flux_w": source_sum_flux_w.tolist(),
            "source_sum_native_flux_w": source_sum_native_flux_w.tolist(),
            "reference_integrated_flux_w": reference_flux_w.tolist(),
            "integrated_flux_difference_w": difference_flux_w.tolist(),
            "integrated_flux_relative_difference": (
                flux_relative_difference.tolist()
            ),
            "map_symmetric_normalized_l1_difference_diagnostic": (
                map_symmetric_l1_array.tolist()
            ),
            "map_union_pearson_correlation_diagnostic": (
                map_union_correlation_array.tolist()
            ),
            "map_union_pearson_correlation_defined": (
                map_union_correlation_defined_array.tolist()
            ),
            "map_union_pixel_count": map_union_pixel_count,
            "map_diagnostics_are_acceptance_gates": False,
            "canonical_angle_order_deg": list(CANONICAL_ANGLES),
            "detector_state_for_canonical_angle": canonical_state_ids,
            "canonical_source_sum_integrated_flux_w": canonical_flux_w.tolist(),
            "integrated_stokes_w": {
                "S0": float(integrated_stokes_w[0]),
                "S1": float(integrated_stokes_w[1]),
                "S2": float(integrated_stokes_w[2]),
            },
            "integrated_linear_dolp": integrated_dolp,
            "reference_integrated_linear_dolp": reference_dolp,
            "integrated_dolp_absolute_difference": dolp_absolute_difference,
            "positive_s0_pixel_count": positive_s0_count,
            "linear_physicality_violation_pixel_count": violation_count,
            "linear_physicality_violation_fraction": violation_fraction,
            "reference_linear_physicality_violation_fraction": (
                reference_violation_fraction
            ),
            "physicality_violation_fraction_absolute_difference": (
                violation_fraction_absolute_difference
            ),
            "acceptance_gates": acceptance_gates,
        }
        require(
            all(gate["status"] == "passed" for gate in acceptance_gates),
            "one or more preregistered source-layer anchor gates failed",
        )

        final_npz_path = artifact_dir / output["final_npz"]
        np.savez_compressed(
            final_npz_path,
            detector_state_ids=np.asarray(DETECTOR_IDS),
            source_feature_names=np.asarray(SOURCE_FEATURE_NAMES),
            source_polarizer_angles_deg=np.asarray(source_angles, dtype=np.int16),
            source_maps_w_m2=source_maps,
            source_sum_maps_w_m2=source_sum_maps,
            reference_aggregate_maps_w_m2=reference_maps,
            difference_maps_w_m2=difference_maps,
            source_integrated_flux_w=source_flux_w,
            source_native_flux_w=source_native_flux_w,
            source_sum_integrated_flux_w=source_sum_flux_w,
            source_sum_native_flux_w=source_sum_native_flux_w,
            reference_integrated_flux_w=reference_flux_w,
            reference_native_flux_w=reference_native_flux_w,
            difference_integrated_flux_w=difference_flux_w,
            integrated_flux_relative_difference=flux_relative_difference,
            map_symmetric_normalized_l1_difference=map_symmetric_l1_array,
            map_union_pearson_correlation=map_union_correlation_array,
            map_union_pearson_correlation_defined=(
                map_union_correlation_defined_array
            ),
            canonical_analyzer_angles_deg=np.asarray(
                CANONICAL_ANGLES, dtype=np.int16
            ),
            detector_state_for_canonical_angle=np.asarray(canonical_state_ids),
            canonical_source_sum_maps_w_m2=canonical_stack,
            canonical_source_sum_integrated_flux_w=canonical_flux_w,
            stokes_s0_w_m2=stokes_s0,
            stokes_s1_w_m2=stokes_s1,
            stokes_s2_w_m2=stokes_s2,
            integrated_stokes_w=integrated_stokes_w,
            integrated_linear_dolp=np.asarray(integrated_dolp, dtype=np.float64),
            linear_physicality_violation_mask=physicality_violations,
            positive_s0_pixel_count=np.asarray(positive_s0_count, dtype=np.int64),
            linear_physicality_violation_pixel_count=np.asarray(
                violation_count, dtype=np.int64
            ),
            linear_physicality_violation_fraction=np.asarray(
                violation_fraction, dtype=np.float64
            ),
            reference_integrated_linear_dolp=np.asarray(
                reference_dolp, dtype=np.float64
            ),
            integrated_dolp_absolute_difference=np.asarray(
                dolp_absolute_difference, dtype=np.float64
            ),
            reference_linear_physicality_violation_fraction=np.asarray(
                reference_violation_fraction, dtype=np.float64
            ),
            physicality_violation_fraction_absolute_difference=np.asarray(
                violation_fraction_absolute_difference, dtype=np.float64
            ),
            units=np.asarray("W/m^2"),
            integrated_flux_units=np.asarray("W"),
            pixel_size_mm=pixel_size_mm[0, 0],
            sensor_bounds_mm=bounds_mm[0, 0],
            native_xmp_to_camera_raster_transform=np.asarray("horizontal_flip"),
            intrinsics_render_px=np.asarray(
                camera_config["intrinsics_render_px"], dtype=np.float64
            ),
            camera_origin_world_mm=np.asarray(
                camera_config["origin_world_mm"], dtype=np.float64
            ),
            camera_axes_world=np.asarray(
                [
                    camera_config["axis_x_world"],
                    camera_config["axis_y_world"],
                    camera_config["axis_z_world"],
                ],
                dtype=np.float64,
            ),
            camera_active_raster_mm=np.asarray(
                camera_config["active_raster_mm"], dtype=np.float64
            ),
            camera_render_resolution_px=np.asarray(
                camera_config["render_resolution_px"], dtype=np.int32
            ),
            camera_native_resolution_px=np.asarray(
                camera_config["native_resolution_px"], dtype=np.int32
            ),
            camera_field_matched_focal_length_mm=np.asarray(
                camera_config["field_matched_focal_length_mm"], dtype=np.float64
            ),
            camera_id=np.asarray(camera_config["camera_id"]),
            camera_model=np.asarray(camera_config["camera_model"]),
            analytic_target_bounds_px=expected_bounds,
            target_geometry_id=np.asarray(config["scene"]["target_geometry_id"]),
            material_id=np.asarray(config["scene"]["material_id"]),
            turntable_station_id=np.asarray(
                config["scene"]["turntable_station_id"]
            ),
            camera_frame_dofp_tile_deg=np.asarray(
                config["camera_frame_dofp_tile_deg"], dtype=np.int16
            ),
        )
        with np.load(final_npz_path, allow_pickle=False) as final_payload:
            final_field_names = sorted(final_payload.files)
        report["quantitative_validation"]["final_npz"] = {
            "path": repository_relative(final_npz_path, "final comparison NPZ"),
            "field_names": final_field_names,
            "source_maps_shape_state_source_y_x": list(source_maps.shape),
            "source_sum_maps_shape_state_y_x": list(source_sum_maps.shape),
            "reference_maps_shape_state_y_x": list(reference_maps.shape),
            "stokes_map_shape_y_x": list(stokes_s0.shape),
        }

        expected_inventory = [
            record["path"] for record in output["package_inventory"]
        ]
        observed_inventory = sorted(
            str(path.relative_to(artifact_dir)).replace("\\", "/")
            for path in artifact_dir.rglob("*")
            if path.is_file()
        )
        require(
            observed_inventory == sorted(expected_inventory),
            f"exact 29-file package inventory differs: {observed_inventory}",
        )
        report["artifacts"] = [
            artifact_metadata(artifact_dir / record["path"], record["role"])
            for record in output["package_inventory"]
        ]
        require(len(report["artifacts"]) == 29, "audit artifact count differs")
        report["package"] = {
            "path": repository_relative(artifact_dir, "artifact directory"),
            "file_count": len(observed_inventory),
            "inventory": observed_inventory,
        }
        report["execution_status"] = "passed"
        report["last_completed_stage"] = (
            "source_layer_anchor_comparison_validated_and_packaged"
        )
    except BaseException as error:
        caught = error
        report["execution_status"] = "failed"
        report["failures"].append(f"{type(error).__name__}: {error}")
    finally:
        report["duration_seconds"] = round(time.time() - started, 3)
        if project is not None:
            try:
                project.delete()
            except Exception as cleanup_error:
                report["project_cleanup_error"] = (
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
        if speos is not None:
            try:
                speos.close()
            except Exception as cleanup_error:
                report["rpc_cleanup_error"] = (
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
        if write_audit and resume_checkpoints_loaded:
            write_json(audit_path, report)

    if caught is not None:
        raise caught
    print(json.dumps({"status": report["execution_status"], "audit": str(audit_path)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
