#!/usr/bin/env python3
"""Run the frozen MiT-B0 C0--C7 attribution matrix sequentially."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--mode", action="append")
    parser.add_argument("--seed", type=int, action="append")
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    modes = args.mode or [*config["modes"], *config.get("extra_control", {})]
    seeds = args.seed or [int(value) for value in config["seeds"]]
    script = Path(__file__).with_name("run_mit_b0_pilot.py")
    env = dict(os.environ)
    env.setdefault("HF_HOME", "/mnt/ssd/polycamera_offline/cache/huggingface")
    failures = []
    for mode in modes:
        for seed in seeds:
            run_dir = args.output_root / mode / f"seed_{seed}"
            result = run_dir / "result.json"
            if result.exists():
                print(f"skip complete {mode} seed={seed}", flush=True)
                continue
            run_dir.mkdir(parents=True, exist_ok=True)
            command = [
                sys.executable,
                str(script),
                "--config",
                str(args.config),
                "--metadata",
                str(args.metadata),
                "--split",
                str(args.split),
                "--root",
                str(args.root),
                "--mode",
                mode,
                "--seed",
                str(seed),
                "--run-dir",
                str(run_dir),
            ]
            print(f"start {mode} seed={seed}", flush=True)
            with (run_dir / "console.log").open("w", encoding="utf-8") as log:
                completed = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
            if completed.returncode:
                failures.append({"mode": mode, "seed": seed, "returncode": completed.returncode})
                print(f"FAILED {mode} seed={seed} code={completed.returncode}", flush=True)
            else:
                print(f"done {mode} seed={seed}", flush=True)
    summary = {
        "protocol": config["protocol"],
        "config": str(args.config),
        "modes": modes,
        "seeds": seeds,
        "failures": failures,
    }
    args.output_root.mkdir(parents=True, exist_ok=True)
    (args.output_root / "matrix_run_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if failures:
        raise SystemExit(f"{len(failures)} runs failed")


if __name__ == "__main__":
    main()
