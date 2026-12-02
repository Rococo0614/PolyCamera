#!/usr/bin/env python3
"""Audit UMPD v1 integrity, scene pairing, videos, and DoFP angle mapping."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image
from scipy.optimize import linear_sum_assignment


SCENE_RE = re.compile(r"^(S\d{2})_([HLM])Pol_(.+)_D(\d+)cm$")
NTU_RE = re.compile(r"NTU(\d+(?:p\d+)?)")
ANGLES = ("000", "045", "090", "135")
PARITIES = ((0, 0), (0, 1), (1, 0), (1, 1))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def decode_image(path: Path) -> dict[str, object]:
    with Image.open(path) as image:
        image.load()
        array = np.asarray(image)
        return {
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "dtype": str(array.dtype),
            "min": float(array.min()),
            "max": float(array.max()),
            "mean": float(array.mean()),
        }


def parse_main_record(path: Path, dataset_root: Path) -> dict[str, object]:
    scene_folder = path.parents[1].name
    condition_folder = path.parent.name
    match = SCENE_RE.match(scene_folder)
    if not match:
        raise ValueError(f"Unexpected UMPD scene folder {scene_folder}")
    scene, pol_class, target, distance = match.groups()
    condition = condition_folder.split("_", 1)[1]
    ntu_match = NTU_RE.search(condition)
    ntu = None
    if ntu_match:
        ntu = float(ntu_match.group(1).replace("p", "."))
    return {
        "relative_path": str(path.relative_to(dataset_root)),
        "scene": scene,
        "polarization_class": pol_class,
        "target": target,
        "distance_cm": int(distance),
        "condition": condition,
        "is_clear": condition == "Clear",
        "is_unmixed": "Unmixed" in condition,
        "ntu": ntu,
        "light_enhanced": "LightEnhanced" in condition,
        "target_repositioned": "TargetRepositioned" in condition,
    }


def normalized_gradient(image: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    resized = cv2.resize(image.astype(np.float32), size, interpolation=cv2.INTER_AREA)
    height, width = resized.shape
    margin_y = max(4, height // 20)
    margin_x = max(4, width // 20)
    resized = resized[margin_y:-margin_y, margin_x:-margin_x]
    gx = cv2.Sobel(resized, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(resized, cv2.CV_32F, 0, 1, ksize=3)
    gradient = cv2.magnitude(gx, gy)
    gradient -= gradient.mean()
    norm = float(np.linalg.norm(gradient))
    return gradient / max(norm, 1e-8)


def angle_mapping_audit(dataset_root: Path) -> dict[str, object]:
    root = (
        dataset_root
        / "supplementary_experiments"
        / "system_comparison"
        / "S04_MPol_steel_ruler_and_paper_note_D30cm"
    )
    dofp_root = root / "dofp_camera"
    rotating_root = root / "cmos_rotating_polarizer"
    condition_rows = []
    matrices = []
    for dofp_condition in sorted(path for path in dofp_root.iterdir() if path.is_dir()):
        rotating_condition = rotating_root / dofp_condition.name
        dofp_paths = list(dofp_condition.glob("*_DoFPraw.bmp"))
        if len(dofp_paths) != 1 or not rotating_condition.is_dir():
            continue
        raw = cv2.imread(str(dofp_paths[0]), cv2.IMREAD_GRAYSCALE)
        if raw is None:
            raise RuntimeError(f"Could not decode {dofp_paths[0]}")
        parity_images = [raw[row::2, column::2] for row, column in PARITIES]
        target_size = (parity_images[0].shape[1], parity_images[0].shape[0])
        rotating_images = []
        for angle in ANGLES:
            candidates = list(rotating_condition.glob(f"*_Pol{angle.lstrip('0') or '00'}.bmp"))
            if angle == "000":
                candidates = list(rotating_condition.glob("*_Pol00.bmp"))
            elif angle == "045":
                candidates = list(rotating_condition.glob("*_Pol45.bmp"))
            elif angle == "090":
                candidates = list(rotating_condition.glob("*_Pol90.bmp"))
            if len(candidates) != 1:
                raise RuntimeError(
                    f"Expected one rotating-polarizer {angle} image under {rotating_condition}"
                )
            image = cv2.imread(str(candidates[0]), cv2.IMREAD_GRAYSCALE)
            if image is None:
                raise RuntimeError(f"Could not decode {candidates[0]}")
            rotating_images.append(image)
        parity_features = [normalized_gradient(image, target_size) for image in parity_images]
        rotating_features = [normalized_gradient(image, target_size) for image in rotating_images]
        matrix = np.asarray(
            [
                [float(np.sum(parity * rotating)) for rotating in rotating_features]
                for parity in parity_features
            ]
        )
        row_indices, column_indices = linear_sum_assignment(-matrix)
        mapping = {
            f"{PARITIES[row][0]}{PARITIES[row][1]}": ANGLES[column]
            for row, column in zip(row_indices, column_indices)
        }
        condition_rows.append(
            {
                "condition": dofp_condition.name,
                "correlation_matrix_parity_by_angle": matrix.tolist(),
                "best_mapping": mapping,
                "assignment_mean_correlation": float(
                    np.mean([matrix[row, column] for row, column in zip(row_indices, column_indices)])
                ),
            }
        )
        matrices.append(matrix)
    aggregate = np.mean(matrices, axis=0)
    row_indices, column_indices = linear_sum_assignment(-aggregate)
    mapping = {
        f"{PARITIES[row][0]}{PARITIES[row][1]}": ANGLES[column]
        for row, column in zip(row_indices, column_indices)
    }
    vendor_mapping = {"00": "090", "01": "045", "10": "135", "11": "000"}
    agreeing_conditions = sum(
        row["best_mapping"] == mapping for row in condition_rows
    )
    gate = {
        "aggregate_matches_lucid_imx250_polarizer_layout": mapping
        == vendor_mapping,
        "conditions_matching_aggregate": agreeing_conditions,
        "conditions_total": len(condition_rows),
        "majority_conditions_match_aggregate": agreeing_conditions
        > len(condition_rows) / 2,
    }
    gate["pass"] = bool(
        gate["aggregate_matches_lucid_imx250_polarizer_layout"]
        and gate["majority_conditions_match_aggregate"]
    )
    return {
        "parity_order": [f"{row}{column}" for row, column in PARITIES],
        "angle_order": list(ANGLES),
        "aggregate_correlation_matrix": aggregate.tolist(),
        "aggregate_best_mapping": mapping,
        "lucid_imx250_reference_mapping": vendor_mapping,
        "lucid_imx250_reference": (
            "https://www.alliedvision.com/assets/support/Camera-Documentation/Allied-Vision/"
            "FAQs-Application-Notes/AppNote_Pixel-Based_Polarizer.pdf"
        ),
        "mapping_gate": gate,
        "conditions": condition_rows,
        "interpretation": (
            "The image-correlation assignment is strongest in clear water and weakens at high turbidity. "
            "Training may use the aggregate assignment only when it also matches the published LUCID/Sony "
            "polarizer parity and a majority of the eight system-comparison conditions."
        ),
    }


def video_audit(path: Path) -> dict[str, object]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise RuntimeError(f"Could not open {path}")
    result = {
        "path": str(path),
        "frames": int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
        "fps": float(capture.get(cv2.CAP_PROP_FPS)),
        "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "fourcc": int(capture.get(cv2.CAP_PROP_FOURCC)),
    }
    ok, frame = capture.read()
    capture.release()
    result["first_frame_decoded"] = bool(ok and frame is not None)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    manifest_path = args.root / "download_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["downloaded_total_bytes"] != manifest["expected_total_bytes"]:
        raise RuntimeError("UMPD download manifest is incomplete")
    if manifest["files"] != 290 or len(manifest.get("rows", [])) != 290:
        raise RuntimeError(
            f"Expected 290 UMPD manifest rows, got files={manifest.get('files')} "
            f"rows={len(manifest.get('rows', []))}"
        )
    manifest_paths = [Path(row["path"]) for row in manifest["rows"]]
    if len({str(path) for path in manifest_paths}) != 290:
        raise RuntimeError("UMPD manifest paths are not unique")
    bad_manifest_files = [
        str(path)
        for path, row in zip(manifest_paths, manifest["rows"])
        if not path.is_file() or path.stat().st_size != int(row["bytes"])
    ]
    if bad_manifest_files:
        raise RuntimeError(
            f"UMPD manifest/file size mismatch for {bad_manifest_files[:5]}"
        )
    dataset_root = args.root / "UMPD"
    main_files = sorted((dataset_root / "main_experiments").rglob("*.tiff"))
    temporal_files = sorted(
        (dataset_root / "supplementary_experiments" / "temporal_averaging").rglob("*.tiff")
    )
    system_files = sorted(
        (dataset_root / "supplementary_experiments" / "system_comparison").rglob("*.bmp")
    )
    video_files = sorted(
        (dataset_root / "supplementary_experiments" / "dynamic_target_videos").rglob("*.avi")
    )
    expected = {"main": 203, "temporal": 44, "system": 40, "videos": 2}
    observed = {
        "main": len(main_files),
        "temporal": len(temporal_files),
        "system": len(system_files),
        "videos": len(video_files),
    }
    if observed != expected:
        raise RuntimeError(f"Unexpected UMPD counts {observed} != {expected}")

    image_audits = {}
    for path in [*main_files, *temporal_files, *system_files]:
        image_audits[str(path.relative_to(dataset_root))] = decode_image(path)
    records = [parse_main_record(path, dataset_root) for path in main_files]
    clear_by_scene = {
        row["scene"]: row["relative_path"] for row in records if row["is_clear"]
    }
    for row in records:
        row["clear_reference"] = clear_by_scene.get(row["scene"])
        row["paired_pixel_gt_eligible"] = bool(
            row["clear_reference"]
            and not row["is_clear"]
            and not row["target_repositioned"]
        )
        row["uniform_primary_eligible"] = bool(
            row["paired_pixel_gt_eligible"]
            and row["ntu"] is not None
            and not row["light_enhanced"]
        )

    category_counts = Counter()
    for row in records:
        if row["is_clear"]:
            category_counts["clear"] += 1
        elif row["is_unmixed"]:
            category_counts["unmixed"] += 1
        elif row["light_enhanced"]:
            category_counts["light_enhanced"] += 1
        elif row["target_repositioned"]:
            category_counts["target_repositioned"] += 1
        elif row["ntu"] is not None:
            category_counts["uniform_ntu"] += 1

    result = {
        "experiment": "umpd-v1-integrity-and-direction-audit",
        "source": {
            "doi": "10.57760/sciencedb.019z3",
            "dataset_id": manifest["dataset_id"],
            "version": manifest["version"],
            "license": manifest["license"],
            "download_manifest": str(manifest_path),
            "download_manifest_sha256": sha256(manifest_path),
            "files": manifest["files"],
            "bytes": manifest["downloaded_total_bytes"],
        },
        "counts": observed,
        "main": {
            "scenes": len({row["scene"] for row in records}),
            "clear_reference_scenes": len(clear_by_scene),
            "category_counts": dict(sorted(category_counts.items())),
            "paired_pixel_gt_eligible": sum(row["paired_pixel_gt_eligible"] for row in records),
            "uniform_primary_eligible": sum(row["uniform_primary_eligible"] for row in records),
            "polarization_classes": dict(Counter(row["polarization_class"] for row in records)),
            "records": records,
        },
        "image_decode": {
            "decoded": len(image_audits),
            "unique_shapes": sorted(
                {
                    f"{item['height']}x{item['width']}:{item['mode']}:{item['dtype']}"
                    for item in image_audits.values()
                }
            ),
            "rows": image_audits,
        },
        "videos": [video_audit(path) for path in video_files],
        "direction_mapping": angle_mapping_audit(dataset_root),
        "claim_boundary": (
            "Clear-water pairing is scene-level and excludes target-repositioned captures. "
            "Unmixed, light-enhanced, system-comparison, temporal, and video data remain separate "
            "protocols. Direction assignment is an image-correlation audit against the rotating-polarizer "
            "system and must be checked for agreement across conditions before training."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "counts": observed,
                "categories": result["main"]["category_counts"],
                "direction": result["direction_mapping"]["aggregate_best_mapping"],
                "videos": result["videos"],
            },
            indent=2,
        )
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
