#!/usr/bin/env python3
"""Verify the local PySpeos 2026 R1 client and optionally smoke-test RPC."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import warnings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--launch-rpc",
        action="store_true",
        help="Launch and close a local Speos RPC server after checking imports.",
    )
    args = parser.parse_args()

    warnings.filterwarnings("ignore", message="Preview unsupported without")
    try:
        import ansys.speos.core as core
        from ansys.speos.core import launcher
        from ansys.speos.core.speos import DEFAULT_VERSION
    except Exception as exc:  # pragma: no cover - depends on workstation install
        print(f"FAIL: PySpeos import failed: {exc}", file=sys.stderr)
        return 1

    install_dir = Path(launcher.retrieve_speos_install_dir(version="261"))
    rpc_exe = install_dir / "SpeosRPC_Server.exe"
    report: dict[str, object] = {
        "pyspeos_version": core.__version__,
        "default_version": str(DEFAULT_VERSION),
        "default_port": str(launcher.DEFAULT_PORT),
        "install_dir": str(install_dir),
        "rpc_executable_exists": rpc_exe.is_file(),
        "rpc_smoke_test": "not_requested",
    }

    failures = []
    if core.__version__ != "0.10.0":
        failures.append(f"expected ansys-speos-core 0.10.0, got {core.__version__}")
    if str(DEFAULT_VERSION) != "261":
        failures.append(f"expected default release 261, got {DEFAULT_VERSION}")
    if not rpc_exe.is_file():
        failures.append(f"missing RPC executable: {rpc_exe}")

    if args.launch_rpc and not failures:
        client = None
        try:
            client = launcher.launch_local_speos_rpc_server(version="261")
            report["rpc_smoke_test"] = "passed"
        except Exception as exc:  # pragma: no cover - requires licensed install
            report["rpc_smoke_test"] = f"failed: {exc}"
            failures.append("RPC launch/connect failed")
        finally:
            if client is not None:
                client.close()

    print(json.dumps(report, indent=2))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
