#!/usr/bin/env python3
"""Create compact half-resolution Cityscapes clear/label/transmittance caches."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def paths_for(root: Path, identifier: str) -> tuple[Path, Path, Path]:
    split, city, name = identifier.split("/")
    return (
        root / "leftImg8bit" / split / city / f"{name}_leftImg8bit.png",
        root / "gtFine" / split / city / f"{name}_gtFine_labelIds.png",
        root
        / "leftImg8bit_transmittance"
        / split
        / city
        / f"{name}_leftImg8bit_transmittance_beta_0.01.png",
    )


def process(job: tuple[str, str, str]) -> dict:
    identifier, root_value, output_value = job
    root = Path(root_value)
    output_root = Path(output_value)
    image_path, segmentation_path, transmittance_path = paths_for(root, identifier)
    image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    segmentation = cv2.imread(str(segmentation_path), cv2.IMREAD_GRAYSCALE)
    transmittance = cv2.imread(str(transmittance_path), cv2.IMREAD_GRAYSCALE)
    if image is None or segmentation is None or transmittance is None:
        raise FileNotFoundError(identifier)
    if image.shape[:2] != (1024, 2048) or segmentation.shape != (1024, 2048):
        raise RuntimeError(f"Unexpected source shape for {identifier}")
    selection = (slice(32, -32), slice(32, -32))
    image = image[selection]
    segmentation = segmentation[selection]
    transmittance = transmittance[selection]
    image = cv2.resize(image, (992, 480), interpolation=cv2.INTER_NEAREST)
    segmentation = cv2.resize(segmentation, (992, 480), interpolation=cv2.INTER_NEAREST)
    transmittance = cv2.resize(transmittance, (992, 480), interpolation=cv2.INTER_NEAREST)
    image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    output = output_root / f"{identifier}.npz"
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".npz.part")
    with temporary.open("wb") as handle:
        np.savez(
            handle,
            image=image.astype(np.uint8),
            segmentation=segmentation.astype(np.uint8),
            transmittance=transmittance.astype(np.uint8),
        )
    temporary.replace(output)
    return {
        "id": identifier,
        "path": str(output),
        "bytes": output.stat().st_size,
        "shape": [480, 992],
        "transmittance_min": int(transmittance.min()),
        "transmittance_max": int(transmittance.max()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    split = json.loads(args.split.read_text())
    identifiers = sorted(
        set(split["fit"])
        | set(split["development"])
        | set(split["val_final"])
        | set(split["test_final"])
    )
    jobs = [(value, str(args.data_root), str(args.output_root)) for value in identifiers]
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        for index, row in enumerate(executor.map(process, jobs, chunksize=4), start=1):
            rows.append(row)
            if index % 250 == 0:
                print(f"cached {index}/{len(jobs)}", flush=True)
    result = {
        "protocol": "cityscapes-dehaze-halfres-cache-v1",
        "source_root": str(args.data_root),
        "output_root": str(args.output_root),
        "source_split": str(args.split),
        "source_split_sha256": sha256(args.split),
        "preprocessing": (
            "Crop 32 native pixels on every border, then resize 0.5x to 480x992 with nearest "
            "interpolation, matching the released preprocessing script. Store clear RGB, gtFine "
            "labelIds, and beta=0.01 DBF transmittance as uint8."
        ),
        "rows": rows,
        "counts": {
            "files": len(rows),
            "bytes": sum(row["bytes"] for row in rows),
            "zero_transmittance_files": sum(row["transmittance_min"] == 0 for row in rows),
        },
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result["counts"], indent=2, sort_keys=True))
    print(f"wrote {args.manifest}")


if __name__ == "__main__":
    main()
