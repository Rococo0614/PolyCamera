#!/usr/bin/env python3
"""Run a low-risk Speos SensorCamera image-formation smoke test for v7 TT03."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import re
import shutil
import struct
import time
from typing import Any
import zlib

import numpy as np

from run_pyspeos_v7_l0_matrix import (
    add_mesh_body,
    artifact_metadata,
    imported_context,
    load_json,
    normalized,
    repository_relative,
    sha256,
    target_geometry,
    target_records,
    write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEOS_ROOT = Path(__file__).parent / "speos"
RESULTS_ROOT = SPEOS_ROOT / "results"
DEFAULT_CONFIG = SPEOS_ROOT / "v7_camera_imaging_smoke_config_v1.json"


def png_header(path: Path) -> dict[str, int]:
    """Read the PNG IHDR without adding an image-library dependency to PySpeos."""

    with path.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"not a PNG file: {path}")
        length = struct.unpack(">I", stream.read(4))[0]
        if stream.read(4) != b"IHDR" or length != 13:
            raise ValueError(f"PNG does not start with a standard IHDR: {path}")
        width, height, bit_depth, color_type, compression, filtering, interlace = struct.unpack(
            ">IIBBBBB", stream.read(13)
        )
    return {
        "width_px": width,
        "height_px": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "compression_method": compression,
        "filter_method": filtering,
        "interlace_method": interlace,
    }


def png_rgb16(path: Path) -> np.ndarray:
    """Decode a non-interlaced 16-bit RGB PNG without adding Pillow to PySpeos."""

    payload = path.read_bytes()
    if payload[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a PNG file: {path}")
    offset = 8
    header: tuple[int, int, int, int, int, int, int] | None = None
    compressed = bytearray()
    while offset < len(payload):
        length = struct.unpack(">I", payload[offset : offset + 4])[0]
        chunk_type = payload[offset + 4 : offset + 8]
        chunk = payload[offset + 8 : offset + 8 + length]
        offset += length + 12
        if chunk_type == b"IHDR":
            header = struct.unpack(">IIBBBBB", chunk)
        elif chunk_type == b"IDAT":
            compressed.extend(chunk)
        elif chunk_type == b"IEND":
            break
    if header is None:
        raise ValueError(f"PNG has no IHDR: {path}")
    width, height, bit_depth, color_type, compression, filtering, interlace = header
    if (bit_depth, color_type, compression, filtering, interlace) != (16, 2, 0, 0, 0):
        raise ValueError(f"unsupported PNG encoding for numeric validation: {header}")

    bytes_per_pixel = 6
    stride = width * bytes_per_pixel
    raw = zlib.decompress(compressed)
    if len(raw) != height * (stride + 1):
        raise ValueError(f"PNG scanline payload has an unexpected length: {len(raw)}")
    decoded = bytearray(height * stride)
    previous = bytearray(stride)
    source_offset = 0
    for row_index in range(height):
        filter_type = raw[source_offset]
        source_offset += 1
        current = bytearray(raw[source_offset : source_offset + stride])
        source_offset += stride
        if filter_type not in (0, 1, 2, 3, 4):
            raise ValueError(f"unsupported PNG filter type: {filter_type}")
        for byte_index in range(stride):
            left = current[byte_index - bytes_per_pixel] if byte_index >= bytes_per_pixel else 0
            above = previous[byte_index]
            upper_left = (
                previous[byte_index - bytes_per_pixel]
                if byte_index >= bytes_per_pixel
                else 0
            )
            if filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = above
            elif filter_type == 3:
                predictor = (left + above) // 2
            elif filter_type == 4:
                estimate = left + above - upper_left
                left_distance = abs(estimate - left)
                above_distance = abs(estimate - above)
                upper_left_distance = abs(estimate - upper_left)
                if left_distance <= above_distance and left_distance <= upper_left_distance:
                    predictor = left
                elif above_distance <= upper_left_distance:
                    predictor = above
                else:
                    predictor = upper_left
            else:
                predictor = 0
            current[byte_index] = (current[byte_index] + predictor) & 0xFF
        start = row_index * stride
        decoded[start : start + stride] = current
        previous = current
    return np.frombuffer(decoded, dtype=">u2").reshape((height, width, 3))


def radiance_hdr_rgb(path: Path) -> np.ndarray:
    """Decode the 32-bit RLE RGBE output written by the Speos camera."""

    payload = path.read_bytes()
    offset = 0

    def line() -> bytes:
        nonlocal offset
        end = payload.find(b"\n", offset)
        if end < 0:
            raise ValueError(f"truncated Radiance HDR header: {path}")
        value = payload[offset:end].rstrip(b"\r")
        offset = end + 1
        return value

    if line() not in (b"#?RADIANCE", b"#?RGBE"):
        raise ValueError(f"not a Radiance HDR file: {path}")
    format_seen = False
    while True:
        header_line = line()
        if not header_line:
            break
        if header_line == b"FORMAT=32-bit_rle_rgbe":
            format_seen = True
    if not format_seen:
        raise ValueError(f"unsupported Radiance HDR format: {path}")
    resolution = line().decode("ascii")
    match = re.fullmatch(r"([+-])Y\s+(\d+)\s+([+-])X\s+(\d+)", resolution)
    if match is None:
        raise ValueError(f"unsupported Radiance HDR orientation: {resolution}")
    y_sign, height_text, x_sign, width_text = match.groups()
    height, width = int(height_text), int(width_text)
    if not 8 <= width <= 32767:
        raise ValueError(f"unsupported Radiance HDR scanline width: {width}")

    rgbe = np.empty((height, width, 4), dtype=np.uint8)
    for row in range(height):
        if offset + 4 > len(payload):
            raise ValueError(f"truncated Radiance HDR scanline header: {path}")
        marker = payload[offset : offset + 4]
        offset += 4
        if marker[:2] != b"\x02\x02" or (marker[2] << 8 | marker[3]) != width:
            raise ValueError(f"unsupported non-RLE Radiance HDR scanline: {path}")
        channels = np.empty((4, width), dtype=np.uint8)
        for channel in range(4):
            column = 0
            while column < width:
                if offset >= len(payload):
                    raise ValueError(f"truncated Radiance HDR RLE payload: {path}")
                count = payload[offset]
                offset += 1
                if count > 128:
                    run_length = count - 128
                    if run_length == 0 or offset >= len(payload):
                        raise ValueError(f"invalid Radiance HDR RLE run: {path}")
                    channels[channel, column : column + run_length] = payload[offset]
                    offset += 1
                    column += run_length
                else:
                    if count == 0 or offset + count > len(payload):
                        raise ValueError(f"invalid Radiance HDR literal run: {path}")
                    channels[channel, column : column + count] = np.frombuffer(
                        payload[offset : offset + count], dtype=np.uint8
                    )
                    offset += count
                    column += count
                if column > width:
                    raise ValueError(f"Radiance HDR RLE run exceeds scanline: {path}")
        rgbe[row] = channels.T

    exponent = rgbe[:, :, 3].astype(np.int32)
    scale = np.zeros((height, width), dtype=np.float32)
    valid = exponent > 0
    scale[valid] = np.ldexp(1.0, exponent[valid] - 136)
    rgb = rgbe[:, :, :3].astype(np.float32) * scale[:, :, None]
    if y_sign == "+":
        rgb = rgb[::-1]
    if x_sign == "-":
        rgb = rgb[:, ::-1]
    return rgb


def inverse_solver_report_metrics(path: Path) -> dict[str, Any]:
    """Extract the stable camera-smoke fields from an inverse solver report."""

    report = path.read_text(encoding="utf-8")

    def table_integer(label: str) -> int:
        match = re.search(rf"<th>{re.escape(label)}</th>\s*<td>([\d,]+)", report, re.I)
        if match is None:
            raise RuntimeError(f"Speos inverse HTML is missing integer metric: {label}")
        return int(match.group(1).replace(",", ""))

    def list_integer(label: str) -> int:
        match = re.search(rf"<li>{re.escape(label)}:\s*([\d,]+)</li>", report, re.I)
        if match is None:
            raise RuntimeError(f"Speos inverse HTML is missing list metric: {label}")
        return int(match.group(1).replace(",", ""))

    seed = re.search(r"Main Seed:\s*(0x[0-9a-fA-F]+)LL", report)
    duration = re.search(r"<th>Total duration</th>\s*<td>([\d,]+) sec", report, re.I)
    pixel_block = re.search(
        r"Pixels per body</button>\s*<div class=\"content\">\s*<ul>(.*?)</ul>",
        report,
        re.I | re.S,
    )
    if seed is None or duration is None or pixel_block is None:
        raise RuntimeError("Speos inverse HTML is missing seed, duration, or pixels-per-body data")
    pixels_per_body = {
        name.strip(): float(count.replace(",", ""))
        for name, count in re.findall(
            r"<li>([^<:]+):\s*([\d,.]+)</li>",
            pixel_block.group(1),
        )
    }
    return {
        "passes": list_integer("Number of passes"),
        "total_errors": table_integer("Total number of errors"),
        "source_count": table_integer("Number of sources"),
        "geometry_body_count": table_integer("Number of bodies"),
        "geometry_face_count": table_integer("Number of faces"),
        "geometry_triangle_count": table_integer("Number of triangles"),
        "gathering_rays_per_source": table_integer("Number of gathering rays per source"),
        "simulation_threads": table_integer("Total number of simulation threads"),
        "total_duration_seconds": int(duration.group(1).replace(",", "")),
        "pixels_per_body": pixels_per_body,
        "main_seed_hex": seed.group(1).lower(),
    }


def target_projection_bounds_px(points: np.ndarray, camera: dict[str, Any]) -> list[float]:
    """Project target vertices with the declared +X-right, +Y-down, +Z-forward contract."""

    relative = np.asarray(points, dtype=float) - np.asarray(camera["origin_world_mm"], dtype=float)
    camera_axes = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=float,
    )
    camera_points = relative @ camera_axes.T
    if np.any(camera_points[:, 2] <= 0.0):
        raise RuntimeError("target vertex lies behind the declared camera view axis")
    intrinsics = np.asarray(camera["intrinsics_render_px"], dtype=float)
    projected = np.column_stack(
        (
            intrinsics[0, 2] + intrinsics[0, 0] * camera_points[:, 0] / camera_points[:, 2],
            intrinsics[1, 2] + intrinsics[1, 1] * camera_points[:, 1] / camera_points[:, 2],
        )
    )
    return [
        float(projected[:, 0].min()),
        float(projected[:, 1].min()),
        float(projected[:, 0].max()),
        float(projected[:, 1].max()),
    ]


def validate_config(config: dict[str, Any]) -> None:
    camera = config["camera"]
    scene = config["scene"]
    solver = config["solver"]
    if scene["turntable_station_id"] != "TT03" or scene["commanded_angle_deg"] != 135.0:
        raise ValueError("the camera smoke must remain anchored to TT03")
    if scene["target_geometry_id"] != "near_stair_90x50x40":
        raise ValueError("the camera orientation smoke requires the asymmetric stair target")
    if scene["wavelength_nm"] != 500.0:
        raise ValueError("the camera smoke sensitivity is defined only at 500 nm")
    width, height = [int(value) for value in camera["render_resolution_px"]]
    if width <= 0 or height <= 0 or width % 4 or height % 4:
        raise ValueError("render dimensions must be positive and divisible by four")
    axes = np.asarray(
        [camera["axis_x_world"], camera["axis_y_world"], camera["axis_z_world"]],
        dtype=float,
    )
    if not np.allclose(axes @ axes.T, np.eye(3), atol=1e-9) or not np.allclose(
        np.cross(axes[0], axes[1]), axes[2], atol=1e-9
    ):
        raise ValueError("camera axes must be orthonormal and right-handed")
    raster = np.asarray(camera["active_raster_mm"], dtype=float)
    field = np.asarray(camera["field_at_working_distance_mm"], dtype=float)
    focal = raster * float(camera["working_distance_mm"]) / field
    if not np.allclose(focal, camera["field_matched_focal_length_mm"], atol=1e-8):
        raise ValueError("field-matched focal length is inconsistent with the frozen field model")
    expected_intrinsics = np.asarray(
        [
            [width * camera["working_distance_mm"] / field[0], 0.0, (width - 1) / 2.0],
            [0.0, height * camera["working_distance_mm"] / field[1], (height - 1) / 2.0],
            [0.0, 0.0, 1.0],
        ]
    )
    if not np.allclose(expected_intrinsics, camera["intrinsics_render_px"], atol=1e-6):
        raise ValueError("render intrinsics are inconsistent with the field-matched camera")
    if float(camera["f_number"]) <= 0.0:
        raise ValueError("camera f-number must be positive")
    if solver["simulation_type"] != "inverse":
        raise ValueError("SensorCamera smoke requires an inverse simulation")
    positive_solver_fields = (
        "stop_condition_passes",
        "number_of_gathering_rays_per_source",
        "threads",
        "max_impacts",
    )
    for key in positive_solver_fields:
        if int(solver[key]) <= 0:
            raise ValueError(f"solver {key} must be positive")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the dedicated configured smoke result directory",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    validate_config(config)
    output = config["outputs"]
    audit_path = (REPO_ROOT / output["audit"]).resolve()
    artifact_dir = (REPO_ROOT / output["artifact_directory"]).resolve()
    if artifact_dir.parent != RESULTS_ROOT.resolve() or re.fullmatch(
        r"v7_camera_imaging_smoke_[A-Za-z0-9_-]+", artifact_dir.name
    ) is None:
        parser.error("artifact directory must be a dedicated camera-smoke result child")
    if audit_path.parent != SPEOS_ROOT.resolve() or not audit_path.name.startswith(
        "v7_camera_imaging_smoke_results_"
    ):
        parser.error("audit must be a versioned camera-smoke JSON in speos")
    repository_relative(config_path, "config")
    repository_relative(audit_path, "audit")
    repository_relative(artifact_dir, "artifact directory")

    dependencies = {
        name: (REPO_ROOT / relative_path).resolve()
        for name, relative_path in config["dependencies"].items()
    }
    missing = [name for name, path in dependencies.items() if not path.is_file()]
    if missing:
        parser.error("missing dependencies: " + ", ".join(missing))
    for name, expected in config["frozen_sha256"].items():
        observed = sha256(dependencies[name])
        if observed != expected:
            parser.error(f"frozen dependency hash changed for {name}: {observed} != {expected}")

    if artifact_dir.exists():
        if not args.overwrite:
            parser.error(f"artifact directory already exists; use --overwrite: {artifact_dir}")
        shutil.rmtree(artifact_dir)
    artifact_dir.mkdir(parents=True)
    material_path = artifact_dir / output["context_material"]
    material_path.parent.mkdir(parents=True)

    report: dict[str, Any] = {
        "audit_id": "polycamera-v7-camera-imaging-smoke-results-v1",
        "date": config["date"],
        "engineering_status": config["engineering_status"],
        "claim_boundary": config["claim_boundary"],
        "config_path": repository_relative(config_path, "config"),
        "input_sha256": {
            "config": sha256(config_path),
            "runner": sha256(Path(__file__).resolve()),
            **{name: sha256(path) for name, path in dependencies.items()},
        },
        "execution_status": "not_run",
        "last_completed_stage": "inputs_validated",
        "camera": config["camera"],
        "scene": config["scene"],
        "solver": config["solver"],
        "artifacts": [],
    }
    started = time.time()
    speos = None
    project = None
    try:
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
            "python": platform.python_version(),
        }
        SimpleScatteringSurfaceFile(
            description="PolyCamera camera-smoke context black absorber",
            mode=SimpleScatteringMode.reflection,
            absorption=100.0,
            lambertian=0.0,
            gaussian=0.0,
        ).save(material_path)
        report["last_completed_stage"] = "context_material_written"

        partition = load_json(dependencies["partition_manifest"])
        pose = next(
            item
            for item in partition["pose_contexts"]
            if item["turntable_station_id"] == config["scene"]["turntable_station_id"]
        )
        context_glb = dependencies["tt03_context_glb"]
        if context_glb.stat().st_size != pose["file_size"] or sha256(context_glb) != pose["sha256"]:
            raise RuntimeError("TT03 context GLB differs from the partition manifest")

        l0_config = load_json(dependencies["l0_config"])
        target = target_records(
            config["scene"]["target_geometry_id"],
            l0_config["target_mesh"],
            float(config["scene"]["commanded_angle_deg"]),
        )
        geometry = target_geometry(target, config["scene"]["target_geometry_id"])
        report["target_geometry"] = {
            "triangle_count": len(target),
            "vertex_count": len(geometry["vertices"]),
            "face_count": len(geometry["faces"]),
            "closed_mesh_topology": geometry["closed_mesh_topology"],
        }
        report["analytic_target_bounds_px"] = target_projection_bounds_px(
            geometry["vertices"], config["camera"]
        )

        speos = launcher.launch_local_speos_rpc_server(version=config["ansys_release"])
        report["last_completed_stage"] = "rpc_launched"
        project = Project(speos=speos, path=context_glb)
        if project.root_part is None:
            raise RuntimeError("TT03 context GLB import produced no root part")
        context_bodies, context_summary = imported_context(project.root_part)
        expected_context = {
            "body_count": config["acceptance"]["expected_context_body_count"],
            "face_count": config["acceptance"]["expected_context_face_count"],
            "triangle_count": config["acceptance"]["expected_context_triangle_count"],
        }
        if any(context_summary[key] != value for key, value in expected_context.items()):
            raise RuntimeError(f"TT03 context topology differs from the frozen contract: {context_summary}")
        report["context_import"] = context_summary
        report["last_completed_stage"] = "context_import_validated"

        context_property = project.create_optical_property(name="OP_CONTEXT_BLACK")
        context_property.set_volume_none()
        context_property.set_surface_library().file_uri = material_path
        context_property.geometries = context_bodies
        context_property.commit()

        target_body = add_mesh_body(project.root_part, "TARGET_STAIR_CAMERA_SMOKE", geometry)
        project.root_part.commit()
        source = project.create_source(name="SOURCE_TARGET_SELF_EMISSIVE", feature_type=SourceSurface)
        source.set_exitance_constant().geometries = [(face, False) for face in target_body.faces]
        source.flux.set_radiant()
        source.flux.value = float(config["scene"]["source_radiant_flux_w"])
        source.spectrum.set_library().file_uri = dependencies["source_spectrum"]
        source.commit()
        report["committed_source"] = {
            "radiant_flux_w": source.flux.value,
            "spectrum_file": repository_relative(
                dependencies["source_spectrum"], "source spectrum file"
            ),
        }
        report["last_completed_stage"] = "source_committed"

        camera_config = config["camera"]
        camera = project.create_sensor(name=output["camera_result_name"], feature_type=SensorCamera)
        camera.distortion_file_uri = dependencies["camera_distortion"]
        camera.focal_length = float(camera_config["field_matched_focal_length_mm"])
        camera.imager_distance = float(camera_config["field_matched_focal_length_mm"])
        camera.f_number = float(camera_config["f_number"])
        camera.horz_pixel = int(camera_config["render_resolution_px"][0])
        camera.vert_pixel = int(camera_config["render_resolution_px"][1])
        camera.width = float(camera_config["active_raster_mm"][0])
        camera.height = float(camera_config["active_raster_mm"][1])
        speos_axis_x = normalized(camera_config["axis_x_world"])
        speos_axis_y = -normalized(camera_config["axis_y_world"])
        speos_axis_z = -normalized(camera_config["axis_z_world"])
        camera.axis_system = [
            *[float(value) for value in camera_config["origin_world_mm"]],
            *speos_axis_x.tolist(),
            *speos_axis_y.tolist(),
            *speos_axis_z.tolist(),
        ]
        photometric = camera.set_mode_photometric()
        photometric.acquisition_integration = float(camera_config["acquisition_integration_s"])
        photometric.gamma_correction = float(camera_config["gamma"])
        photometric.set_png_bits_16()
        photometric.set_layer_type_none()
        photometric.set_mode_monochromatic(dependencies["camera_sensitivity"])
        wavelength_range = photometric.set_wavelengths_range()
        wavelength_range.start = 499.0
        wavelength_range.end = 501.0
        wavelength_range.sampling = 3
        camera.result_file_name = output["camera_result_name"]
        camera.commit()
        report["committed_camera"] = {
            "focal_length_mm": camera.focal_length,
            "resolution_px": [camera.horz_pixel, camera.vert_pixel],
            "active_raster_mm": [camera.width, camera.height],
            "axis_system": list(camera.axis_system),
            "gamma": camera.photometric.gamma_correction,
            "acquisition_integration_s": camera.photometric.acquisition_integration,
            "distortion_file": repository_relative(
                dependencies["camera_distortion"], "camera distortion file"
            ),
            "imager_distance_mm": camera.imager_distance,
            "f_number": camera.f_number,
        }
        report["last_completed_stage"] = "camera_committed"

        simulation = project.create_simulation(
            name="V7_TT03_CAMERA_IMAGE_FORMATION_SMOKE",
            feature_type=SimulationInverse,
        )
        simulation.source_paths = [source]
        simulation.sensor_paths = [camera]
        simulation.stop_condition_passes_number = int(
            config["solver"]["stop_condition_passes"]
        )
        simulation.number_of_gathering_rays_per_source = int(
            config["solver"]["number_of_gathering_rays_per_source"]
        )
        simulation.max_impact = int(config["solver"]["max_impacts"])
        simulation.commit()
        report["committed_simulation"] = {
            "type": type(simulation).__name__,
            "stop_condition_passes": simulation.stop_condition_passes_number,
            "number_of_gathering_rays_per_source": simulation.number_of_gathering_rays_per_source,
            "max_impacts": simulation.max_impact,
        }
        report["last_completed_stage"] = "inverse_simulation_committed"
        results = simulation.compute_CPU(threads_number=int(config["solver"]["threads"]))
        if simulation.job_link is None:
            raise RuntimeError("Speos compute returned without a job link")
        state = ProtoJob.State.Name(simulation.job_link.get_state().state)
        report["solver_job_state"] = state
        if state != "FINISHED":
            try:
                native_error = simulation.job_link.get_error()
                report["solver_job_error"] = MessageToDict(
                    native_error,
                    preserving_proto_field_name=True,
                )
                report["solver_job_error_text"] = str(native_error).strip()
            except Exception as diagnostic_error:
                report["solver_job_error_capture_error"] = (
                    f"{type(diagnostic_error).__name__}: {diagnostic_error}"
                )
            raise RuntimeError(f"Speos job ended in state {state}")
        report["last_completed_stage"] = "inverse_solver_finished"

        result_paths: list[Path] = []
        for result in results:
            if not result.HasField("path"):
                raise RuntimeError("Speos returned a non-local result")
            source_path = Path(result.path)
            destination = artifact_dir / source_path.name
            if source_path.resolve() != destination.resolve():
                shutil.copyfile(source_path, destination)
            result_paths.append(destination)
        png_paths = [path for path in result_paths if path.suffix.lower() == ".png"]
        hdr_paths = [path for path in result_paths if path.suffix.lower() == ".hdr"]
        html_paths = [path for path in result_paths if path.suffix.lower() == ".html"]
        if len(png_paths) != 1 or len(hdr_paths) != 1 or len(html_paths) != 1:
            raise RuntimeError(
                "camera smoke expected one PNG, one HDR and one HTML, got "
                f"{[path.name for path in result_paths]}"
            )
        report["artifacts"] = [
            artifact_metadata(material_path, "context_black_material"),
            *[
                artifact_metadata(path, f"camera_smoke_{path.suffix.lower().lstrip('.')}")
                for path in result_paths
            ],
        ]
        header = png_header(png_paths[0])
        expected_header = {
            "width_px": int(config["acceptance"]["expected_png_width_px"]),
            "height_px": int(config["acceptance"]["expected_png_height_px"]),
            "bit_depth": int(config["acceptance"]["expected_png_bit_depth"]),
        }
        if any(header[key] != value for key, value in expected_header.items()):
            raise RuntimeError(f"camera PNG header differs from the configured raster: {header}")
        report["camera_png"] = {
            "path": repository_relative(png_paths[0], "camera PNG"),
            **header,
        }
        pixels = png_rgb16(png_paths[0])
        signal = np.max(pixels, axis=2)
        nonzero = signal > 0
        nonzero_count = int(np.count_nonzero(nonzero))
        if nonzero_count < int(config["acceptance"]["minimum_nonzero_pixel_count"]):
            raise RuntimeError(f"camera PNG has insufficient target signal: {nonzero_count} pixels")
        rows, columns = np.nonzero(nonzero)
        observed_bounds = [
            int(columns.min()),
            int(rows.min()),
            int(columns.max()),
            int(rows.max()),
        ]
        analytic_bounds = np.asarray(report["analytic_target_bounds_px"], dtype=float)
        expected_bounds = np.asarray(
            [
                np.floor(analytic_bounds[0]),
                np.floor(analytic_bounds[1]),
                np.ceil(analytic_bounds[2]),
                np.ceil(analytic_bounds[3]),
            ],
            dtype=float,
        )
        width, height = camera_config["render_resolution_px"]
        orientation_candidates = {
            "identity": expected_bounds,
            "horizontal_flip": expected_bounds[[2, 1, 0, 3]]
            * np.asarray([-1.0, 1.0, -1.0, 1.0])
            + np.asarray([width - 1, 0.0, width - 1, 0.0]),
            "vertical_flip": expected_bounds[[0, 3, 2, 1]]
            * np.asarray([1.0, -1.0, 1.0, -1.0])
            + np.asarray([0.0, height - 1, 0.0, height - 1]),
        }
        orientation_candidates["both_flips"] = np.asarray(
            [
                width - 1 - expected_bounds[2],
                height - 1 - expected_bounds[3],
                width - 1 - expected_bounds[0],
                height - 1 - expected_bounds[1],
            ]
        )
        orientation_errors = {
            name: [float(value) for value in np.abs(candidate - observed_bounds)]
            for name, candidate in orientation_candidates.items()
        }
        best_orientation = min(
            orientation_errors,
            key=lambda name: sum(orientation_errors[name]),
        )
        if best_orientation != "identity":
            raise RuntimeError(f"camera PNG orientation differs from the contract: {best_orientation}")
        if max(orientation_errors["identity"]) > float(
            config["acceptance"]["maximum_projection_edge_error_px"]
        ):
            raise RuntimeError(
                f"camera PNG bounds differ from the analytic projection: {orientation_errors['identity']}"
            )
        report["camera_png_signal"] = {
            "nonzero_pixel_count": nonzero_count,
            "nonzero_pixel_fraction": float(nonzero_count / nonzero.size),
            "nonzero_bounds_px": observed_bounds,
            "channel_min": [int(value) for value in pixels.min(axis=(0, 1))],
            "channel_max": [int(value) for value in pixels.max(axis=(0, 1))],
            "saturated_pixel_count": int(np.count_nonzero(np.any(pixels == 65535, axis=2))),
            "maximum_channel_delta": int(
                np.ptp(pixels.astype(np.int64), axis=2).max()
            ),
            "orientation_candidate_edge_errors_px": orientation_errors,
            "best_orientation_match": best_orientation,
        }
        hdr_pixels = radiance_hdr_rgb(hdr_paths[0])
        if hdr_pixels.shape != pixels.shape or not np.all(np.isfinite(hdr_pixels)):
            raise RuntimeError(
                f"camera HDR shape or finiteness differs from the PNG contract: {hdr_pixels.shape}"
            )
        hdr_signal = np.max(hdr_pixels, axis=2)
        hdr_nonzero = hdr_signal > 0.0
        if not np.array_equal(hdr_nonzero, nonzero):
            raise RuntimeError("camera HDR and PNG nonzero support differ")
        report["camera_hdr"] = {
            "path": repository_relative(hdr_paths[0], "camera HDR"),
            "encoding": (
                "Radiance 32-bit RLE RGBE decoded to float32 RGB; camera-processed preview, "
                "not a cross-run radiometric quantity"
            ),
            "shape_y_x_channels": list(hdr_pixels.shape),
            "channel_min": [float(value) for value in hdr_pixels.min(axis=(0, 1))],
            "channel_max": [float(value) for value in hdr_pixels.max(axis=(0, 1))],
            "nonzero_pixel_count": int(np.count_nonzero(hdr_nonzero)),
            "maximum_channel_delta": float(
                np.ptp(hdr_pixels.astype(np.float64), axis=2).max()
            ),
        }
        if report["camera_hdr"]["maximum_channel_delta"] > float(
            config["acceptance"]["maximum_monochromatic_hdr_channel_delta"]
        ):
            raise RuntimeError("monochromatic camera HDR channels differ beyond tolerance")
        report["solver_report"] = inverse_solver_report_metrics(html_paths[0])
        target_pixels = report["solver_report"]["pixels_per_body"].get(
            "TARGET_STAIR_CAMERA_SMOKE", 0
        )
        if target_pixels < int(config["acceptance"]["minimum_target_body_pixel_count"]):
            raise RuntimeError(f"inverse report has insufficient target-body pixels: {target_pixels}")
        if report["solver_report"]["passes"] != int(config["solver"]["stop_condition_passes"]):
            raise RuntimeError("inverse report pass count differs from the configured stop condition")
        if report["solver_report"]["total_errors"] != 0:
            raise RuntimeError("inverse solver report contains errors")
        report["execution_status"] = "passed"
        report["last_completed_stage"] = "camera_content_orientation_and_report_validated"
    except Exception as error:
        report["execution_status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report["duration_seconds"] = round(time.time() - started, 3)
        if project is not None:
            try:
                project.delete()
            except Exception as cleanup_error:
                report["project_cleanup_error"] = f"{type(cleanup_error).__name__}: {cleanup_error}"
        if speos is not None:
            try:
                speos.close()
            except Exception as cleanup_error:
                report["rpc_cleanup_error"] = f"{type(cleanup_error).__name__}: {cleanup_error}"
        write_json(audit_path, report)

    print(json.dumps({"status": report["execution_status"], "audit": str(audit_path)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
