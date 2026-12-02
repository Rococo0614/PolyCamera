#!/usr/bin/env python3
"""Evaluate the released PGSNet checkpoint with its official test protocol."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import numpy as np
from PIL import Image
import torch
from torch.utils.data import DataLoader, Dataset

from scripts.evaluate_rgbpglass_attribution import weighted_f_measure
from scripts.run_rgbpglass_attribution import sample_metrics, summarize


IMAGENET_MEAN = torch.tensor((0.485, 0.456, 0.406)).view(3, 1, 1)
IMAGENET_STD = torch.tensor((0.229, 0.224, 0.225)).view(3, 1, 1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_revision(path: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
    ).strip()


def pil_tensor(path: Path, size: int, reverse_channels: bool = False) -> torch.Tensor:
    with Image.open(path) as image:
        image = image.convert("RGB")
        if reverse_channels:
            channels = image.split()
            image = Image.merge("RGB", tuple(reversed(channels)))
        image = image.resize((size, size), Image.Resampling.BILINEAR)
        array = np.asarray(image, dtype=np.uint8)
    return torch.from_numpy(np.array(array, copy=True)).permute(2, 0, 1).float().div_(255.0)


class OfficialDataset(Dataset):
    def __init__(self, root: Path, identifiers: list[str], size: int = 416) -> None:
        self.root = root
        self.identifiers = identifiers
        self.size = size

    def __len__(self) -> int:
        return len(self.identifiers)

    def __getitem__(self, index: int) -> dict[str, Any]:
        identifier = self.identifiers[index]
        image = pil_tensor(
            self.root / "image" / f"{identifier}_rgb.tiff", self.size
        )
        aolp = pil_tensor(
            self.root / "aolp" / f"{identifier}_aolp.tiff",
            self.size,
            reverse_channels=True,
        )
        dolp = pil_tensor(
            self.root / "dolp" / f"{identifier}_dolp.tiff",
            self.size,
            reverse_channels=True,
        )
        with Image.open(self.root / "mask" / f"{identifier}_mask.png") as mask_image:
            mask = torch.from_numpy(
                np.array(mask_image.convert("1"), dtype=np.bool_, copy=True)
            ).float()
        return {
            "image": (image - IMAGENET_MEAN) / IMAGENET_STD,
            "aolp": aolp,
            "dolp": dolp,
            "mask": mask,
            "sample_id": identifier,
        }


def matlab_compatible_probability(
    prediction: torch.Tensor, native_size: tuple[int, int]
) -> np.ndarray:
    """Reproduce ToPILImage, PIL resize, PNG, and MATLAB mat2gray stages."""

    array = prediction.detach().float().clamp(0, 1).cpu().numpy()
    quantized = (array * 255.0).astype(np.uint8)
    image = Image.fromarray(quantized, mode="L").resize(
        (native_size[1], native_size[0]), Image.Resampling.BILINEAR
    )
    values = np.asarray(image, dtype=np.float64)
    minimum = float(values.min())
    maximum = float(values.max())
    if maximum <= minimum:
        return np.zeros_like(values)
    return (values - minimum) / (maximum - minimum)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--resnet-backbone", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    from model.pgsnet import PGSNet

    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    identifiers = audit["test"]["sample_ids"]
    if len(identifiers) != 1304:
        raise RuntimeError(f"Expected 1304 official test samples, got {len(identifiers)}")
    # The released final state dict is complete. Loading ImageNet backbones first
    # only to overwrite them is mathematically redundant and triples host I/O.
    model = PGSNet(None, None, None, args.resnet_backbone)
    state = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    model.load_state_dict(state, strict=True)
    del state
    model = model.cuda().eval()
    loader = DataLoader(
        OfficialDataset(args.data_root, identifiers, size=416),
        batch_size=1,
        shuffle=False,
        num_workers=args.workers,
        pin_memory=True,
        persistent_workers=args.workers > 0,
    )
    prediction_dir = args.output_dir / "prediction"
    prediction_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    timings = []
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        for index, batch in enumerate(loader):
            image = batch["image"].cuda(non_blocking=True)
            aolp = batch["aolp"].cuda(non_blocking=True)
            dolp = batch["dolp"].cuda(non_blocking=True)
            torch.cuda.synchronize()
            started = time.perf_counter()
            prediction = model(image, aolp, dolp)[0, 0]
            torch.cuda.synchronize()
            timings.append((time.perf_counter() - started) * 1000.0)
            truth = batch["mask"].numpy()[0]
            probability = matlab_compatible_probability(
                prediction, tuple(truth.shape)
            )
            metrics = sample_metrics(probability, truth)
            metrics["weighted_f"] = weighted_f_measure(probability, truth)
            identifier = batch["sample_id"][0]
            rows.append({"sample_id": identifier, **metrics})
            Image.fromarray(
                np.clip(np.rint(probability * 255.0), 0, 255).astype(np.uint8)
            ).save(prediction_dir / f"{identifier}_mask.png", optimize=True)
            if (index + 1) % 100 == 0:
                print(f"{index + 1}/{len(loader)}", flush=True)

    summary = summarize(rows)
    summary["macro_weighted_f"] = float(
        np.mean([row["weighted_f"] for row in rows])
    )
    timing_values = np.asarray(timings[1:] or timings)
    timing = {
        "samples": int(timing_values.size),
        "mean_ms": float(timing_values.mean()),
        "p50_ms": float(np.percentile(timing_values, 50)),
        "p95_ms": float(np.percentile(timing_values, 95)),
        "scope": "GPU model only at 416x416; excludes TIFF decode, resize, metric computation, and PNG saving",
    }
    full = {
        "experiment": "pgsnet-official-checkpoint-rgbp-glass-test-v1",
        "upstream": {
            "repository": "https://github.com/Mhaiyang/CVPR2022_PGSNet",
            "revision": git_revision(repo),
            "checkpoint": str(args.checkpoint),
            "checkpoint_sha256": sha256(args.checkpoint),
            "resnet18_backbone_sha256": sha256(args.resnet_backbone),
            "parameters": sum(value.numel() for value in model.parameters()),
        },
        "data": {
            "root": str(args.data_root),
            "audit": str(args.audit),
            "audit_sha256": sha256(args.audit),
            "test_archive_sha256": audit["test"]["archive_sha256"],
            "samples": len(identifiers),
        },
        "protocol": {
            "input": "released RGB plus channel-reversed trichromatic AoLP and DoLP",
            "model_input": "PIL bilinear 416x416; RGB ImageNet normalization; AoLP/DoLP ToTensor only",
            "output": "float prediction -> uint8 PIL -> bilinear native 512x612 -> per-image mat2gray",
            "threshold": 0.5,
            "aggregation": "unweighted mean of per-image metrics, matching eval/main.m",
            "paper_reference": {
                "iou_percent": 81.08,
                "weighted_f": 0.842,
                "mae": 0.091,
                "ber_percent": 9.63,
            },
        },
        "summary": summary,
        "timing": timing,
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "peak_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
        },
        "prediction_dir": str(prediction_dir),
        "claim_boundary": (
            "This is a local execution of the released checkpoint under the released preprocessing and metric "
            "path. It is an official-model capability/reproduction line, not a matched RGB-versus-polar training "
            "ablation and not directly ranked against the compact MiT-B0 attribution line."
        ),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    full_path = args.output_dir / "full_result.json"
    full_path.write_text(json.dumps(full, indent=2, sort_keys=True) + "\n")
    compact_summary = dict(summary)
    compact_summary.pop("rows")
    compact = {
        **{key: value for key, value in full.items() if key != "summary"},
        "summary": compact_summary,
        "full_result": str(full_path),
        "full_result_sha256": sha256(full_path),
    }
    args.evidence_output.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_output.write_text(
        json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(compact_summary, indent=2, sort_keys=True))
    print(f"wrote {args.evidence_output}")


if __name__ == "__main__":
    main()
