#!/usr/bin/env python3
"""Download and hash the public UMPD v1 file tree from ScienceDB."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import parse_qs, unquote, urlparse

import requests


DATASET_ID = "cf5835b1b5c8413b9abd81e175f85814"
EXPECTED_TOTAL_BYTES = 7_869_206_747


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def discover_urls(dataset_id: str, version: str) -> list[str]:
    endpoint = "https://www.scidb.cn/api/gin-sdb-filetree/getAllUrl"
    response = requests.get(
        endpoint,
        params={
            "dataSetId": dataset_id,
            "type": "dataset",
            "version": version,
            "global": "en",
        },
        headers={"User-Agent": "Mozilla/5.0 PolyCamera academic dataset audit"},
        timeout=120,
    )
    response.raise_for_status()
    urls = [line.strip() for line in response.text.splitlines() if line.strip()]
    if not urls:
        raise RuntimeError("ScienceDB returned an empty UMPD file list")
    return urls


def relative_path(url: str, version: str) -> Path:
    query = parse_qs(urlparse(url).query)
    remote = unquote(query["path"][0]).lstrip("/")
    prefix = f"{version}/"
    if not remote.startswith(prefix):
        raise ValueError(f"Unexpected ScienceDB path: {remote}")
    return Path(remote[len(prefix) :])


def download_one(url: str, destination: Path, retries: int) -> dict[str, object]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Files are published atomically below by replacing a .part path only after
    # the HTTP response has completed and passed its length check. A final path
    # left by an earlier invocation is therefore safe to reuse and hash; without
    # this branch every resume would redownload the complete 7.87 GB release.
    if destination.is_file():
        return {
            "path": str(destination),
            "bytes": destination.stat().st_size,
            "sha256": sha256(destination),
            "source_url": url,
            "reused_existing": True,
        }
    temporary = destination.with_suffix(destination.suffix + ".part")
    headers = {"User-Agent": "Mozilla/5.0 PolyCamera academic dataset audit"}
    for attempt in range(1, retries + 1):
        existing = temporary.stat().st_size if temporary.exists() else 0
        request_headers = dict(headers)
        if existing:
            request_headers["Range"] = f"bytes={existing}-"
        try:
            with requests.get(
                url,
                headers=request_headers,
                stream=True,
                timeout=(30, 180),
            ) as response:
                if response.status_code == 416 and temporary.exists():
                    temporary.replace(destination)
                    break
                response.raise_for_status()
                if existing and response.status_code != 206:
                    temporary.unlink(missing_ok=True)
                    existing = 0
                mode = "ab" if existing and response.status_code == 206 else "wb"
                with temporary.open(mode) as output:
                    for block in response.iter_content(1 << 20):
                        if block:
                            output.write(block)
                expected_part = response.headers.get("Content-Length")
                if expected_part is not None:
                    expected_total = int(expected_part) + (existing if response.status_code == 206 else 0)
                    if temporary.stat().st_size != expected_total:
                        raise IOError(
                            f"size mismatch {temporary.stat().st_size} != {expected_total}"
                        )
                temporary.replace(destination)
                break
        except (requests.RequestException, OSError) as error:
            if attempt == retries:
                raise RuntimeError(f"Failed {destination}: {error}") from error
            time.sleep(min(2**attempt, 30))
    return {
        "path": str(destination),
        "bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "source_url": url,
        "reused_existing": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--dataset-id", default=DATASET_ID)
    parser.add_argument("--version", default="V1")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--retries", type=int, default=8)
    parser.add_argument("--expected-total-bytes", type=int, default=EXPECTED_TOTAL_BYTES)
    args = parser.parse_args()

    urls = discover_urls(args.dataset_id, args.version)
    args.output_root.mkdir(parents=True, exist_ok=True)
    (args.output_root / "source_urls.txt").write_text("\n".join(urls) + "\n", encoding="utf-8")
    jobs = [(url, args.output_root / relative_path(url, args.version)) for url in urls]
    started = time.time()
    rows = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(download_one, url, path, args.retries): path
            for url, path in jobs
        }
        for index, future in enumerate(as_completed(futures), start=1):
            row = future.result()
            rows.append(row)
            print(
                f"{index}/{len(futures)} {Path(row['path']).relative_to(args.output_root)} "
                f"{int(row['bytes']) / 1e6:.1f} MB",
                flush=True,
            )

    rows.sort(key=lambda row: str(row["path"]))
    total_bytes = sum(int(row["bytes"]) for row in rows)
    if args.expected_total_bytes and total_bytes != args.expected_total_bytes:
        raise RuntimeError(
            f"Downloaded bytes {total_bytes} do not match ScienceDB metadata "
            f"{args.expected_total_bytes}"
        )
    manifest = {
        "dataset": "UMPD v1",
        "dataset_id": args.dataset_id,
        "version": args.version,
        "doi": "10.57760/sciencedb.019z3",
        "license": "CC BY 4.0",
        "expected_total_bytes": args.expected_total_bytes,
        "files": len(rows),
        "downloaded_total_bytes": total_bytes,
        "wall_seconds": time.time() - started,
        "rows": rows,
    }
    (args.output_root / "download_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output_root / 'download_manifest.json'}")


if __name__ == "__main__":
    main()
