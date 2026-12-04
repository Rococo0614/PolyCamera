#!/usr/bin/env python3
"""Run the frozen ICCV-2025 generic-central implementation on synthetic data."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess

import cv2
import numpy as np
from scipy.io import savemat
import yaml

from polrep.geometry import depth_to_normals, normalize_normals


def make_surface(size: int) -> tuple[np.ndarray, np.ndarray]:
    y, x = np.mgrid[:size, :size]
    xn = (x - (size - 1) / 2.0) / size
    yn = (y - (size - 1) / 2.0) / size
    depth = 0.8 + 0.03 * xn - 0.02 * yn
    k = np.array(
        [[120.0, 0.0, (size - 1) / 2], [0.0, 120.0, (size - 1) / 2], [0.0, 0.0, 1.0]]
    )
    return depth, k


def perturb(normal: np.ndarray, sigma_deg: float, rng: np.random.Generator) -> np.ndarray:
    if sigma_deg == 0:
        return normal.copy()
    noise = rng.normal(0.0, np.deg2rad(sigma_deg), normal.shape)
    noise -= np.sum(noise * normal, axis=-1, keepdims=True) * normal
    return normalize_normals(normal + noise)


def write_dataset(root: Path, depth: np.ndarray, normal_internal: np.ndarray, k: np.ndarray) -> None:
    (root / "normals/bear").mkdir(parents=True, exist_ok=True)
    (root / "depth_gt").mkdir(parents=True, exist_ok=True)
    (root / "pmsData/bearPNG").mkdir(parents=True, exist_ok=True)
    mask = np.full(depth.shape, 255, dtype=np.uint8)
    mask[:2, :] = 0
    mask[-2:, :] = 0
    mask[:, :2] = 0
    mask[:, -2:] = 0
    cv2.imwrite(str(root / "normals/bear/mask.png"), mask)
    np.savetxt(root / "normals/bear/K.txt", k)
    savemat(root / "depth_gt/bear_gt.mat", {"depth_gt": depth})
    # The official adapter flips y/z and expects visible normals to satisfy
    # n dot viewing_ray < 0.  Our synthetic normals point along +z.
    normal_file = normal_internal * np.array([-1.0, 1.0, 1.0])
    savemat(root / "pmsData/bearPNG/Normal_gt.mat", {"Normal_gt": normal_file})


def write_compatibility(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyvista.py").write_text(
        "from pathlib import Path\n"
        "class PolyData:\n"
        "    def __init__(self, *args, **kwargs): pass\n"
        "    def save(self, path, binary=False): Path(path).write_text('mesh suppressed by audit wrapper\\n')\n",
        encoding="utf-8",
    )
    (root / "sitecustomize.py").write_text(
        "import scipy.sparse.linalg as _l\n"
        "_cg = _l.cg\n"
        "def cg(A, b, *args, tol=None, **kwargs):\n"
        "    if tol is not None and 'rtol' not in kwargs: kwargs['rtol'] = tol\n"
        "    return _cg(A, b, *args, **kwargs)\n"
        "_l.cg = cg\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--python-deps", type=Path, required=True)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--size", type=int, default=48)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    depth, k = make_surface(args.size)
    normal = depth_to_normals(depth, k)
    compatibility = args.run_root / "compatibility"
    write_compatibility(compatibility)
    rows = []
    revision = subprocess.check_output(
        ["git", "-C", str(args.repo), "rev-parse", "HEAD"], text=True
    ).strip()
    for sigma in (0.0, 5.0):
        case = f"tilted_plane_noise_{sigma:g}deg"
        data_root = args.run_root / case / "data"
        output_root = args.run_root / case / "output"
        write_dataset(data_root, depth, perturb(normal, sigma, rng), k)
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(
            [str(compatibility), str(args.repo), str(args.python_deps), existing]
        )
        command = [
            str(args.python),
            str(args.repo / "main.py"),
            "--data-dir",
            str(data_root),
            "--dataset-type",
            "diligent",
            "--obj-name",
            "bear",
            "--num-shifts",
            "4",
            "--lambda-m",
            "0.5",
            "--normal-type",
            "gt",
            "--q-beta",
            "50",
            "--rho-beta",
            "0.25",
            "--gamma-type",
            "ours",
            "--w-b-to-a-outlier-th",
            "1.1",
            "--num-ms",
            "15",
            "--max-iter",
            "150",
            "--output-folder",
            str(output_root),
        ]
        subprocess.run(command, env=env, check=True)
        configs = sorted(output_root.rglob("config.yaml"))
        if len(configs) != 1:
            raise RuntimeError(f"Expected one official config for {case}, found {configs}")
        result = yaml.safe_load(configs[0].read_text(encoding="utf-8"))
        rows.append(
            {
                "case": case,
                "normal_noise_deg": sigma,
                "made_official_generic_central": float(result["made_ours"]),
                "made_official_bini_from_same_runner": float(result["made_bini"]),
                "official_config": str(configs[0]),
            }
        )
    result = {
        "experiment": "generic-central-official-synthetic-smoke-v1",
        "repository": str(args.repo),
        "repository_revision": revision,
        "size": [args.size, args.size],
        "rows": rows,
        "claim_boundary": (
            "Frozen official code is run through a compatibility wrapper on one synthetic tilted plane. MADE is the official scale-aligned metric. "
            "This smoke establishes executable integration only and is not a full public-benchmark reproduction."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
