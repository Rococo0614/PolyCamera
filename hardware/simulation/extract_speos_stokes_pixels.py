#!/usr/bin/env python3
"""Extract per-pixel Stokes and ideal-analyzer data from Speos XMP files."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
from typing import Any


DEFAULT_VIEWER_DIRECTORY = Path(
    r"C:\Program Files\ANSYS Inc\v261\Optical Products\Viewers"
)
REQUIRED_LAYERS = ("S0", "S1", "S2", "S3")
IRRADIANCE_TOLERANCE_W_PER_M2 = 1e-12
PHYSICALITY_RELATIVE_TOLERANCE = 1e-6
ANALYZER_FORMULAS = {
    "I0": "(S0 + S1) / 2",
    "I45": "(S0 + S2) / 2",
    "I90": "(S0 - S1) / 2",
    "I135": "(S0 - S2) / 2",
}
RECEIVER_FRAME_POLARIZATION_TILE_DEG = [[90, 45], [135, 0]]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")


def write_gzip_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", newline="\n") as stream:
        json.dump(
            payload,
            stream,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
        stream.write("\n")


def integrate_irradiance(
    values: list[float], pixel_area_m2: float, label: str, xmp_path: Path
) -> float:
    try:
        integrated_flux_w = math.fsum(values) * pixel_area_m2
    except (OverflowError, ValueError) as exc:
        raise RuntimeError(f"{xmp_path}: could not integrate {label}: {exc}") from exc
    if not math.isfinite(integrated_flux_w):
        raise RuntimeError(f"{xmp_path}: integrated {label} is not finite")
    return integrated_flux_w


def normalized_value(
    numerator: float, denominator: float, label: str, xmp_path: Path
) -> float:
    value = numerator / denominator
    if not math.isfinite(value):
        raise RuntimeError(f"{xmp_path}: normalized {label} is not finite")
    return value


def as_rows(values: list[float], width: int) -> list[list[float]]:
    return [values[offset : offset + width] for offset in range(0, len(values), width)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xmp", type=Path, nargs="+", metavar="XMP")
    parser.add_argument("--summary-output", type=Path, required=True)
    parser.add_argument("--maps-output", type=Path, required=True)
    parser.add_argument("--viewer-directory", type=Path, default=DEFAULT_VIEWER_DIRECTORY)
    args = parser.parse_args()

    if (
        platform.python_implementation() != "CPython"
        or sys.version_info[:2] != (3, 10)
        or sys.maxsize <= 2**32
    ):
        parser.error("Speos Viewer wrappers require 64-bit CPython 3.10")

    viewer_directory = args.viewer_directory.resolve()
    if not viewer_directory.is_dir():
        parser.error(f"Speos Viewer directory does not exist: {viewer_directory}")

    xmp_paths = [path.resolve() for path in args.xmp]
    missing = [path for path in xmp_paths if not path.is_file()]
    if missing:
        parser.error("XMP file does not exist: " + ", ".join(str(path) for path in missing))

    summary_output = args.summary_output.resolve()
    maps_output = args.maps_output.resolve()
    if summary_output.suffix.lower() != ".json":
        parser.error("--summary-output must use the .json suffix")
    if not maps_output.name.lower().endswith(".json.gz"):
        parser.error("--maps-output must use the .json.gz suffix")

    summary: dict[str, Any] = {
        "schema_version": 1,
        "software": {
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "viewer_directory": str(viewer_directory),
        },
        "thresholds": {
            "irradiance_tolerance_w_per_m2": IRRADIANCE_TOLERANCE_W_PER_M2,
            "physicality_relative_tolerance": PHYSICALITY_RELATIVE_TOLERANCE,
        },
        "files": [],
    }
    maps: dict[str, Any] = {
        "schema_version": 1,
        "quantity": "ideal linear-analyzer irradiance",
        "units": "W/m^2",
        "array_layout": "row-major nested arrays indexed as [y][x]",
        "formulas": ANALYZER_FORMULAS,
        "receiver_frame_polarization_tile_deg": RECEIVER_FRAME_POLARIZATION_TILE_DEG,
        "mosaic_selection": (
            "receiver_frame_polarization_tile_deg[y % 2][x % 2] selects I<angle>"
        ),
        "files": [],
    }

    sys.dont_write_bytecode = True
    dll_directory = os.add_dll_directory(str(viewer_directory))
    try:
        sys.path.insert(0, str(viewer_directory))

        import IllumineCore_pywrap as illumine_core
        import IllumineSpeos_pywrap as illumine_speos

        def core_text(value: Any) -> str:
            return "".join(value.Get(index) for index in range(value.Size()))

        def copt_text(value: Any) -> str:
            return core_text(value.ToOptisString())

        def require_no_error(error: Any, action: str) -> None:
            if error.IsNull():
                return
            native = error.Ptr()
            message = illumine_speos.COptString()
            native.GetErrorMessage(message)
            raise RuntimeError(
                f"{action}: {copt_text(native.ErrorName())}: {copt_text(message)} "
                f"({copt_text(native.GetErrorFile())}:{native.GetErrorLine()})"
            )

        license_initialized = False
        try:
            license_error = illumine_speos.COPTLicenseManager.InitLicenseAndConfig(
                illumine_core.eANSYSProductSPEOS,
                illumine_core.eANSYSApplicationRPC,
            )
            require_no_error(license_error, "InitLicenseAndConfig")
            license_initialized = True

            for xmp_path in xmp_paths:
                native_path = illumine_speos.COptString(
                    illumine_core.String(str(xmp_path))
                )
                opened = illumine_speos.COPTKernelResult.CreateXMPFileInfo(
                    native_path, True
                )
                if not opened.HasValue():
                    holder = opened.Error()
                    native = holder.Ptr()
                    raise RuntimeError(
                        f"CreateXMPFileInfo({xmp_path}): {native.Group()}/{native.Name()}: "
                        f"{core_text(native.Message())} "
                        f"({native.Filename()}:{native.Line()})"
                    )

                xmp = opened.Value()
                value_pointer = None
                try:
                    pixel_count_x = xmp.GetBitmapSizeX()
                    pixel_count_y = xmp.GetBitmapSizeY()
                    if pixel_count_x <= 0 or pixel_count_y <= 0:
                        raise RuntimeError(f"XMP has invalid pixel dimensions: {xmp_path}")

                    x_min_mm = float(xmp.GetXMin())
                    x_max_mm = float(xmp.GetXMax())
                    y_min_mm = float(xmp.GetYMin())
                    y_max_mm = float(xmp.GetYMax())
                    bounds_mm = [x_min_mm, x_max_mm, y_min_mm, y_max_mm]
                    if not all(math.isfinite(value) for value in bounds_mm):
                        raise RuntimeError(f"XMP has non-finite bounds: {xmp_path}")
                    if x_max_mm <= x_min_mm or y_max_mm <= y_min_mm:
                        raise RuntimeError(f"XMP has invalid bounds: {xmp_path}")

                    pixel_size_x_mm = (x_max_mm - x_min_mm) / pixel_count_x
                    pixel_size_y_mm = (y_max_mm - y_min_mm) / pixel_count_y
                    pixel_area_m2 = pixel_size_x_mm * pixel_size_y_mm * 1e-6
                    if not math.isfinite(pixel_area_m2) or pixel_area_m2 <= 0.0:
                        raise RuntimeError(f"XMP has invalid pixel area: {xmp_path}")

                    layer_separation = xmp.GetDataSeparatedByLayer()
                    if (
                        layer_separation
                        != illumine_speos.COptXMPFileInfoItf.Polarization
                    ):
                        raise RuntimeError(
                            f"XMP is not polarization-separated: {xmp_path}"
                        )

                    layer_names = []
                    for layer_index in range(xmp.GetLayerNumber()):
                        require_no_error(
                            xmp.SetSelectedLayer(layer_index),
                            f"SetSelectedLayer({layer_index})",
                        )
                        layer_name_output = illumine_speos.COptString()
                        require_no_error(
                            xmp.GetLayerName(layer_index, layer_name_output),
                            f"GetLayerName({layer_index})",
                        )
                        layer_names.append(copt_text(layer_name_output))
                    if layer_names != list(REQUIRED_LAYERS):
                        raise RuntimeError(
                            f"{xmp_path}: expected exact layers "
                            f"{list(REQUIRED_LAYERS)}, got {layer_names}"
                        )

                    value_pointer = illumine_core.new_floatp()
                    stokes_values: dict[str, list[float]] = {}
                    for layer_index, layer_name in enumerate(REQUIRED_LAYERS):
                        require_no_error(
                            xmp.SetSelectedLayer(layer_index),
                            f"SetSelectedLayer({layer_index})",
                        )
                        values = []
                        for pixel_y in range(pixel_count_y):
                            for pixel_x in range(pixel_count_x):
                                require_no_error(
                                    xmp.GetValue(value_pointer, pixel_x, pixel_y),
                                    f"GetValue({pixel_x}, {pixel_y})",
                                )
                                value = float(
                                    illumine_core.floatp_value(value_pointer)
                                )
                                if not math.isfinite(value):
                                    raise RuntimeError(
                                        f"{xmp_path}: {layer_name} has a non-finite "
                                        f"sample at ({pixel_x}, {pixel_y})"
                                    )
                                values.append(value)
                        stokes_values[layer_name] = values

                    analyzer_values = {
                        "I0": [],
                        "I45": [],
                        "I90": [],
                        "I135": [],
                    }
                    positive_s0_sample_count = 0
                    negative_s0_sample_count = 0
                    physicality_violation_sample_count = 0
                    sample_count = pixel_count_x * pixel_count_y
                    for sample_index in range(sample_count):
                        s0 = stokes_values["S0"][sample_index]
                        s1 = stokes_values["S1"][sample_index]
                        s2 = stokes_values["S2"][sample_index]
                        s3 = stokes_values["S3"][sample_index]

                        if s0 > IRRADIANCE_TOLERANCE_W_PER_M2:
                            positive_s0_sample_count += 1
                        elif s0 < -IRRADIANCE_TOLERANCE_W_PER_M2:
                            negative_s0_sample_count += 1

                        polarization_magnitude = math.hypot(s1, s2, s3)
                        physicality_tolerance = max(
                            IRRADIANCE_TOLERANCE_W_PER_M2,
                            PHYSICALITY_RELATIVE_TOLERANCE * abs(s0),
                        )
                        if polarization_magnitude > s0 + physicality_tolerance:
                            physicality_violation_sample_count += 1

                        analyzer_samples = {
                            "I0": (s0 + s1) / 2.0,
                            "I45": (s0 + s2) / 2.0,
                            "I90": (s0 - s1) / 2.0,
                            "I135": (s0 - s2) / 2.0,
                        }
                        for analyzer_name, analyzer_sample in analyzer_samples.items():
                            if not math.isfinite(analyzer_sample):
                                pixel_y, pixel_x = divmod(sample_index, pixel_count_x)
                                raise RuntimeError(
                                    f"{xmp_path}: {analyzer_name} is not finite at "
                                    f"({pixel_x}, {pixel_y})"
                                )
                            analyzer_values[analyzer_name].append(analyzer_sample)

                    integrated_stokes_w = {
                        layer_name: integrate_irradiance(
                            stokes_values[layer_name],
                            pixel_area_m2,
                            layer_name,
                            xmp_path,
                        )
                        for layer_name in REQUIRED_LAYERS
                    }
                    ideal_analyzer_integrated_flux_w = {
                        analyzer_name: integrate_irradiance(
                            values,
                            pixel_area_m2,
                            analyzer_name,
                            xmp_path,
                        )
                        for analyzer_name, values in analyzer_values.items()
                    }
                    negative_analyzer_sample_counts = {
                        analyzer_name: sum(
                            value < -IRRADIANCE_TOLERANCE_W_PER_M2
                            for value in values
                        )
                        for analyzer_name, values in analyzer_values.items()
                    }

                    s0_flux_w = integrated_stokes_w["S0"]
                    if s0_flux_w == 0.0:
                        q = None
                        u = None
                        v = None
                        degree_of_linear_polarization = None
                        degree_of_polarization = None
                    else:
                        q = normalized_value(
                            integrated_stokes_w["S1"], s0_flux_w, "q", xmp_path
                        )
                        u = normalized_value(
                            integrated_stokes_w["S2"], s0_flux_w, "u", xmp_path
                        )
                        v = normalized_value(
                            integrated_stokes_w["S3"], s0_flux_w, "v", xmp_path
                        )
                        degree_of_linear_polarization = normalized_value(
                            math.hypot(
                                integrated_stokes_w["S1"],
                                integrated_stokes_w["S2"],
                            ),
                            s0_flux_w,
                            "degree of linear polarization",
                            xmp_path,
                        )
                        degree_of_polarization = normalized_value(
                            math.hypot(
                                integrated_stokes_w["S1"],
                                integrated_stokes_w["S2"],
                                integrated_stokes_w["S3"],
                            ),
                            s0_flux_w,
                            "degree of polarization",
                            xmp_path,
                        )

                    xmp_sha256 = sha256(xmp_path)
                    summary["files"].append(
                        {
                            "path": str(xmp_path),
                            "file_size": xmp_path.stat().st_size,
                            "sha256": xmp_sha256,
                            "layer_names": layer_names,
                            "pixel_dimensions": [pixel_count_x, pixel_count_y],
                            "bounds_mm": bounds_mm,
                            "pixel_size_mm": [pixel_size_x_mm, pixel_size_y_mm],
                            "pixel_area_m2": pixel_area_m2,
                            "integrated_stokes_w": integrated_stokes_w,
                            "q": q,
                            "u": u,
                            "v": v,
                            "degree_of_linear_polarization": (
                                degree_of_linear_polarization
                            ),
                            "degree_of_polarization": degree_of_polarization,
                            "positive_s0_sample_count": positive_s0_sample_count,
                            "negative_s0_sample_count": negative_s0_sample_count,
                            "near_zero_s0_sample_count": (
                                sample_count
                                - positive_s0_sample_count
                                - negative_s0_sample_count
                            ),
                            "physicality_violation_sample_count": (
                                physicality_violation_sample_count
                            ),
                            "ideal_analyzer_integrated_flux_w": (
                                ideal_analyzer_integrated_flux_w
                            ),
                            "negative_analyzer_sample_counts": (
                                negative_analyzer_sample_counts
                            ),
                        }
                    )

                    mosaiced_values = []
                    for pixel_y in range(pixel_count_y):
                        for pixel_x in range(pixel_count_x):
                            analyzer_angle = RECEIVER_FRAME_POLARIZATION_TILE_DEG[
                                pixel_y % 2
                            ][pixel_x % 2]
                            analyzer_name = f"I{analyzer_angle}"
                            sample_index = pixel_y * pixel_count_x + pixel_x
                            mosaiced_values.append(
                                analyzer_values[analyzer_name][sample_index]
                            )

                    maps["files"].append(
                        {
                            "path": str(xmp_path),
                            "sha256": xmp_sha256,
                            "pixel_dimensions": [pixel_count_x, pixel_count_y],
                            "ideal_analyzer_irradiance_w_per_m2": {
                                analyzer_name: as_rows(values, pixel_count_x)
                                for analyzer_name, values in analyzer_values.items()
                            },
                            "mosaiced_irradiance_w_per_m2": as_rows(
                                mosaiced_values, pixel_count_x
                            ),
                        }
                    )
                finally:
                    extraction_failed = sys.exc_info()[0] is not None
                    cleanup_error = None
                    if value_pointer is not None:
                        try:
                            illumine_core.delete_floatp(value_pointer)
                        except Exception as exc:  # pragma: no cover - native cleanup
                            cleanup_error = exc
                    try:
                        xmp.Delete()
                    except Exception as exc:  # pragma: no cover - native cleanup
                        if cleanup_error is None:
                            cleanup_error = exc
                    if cleanup_error is not None and not extraction_failed:
                        raise cleanup_error
        finally:
            extraction_failed = sys.exc_info()[0] is not None
            if license_initialized:
                try:
                    release_error = illumine_speos.COPTLicenseManager.ReleaseLicense()
                    if not extraction_failed:
                        require_no_error(release_error, "ReleaseLicense")
                except Exception:
                    if not extraction_failed:
                        raise
    finally:
        extraction_failed = sys.exc_info()[0] is not None
        try:
            dll_directory.close()
        except Exception:
            if not extraction_failed:
                raise

    write_gzip_json(maps_output, maps)
    write_json(summary_output, summary)
    print(
        f"Extracted {len(xmp_paths)} polarization XMP file(s); "
        f"wrote {summary_output} and {maps_output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
