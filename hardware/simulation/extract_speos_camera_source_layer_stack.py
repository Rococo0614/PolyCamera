#!/usr/bin/env python3
"""Extract a canonical two-source stack from five SensorCamera XMP files."""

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
DETECTOR_STATE_IDS = ("NONE", "DA000", "DA045", "DA090", "DA135")
SOURCE_FEATURE_NAMES = (
    "SOURCE_SPOT_0_POLARIZED",
    "SOURCE_SPOT_90_POLARIZED",
)
EXPECTED_NATIVE_LAYER_NAMES = SOURCE_FEATURE_NAMES
EXPECTED_DIMENSIONS = (612, 512)
EXPECTED_MEASURE_TYPE = 0
EXPECTED_SENSOR_TYPE = 3
EXPECTED_IS_RADIOMETRIC = False
INTEGRATION_RELATIVE_TOLERANCE = 1e-6
INTEGRATION_ABSOLUTE_TOLERANCE_W = 1e-15
TEXT_HASH_SUFFIXES = {".csv", ".html", ".json", ".md", ".ps1", ".py", ".svg", ".txt"}
NPZ_FIELD_NAMES = (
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
)


def sha256(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
    temporary.replace(path)


def fixed_unicode_array(values: Any) -> np.ndarray:
    array = np.asarray(values, dtype=np.str_)
    if array.dtype.kind != "U" or array.dtype.hasobject:
        raise RuntimeError("string metadata could not be represented as fixed-width Unicode")
    return array


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "xmp",
        type=Path,
        nargs=5,
        metavar="XMP",
        help="source-separated XMPs ordered NONE DA000 DA045 DA090 DA135",
    )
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
    missing = [str(path) for path in xmp_paths if not path.is_file()]
    if missing:
        parser.error("XMP file does not exist: " + ", ".join(missing))
    npz_output = args.npz_output.resolve()
    summary_output = args.summary_output.resolve()
    if npz_output.suffix.lower() != ".npz":
        parser.error("--npz-output must use the .npz suffix")
    if summary_output.suffix.lower() != ".json":
        parser.error("--summary-output must use the .json suffix")

    state_count = len(DETECTOR_STATE_IDS)
    source_count = len(SOURCE_FEATURE_NAMES)
    width, height = EXPECTED_DIMENSIONS
    maps_w_m2 = np.empty((state_count, source_count, height, width), dtype=np.float32)
    bounds_mm = np.empty((state_count, source_count, 4), dtype=np.float64)
    pixel_size_mm = np.empty((state_count, source_count, 2), dtype=np.float64)
    integrated_flux_w = np.empty((state_count, source_count), dtype=np.float64)
    native_radiometric_flux_w = np.empty((state_count, source_count), dtype=np.float64)
    native_layer_names = np.empty(
        (state_count, source_count),
        dtype=f"<U{max(len(name) for name in EXPECTED_NATIVE_LAYER_NAMES)}",
    )
    separation_modes: list[str] = []

    summary: dict[str, Any] = {
        "schema_version": 1,
        "status": "not_evaluated",
        "quantity": "camera sensor-plane irradiance",
        "units": "W/m^2",
        "array_layout": "maps_w_m2[detector_state, source_feature, pixel_y, pixel_x]",
        "native_xmp_to_camera_raster_transform": "horizontal_flip",
        "detector_state_ids_canonical_order": list(DETECTOR_STATE_IDS),
        "source_feature_names_canonical_order": list(SOURCE_FEATURE_NAMES),
        "expected_native_layer_name_set": list(EXPECTED_NATIVE_LAYER_NAMES),
        "integration_tolerance": {
            "relative": INTEGRATION_RELATIVE_TOLERANCE,
            "absolute_w": INTEGRATION_ABSOLUTE_TOLERANCE_W,
        },
        "hash_convention": {
            "algorithm": "sha256",
            "recognized_text_suffixes": sorted(TEXT_HASH_SUFFIXES),
            "text_newline_normalization": "CRLF and CR converted to LF",
            "other_files": "raw bytes",
        },
        "software": {
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "python_implementation": platform.python_implementation(),
            "architecture_bits": 64 if sys.maxsize > 2**32 else 32,
            "viewer_directory": str(viewer_directory),
        },
        "files": [],
    }

    sys.dont_write_bytecode = True
    dll_directory = os.add_dll_directory(str(viewer_directory))
    sys.path.insert(0, str(viewer_directory))
    try:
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
        source_separation_code = int(illumine_speos.COptXMPFileInfoItf.Source)
        expected_geometry: tuple[int, int, tuple[float, ...]] | None = None
        license_initialized = False
        try:
            license_error = illumine_speos.COPTLicenseManager.InitLicenseAndConfig(
                illumine_core.eANSYSProductSPEOS,
                illumine_core.eANSYSApplicationRPC,
            )
            require_no_error(license_error, "InitLicenseAndConfig")
            license_initialized = True

            for state_index, (detector_state_id, xmp_path) in enumerate(
                zip(DETECTOR_STATE_IDS, xmp_paths, strict=True)
            ):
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
                    observed_width = int(xmp.GetBitmapSizeX())
                    observed_height = int(xmp.GetBitmapSizeY())
                    if (observed_width, observed_height) != EXPECTED_DIMENSIONS:
                        raise RuntimeError(
                            f"{detector_state_id} dimensions {(observed_width, observed_height)} "
                            f"differ from {EXPECTED_DIMENSIONS}"
                        )
                    observed_bounds = (
                        float(xmp.GetXMin()),
                        float(xmp.GetXMax()),
                        float(xmp.GetYMin()),
                        float(xmp.GetYMax()),
                    )
                    if not all(math.isfinite(value) for value in observed_bounds):
                        raise RuntimeError(f"{detector_state_id} XMP has non-finite bounds")
                    if (
                        observed_bounds[1] <= observed_bounds[0]
                        or observed_bounds[3] <= observed_bounds[2]
                    ):
                        raise RuntimeError(
                            f"{detector_state_id} XMP has invalid bounds: {observed_bounds}"
                        )
                    geometry = (observed_width, observed_height, observed_bounds)
                    if expected_geometry is None:
                        expected_geometry = geometry
                    elif geometry != expected_geometry:
                        raise RuntimeError(
                            f"{detector_state_id} raster geometry differs from {DETECTOR_STATE_IDS[0]}"
                        )

                    observed_pixel_size = (
                        (observed_bounds[1] - observed_bounds[0]) / observed_width,
                        (observed_bounds[3] - observed_bounds[2]) / observed_height,
                    )
                    if not all(
                        math.isfinite(value) and value > 0.0
                        for value in observed_pixel_size
                    ):
                        raise RuntimeError(
                            f"{detector_state_id} XMP has invalid pixel size: {observed_pixel_size}"
                        )
                    pixel_area_m2 = (
                        observed_pixel_size[0] * observed_pixel_size[1] * 1e-6
                    )
                    if not math.isfinite(pixel_area_m2) or pixel_area_m2 <= 0.0:
                        raise RuntimeError(f"{detector_state_id} XMP has invalid pixel area")

                    separation_code = int(xmp.GetDataSeparatedByLayer())
                    separation_mode = separation_names.get(
                        separation_code, f"UNKNOWN_{separation_code}"
                    )
                    if separation_code != source_separation_code:
                        raise RuntimeError(
                            f"{detector_state_id} separation mode {separation_mode!r} "
                            "differs from 'Source'"
                        )
                    is_irradiance = bool(xmp.IsIrradiance())
                    if not is_irradiance:
                        raise RuntimeError(f"{detector_state_id} XMP is not irradiance")
                    measure_type = int(xmp.GetMeasureType())
                    sensor_type = int(xmp.GetSensorType())
                    is_radiometric = bool(xmp.IsRadiometric())
                    if (
                        measure_type != EXPECTED_MEASURE_TYPE
                        or sensor_type != EXPECTED_SENSOR_TYPE
                        or is_radiometric is not EXPECTED_IS_RADIOMETRIC
                    ):
                        raise RuntimeError(
                            f"{detector_state_id} XMP type metadata differs: "
                            f"measure_type={measure_type}, sensor_type={sensor_type}, "
                            f"is_radiometric={is_radiometric}"
                        )

                    layer_count = int(xmp.GetLayerNumber())
                    observed_layer_names: list[str] = []
                    for native_layer_index in range(layer_count):
                        layer_name_output = illumine_speos.COptString()
                        require_no_error(
                            xmp.GetLayerName(native_layer_index, layer_name_output),
                            f"{detector_state_id}/GetLayerName({native_layer_index})",
                        )
                        observed_layer_names.append(copt_text(layer_name_output))
                    if (
                        layer_count != source_count
                        or len(set(observed_layer_names)) != source_count
                        or set(observed_layer_names) != set(EXPECTED_NATIVE_LAYER_NAMES)
                    ):
                        raise RuntimeError(
                            f"{detector_state_id} native layers are {observed_layer_names!r}; "
                            f"expected exactly {list(EXPECTED_NATIVE_LAYER_NAMES)!r}"
                        )

                    file_record: dict[str, Any] = {
                        "state_index": state_index,
                        "detector_state_id": detector_state_id,
                        "path": str(xmp_path),
                        "file_size": xmp_path.stat().st_size,
                        "sha256": sha256(xmp_path),
                        "pixel_dimensions_x_y": [observed_width, observed_height],
                        "bounds_mm": list(observed_bounds),
                        "pixel_size_mm": list(observed_pixel_size),
                        "pixel_area_m2": pixel_area_m2,
                        "measure_type": measure_type,
                        "sensor_type": sensor_type,
                        "is_radiometric": is_radiometric,
                        "is_irradiance": is_irradiance,
                        "native_flux_accessor": "GetRadiometricFlux",
                        "separation_mode_code": separation_code,
                        "separation_mode": separation_mode,
                        "layer_count": layer_count,
                        "observed_layer_names_in_native_order": observed_layer_names,
                        "canonical_layers": [],
                    }
                    bounds_mm[state_index, :, :] = observed_bounds
                    pixel_size_mm[state_index, :, :] = observed_pixel_size
                    separation_modes.append(separation_mode)
                    value_pointer = illumine_core.new_floatp()

                    for source_index, native_layer_name in enumerate(
                        EXPECTED_NATIVE_LAYER_NAMES
                    ):
                        native_layer_index = observed_layer_names.index(native_layer_name)
                        require_no_error(
                            xmp.SetSelectedLayer(native_layer_index),
                            f"{detector_state_id}/SetSelectedLayer({native_layer_index})",
                        )
                        values = np.empty((height, width), dtype=np.float32)
                        for pixel_y in range(height):
                            for pixel_x in range(width):
                                require_no_error(
                                    xmp.GetValue(value_pointer, pixel_x, pixel_y),
                                    f"{detector_state_id}/{native_layer_name}/"
                                    f"GetValue({pixel_x}, {pixel_y})",
                                )
                                values[pixel_y, pixel_x] = illumine_core.floatp_value(
                                    value_pointer
                                )
                        if not np.all(np.isfinite(values)):
                            raise RuntimeError(
                                f"{detector_state_id}/{native_layer_name} contains "
                                "non-finite irradiance"
                            )
                        if np.any(values < 0.0):
                            raise RuntimeError(
                                f"{detector_state_id}/{native_layer_name} contains "
                                "negative irradiance"
                            )

                        # Native X increases opposite to the established camera raster X direction.
                        values = values[:, ::-1].copy()
                        map_flux_w = float(
                            values.sum(dtype=np.float64) * pixel_area_m2
                        )
                        native_flux_w = float(xmp.GetRadiometricFlux())
                        if not math.isfinite(map_flux_w) or map_flux_w < 0.0:
                            raise RuntimeError(
                                f"{detector_state_id}/{native_layer_name} has invalid map flux"
                            )
                        if not math.isfinite(native_flux_w) or native_flux_w < 0.0:
                            raise RuntimeError(
                                f"{detector_state_id}/{native_layer_name} has invalid native flux"
                            )
                        if not math.isclose(
                            map_flux_w,
                            native_flux_w,
                            rel_tol=INTEGRATION_RELATIVE_TOLERANCE,
                            abs_tol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
                        ):
                            raise RuntimeError(
                                f"{detector_state_id}/{native_layer_name} map/native "
                                f"integration differs: {map_flux_w} vs {native_flux_w}"
                            )

                        maps_w_m2[state_index, source_index] = values
                        integrated_flux_w[state_index, source_index] = map_flux_w
                        native_radiometric_flux_w[state_index, source_index] = native_flux_w
                        native_layer_names[state_index, source_index] = native_layer_name
                        file_record["canonical_layers"].append(
                            {
                                "source_index": source_index,
                                "source_feature_name": SOURCE_FEATURE_NAMES[source_index],
                                "native_layer_name": native_layer_name,
                                "native_layer_index": native_layer_index,
                                "minimum_w_m2": float(values.min()),
                                "maximum_w_m2": float(values.max()),
                                "nonzero_pixel_count": int(np.count_nonzero(values > 0.0)),
                                "integrated_flux_w": map_flux_w,
                                "native_radiometric_flux_w": native_flux_w,
                                "integration_native_difference_w": map_flux_w - native_flux_w,
                            }
                        )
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
    finally:
        dll_directory.close()

    numeric_arrays = {
        "maps_w_m2": maps_w_m2,
        "bounds_mm": bounds_mm,
        "pixel_size_mm": pixel_size_mm,
        "integrated_flux_w": integrated_flux_w,
        "native_radiometric_flux_w": native_radiometric_flux_w,
    }
    for name, array in numeric_arrays.items():
        if not np.all(np.isfinite(array)):
            raise RuntimeError(f"{name} contains non-finite values")
    for name in (
        "maps_w_m2",
        "pixel_size_mm",
        "integrated_flux_w",
        "native_radiometric_flux_w",
    ):
        if np.any(numeric_arrays[name] < 0.0):
            raise RuntimeError(f"{name} contains negative values")
    if np.any(pixel_size_mm <= 0.0):
        raise RuntimeError("pixel_size_mm contains non-positive values")
    if not np.all(bounds_mm == bounds_mm[0, 0]):
        raise RuntimeError("bounds_mm are not common across detector states and layers")
    if not np.all(pixel_size_mm == pixel_size_mm[0, 0]):
        raise RuntimeError("pixel_size_mm are not common across detector states and layers")

    pixel_areas_m2 = np.prod(pixel_size_mm, axis=-1, dtype=np.float64) * 1e-6
    reintegrated_flux_w = (
        maps_w_m2.sum(axis=(-2, -1), dtype=np.float64) * pixel_areas_m2
    )
    if not np.allclose(
        reintegrated_flux_w,
        integrated_flux_w,
        rtol=INTEGRATION_RELATIVE_TOLERANCE,
        atol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
    ):
        raise RuntimeError("stored map integration differs from integrated_flux_w")
    if not np.allclose(
        integrated_flux_w,
        native_radiometric_flux_w,
        rtol=INTEGRATION_RELATIVE_TOLERANCE,
        atol=INTEGRATION_ABSOLUTE_TOLERANCE_W,
    ):
        raise RuntimeError("map-integrated flux differs from native radiometric flux")

    arrays = {
        "detector_state_ids": fixed_unicode_array(DETECTOR_STATE_IDS),
        "source_feature_names": fixed_unicode_array(SOURCE_FEATURE_NAMES),
        "native_layer_names": native_layer_names,
        "maps_w_m2": maps_w_m2,
        "bounds_mm": bounds_mm,
        "pixel_size_mm": pixel_size_mm,
        "integrated_flux_w": integrated_flux_w,
        "native_radiometric_flux_w": native_radiometric_flux_w,
        "separation_modes": fixed_unicode_array(separation_modes),
        "source_paths": fixed_unicode_array([str(path) for path in xmp_paths]),
    }
    if tuple(arrays) != NPZ_FIELD_NAMES:
        raise RuntimeError("internal NPZ field order differs from the contract")
    if any(array.dtype.hasobject for array in arrays.values()):
        raise RuntimeError("NPZ contract forbids object arrays")

    npz_output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(npz_output, **arrays)
    array_axes = {
        "detector_state_ids": ["detector_state"],
        "source_feature_names": ["source_feature"],
        "native_layer_names": ["detector_state", "source_feature"],
        "maps_w_m2": ["detector_state", "source_feature", "pixel_y", "pixel_x"],
        "bounds_mm": ["detector_state", "source_feature", "x_min_x_max_y_min_y_max"],
        "pixel_size_mm": ["detector_state", "source_feature", "x_y"],
        "integrated_flux_w": ["detector_state", "source_feature"],
        "native_radiometric_flux_w": ["detector_state", "source_feature"],
        "separation_modes": ["detector_state"],
        "source_paths": ["detector_state"],
    }
    npz_hash = sha256(npz_output)
    summary["input_sha256_by_detector_state"] = {
        record["detector_state_id"]: record["sha256"] for record in summary["files"]
    }
    summary["observed_native_layer_order_by_detector_state"] = {
        record["detector_state_id"]: record["observed_layer_names_in_native_order"]
        for record in summary["files"]
    }
    summary["observed_is_radiometric_by_detector_state"] = {
        record["detector_state_id"]: record["is_radiometric"]
        for record in summary["files"]
    }
    summary["npz"] = {
        "path": str(npz_output),
        "file_size": npz_output.stat().st_size,
        "sha256": npz_hash,
        "field_names": list(NPZ_FIELD_NAMES),
        "allow_pickle_required": False,
        "schema": {
            name: {
                "dtype": str(array.dtype),
                "shape": list(array.shape),
                "axes": array_axes[name],
            }
            for name, array in arrays.items()
        },
    }
    summary["output_sha256"] = {"npz": npz_hash}
    summary["status"] = "passed"
    write_json(summary_output, summary)
    print(
        json.dumps(
            {
                "status": summary["status"],
                "shape": list(maps_w_m2.shape),
                "npz": str(npz_output),
                "summary": str(summary_output),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
