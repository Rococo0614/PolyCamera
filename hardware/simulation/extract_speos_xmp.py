#!/usr/bin/env python3
"""Extract layer values and integrated flux from Speos XMP files."""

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


DEFAULT_VIEWER_DIRECTORY = Path(
    r"C:\Program Files\ANSYS Inc\v261\Optical Products\Viewers"
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xmp", type=Path, nargs="+")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--viewer-directory", type=Path, default=DEFAULT_VIEWER_DIRECTORY)
    args = parser.parse_args()

    if sys.version_info[:2] != (3, 10) or sys.maxsize <= 2**32:
        parser.error("Speos Viewer wrappers require 64-bit CPython 3.10")

    viewer_directory = args.viewer_directory.resolve()
    if not viewer_directory.is_dir():
        parser.error(f"Speos Viewer directory does not exist: {viewer_directory}")

    xmp_paths = [path.resolve() for path in args.xmp]
    missing = [path for path in xmp_paths if not path.is_file()]
    if missing:
        parser.error("XMP file does not exist: " + ", ".join(str(path) for path in missing))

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

    report: dict[str, Any] = {
        "schema_version": 1,
        "software": {
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "viewer_directory": str(viewer_directory),
        },
        "files": [],
    }
    license_initialized = False
    try:
        license_error = illumine_speos.COPTLicenseManager.InitLicenseAndConfig(
            illumine_core.eANSYSProductSPEOS,
            illumine_core.eANSYSApplicationRPC,
        )
        require_no_error(license_error, "InitLicenseAndConfig")
        license_initialized = True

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
                pixel_count_x = xmp.GetBitmapSizeX()
                pixel_count_y = xmp.GetBitmapSizeY()
                x_min_mm = xmp.GetXMin()
                x_max_mm = xmp.GetXMax()
                y_min_mm = xmp.GetYMin()
                y_max_mm = xmp.GetYMax()
                if pixel_count_x <= 0 or pixel_count_y <= 0:
                    raise RuntimeError(f"XMP has invalid pixel dimensions: {xmp_path}")

                pixel_size_x_mm = (x_max_mm - x_min_mm) / pixel_count_x
                pixel_size_y_mm = (y_max_mm - y_min_mm) / pixel_count_y
                pixel_area_m2 = pixel_size_x_mm * pixel_size_y_mm * 1e-6
                value_pointer = illumine_core.new_floatp()
                layers = []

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
                    layer_name = copt_text(layer_name_output)

                    values = []
                    for pixel_y in range(pixel_count_y):
                        for pixel_x in range(pixel_count_x):
                            require_no_error(
                                xmp.GetValue(value_pointer, pixel_x, pixel_y),
                                f"GetValue({pixel_x}, {pixel_y})",
                            )
                            values.append(illumine_core.floatp_value(value_pointer))

                    sample_sum = math.fsum(values)
                    integrated_flux_w = sample_sum * pixel_area_m2
                    native_flux_w = xmp.GetRadiometricFlux()
                    layers.append(
                        {
                            "index": layer_index,
                            "name": layer_name,
                            "sample_sum": sample_sum,
                            "minimum": min(values),
                            "maximum": max(values),
                            "integrated_flux_w": integrated_flux_w,
                            "native_radiometric_flux_w": native_flux_w,
                            "integration_native_difference_w": integrated_flux_w
                            - native_flux_w,
                        }
                    )

                report["files"].append(
                    {
                        "path": str(xmp_path),
                        "file_size": xmp_path.stat().st_size,
                        "sha256": sha256(xmp_path),
                        "measure_type": xmp.GetMeasureType(),
                        "sensor_type": xmp.GetSensorType(),
                        "is_radiometric": bool(xmp.IsRadiometric()),
                        "is_spectral": bool(xmp.IsSpectral()),
                        "layer_separation": xmp.GetDataSeparatedByLayer(),
                        "is_polarization_separated": (
                            xmp.GetDataSeparatedByLayer()
                            == illumine_speos.COptXMPFileInfoItf.Polarization
                        ),
                        "pixel_dimensions": [pixel_count_x, pixel_count_y],
                        "bounds_mm": [x_min_mm, x_max_mm, y_min_mm, y_max_mm],
                        "pixel_size_mm": [pixel_size_x_mm, pixel_size_y_mm],
                        "pixel_area_m2": pixel_area_m2,
                        "layers": layers,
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

    if args.output:
        write_json(args.output.resolve(), report)
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
