#!/usr/bin/env python3
"""Export one Speos XM3 result to text in an isolated COM process."""

from __future__ import annotations

import argparse
import csv
import gc
import io
from pathlib import Path
import subprocess
import time


def viewer_process_ids() -> set[int]:
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Xm3Viewer.exe", "/FO", "CSV", "/NH"],
        check=True,
        capture_output=True,
        text=True,
    )
    pids: set[int] = set()
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row) >= 2 and row[0].casefold() == "xm3viewer.exe":
            pids.add(int(row[1].replace(",", "")))
    return pids


def wait_for_owned_viewer_exit(pid: int, timeout_seconds: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while pid in viewer_process_ids() and time.monotonic() < deadline:
        time.sleep(0.05)
    if pid not in viewer_process_ids():
        return
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=True, capture_output=True)
    if pid in viewer_process_ids():
        raise RuntimeError(f"owned XM3 viewer process did not exit: {pid}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xm3", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    xm3_path = args.xm3.resolve()
    output_path = args.output.resolve()
    if not xm3_path.is_file():
        parser.error(f"XM3 input does not exist: {xm3_path}")
    if not output_path.parent.is_dir():
        parser.error(f"text output parent does not exist: {output_path.parent}")

    import comtypes
    import comtypes.client

    existing_pids = viewer_process_ids()
    viewer = comtypes.client.CreateObject("Xm3Viewer.Application261")
    viewer_pid_value = viewer.GetPID
    viewer_pid = int(viewer_pid_value() if callable(viewer_pid_value) else viewer_pid_value)
    if viewer_pid in existing_pids:
        del viewer
        gc.collect()
        raise RuntimeError("an existing XM3 viewer process is active; refusing to reuse or terminate it")
    viewer.OpenFile(str(xm3_path))
    viewer.Export(str(output_path))
    try:
        viewer.CloseFile()
    except Exception:
        pass
    finally:
        del viewer
        gc.collect()
        comtypes.CoUninitialize()
    wait_for_owned_viewer_exit(viewer_pid)
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("XM3 viewer did not produce a text result")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
