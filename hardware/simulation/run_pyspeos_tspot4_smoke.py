#!/usr/bin/env python3
"""Run a minimal TSPOT4 ray-source PySpeos CPU solve and record evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import shutil
import tempfile
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path(__file__).parent / "speos" / "tspot4_sensitivity_config_v1.json"
DEFAULT_OUTPUT = Path(__file__).parent / "speos" / "pyspeos_tspot4_smoke_v1.json"
DEFAULT_ARTIFACT_DIR = (
    Path(__file__).parent / "speos" / "results" / "pyspeos_tspot4_smoke_v1"
)
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".py", ".svg", ".txt"}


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


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def cosine_power_exponent(half_power_half_angle_deg: float) -> float:
    return math.log(0.5) / math.log(math.cos(math.radians(half_power_half_angle_deg)))


def write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")


def build_rays(
    ray_count: int,
    emitter_width_mm: float,
    emitter_height_mm: float,
    half_power_half_angle_deg: float,
    wavelength_nm: float,
    *,
    polarized: bool,
):
    from ansys.speos.core.input_files.ray_file import Ray

    exponent = cosine_power_exponent(half_power_half_angle_deg)
    golden_ratio = (1.0 + math.sqrt(5.0)) / 2.0
    rays = []
    for index in range(ray_count):
        u = (index + 0.5) / ray_count
        v = ((index + 0.5) / golden_ratio) % 1.0
        cosine_theta = u ** (1.0 / (exponent + 1.0))
        sine_theta = math.sqrt(max(0.0, 1.0 - cosine_theta**2))
        phi = 2.0 * math.pi * v
        direction = (
            sine_theta * math.cos(phi),
            sine_theta * math.sin(phi),
            cosine_theta,
        )

        # A projected global X axis gives a valid linear-polarization major axis per ray.
        dot_x = direction[0]
        polarization_axis = [
            1.0 - dot_x * direction[0],
            -dot_x * direction[1],
            -dot_x * direction[2],
        ]
        axis_norm = math.hypot(*polarization_axis)
        polarization_axis = [value / axis_norm for value in polarization_axis]

        x_index = index % 64
        y_index = (index // 64) % 64
        x = ((x_index + 0.5) / 64.0 - 0.5) * emitter_width_mm
        y = ((y_index + 0.5) / 64.0 - 0.5) * emitter_height_mm
        polarization = (*polarization_axis, 0.0, 0.0) if polarized else None
        rays.append(
            Ray(
                position=(x, y, 0.0),
                direction=direction,
                wavelength=wavelength_nm,
                energy=1.0,
                polarization=polarization,
            )
        )
    return rays


def result_metadata(result: Any, artifact_dir: Path) -> dict[str, Any]:
    if result.HasField("path"):
        path = Path(result.path)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = artifact_dir / path.name
        shutil.copyfile(path, artifact_path)
        return {
            "transport": "local_path",
            "path": repository_relative(artifact_path, "result artifact"),
            "file_size": artifact_path.stat().st_size,
            "sha256": sha256(artifact_path),
        }
    if result.HasField("upload_response"):
        raise RuntimeError(
            "Speos returned an upload response; versioned smoke evidence requires local result paths"
        )
    raise RuntimeError("Speos returned an unsupported result transport")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--artifact-dir", type=Path, default=DEFAULT_ARTIFACT_DIR)
    parser.add_argument("--ray-count", type=int, default=4096)
    parser.add_argument("--solve-rays", type=int, default=20000)
    parser.add_argument("--threads", type=int, default=1)
    args = parser.parse_args()

    config_path = args.config.resolve()
    output_path = args.output.resolve()
    artifact_dir = args.artifact_dir.resolve()
    try:
        config_record = repository_relative(config_path, "config")
        repository_relative(output_path, "output")
        repository_relative(artifact_dir, "artifact directory")
    except ValueError as exc:
        parser.error(str(exc))

    config = load_json(config_path)
    source_model = config["source_model"]
    candidate_angle = min(source_model["beam_half_power_half_angles_deg"])
    reference_flux = 1.0
    report: dict[str, Any] = {
        "audit_id": "polycamera-pyspeos-tspot4-smoke-v1",
        "date": config["date"],
        "scope": "standalone binary ray-file source to planar irradiance sensor",
        "claim_boundary": (
            "This unit smoke test proves local PySpeos model construction, unpolarized binary "
            "ray-file ingestion, solver execution and result generation only. The separate "
            "polarized text-ray probe is an interface audit, not a successful polarized solve. "
            "Neither path contains PolyCamera CAD, targets, media or camera response and neither "
            "is an A/B sensitivity result."
        ),
        "config_path": config_record,
        "hash_convention": "SHA-256 over raw bytes except CRLF and CR are normalized to LF for declared text extensions",
        "input_sha256": {
            "config": sha256(config_path),
            "script": sha256(Path(__file__).resolve()),
        },
        "inputs": {
            "ray_count_in_file": args.ray_count,
            "simulation_stop_rays": args.solve_rays,
            "threads": args.threads,
            "emitting_face_mm": source_model["emitting_face_mm"],
            "beam_half_power_half_angle_deg": candidate_angle,
            "wavelength_nm": source_model["reference_wavelength_nm"],
            "luminous_flux_lm": reference_flux,
            "source_polarization": "unpolarized binary .ray for solver-path isolation",
            "source_format": "Speos binary .ray",
            "source_normalization": "1 lm unit source for solver-path isolation; not a TSPOT4 power claim",
            "sensor_plane_mm": [600.0, 600.0],
            "sensor_distance_mm": 1000.0,
            "sensor_samples": [64, 64],
            "sensor_type": "radiometric",
            "sensor_layer_type": "by_polarization",
        },
        "execution_status": "not_run",
        "results": [],
    }

    speos = None
    try:
        import ansys.speos.core as core
        from ansys.speos.core import Project, launcher
        from ansys.speos.core.input_files.ray_file import RayFile
        from ansys.speos.core.sensor import SensorIrradiance
        from ansys.speos.core.source import SourceRayFile

        report["software"] = {
            "ansys_speos_core_version": core.__version__,
            "ansys_release": "261",
            "python": platform.python_version(),
        }
        binary_rays = build_rays(
            args.ray_count,
            source_model["emitting_face_mm"][0],
            source_model["emitting_face_mm"][1],
            candidate_angle,
            source_model["reference_wavelength_nm"],
            polarized=False,
        )
        polarized_rays = build_rays(
            args.ray_count,
            source_model["emitting_face_mm"][0],
            source_model["emitting_face_mm"][1],
            candidate_angle,
            source_model["reference_wavelength_nm"],
            polarized=True,
        )
        with tempfile.TemporaryDirectory(prefix="polycamera_pyspeos_smoke_") as temp_name:
            temp_dir = Path(temp_name)
            polarized_path = RayFile(rays=polarized_rays).save_text(
                temp_dir / "tspot4_polarized_text.ray"
            )
            reloaded_polarized = RayFile.load_text(polarized_path)
            report["polarized_text_ray_probe"] = {
                "offline_round_trip": "passed",
                "ray_count": len(reloaded_polarized.rays),
                "sha256": sha256(polarized_path),
                "solver_ingestion_status": "not_run",
                "format_boundary": (
                    "PySpeos binary .ray does not carry polarization; the text flavor carries "
                    "polarization but may not be accepted directly by the Speos ray-file source."
                ),
            }
            speos = launcher.launch_local_speos_rpc_server(version="261")
            try:
                probe_project = Project(speos=speos)
                probe_source = probe_project.create_source(
                    name="TSPOT4.PolarizedTextRay.Probe", feature_type=SourceRayFile
                )
                probe_source.ray_file_uri = polarized_path
                probe_source.flux.set_luminous()
                probe_source.flux.value = reference_flux
                probe_source.commit()
                report["polarized_text_ray_probe"]["solver_ingestion_status"] = "accepted"
            except Exception as exc:
                failure = str(exc)
                report["polarized_text_ray_probe"][
                    "solver_ingestion_status"
                ] = "blocked"
                report["polarized_text_ray_probe"]["failure_type"] = type(exc).__name__
                if "OPTInvalidFileInput" in failure:
                    report["polarized_text_ray_probe"][
                        "error_name"
                    ] = "OPTInvalidFileInput"
                    report["polarized_text_ray_probe"]["failure"] = (
                        "Speos 2026 R1 SourceRayFile rejected the polarized text .ray during "
                        "source commit."
                    )
                else:
                    report["polarized_text_ray_probe"]["failure"] = failure
            finally:
                speos.close()
                speos = None

            ray_path = RayFile(
                rays=binary_rays,
                luminous_flux=reference_flux,
            ).save(temp_dir / "tspot4_unpolarized.ray")
            artifact_dir.mkdir(parents=True, exist_ok=True)
            ray_artifact = artifact_dir / ray_path.name
            shutil.copyfile(ray_path, ray_artifact)
            report["ray_file"] = {
                "path": repository_relative(ray_artifact, "ray artifact"),
                "file_size": ray_artifact.stat().st_size,
                "sha256": sha256(ray_artifact),
            }

            speos = launcher.launch_local_speos_rpc_server(version="261")
            project = Project(speos=speos)

            source = project.create_source(
                name="TSPOT4.BinaryRay.Smoke", feature_type=SourceRayFile
            )
            source.ray_file_uri = ray_path
            source.flux.set_luminous()
            source.flux.value = reference_flux
            source.commit()

            sensor = project.create_sensor(
                name="Irradiance.Polarization.Smoke", feature_type=SensorIrradiance
            )
            sensor.set_type_radiometric()
            sensor.set_illuminance_type_planar()
            sensor.axis_system = [
                0.0,
                0.0,
                1000.0,
                1.0,
                0.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                0.0,
                1.0,
            ]
            sensor.integration_direction = [0.0, 0.0, -1.0]
            sensor.dimensions.x_start = -300.0
            sensor.dimensions.x_end = 300.0
            sensor.dimensions.x_sampling = 64
            sensor.dimensions.y_start = -300.0
            sensor.dimensions.y_end = 300.0
            sensor.dimensions.y_sampling = 64
            sensor.set_layer_type_polarization()
            sensor.commit()

            simulation = project.create_simulation(name="Direct.TSPOT4.Ray.Smoke")
            simulation.source_paths = [source]
            simulation.sensor_paths = [sensor]
            simulation.stop_condition_rays_number = args.solve_rays
            simulation.max_impact = 10
            simulation.commit()
            results = simulation.compute_CPU(threads_number=args.threads)
            report["results"] = [
                result_metadata(result, artifact_dir) for result in results
            ]
            if not results:
                raise RuntimeError("Speos compute completed without a result artifact")
            report["execution_status"] = "passed"
            report["solver_license_checkout"] = "demonstrated_by_completed_cpu_compute"
    except Exception as exc:  # pragma: no cover - depends on licensed workstation
        report["execution_status"] = "failed"
        report["failure_type"] = type(exc).__name__
        report["failure"] = str(exc)
    finally:
        if speos is not None:
            speos.close()
        write_report(output_path, report)

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["execution_status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
