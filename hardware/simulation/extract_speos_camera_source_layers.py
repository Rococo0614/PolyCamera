#!/usr/bin/env python3
"""Extract and contract-check aggregate and per-source SensorCamera layers."""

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
EXPECTED_SOURCES = ("SOURCE_SPOT_0", "SOURCE_SPOT_90")
EXPECTED_DIMENSIONS = (612, 512)
INTEGRATION_RELATIVE_TOLERANCE = 1e-6
INTEGRATION_ABSOLUTE_TOLERANCE_W = 1e-15


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all-sources-xmp", type=Path, required=True)
    parser.add_argument("--by-source-xmp", type=Path, required=True)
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
    inputs = [
        ("ALL_SOURCES", args.all_sources_xmp.resolve()),
        ("BY_SOURCE", args.by_source_xmp.resolve()),
    ]
    missing = [str(path) for _, path in inputs if not path.is_file()]
    if missing:
        parser.error("XMP file does not exist: " + ", ".join(missing))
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

    separation_names = {
        int(illumine_speos.COptXMPFileInfoItf._None): "_None",
        int(illumine_speos.COptXMPFileInfoItf.Source): "Source",
        int(illumine_speos.COptXMPFileInfoItf.Face): "Face",
        int(illumine_speos.COptXMPFileInfoItf.Sequence): "Sequence",
        int(illumine_speos.COptXMPFileInfoItf.Polarization): "Polarization",
        int(illumine_speos.COptXMPFileInfoItf.IncidenceAngle): "IncidenceAngle",
    }
    summary: dict[str, Any] = {
        "schema_version": 1,
        "status": "not_evaluated",
        "contract_errors": [],
        "quantity": "camera sensor-plane irradiance",
        "units": "W/m^2",
        "array_layout": "maps_w_m2[layer_record, pixel_y, pixel_x]",
        "native_xmp_to_camera_raster_transform": "horizontal_flip",
        "expected_source_names_canonical_order": list(EXPECTED_SOURCES),
        "software": {
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "python_implementation": platform.python_implementation(),
            "architecture_bits": 64 if sys.maxsize > 2**32 else 32,
            "viewer_directory": str(viewer_directory),
        },
        "files": [],
    }
    records: list[dict[str, Any]] = []
    maps: list[np.ndarray] = []
    license_initialized = False
    try:
        license_error = illumine_speos.COPTLicenseManager.InitLicenseAndConfig(
            illumine_core.eANSYSProductSPEOS,
            illumine_core.eANSYSApplicationRPC,
        )
        require_no_error(license_error, "InitLicenseAndConfig")
        license_initialized = True

        expected_geometry: tuple[int, int, tuple[float, ...]] | None = None
        for file_index, (mode_id, xmp_path) in enumerate(inputs):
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
                bounds = (
                    float(xmp.GetXMin()),
                    float(xmp.GetXMax()),
                    float(xmp.GetYMin()),
                    float(xmp.GetYMax()),
                )
                if (width, height) != EXPECTED_DIMENSIONS:
                    summary["contract_errors"].append(
                        f"{mode_id} dimensions {(width, height)} differ from {EXPECTED_DIMENSIONS}"
                    )
                if not all(math.isfinite(value) for value in bounds):
                    raise RuntimeError(f"{mode_id} XMP has non-finite bounds")
                if bounds[1] <= bounds[0] or bounds[3] <= bounds[2]:
                    raise RuntimeError(f"{mode_id} XMP has invalid bounds: {bounds}")
                geometry = (width, height, bounds)
                if expected_geometry is None:
                    expected_geometry = geometry
                elif geometry != expected_geometry:
                    summary["contract_errors"].append(
                        f"{mode_id} raster geometry differs from ALL_SOURCES"
                    )
                pixel_size = (
                    (bounds[1] - bounds[0]) / width,
                    (bounds[3] - bounds[2]) / height,
                )
                pixel_area_m2 = pixel_size[0] * pixel_size[1] * 1e-6
                separation_code = int(xmp.GetDataSeparatedByLayer())
                separation_mode = separation_names.get(
                    separation_code, f"UNKNOWN_{separation_code}"
                )
                expected_mode = "_None" if mode_id == "ALL_SOURCES" else "Source"
                if separation_mode != expected_mode:
                    summary["contract_errors"].append(
                        f"{mode_id} separation mode {separation_mode!r} differs from {expected_mode!r}"
                    )
                if not bool(xmp.IsIrradiance()):
                    summary["contract_errors"].append(f"{mode_id} XMP is not irradiance")

                layer_names: list[str] = []
                for layer_index in range(int(xmp.GetLayerNumber())):
                    layer_name_output = illumine_speos.COptString()
                    require_no_error(
                        xmp.GetLayerName(layer_index, layer_name_output),
                        f"GetLayerName({layer_index})",
                    )
                    layer_names.append(copt_text(layer_name_output))

                if mode_id == "ALL_SOURCES" and layer_names != ["All Sources"]:
                    summary["contract_errors"].append(
                        f"ALL_SOURCES native layer order is {layer_names!r}, expected ['All Sources']"
                    )
                if mode_id == "BY_SOURCE" and (
                    len(layer_names) != 2
                    or len(set(layer_names)) != 2
                    or set(layer_names) != set(EXPECTED_SOURCES)
                ):
                    summary["contract_errors"].append(
                        "BY_SOURCE native layer set is "
                        f"{layer_names!r}, expected exactly {list(EXPECTED_SOURCES)!r}"
                    )

                file_record: dict[str, Any] = {
                    "file_index": file_index,
                    "mode_id": mode_id,
                    "path": str(xmp_path),
                    "file_size": xmp_path.stat().st_size,
                    "sha256": sha256(xmp_path),
                    "pixel_dimensions_x_y": [width, height],
                    "bounds_mm": list(bounds),
                    "pixel_size_mm": list(pixel_size),
                    "pixel_area_m2": pixel_area_m2,
                    "measure_type": int(xmp.GetMeasureType()),
                    "sensor_type": int(xmp.GetSensorType()),
                    "is_radiometric": bool(xmp.IsRadiometric()),
                    "is_irradiance": bool(xmp.IsIrradiance()),
                    "native_flux_accessor": "GetRadiometricFlux",
                    "separation_mode_code": separation_code,
                    "separation_mode": separation_mode,
                    "layer_count": len(layer_names),
                    "observed_layer_names_in_native_order": layer_names,
                    "layers": [],
                }
                value_pointer = illumine_core.new_floatp()
                for layer_index, layer_name in enumerate(layer_names):
                    require_no_error(
                        xmp.SetSelectedLayer(layer_index),
                        f"SetSelectedLayer({layer_index})",
                    )
                    values = np.empty((height, width), dtype=np.float32)
                    for pixel_y in range(height):
                        for pixel_x in range(width):
                            require_no_error(
                                xmp.GetValue(value_pointer, pixel_x, pixel_y),
                                f"GetValue({pixel_x}, {pixel_y})",
                            )
                            values[pixel_y, pixel_x] = illumine_core.floatp_value(
                                value_pointer
                            )
                    if not np.all(np.isfinite(values)):
                        raise RuntimeError(
                            f"{mode_id}/{layer_name} contains non-finite irradiance"
                        )
                    if float(values.min()) < 0.0:
                        raise RuntimeError(
                            f"{mode_id}/{layer_name} contains negative irradiance"
                        )
                    # Native X increases opposite to the established camera raster X direction.
                    values = values[:, ::-1].copy()
                    integrated_flux_w = float(
                        values.sum(dtype=np.float64) * pixel_area_m2
                    )
                    native_flux_w = float(xmp.GetRadiometricFlux())
                    if integrated_flux_w <= 0.0 or native_flux_w <= 0.0:
                        summary["contract_errors"].append(
                            f"{mode_id}/{layer_name} does not contain positive signal"
                        )
                    if not math.isclose(
                        integrated_flux_w,
                        native_flux_w,
                        rel_tol=INTEGRATION_RELATIVE_TOLERANCE,
                        abs_tol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
                    ):
                        summary["contract_errors"].append(
                            f"{mode_id}/{layer_name} map/native integration differs: "
                            f"{integrated_flux_w} vs {native_flux_w}"
                        )
                    layer_record = {
                        "file_index": file_index,
                        "layer_index": layer_index,
                        "name": layer_name,
                        "minimum_w_m2": float(values.min()),
                        "maximum_w_m2": float(values.max()),
                        "nonzero_pixel_count": int(np.count_nonzero(values > 0.0)),
                        "integrated_flux_w": integrated_flux_w,
                        "native_radiometric_flux_w": native_flux_w,
                        "integration_native_difference_w": integrated_flux_w
                        - native_flux_w,
                    }
                    file_record["layers"].append(layer_record)
                    records.append(
                        {
                            **layer_record,
                            "mode_id": mode_id,
                            "source_path": str(xmp_path),
                            "raw_layer_name": layer_name,
                            "separation_mode_code": separation_code,
                            "separation_mode": separation_mode,
                            "bounds_mm": bounds,
                            "pixel_size_mm": pixel_size,
                        }
                    )
                    maps.append(values)
                summary["files"].append(file_record)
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

    if len(records) != 3 or len(maps) != 3:
        summary["contract_errors"].append(
            f"flat layer record count is {len(records)}, expected 3"
        )
    if not maps:
        raise RuntimeError("no native layer maps were extracted")
    map_stack = np.stack(maps).astype(np.float32, copy=False)
    npz_output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        npz_output,
        file_indices=np.asarray([record["file_index"] for record in records], dtype=np.int32),
        layer_indices=np.asarray([record["layer_index"] for record in records], dtype=np.int32),
        file_mode_ids=np.asarray([record["mode_id"] for record in records]),
        source_paths=np.asarray([record["source_path"] for record in records]),
        raw_layer_names=np.asarray([record["raw_layer_name"] for record in records]),
        separation_mode_codes=np.asarray(
            [record["separation_mode_code"] for record in records], dtype=np.int32
        ),
        separation_modes=np.asarray([record["separation_mode"] for record in records]),
        maps_w_m2=map_stack,
        bounds_mm=np.asarray([record["bounds_mm"] for record in records], dtype=np.float64),
        pixel_size_mm=np.asarray(
            [record["pixel_size_mm"] for record in records], dtype=np.float64
        ),
        integrated_flux_w=np.asarray(
            [record["integrated_flux_w"] for record in records], dtype=np.float64
        ),
        native_radiometric_flux_w=np.asarray(
            [record["native_radiometric_flux_w"] for record in records],
            dtype=np.float64,
        ),
    )
    summary["npz"] = {
        "path": str(npz_output),
        "sha256": sha256(npz_output),
        "field_names": [
            "file_indices",
            "layer_indices",
            "file_mode_ids",
            "source_paths",
            "raw_layer_names",
            "separation_mode_codes",
            "separation_modes",
            "maps_w_m2",
            "bounds_mm",
            "pixel_size_mm",
            "integrated_flux_w",
            "native_radiometric_flux_w"
        ],
        "layer_record_count": len(records),
        "maps_shape_layer_y_x": list(map_stack.shape),
        "maps_dtype": str(map_stack.dtype),
    }
    summary["status"] = "passed" if not summary["contract_errors"] else "failed"
    write_json(summary_output, summary)
    print(
        json.dumps(
            {
                "status": summary["status"],
                "observed_layer_orders": {
                    record["mode_id"]: record["observed_layer_names_in_native_order"]
                    for record in summary["files"]
                },
                "npz": str(npz_output),
                "summary": str(summary_output),
            },
            sort_keys=True,
        )
    )
    return 0 if summary["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
