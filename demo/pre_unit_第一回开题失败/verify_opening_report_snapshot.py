#!/usr/bin/env python3
"""Verify the checked-in opening-report release artifacts against their manifest."""

from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import xml.etree.ElementTree as ET
from zipfile import ZipFile


WORKSPACE = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = Path(__file__).resolve().with_name("opening_report_v2_build.json")
EXPECTED_ARTIFACTS = {
    "markdown": "demo/pre_unit/紧凑偏振三维开题报告-v2.md",
    "docx": "demo/pre_unit/紧凑偏振三维开题报告-v2.docx",
    "pdf": "demo/pre_unit/紧凑偏振三维开题报告-v2.pdf",
    "route_figure": "demo/pre_unit/images/opening_report_v2_route.png",
    "reference_template": "demo/pre_unit/opening_report_reference_v2.docx",
}
CP = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
DC = "{http://purl.org/dc/elements/1.1/}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def text_sha256(path: Path) -> str:
    data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def verify_docx_package(path: Path, data: bytes | None = None) -> tuple[int, int, int]:
    with ZipFile(path if data is None else BytesIO(data)) as archive:
        corrupt = archive.testzip()
        if corrupt:
            raise RuntimeError(f"Corrupt DOCX member in {path}: {corrupt}")
        core = ET.fromstring(archive.read("docProps/core.xml"))
        for tag in (DC + "creator", CP + "lastModifiedBy"):
            value = core.find(tag)
            if value is None or value.text != "PolyCamera":
                raise RuntimeError(f"Unsanitized DOCX metadata in {path}: {tag}")
        if "docProps/custom.xml" in archive.namelist():
            custom = ET.fromstring(archive.read("docProps/custom.xml"))
            if list(custom):
                raise RuntimeError(f"Custom DOCX metadata was not removed from {path}")
        application = ET.fromstring(archive.read("docProps/app.xml"))
        pages = next((item.text for item in application if item.tag.rsplit("}", 1)[-1] == "Pages"), None)
        if pages is None or not pages.isdigit():
            raise RuntimeError(f"DOCX page count is missing from {path}")
        document = ET.fromstring(archive.read("word/document.xml"))
        equation_count = sum(1 for _ in document.iter(M + "oMath"))
        toc_count = sum(1 for item in document.iter(W + "instrText") if re.search(r"\bTOC\b", item.text or ""))
        return int(pages), equation_count, toc_count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--revision", help="Verify artifacts from a full Git commit SHA instead of the working tree")
    args = parser.parse_args()
    manifest_path = args.manifest.resolve(strict=True)
    if not manifest_path.is_relative_to(WORKSPACE) or manifest_path.suffix != ".json":
        parser.error("The manifest must be an existing repository JSON file")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    revision = args.revision or manifest.get("artifact_revision")
    if revision is not None:
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            parser.error("The artifact revision must be a full lowercase Git commit SHA")
        print(f"Verifying historical release artifacts from {revision}")
    artifacts = manifest.get("artifacts")
    metadata = manifest.get("build_metadata")
    if (manifest.get("schema_version") != 1 or not isinstance(artifacts, dict)
            or set(artifacts) != set(EXPECTED_ARTIFACTS) or not isinstance(metadata, dict)):
        raise ValueError("Unexpected opening-report manifest schema")
    required_metadata = {"platform", "python", "pandoc", "office_backend", "page_count",
                         "native_word_equation_count", "equation_roundtrip", "document_fonts"}
    if not required_metadata.issubset(metadata):
        raise ValueError("The manifest is missing required build metadata")
    if type(metadata.get("page_count")) is not int or metadata["page_count"] <= 0:
        raise ValueError("The manifest must record a positive page count")
    if type(metadata.get("native_word_equation_count")) is not int or metadata["native_word_equation_count"] <= 0:
        raise ValueError("The manifest must record a positive native Word equation count")
    for key in ("platform", "python", "pandoc", "office_backend", "equation_roundtrip"):
        if not isinstance(metadata[key], str) or not metadata[key].strip():
            raise ValueError(f"The manifest build metadata is missing {key}")
    if not isinstance(metadata["document_fonts"], dict) or not metadata["document_fonts"]:
        raise ValueError("The manifest must record document font versions")
    if metadata["office_backend"] == "Microsoft Word COM":
        for key in ("microsoft_word", "winword_file_version"):
            if not isinstance(metadata.get(key), str) or not metadata[key].strip():
                raise ValueError(f"The manifest Word build metadata is missing {key}")
    resolved_paths = set()
    for name, expected_path in EXPECTED_ARTIFACTS.items():
        record = artifacts[name]
        if not isinstance(record, dict) or record.get("path") != expected_path:
            raise ValueError(f"Unexpected artifact record for {name}")
        relative = PurePosixPath(record["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid artifact path for {name}")
        path = WORKSPACE.joinpath(*relative.parts).resolve(strict=revision is None)
        if not path.is_relative_to(WORKSPACE) or (revision is None and not path.is_file()):
            raise ValueError(f"Artifact escapes the workspace: {name}")
        if path in resolved_paths:
            raise ValueError(f"Duplicate artifact path: {path}")
        resolved_paths.add(path)
        mode = record.get("hash_mode", "raw")
        expected_mode = "canonical_lf" if name == "markdown" else "raw"
        if mode != expected_mode:
            raise ValueError(f"Unexpected hash mode for {name}: {mode}")
        data = None
        if revision is None:
            actual = text_sha256(path) if mode == "canonical_lf" else sha256(path)
        else:
            data = subprocess.run(
                ["git", "show", f"{revision}:{relative.as_posix()}"], cwd=WORKSPACE,
                check=True, capture_output=True, timeout=120,
            ).stdout
            hashed = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n") if mode == "canonical_lf" else data
            actual = hashlib.sha256(hashed).hexdigest()
        expected = record.get("sha256", "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"Invalid SHA-256 for {name}")
        if actual != expected:
            raise RuntimeError(f"SHA-256 mismatch for {name}: expected {expected}, got {actual}")
        print(f"verified {name} ({mode}): {actual}")
        if name in {"docx", "reference_template"}:
            pages, equations, tocs = verify_docx_package(path, data)
            if name == "docx":
                if pages != metadata["page_count"]:
                    raise RuntimeError(f"DOCX page count mismatch: manifest {metadata['page_count']}, file {pages}")
                if equations != metadata["native_word_equation_count"]:
                    raise RuntimeError(
                        "DOCX equation count mismatch: "
                        f"manifest {metadata['native_word_equation_count']}, file {equations}"
                    )
                if tocs != 1:
                    raise RuntimeError(f"The report must contain one TOC field, found {tocs}")


if __name__ == "__main__":
    main()
