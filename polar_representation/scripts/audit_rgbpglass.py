#!/usr/bin/env python3
"""Audit the approved RGBP-Glass archives without redistributing their data."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any
from zipfile import ZipFile

import numpy as np
from PIL import Image


EXPECTED = {
    "train": {
        "samples": 3207,
        "modalities": {
            "image": "_rgb",
            "aolp": "_aolp",
            "dolp": "_dolp",
            "mask": "_mask",
            "edge": "_edge",
            "reflection": "_reflection",
        },
        "annotation": "instances_train.json",
    },
    "test": {
        "samples": 1304,
        "modalities": {
            "image": "_rgb",
            "aolp": "_aolp",
            "dolp": "_dolp",
            "mask": "_mask",
        },
        "annotation": "instances_test.json",
    },
}

KNOWN_BAD_ENTRIES = {
    "image/20210808013065_rgb.tiff": "CRC failure and undecodable internal LZW region",
    "aolp/20210811002205_aolp.tiff": "ZIP CRC passes but PIL/libtiff reports an undecodable LZW stream",
}
BAD_CRC_RE = re.compile(r"testing:\s+(\S+)\s+bad CRC\s+([0-9a-f]+)\s+\(should be\s+([0-9a-f]+)\)", re.I)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sample_id(filename: str, suffix: str) -> str:
    stem = PurePosixPath(filename).stem
    if not stem.endswith(suffix):
        raise ValueError(f"Unexpected modality filename {filename}; expected suffix {suffix}")
    return stem[: -len(suffix)]


def parse_crc_log(path: Path | None) -> list[dict[str, str]]:
    if path is None:
        return []
    rows = []
    for match in BAD_CRC_RE.finditer(path.read_text(encoding="utf-8", errors="replace")):
        rows.append(
            {
                "entry": match.group(1),
                "observed_crc32": match.group(2).lower(),
                "expected_crc32": match.group(3).lower(),
            }
        )
    return rows


def decode_audit_summary(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    document = json.loads(path.read_text(encoding="utf-8"))
    return {
        "source": str(path),
        "files": document["files"],
        "decoded": document["decoded"],
        "failures": document["failures"],
    }


def inspect_image(data: bytes) -> dict[str, Any]:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        array = np.asarray(image)
        return {
            "size": [image.width, image.height],
            "mode": image.mode,
            "dtype": str(array.dtype),
            "minimum": int(array.min()),
            "maximum": int(array.max()),
        }


def inspect_archive(path: Path, split: str, crc_log: Path | None) -> dict[str, Any]:
    expected = EXPECTED[split]
    with ZipFile(path) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        names = {info.filename for info in infos}
        modality_ids: dict[str, set[str]] = {}
        modality_examples = {}
        for modality, suffix in expected["modalities"].items():
            selected = sorted(
                name
                for name in names
                if len(PurePosixPath(name).parts) == 2
                and PurePosixPath(name).parts[0] == modality
            )
            modality_ids[modality] = {sample_id(name, suffix) for name in selected}
            readable = [name for name in selected if name not in KNOWN_BAD_ENTRIES]
            modality_examples[modality] = inspect_image(archive.read(readable[0]))

        reference = modality_ids["image"]
        pairing = {
            modality: {
                "count": len(values),
                "missing_vs_image": sorted(reference - values),
                "extra_vs_image": sorted(values - reference),
            }
            for modality, values in modality_ids.items()
        }
        annotation_name = expected["annotation"]
        annotation = json.loads(archive.read(annotation_name))
        annotation_names = {row["file_name"] for row in annotation["images"]}
        image_names = {f"{identifier}_rgb.tiff" for identifier in reference}
        license_entries = sorted(
            name for name in names if PurePosixPath(name).name.lower().startswith("license")
        )
        crc_failures = parse_crc_log(crc_log)
        if split == "train" and crc_log is not None:
            observed_bad = [row["entry"] for row in crc_failures]
            if observed_bad != ["image/20210808013065_rgb.tiff"]:
                raise RuntimeError(f"Unexpected train CRC failures: {observed_bad}")

        all_paired = set.intersection(*modality_ids.values())
        if len(reference) != expected["samples"] or any(
            values != reference for values in modality_ids.values()
        ):
            raise RuntimeError(f"{split} modality pairing does not match the release count")
        if annotation_names != image_names:
            raise RuntimeError(f"{split} COCO image records do not match image filenames")
        return {
            "archive": str(path),
            "archive_bytes": path.stat().st_size,
            "archive_sha256": sha256(path),
            "entries": len(infos),
            "uncompressed_bytes": sum(info.file_size for info in infos),
            "sample_count": len(reference),
            "paired_sample_count": len(all_paired),
            "sample_ids": sorted(reference),
            "date_counts": dict(sorted(Counter(value[:8] for value in reference).items())),
            "sequence_group_counts": dict(
                sorted(Counter(value[:12] for value in reference).items())
            ),
            "modalities": pairing,
            "examples": modality_examples,
            "annotation": {
                "entry": annotation_name,
                "images": len(annotation["images"]),
                "annotations": len(annotation["annotations"]),
                "categories": annotation["categories"],
            },
            "crc_failures": crc_failures,
            "license_entries": license_entries,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-zip", type=Path, required=True)
    parser.add_argument("--test-zip", type=Path)
    parser.add_argument("--train-crc-log", type=Path)
    parser.add_argument("--test-crc-log", type=Path)
    parser.add_argument("--train-image-decode-audit", type=Path)
    parser.add_argument("--train-label-decode-audit", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    train = inspect_archive(args.train_zip, "train", args.train_crc_log)
    test = (
        inspect_archive(args.test_zip, "test", args.test_crc_log)
        if args.test_zip is not None
        else None
    )
    result = {
        "experiment": "rgbp-glass-release-audit-v1",
        "official_source": {
            "project": "https://mhaiyang.github.io/CVPR2022_PGSNet/",
            "application": "http://iccddlut.com/dataset/rgbpglass",
            "approved_download_information": "http://iccddlut.com/dataset/rgbpglass/download-info",
            "train_google_drive_id": "1L7M3DlSeIeFr7eqDFfp5X_9UH6Qr-tPB",
            "test_google_drive_id": "1RyIAPN9xZLe6GPeDmPrU2RJ9fbBroga8",
            "paper_split": {"train": 3207, "test": 1304},
            "access": "downloaded after the user submitted the official application form",
            "license_status": (
                "No dataset LICENSE entry is present in the supplied train archive. The code repository's "
                "BSD-style license is not assumed to license the data. Keep the data on SSD, do not redistribute, "
                "and cite the CVPR 2022 paper."
            ),
        },
        "train": train,
        "test": test,
        "full_decode_audits": {
            "rgb_aolp_dolp": decode_audit_summary(args.train_image_decode_audit),
            "mask_edge_reflection": decode_audit_summary(args.train_label_decode_audit),
        },
        "known_source_defects": [
            {
                "entry": "image/20210808013065_rgb.tiff",
                "sample_id": "20210808013065",
                "action": "exclude the complete sample from every training modality",
                "reason": (
                    "The official ZIP's central directory expects CRC32 108fddca, while both the local payload and a "
                    "fresh byte-range read from the official Google Drive object decode to CRC32 abd3fc74. The TIFF "
                    "contains an undecodable 22-row LZW region. This is an upstream archive defect, not a local transfer "
                    "error; no content interpolation is used."
                ),
                "compressed_payload_range": [7676005294, 7677823863],
                "local_and_remote_payload_sha256": "561b5243be5a7c40b32dcc6333ec91f0630f6c0105763e32f23974e91f1f29cd",
            },
            {
                "entry": "aolp/20210811002205_aolp.tiff",
                "sample_id": "20210811002205",
                "action": "exclude the complete sample from every training modality",
                "reason": (
                    "The ZIP entry passes CRC, but a complete post-extraction decode sweep reports an internal "
                    "LZW decoder error. No replacement or interpolation is used."
                ),
            },
        ],
        "valid_training_samples": 3205,
        "claim_boundary": (
            "This audit establishes archive structure, pairing, representative decoding, COCO filename agreement, "
            "and recorded CRC outcomes. It does not grant redistribution rights or convert released AoLP/DoLP into "
            "measured four-analyzer raw data."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "train_samples": train["sample_count"],
                "train_crc_failures": train["crc_failures"],
                "test_samples": test["sample_count"] if test else None,
                "valid_training_samples": result["valid_training_samples"],
            },
            indent=2,
        )
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
