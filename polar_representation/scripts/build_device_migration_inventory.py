#!/usr/bin/env python3
"""Build a machine-readable size/file inventory for device migration."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def inventory(path: Path) -> dict[str, int | str | bool]:
    if not path.exists():
        return {"exists": False, "bytes": 0, "files": 0, "path": str(path)}
    if path.is_file():
        return {"exists": True, "bytes": path.stat().st_size, "files": 1, "path": str(path)}
    total = 0
    files = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
                files += 1
            except FileNotFoundError:
                pass
    return {"exists": True, "bytes": total, "files": files, "path": str(path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ssd-root", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    root = args.ssd_root or Path(config["ssd_root"])
    tiers = {}
    for tier, entries in config["tiers"].items():
        rows = []
        for entry in entries:
            measured = inventory(root / entry["path"])
            rows.append({**entry, **measured})
        tiers[tier] = {
            "rows": rows,
            "existing_bytes": sum(row["bytes"] for row in rows if row["exists"]),
            "existing_files": sum(row["files"] for row in rows if row["exists"]),
        }
    result = {
        "protocol": config["protocol"],
        "git_commit": config["git_commit"],
        "ssd_root": str(root),
        "tiers": tiers,
        "new_device_required_directories": config["new_device_required_directories"],
        "boundary": config["boundary"],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for tier, details in tiers.items():
        print(tier, f"{details['existing_bytes'] / 2**30:.2f} GiB", details["existing_files"], "files")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
