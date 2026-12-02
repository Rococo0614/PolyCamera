#!/usr/bin/env python3
"""Resume a large HTTP file with verified, immutable byte-range chunks."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from pathlib import Path
import re
import time

import requests


CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")


def ranges(start: int, total: int, chunk_size: int) -> list[tuple[int, int]]:
    return [
        (offset, min(offset + chunk_size, total) - 1)
        for offset in range(start, total, chunk_size)
    ]


def download_chunk(
    url: str,
    chunk_dir: Path,
    start: int,
    end: int,
    total: int,
    retries: int,
) -> Path:
    destination = chunk_dir / f"{start:012d}-{end:012d}.chunk"
    expected = end - start + 1
    if destination.is_file() and destination.stat().st_size == expected:
        return destination
    temporary = destination.with_suffix(".chunk.part")
    for attempt in range(1, retries + 1):
        have = temporary.stat().st_size if temporary.exists() else 0
        if have > expected:
            temporary.unlink()
            have = 0
        request_start = start + have
        try:
            with requests.get(
                url,
                headers={
                    "Range": f"bytes={request_start}-{end}",
                    "User-Agent": "Mozilla/5.0 PolyCamera verified range downloader",
                },
                stream=True,
                allow_redirects=True,
                timeout=(30, 180),
            ) as response:
                response.raise_for_status()
                match = CONTENT_RANGE.fullmatch(response.headers.get("Content-Range", ""))
                observed = tuple(int(value) for value in match.groups()) if match else None
                required = (request_start, end, total)
                if response.status_code != 206 or observed != required:
                    raise IOError(
                        f"server did not honor range {required}: "
                        f"status={response.status_code}, content-range={observed}"
                    )
                with temporary.open("ab" if have else "wb") as handle:
                    for block in response.iter_content(4 << 20):
                        if block:
                            handle.write(block)
            if temporary.stat().st_size != expected:
                raise IOError(
                    f"chunk length {temporary.stat().st_size} != {expected}"
                )
            temporary.replace(destination)
            return destination
        except (requests.RequestException, OSError) as error:
            if attempt == retries:
                raise RuntimeError(
                    f"failed range {start}-{end} after {retries} attempts: {error}"
                ) from error
            time.sleep(min(2**attempt, 30))
    raise AssertionError("unreachable")


def copy_and_hash(source: Path, output, digest: hashlib._Hash) -> int:
    written = 0
    with source.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            output.write(block)
            digest.update(block)
            written += len(block)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-bytes", type=int, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--chunk-size-mib", type=int, default=512)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--retries", type=int, default=20)
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    prefix_size = args.output.stat().st_size if args.output.exists() else 0
    if prefix_size > args.expected_bytes:
        raise RuntimeError(
            f"existing prefix {prefix_size} exceeds expected {args.expected_bytes}"
        )
    chunk_dir = args.output.parent / f".{args.output.name}.range-chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    plan = ranges(
        prefix_size, args.expected_bytes, args.chunk_size_mib * (1 << 20)
    )
    completed: dict[tuple[int, int], Path] = {}
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(
                download_chunk,
                args.url,
                chunk_dir,
                start,
                end,
                args.expected_bytes,
                args.retries,
            ): (start, end)
            for start, end in plan
        }
        for index, future in enumerate(as_completed(futures), start=1):
            byte_range = futures[future]
            completed[byte_range] = future.result()
            print(
                f"chunk {index}/{len(plan)} {byte_range[0]}-{byte_range[1]}",
                flush=True,
            )

    assembled = args.output.with_name(args.output.name + ".assembled")
    digest = hashlib.sha256()
    written = 0
    with assembled.open("wb") as output:
        if prefix_size:
            written += copy_and_hash(args.output, output, digest)
        for byte_range in sorted(completed):
            written += copy_and_hash(completed[byte_range], output, digest)
        output.flush()
    observed_sha256 = digest.hexdigest()
    if written != args.expected_bytes or assembled.stat().st_size != args.expected_bytes:
        raise RuntimeError(
            f"assembled bytes {written}/{assembled.stat().st_size} != {args.expected_bytes}"
        )
    if observed_sha256.lower() != args.expected_sha256.lower():
        raise RuntimeError(
            f"SHA-256 {observed_sha256} != {args.expected_sha256}; "
            "original prefix and chunks are preserved"
        )
    assembled.replace(args.output)
    for path in completed.values():
        path.unlink()
    for path in chunk_dir.glob("*.part"):
        path.unlink()
    chunk_dir.rmdir()
    print(f"verified {args.output} {written} bytes sha256={observed_sha256}")


if __name__ == "__main__":
    main()
