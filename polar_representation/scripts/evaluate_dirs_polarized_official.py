#!/usr/bin/env python3
"""Evaluate the released polarized DIRS checkpoint on PolaRGB with full audit metadata."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import lpips
import numpy as np
from PIL import Image
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity
import torch
import torch.nn.functional as F

from polrep.statistics import summarize_with_interval


POLAR_ANGLES = ("000", "045", "090", "135")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_revision(repo: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        text=True,
    ).strip()


def split_frame_token(stem: str) -> tuple[str, str]:
    if "_" not in stem:
        return stem, "rgb"
    frame, token = stem.rsplit("_", 1)
    return frame, token.lower()


def collect_samples(data_root: Path, scenes: list[str]) -> list[dict[str, Any]]:
    input_root = data_root / "test" / "input"
    gt_root = data_root / "test" / "gt"
    samples = []
    for scene in scenes:
        scene_dir = input_root / scene
        gt_scene = gt_root / scene
        if not scene_dir.is_dir() or not gt_scene.is_dir():
            raise FileNotFoundError(f"Missing test scene {scene}: {scene_dir} or {gt_scene}")
        frame_map: dict[str, dict[str, Path]] = {}
        for path in sorted(scene_dir.iterdir()):
            if not path.is_file():
                continue
            frame, token = split_frame_token(path.stem)
            if token in (*POLAR_ANGLES, "rgb"):
                frame_map.setdefault(frame, {})[token] = path
        for frame, paths in sorted(frame_map.items()):
            if all(token in paths for token in (*POLAR_ANGLES, "rgb")):
                samples.append(
                    {
                        "scene": scene,
                        "frame": frame,
                        "gt_scene": gt_scene,
                        **{f"i{token}": paths[token] for token in POLAR_ANGLES},
                        "rgb": paths["rgb"],
                    }
                )
    return samples


def load_gt(gt_scene: Path) -> Image.Image:
    paths = sorted(gt_scene.glob("*_rgb.*"))
    if not paths:
        raise FileNotFoundError(f"No RGB GT under {gt_scene}")
    return Image.open(paths[0]).convert("RGB")


def target_size(height: int, width: int, short_side: int, divisor: int, model_stride: int) -> tuple[int, int]:
    if short_side > 0:
        scale = float(short_side) / float(min(height, width))
        height = max(1, int(round(height * scale)))
        width = max(1, int(round(width * scale)))
    align = math.lcm(max(1, divisor), max(1, model_stride))
    return (
        max(align, int(round(height / align)) * align),
        max(align, int(round(width / align)) * align),
    )


def pil_to_tensor(image: Image.Image) -> torch.Tensor:
    array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0)


def extract_net_state(checkpoint: dict[str, Any]) -> dict[str, torch.Tensor]:
    state = checkpoint.get("state_dict", checkpoint)
    result = {}
    for key, value in state.items():
        if key.startswith("net_g."):
            key = key[len("net_g.") :]
        elif key.startswith("_orig_mod.net_g."):
            key = key[len("_orig_mod.net_g.") :]
        elif key.startswith(("optimizer", "lr_schedulers")):
            continue
        if key.startswith("lrm."):
            key = "lnr." + key[len("lrm.") :]
        elif key.startswith("aoe."):
            key = "lzo." + key[len("aoe.") :]
        elif not key.startswith(("backbone.", "lnr.", "lzo.")):
            key = "backbone." + key
        result[key] = value
    return result


def network_options(checkpoint: dict[str, Any], size: tuple[int, int], swin: Path) -> dict[str, Any]:
    stored = (checkpoint.get("hyper_parameters") or {}).get("opt")
    options = dict(stored["network_g"]) if isinstance(stored, dict) and isinstance(stored.get("network_g"), dict) else {}
    options.update(
        {
            "type": "DIRS_PAIR_POLAR_LORS",
            "input_resolution": [size[1], size[0]],
            "window_size": int(options.get("window_size", 12)),
            "enc_blk_nums": options.get("enc_blk_nums", [12, 8, 4, 2, 2]),
            "dec_blk_nums": options.get("dec_blk_nums", [2, 2, 2, 2, 2]),
            "pretrained_models": {"swin_prior": str(swin)},
        }
    )
    return options


def image_metrics(prediction: torch.Tensor, target: torch.Tensor, lpips_model: torch.nn.Module) -> dict[str, float]:
    pred = prediction.detach().float().clamp(0, 1)
    truth = target.detach().float().clamp(0, 1)
    pred_np = pred[0].cpu().permute(1, 2, 0).numpy()
    truth_np = truth[0].cpu().permute(1, 2, 0).numpy()
    mse = float(np.mean((pred_np - truth_np) ** 2))
    psnr = 99.0 if mse == 0 else float(-10.0 * np.log10(mse))
    ssim = float(structural_similarity(pred_np, truth_np, data_range=1.0, channel_axis=-1))
    delta_e = float(np.mean(deltaE_ciede2000(rgb2lab(pred_np), rgb2lab(truth_np))))
    perceptual = float(lpips_model(pred * 2.0 - 1.0, truth * 2.0 - 1.0).item())
    return {"psnr": psnr, "ssim": ssim, "lpips": perceptual, "ciede2000": delta_e}


def save_tensor(tensor: torch.Tensor, path: Path) -> None:
    array = tensor.detach().float().clamp(0, 1)[0].cpu().permute(1, 2, 0).numpy()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(np.rint(array * 255.0), 0, 255).astype(np.uint8)).save(path)


def summarize(rows: list[dict[str, Any]], prefix: str, metric: str, iterations: int) -> dict[str, Any]:
    values = np.asarray([float(row[f"{prefix}_{metric}"]) for row in rows])
    return summarize_with_interval([row["scene"] for row in rows], values, iterations=iterations)


def summarize_difference(
    rows: list[dict[str, Any]], reference: str, control: str, metric: str, iterations: int
) -> dict[str, Any]:
    values = np.asarray(
        [float(row[f"{reference}_{metric}"]) - float(row[f"{control}_{metric}"]) for row in rows]
    )
    return summarize_with_interval([row["scene"] for row in rows], values, iterations=iterations)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--swin", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--output-images", type=Path)
    parser.add_argument("--short-side", type=int, default=384)
    parser.add_argument("--divisor", type=int, default=12)
    parser.add_argument("--model-stride", type=int, default=32)
    parser.add_argument("--scene", action="append")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--bootstrap-iterations", type=int, default=10000)
    parser.add_argument("--precision", choices=("fp32", "bf16"), default="fp32")
    parser.add_argument(
        "--resize-method",
        choices=("pil_bicubic", "tensor_bilinear"),
        default="pil_bicubic",
    )
    parser.add_argument(
        "--input-mode",
        choices=("full", "stored_rgb_repeat", "mean4_repeat", "zero_polar", "illegal_pairing", "one_pair", "shuffle"),
        default="full",
    )
    args = parser.parse_args()

    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    from xreflection.archs import build_network

    scenes = args.scene or [f"{index:02d}" for index in range(8)]
    samples = collect_samples(args.data_root, scenes)
    if args.limit is not None:
        samples = samples[: args.limit]
    if not samples:
        raise ValueError("No samples selected")
    by_scene: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        by_scene[str(sample["scene"])].append(sample)
    donor_by_key = {}
    for scene_samples in by_scene.values():
        for index, sample in enumerate(scene_samples):
            donor_by_key[(sample["scene"], sample["frame"])] = scene_samples[(index + 1) % len(scene_samples)]

    with Image.open(samples[0]["i000"]) as first:
        size = target_size(first.height, first.width, args.short_side, args.divisor, args.model_stride)
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    model = build_network(network_options(checkpoint, size, args.swin))
    missing, unexpected = model.load_state_dict(extract_net_state(checkpoint), strict=False)
    non_swin_missing = [key for key in missing if not key.startswith("backbone.swin_prior.")]
    if non_swin_missing or unexpected:
        raise RuntimeError(f"Checkpoint mismatch: non_swin_missing={non_swin_missing[:10]}, unexpected={unexpected[:10]}")
    device = torch.device("cuda")
    model = model.to(device).eval()
    lpips_model = lpips.LPIPS(net="alex").to(device).eval()
    torch.cuda.reset_peak_memory_stats()

    rows = []
    gt_cache: dict[str, Image.Image] = {}
    warmup_done = False
    for index, sample in enumerate(samples, start=1):
        started = time.perf_counter()
        width_height = (size[1], size[0])

        def load_resized(path: Path) -> torch.Tensor:
            image = Image.open(path).convert("RGB")
            if args.resize_method == "pil_bicubic":
                return pil_to_tensor(image.resize(width_height, Image.Resampling.BICUBIC))
            return F.interpolate(
                pil_to_tensor(image),
                size=size,
                mode="bilinear",
                align_corners=False,
            )

        tensors = [load_resized(sample[f"i{token}"]) for token in POLAR_ANGLES]
        stored_rgb_cpu = load_resized(sample["rgb"])
        scene = str(sample["scene"])
        if scene not in gt_cache:
            gt_cache[scene] = load_gt(sample["gt_scene"])
        if args.resize_method == "pil_bicubic":
            target_cpu = pil_to_tensor(
                gt_cache[scene].resize(width_height, Image.Resampling.BICUBIC)
            )
        else:
            target_cpu = F.interpolate(
                pil_to_tensor(gt_cache[scene]),
                size=size,
                mode="bilinear",
                align_corners=False,
            )
        decoded = time.perf_counter()

        mean4_cpu = sum(tensors) / 4.0
        polar_l_cpu = torch.cat([tensors[0], tensors[2]], dim=1)
        polar_r_cpu = torch.cat([tensors[1], tensors[3]], dim=1)
        if args.input_mode == "stored_rgb_repeat":
            mean4_cpu = stored_rgb_cpu
            polar_l_cpu = torch.cat([stored_rgb_cpu, stored_rgb_cpu], dim=1)
            polar_r_cpu = torch.cat([stored_rgb_cpu, stored_rgb_cpu], dim=1)
        elif args.input_mode == "mean4_repeat":
            polar_l_cpu = torch.cat([mean4_cpu, mean4_cpu], dim=1)
            polar_r_cpu = torch.cat([mean4_cpu, mean4_cpu], dim=1)
        elif args.input_mode == "zero_polar":
            polar_l_cpu = torch.zeros_like(polar_l_cpu)
            polar_r_cpu = torch.zeros_like(polar_r_cpu)
        elif args.input_mode == "illegal_pairing":
            polar_l_cpu = torch.cat([tensors[0], tensors[1]], dim=1)
            polar_r_cpu = torch.cat([tensors[2], tensors[3]], dim=1)
        elif args.input_mode == "one_pair":
            polar_l_cpu = torch.cat([tensors[0], tensors[2]], dim=1)
            polar_r_cpu = polar_l_cpu.clone()
        elif args.input_mode == "shuffle":
            donor = donor_by_key[(sample["scene"], sample["frame"])]
            donor_tensors = [load_resized(donor[f"i{token}"]) for token in POLAR_ANGLES]
            polar_l_cpu = torch.cat([donor_tensors[0], donor_tensors[2]], dim=1)
            polar_r_cpu = torch.cat([donor_tensors[1], donor_tensors[3]], dim=1)
        mean4 = mean4_cpu.to(device)
        polar_l = polar_l_cpu.to(device)
        polar_r = polar_r_cpu.to(device)
        target = target_cpu.to(device)
        stored_rgb = stored_rgb_cpu.to(device)
        torch.cuda.synchronize()
        transferred = time.perf_counter()

        context = torch.autocast("cuda", dtype=torch.bfloat16) if args.precision == "bf16" else torch.autocast("cuda", enabled=False)
        with torch.inference_mode(), context:
            outputs = model(mean4, polar_l, polar_r)
            prediction = outputs[0].clamp(0, 1)
            reflection = outputs[1].clamp(0, 1)
        torch.cuda.synchronize()
        computed = time.perf_counter()
        if not warmup_done:
            # The first measured row is retained but marked; summary timing excludes it.
            warmup_done = True

        row: dict[str, Any] = {
            "scene": scene,
            "capture_id": str(sample["frame"]),
            "source_rgb": str(sample["rgb"]),
            "decode_ms": (decoded - started) * 1000.0,
            "host_to_device_ms": (transferred - decoded) * 1000.0,
            "compute_ms": (computed - transferred) * 1000.0,
            "total_ms": (computed - started) * 1000.0,
            "timing_warmup": index == 1,
        }
        for prefix, tensor in (("dirs", prediction), ("stored_rgb", stored_rgb), ("mean4", mean4)):
            row.update({f"{prefix}_{key}": value for key, value in image_metrics(tensor, target, lpips_model).items()})
        rows.append(row)

        if args.output_images is not None:
            stem = f"{sample['frame']}"
            save_tensor(prediction, args.output_images / scene / f"{stem}_dirs.png")
            save_tensor(reflection, args.output_images / scene / f"{stem}_reflection.png")
        if index % 25 == 0 or index == len(samples):
            print(f"{index}/{len(samples)}", flush=True)

    metric_names = ("psnr", "ssim", "lpips", "ciede2000")
    summaries = {
        prefix: {metric: summarize(rows, prefix, metric, args.bootstrap_iterations) for metric in metric_names}
        for prefix in ("dirs", "stored_rgb", "mean4")
    }
    differences = {
        f"dirs_minus_{control}": {
            metric: summarize_difference(rows, "dirs", control, metric, args.bootstrap_iterations)
            for metric in metric_names
        }
        for control in ("stored_rgb", "mean4")
    }
    timed_rows = [row for row in rows if not row["timing_warmup"]]
    if not timed_rows:
        timed_rows = rows
    timing = {}
    for key in ("decode_ms", "host_to_device_ms", "compute_ms", "total_ms"):
        values = np.asarray([row[key] for row in timed_rows], dtype=np.float64)
        timing[key] = {
            "mean": float(values.mean()),
            "p50": float(np.percentile(values, 50)),
            "p95": float(np.percentile(values, 95)),
            "max": float(values.max()),
        }

    result = {
        "experiment": "dirs-polarized-official-polargb-evaluation-v1",
        "upstream": {
            "repository": "https://github.com/mingcv/DIRS",
            "revision": git_revision(repo),
            "checkpoint": str(args.checkpoint),
            "checkpoint_sha256": sha256(args.checkpoint),
            "swin_prior": str(args.swin),
            "swin_prior_sha256": sha256(args.swin),
            "checkpoint_missing_keys": len(missing),
            "checkpoint_missing_keys_note": "all missing keys belong to the separately loaded Swin prior",
            "checkpoint_unexpected_keys": len(unexpected),
        },
        "protocol": {
            "data_root": str(args.data_root),
            "scenes": scenes,
            "samples": len(rows),
            "resolution_hw": list(size),
            "short_side": args.short_side,
            "resize": (
                "PIL bicubic"
                if args.resize_method == "pil_bicubic"
                else "torch bilinear align_corners=False"
            )
            + "; dimensions rounded to lcm(divisor=12, model_stride=32)",
            "resize_method": args.resize_method,
            "input_unpolarized": "mean of four stored analyzer RGB images",
            "input_polar_l": "concat(I0,I90)",
            "input_polar_r": "concat(I45,I135)",
            "ground_truth": "scene RGB transmission GT",
            "precision": args.precision,
            "input_mode": args.input_mode,
            "bootstrap_iterations": args.bootstrap_iterations,
            "metric_domain": "float RGB [0,1] after common bicubic resize",
            "timing": "sequential four-file decode, pageable H2D, and CUDA-synchronized inference; first sample excluded",
        },
        "environment": {
            "gpu": torch.cuda.get_device_name(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "concurrent_gpu_processes": torch.cuda.list_gpu_processes(),
            "peak_process_gpu_memory_bytes": int(torch.cuda.max_memory_allocated()),
            "model_parameters": sum(parameter.numel() for parameter in model.parameters()),
        },
        "summaries": summaries,
        "paired_differences": differences,
        "timing": timing,
        "rows": rows,
        "claim_boundary": (
            "This is a local execution of the released polarized DIRS checkpoint on the public release test scenes. "
            "The release test has been inspected historically, the upstream paper reports a different PolarFree value, "
            "and non-full input modes are inference sensitivity diagnostics rather than matched retraining ablations."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"summaries": summaries, "timing": timing}, indent=2))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
