#!/usr/bin/env python3
"""Audit the public SfPUEL 20K training archive and complete modality pairs."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np
from PIL import Image


FOLDERS = ("pol000", "pol045", "pol090", "pol135", "normal", "mask", "material_tag")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def inspect_image(data: bytes) -> dict:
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--crc-log", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    archive_hash = sha256(args.archive)
    with ZipFile(args.archive) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        ids = {
            folder: {
                PurePosixPath(info.filename).stem
                for info in infos
                if PurePosixPath(info.filename).parts[0] == folder
            }
            for folder in FOLDERS
        }
        union = set.union(*ids.values())
        complete = set.intersection(*ids.values())
        incomplete = sorted(union - complete)
        examples = {}
        example_id = sorted(complete)[len(complete) // 2]
        for folder in FOLDERS:
            examples[folder] = inspect_image(
                archive.read(f"{folder}/{example_id}.png")
            )
        crc_status = None
        if args.crc_log is not None:
            text = args.crc_log.read_text(encoding="utf-8", errors="replace")
            crc_status = {
                "log": str(args.crc_log),
                "passed": "No errors detected in compressed data" in text,
                "last_line": text.rstrip().splitlines()[-1] if text.strip() else None,
            }

    result = {
        "experiment": "sfpuel-training-release-audit-v1",
        "source": {
            "repository": "https://huggingface.co/datasets/Youwei2768/SfPUEL-training",
            "revision": "abedd44a2b24cb6d629b5114f6c282c5c29f42b1",
            "license_from_dataset_card": "MIT",
            "archive": str(args.archive),
            "archive_bytes": args.archive.stat().st_size,
            "archive_sha256": archive_hash,
            "lfs_sha256": "938c16c962cb581ec67ab904e7dd8ee9149f49428be9645d54ff4de2f453141d",
        },
        "archive": {
            "entries": len(infos),
            "files": sum(len(values) for values in ids.values()),
            "compressed_bytes": sum(info.compress_size for info in infos),
            "uncompressed_bytes": sum(info.file_size for info in infos),
            "crc": crc_status,
        },
        "pairing": {
            "union_sample_ids": len(union),
            "complete_sample_ids": len(complete),
            "incomplete_sample_ids": incomplete,
            "counts": {folder: len(ids[folder]) for folder in FOLDERS},
            "missing_by_folder": {
                folder: sorted(union - ids[folder]) for folder in FOLDERS
            },
        },
        "complete_sample_ids": sorted(complete),
        "group_key": "numeric prefix before the first underscore",
        "group_counts": dict(
            sorted(Counter(value.split("_", 1)[0] for value in complete).items())
        ),
        "representative_sample": example_id,
        "representative_decode": examples,
        "claim_boundary": (
            "The release is advertised as 20K pairs, but only IDs present in all four polarization folders, "
            "normal, mask, and material_tag are eligible. Annotation-only IDs are excluded as complete samples; "
            "no polarization image is synthesized to fill them."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "files": result["archive"]["files"],
                "complete_samples": len(complete),
                "incomplete_samples": len(incomplete),
                "counts": result["pairing"]["counts"],
                "crc": crc_status,
            },
            indent=2,
        )
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
