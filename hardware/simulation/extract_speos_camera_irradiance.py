#!/usr/bin/env python3
"""Extract full-resolution camera irradiance maps from Speos XMP files."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
from typing import Any

import numpy as np


DEFAULT_VIEWER_DIRECTORY = Path(
    r"C:\Program Files\ANSYS Inc\v261\Optical Products\Viewers"
)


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xmp", type=Path, nargs="+", metavar="XMP")
    parser.add_argument("--npz-output", type=Path, required=True)
    parser.add_argument("--summary-output", type=Path, required=True)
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
    npz_output = args.npz_output.resolve()
    summary_output = args.summary_output.resolve()
    if npz_output.suffix.lower() != ".npz":
        parser.error("--npz-output must use the .npz suffix")
    if summary_output.suffix.lower() != ".json":
        parser.error("--summary-output must use the .json suffix")

    sys.dont_write_bytecode = True
    dll_directory = os.add_dll_directory(str(viewer_directory))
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

    summary: dict[str, Any] = {
        "schema_version": 1,
        "quantity": "camera sensor-plane irradiance",
        "units": "W/m^2",
        "array_layout": "maps[case_index, pixel_y, pixel_x]",
        "software": {
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "viewer_directory": str(viewer_directory),
        },
        "files": [],
    }
    maps: list[np.ndarray] = []
    bounds: list[list[float]] = []
    pixel_sizes: list[list[float]] = []
    integrated_fluxes: list[float] = []
    native_fluxes: list[float] = []
    layer_names: list[str] = []
    license_initialized = False
    try:
        license_error = illumine_speos.COPTLicenseManager.InitLicenseAndConfig(
            illumine_core.eANSYSProductSPEOS,
            illumine_core.eANSYSApplicationRPC,
        )
        require_no_error(license_error, "InitLicenseAndConfig")
        license_initialized = True

        expected_dimensions: tuple[int, int] | None = None
        for xmp_path in xmp_paths:
            native_path = illumine_speos.COptString(illumine_core.String(str(xmp_path)))
            opened = illumine_speos.COPTKernelResult.CreateXMPFileInfo(native_path, True)
            if not opened.HasValue():
                holder = opened.Error()
                native = holder.Ptr()
                raise RuntimeError(
                    f"CreateXMPFileInfo({xmp_path}): {native.Group()}/{native.Name()}: "
                    f"{core_text(native.Message())} ({native.Filename()}:{native.Line()})"
                )
            xmp = opened.Value()
            value_pointer = None
            try:
                width = int(xmp.GetBitmapSizeX())
                height = int(xmp.GetBitmapSizeY())
                if width <= 0 or height <= 0:
                    raise RuntimeError(f"XMP has invalid dimensions: {xmp_path}")
                if expected_dimensions is None:
                    expected_dimensions = (width, height)
                elif expected_dimensions != (width, height):
                    raise RuntimeError(
                        f"XMP dimensions differ: {(width, height)} != {expected_dimensions}"
                    )
                if xmp.GetLayerNumber() != 1:
                    raise RuntimeError(f"camera irradiance XMP must contain exactly one layer: {xmp_path}")
                require_no_error(xmp.SetSelectedLayer(0), "SetSelectedLayer(0)")
                layer_name_output = illumine_speos.COptString()
                require_no_error(
                    xmp.GetLayerName(0, layer_name_output),
                    "GetLayerName(0)",
                )
                layer_name = copt_text(layer_name_output)
                if layer_name != "All Sources":
                    raise RuntimeError(f"unexpected camera irradiance layer {layer_name!r}: {xmp_path}")

                x_min_mm = float(xmp.GetXMin())
                x_max_mm = float(xmp.GetXMax())
                y_min_mm = float(xmp.GetYMin())
                y_max_mm = float(xmp.GetYMax())
                pixel_size_x_mm = (x_max_mm - x_min_mm) / width
                pixel_size_y_mm = (y_max_mm - y_min_mm) / height
                pixel_area_m2 = pixel_size_x_mm * pixel_size_y_mm * 1e-6
                values = np.empty((height, width), dtype=np.float32)
                value_pointer = illumine_core.new_floatp()
                for pixel_y in range(height):
                    for pixel_x in range(width):
                        require_no_error(
                            xmp.GetValue(value_pointer, pixel_x, pixel_y),
                            f"GetValue({pixel_x}, {pixel_y})",
                        )
                        values[pixel_y, pixel_x] = illumine_core.floatp_value(value_pointer)
                if not np.all(np.isfinite(values)):
                    raise RuntimeError(f"camera irradiance XMP contains non-finite values: {xmp_path}")
                if float(values.min()) < 0.0:
                    raise RuntimeError(f"camera irradiance XMP contains negative values: {xmp_path}")
                # Speos XMP pixel X runs opposite to the camera PNG/HDR raster.
                values = values[:, ::-1].copy()
                integrated_flux_w = float(values.sum(dtype=np.float64) * pixel_area_m2)
                native_flux_w = float(xmp.GetRadiometricFlux())
                if not math.isclose(integrated_flux_w, native_flux_w, rel_tol=1e-6, abs_tol=1e-15):
                    raise RuntimeError(
                        f"camera irradiance integration differs from native flux: {xmp_path}"
                    )
                maps.append(values)
                bounds.append([x_min_mm, x_max_mm, y_min_mm, y_max_mm])
                pixel_sizes.append([pixel_size_x_mm, pixel_size_y_mm])
                integrated_fluxes.append(integrated_flux_w)
                native_fluxes.append(native_flux_w)
                layer_names.append(layer_name)
                summary["files"].append(
                    {
                        "path": str(xmp_path),
                        "file_size": xmp_path.stat().st_size,
                        "sha256": sha256(xmp_path),
                        "pixel_dimensions_x_y": [width, height],
                        "bounds_mm": bounds[-1],
                        "pixel_size_mm": pixel_sizes[-1],
                        "pixel_area_m2": pixel_area_m2,
                        "layer_name": layer_name,
                        "minimum_w_m2": float(values.min()),
                        "maximum_w_m2": float(values.max()),
                        "nonzero_pixel_count": int(np.count_nonzero(values > 0.0)),
                        "integrated_flux_w": integrated_flux_w,
                        "native_radiometric_flux_w": native_flux_w,
                        "integration_native_difference_w": integrated_flux_w - native_flux_w,
                    }
                )
            finally:
                if value_pointer is not None:
                    illumine_core.delete_floatp(value_pointer)
                xmp.Delete()
    finally:
        if license_initialized:
            release_error = illumine_speos.COPTLicenseManager.ReleaseLicense()
            if sys.exc_info()[0] is None:
                require_no_error(release_error, "ReleaseLicense")
        dll_directory.close()

    stack = np.stack(maps).astype(np.float32, copy=False)
    npz_output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        npz_output,
        maps=stack,
        source_paths=np.asarray([str(path) for path in xmp_paths]),
        layer_names=np.asarray(layer_names),
        bounds_mm=np.asarray(bounds, dtype=np.float64),
        pixel_size_mm=np.asarray(pixel_sizes, dtype=np.float64),
        integrated_flux_w=np.asarray(integrated_fluxes, dtype=np.float64),
        native_radiometric_flux_w=np.asarray(native_fluxes, dtype=np.float64),
    )
    summary["npz"] = {
        "path": str(npz_output),
        "sha256": sha256(npz_output),
        "maps_shape_case_y_x": list(stack.shape),
        "maps_dtype": str(stack.dtype),
        "native_xmp_to_camera_raster_transform": "horizontal_flip",
    }
    write_json(summary_output, summary)
    print(
        json.dumps(
            {
                "status": "passed",
                "case_count": len(xmp_paths),
                "shape": list(stack.shape),
                "npz": str(npz_output),
                "summary": str(summary_output),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
