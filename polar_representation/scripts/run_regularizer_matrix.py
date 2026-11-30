#!/usr/bin/env python3
"""Run generic and Stokes-rotation consistency controls with equal budget."""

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
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    script = Path(__file__).with_name("run_mit_b0_pilot.py")
    failures = []
    for regularizer in ("generic_noise", "stokes_rotation"):
        for seed in config["seeds"]:
            run_dir = args.output_root / regularizer / f"seed_{seed}"
            if (run_dir / "result.json").exists():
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
                "C5_qu",
                "--seed",
                str(seed),
                "--regularizer",
                regularizer,
                "--run-dir",
                str(run_dir),
            ]
            print(f"start {regularizer} seed={seed}", flush=True)
            with (run_dir / "console.log").open("w", encoding="utf-8") as log:
                completed = subprocess.run(command, env=os.environ, stdout=log, stderr=subprocess.STDOUT)
            if completed.returncode:
                failures.append({"regularizer": regularizer, "seed": seed, "code": completed.returncode})
            print(f"done {regularizer} seed={seed} code={completed.returncode}", flush=True)
    args.output_root.mkdir(parents=True, exist_ok=True)
    (args.output_root / "run_summary.json").write_text(
        json.dumps({"protocol": config["protocol"], "failures": failures}, indent=2) + "\n"
    )
    if failures:
        raise SystemExit(f"{len(failures)} regularizer runs failed")


if __name__ == "__main__":
    main()
