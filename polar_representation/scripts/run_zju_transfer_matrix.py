#!/usr/bin/env python3
"""Run matched frozen-encoder ZJU transfer heads for selected source modes."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--mode", action="append", default=None)
    parser.add_argument("--random-adapter-mode", action="append", default=None)
    parser.add_argument("--no-adapter-mode", action="append", default=None)
    parser.add_argument("--steps", type=int, default=600)
    parser.add_argument("--development-date", default="20200609")
    parser.add_argument("--validation-short-side", type=int, default=512)
    parser.add_argument("--validation-interval", type=int, default=100)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    modes = args.mode or ["C0_s0", "C1_repeat", "C5_qu", "C6_raw4", "C7_dolp_cossin"]
    random_adapter_modes = args.random_adapter_mode or []
    no_adapter_modes = args.no_adapter_mode or []
    script = Path(__file__).with_name("run_zju_frozen_transfer.py")
    failures = []
    jobs = [(mode, "source", mode) for mode in modes]
    jobs.extend((mode, "random_adapter", f"{mode}_random_adapter") for mode in random_adapter_modes)
    jobs.extend(
        (
            mode,
            "no_adapter",
            "ImageNet_no_adapter" if mode == "C0_s0" else f"{mode}_no_adapter",
        )
        for mode in no_adapter_modes
    )
    for mode, initialization, output_name in jobs:
        for source_result in sorted((args.source_root / mode).glob("seed_*/result.json")):
            source = json.loads(source_result.read_text(encoding="utf-8"))
            seed = int(source["seed"])
            output = args.output_root / output_name / f"seed_{seed}"
            if (output / "result.json").exists():
                print(f"skip {output_name} seed={seed}")
                continue
            output.mkdir(parents=True, exist_ok=True)
            command = [
                sys.executable,
                str(script),
                "--checkpoint",
                str(source["selected_checkpoint"]["path"]),
                "--mode",
                mode,
                "--manifest",
                str(args.manifest),
                "--root",
                str(args.root),
                "--output-dir",
                str(output),
                "--seed",
                str(seed),
                "--steps",
                str(args.steps),
                "--development-date",
                args.development_date,
                "--validation-short-side",
                str(args.validation_short_side),
                "--validation-interval",
                str(args.validation_interval),
                "--workers",
                str(args.workers),
                "--encoder-initialization",
                initialization,
            ]
            print(f"start {output_name} seed={seed}", flush=True)
            with (output / "console.log").open("w", encoding="utf-8") as log:
                completed = subprocess.run(command, env=os.environ, stdout=log, stderr=subprocess.STDOUT)
            if completed.returncode:
                failures.append({"mode": output_name, "seed": seed, "returncode": completed.returncode})
            print(f"done {output_name} seed={seed} code={completed.returncode}", flush=True)
    args.output_root.mkdir(parents=True, exist_ok=True)
    (args.output_root / "run_summary.json").write_text(
        json.dumps(
            {
                "modes": modes,
                "random_adapter_modes": random_adapter_modes,
                "no_adapter_modes": no_adapter_modes,
                "steps": args.steps,
                "development_date": args.development_date,
                "failures": failures,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    if failures:
        raise SystemExit(f"{len(failures)} transfer runs failed")


if __name__ == "__main__":
    main()
