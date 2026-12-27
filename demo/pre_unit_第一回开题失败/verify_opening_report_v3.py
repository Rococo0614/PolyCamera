#!/usr/bin/env python3
"""Audit the complete v3 source, preserved inputs, and actual Word/PDF export."""

from __future__ import annotations

import argparse
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import statistics
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from opening_normal_evidence import NORMAL_SNAPSHOT_SHA256, load_normal_evidence


ROOT = Path(__file__).resolve().parents[2]
REPORT = (ROOT / "demo/pre_unit").resolve(strict=True)
ASSETS = (REPORT / "images/opening_v3").resolve(strict=True)
TEMP = Path(os.environ.get("POLYCAMERA_REPORT_TEMP", tempfile.gettempdir())).expanduser().resolve(strict=True)
OFFLINE = Path(os.environ.get("POLYCAMERA_OFFLINE_ROOT", "/mnt/ssd/polycamera_offline")).expanduser().resolve()
ARCHIVED_OFFLINE = PurePosixPath("/mnt/ssd/polycamera_offline")
INPUT_REVISION = "1aa6895e861a30096cfb92c9b04bd4a8c5171279"
V3_SOURCE_REVISION = "49b8acd63ca71353389f33c47749d18659704e0a"
HISTORICAL_REVISION = "ee664daf088ec3efd173bc2a40661e63f96d3aa5"
STEM = "开题报告_v3_对照实验版"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
CHAPTERS = ["选题背景、意义", "国内外研究动态综述", "课题研究内容与方案", "已经完成的研究工作", "论文工作的总体安排"]
INPUTS = ["开题报告_v3.docx", "硕士生选题报告样稿-202111修订(2025).docx", "紧凑偏振三维开题报告-v2.md", "紧凑偏振三维开题报告-v2.docx", "紧凑偏振三维开题报告-v2.pdf"]
TEXT_HASH_SUFFIXES = {".csv", ".json", ".md", ".py", ".svg", ".txt", ".yaml", ".yml"}


def inside(path: Path, parent: Path = ROOT) -> Path:
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(parent):
        raise ValueError(f"Path outside allowed parent: {resolved}")
    return resolved


def digest(path: Path, parent: Path = ROOT) -> str:
    resolved = inside(path, parent)
    data = resolved.read_bytes()
    if resolved.suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return sha256(data).hexdigest()


def git_blob(name: str, revision: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Evidence revision must be a full lowercase Git commit SHA")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Invalid historical evidence path: {name}")
    if name not in {"demo/pre_unit/" + item for item in ARCHIVED_INPUTS}:
        inside(ROOT.joinpath(*relative.parts))
    return subprocess.run(["git", "show", f"{revision}:{relative.as_posix()}"],
                          cwd=ROOT, check=True, capture_output=True, timeout=120).stdout


ARCHIVED_INPUTS = {"开题报告_v3.docx", "opening_report_v3_chapter1.md", "opening_report_v3_body.md",
                   "紧凑偏振三维开题报告-v2.md", "紧凑偏振三维开题报告-v2.docx", "紧凑偏振三维开题报告-v2.pdf"}


def report_input(name: str) -> bytes:
    # The literature branch removed redundant editions after publishing the full v3.
    path = REPORT / name
    if name in ARCHIVED_INPUTS and not path.exists():
        return git_blob("demo/pre_unit/" + name, V3_SOURCE_REVISION)
    data = inside(path, REPORT).read_bytes()
    return data.replace(b"\r\n", b"\n") if path.suffix in TEXT_HASH_SUFFIXES else data


def checkpoint_location(recorded: str) -> Path:
    archived = PurePosixPath(recorded)
    if not archived.is_absolute() or not archived.is_relative_to(ARCHIVED_OFFLINE):
        raise ValueError(f"Checkpoint path is outside the archived offline root: {recorded}")
    relative = archived.relative_to(ARCHIVED_OFFLINE)
    if ".." in relative.parts:
        raise ValueError(f"Invalid checkpoint path: {recorded}")
    candidate = OFFLINE.joinpath(*relative.parts).resolve()
    if not candidate.is_relative_to(OFFLINE):
        raise ValueError(f"Checkpoint path escapes POLYCAMERA_OFFLINE_ROOT: {recorded}")
    return candidate


def load(path: Path) -> dict:
    return json.loads(inside(path).read_text(encoding="utf-8"))


def find_pandoc() -> str:
    executable = shutil.which("pandoc")
    if executable:
        return executable
    if os.name == "nt":
        for candidate in (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Pandoc/pandoc.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Pandoc/pandoc.exe",
        ):
            if candidate.is_file():
                return str(candidate)
    raise RuntimeError("pandoc must be available")


def find_pdf_tool(name: str) -> str:
    executable = shutil.which(name)
    if executable:
        return executable
    if os.name == "nt":
        packages = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Packages"
        pattern = f"oschwartz10612.Poppler_*/poppler-*/Library/bin/{name}.exe"
        candidates = sorted(packages.glob(pattern), reverse=True)
        if candidates:
            return str(candidates[0])
    raise RuntimeError(f"{name} must be available from Poppler")


def compact(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def word_text(element: ET.Element) -> str:
    return "".join(item.text or "" for item in element.iter(W + "t"))


def visible_text(element: ET.Element) -> str:
    if element.tag == W + "t":
        return element.text or ""
    if element.tag == M + "oMath":
        # Captions need the visible glyphs, not structural equation signatures.
        return "".join(item.text or "" for item in element.iter(M + "t"))
    return "".join(visible_text(child) for child in element)


def expand(group: str) -> list[int]:
    numbers = []
    for item in group.split(","):
        bounds = [int(value) for value in item.split("-")]
        assert len(bounds) <= 2 and bounds[0] <= bounds[-1]
        numbers.extend(range(bounds[0], bounds[-1] + 1))
    return numbers


def captions(text: str, prefix: str) -> list[tuple[int, int]]:
    result = [(int(chapter), int(number)) for chapter, number in re.findall(rf"^\s*{prefix}(\d+)-(\d+)\s", text, re.M)]
    grouped = defaultdict(list)
    for chapter, number in result:
        grouped[chapter].append(number)
    for chapter, numbers in grouped.items():
        assert numbers == list(range(1, len(numbers) + 1)), (prefix, chapter, numbers)
    return result


def snapshot_inputs(manifest: dict) -> dict:
    current = {name: sha256(report_input(name)).hexdigest() for name in INPUTS}
    revision = manifest.get("protected_input_revision", INPUT_REVISION)
    expected = {name: sha256(git_blob("demo/pre_unit/" + name, revision)).hexdigest() for name in INPUTS}
    assert current == expected, "An original input changed after the pre-integration commit"
    if "protected_input_sha256" in manifest:
        assert expected == manifest["protected_input_sha256"], "Protected-input manifest changed"
    return current


def first_chapter_check(markdown: str, manifest: dict) -> dict:
    record = manifest["first_chapter"]
    source = report_input(record["source"]).decode("utf-8")
    original = source.split("# 选题背景、意义\n", 1)[1]
    actual = markdown.split("# 选题背景、意义\n", 1)[1].split("# 国内外研究动态综述\n", 1)[0]

    def prose(text: str) -> str:
        text = re.sub(r"\[[\d,\s-]+\]", "", text)
        return compact(text)

    if "background_revision" in manifest:
        background, actual = actual.split("## 选题及意义\n", 1)
        original = original.split("## 选题及意义\n", 1)[1]
        assert sha256(background.lstrip().encode()).hexdigest() == manifest["background_revision"]["background_sha256"]
        if "significance_sha256" in record:
            assert sha256(actual.strip().encode()).hexdigest() == record["significance_sha256"]
            directions = re.findall(r"^\*\*（[一二三]）(.+?)。\*\*", actual, re.M)
            assert directions == record["research_directions"]
            return {
                "source": STEM + ".md",
                "background_preserved": True,
                "significance_verified": True,
                "research_direction_order": directions,
            }
        assert actual.strip() == original.strip(), "The significance section changed during the background revision"
    assert prose(actual) == prose(original), "The preserved chapter text differs from its editable source"
    mapping = {int(old): new for old, new in manifest["reference_mapping_old_to_new"].items()}
    source_citations = re.findall(r"\[([\d,\s-]+)\]", original)
    actual_citations = re.findall(r"\[([\d,\s-]+)\]", actual)
    assert len(source_citations) == len(actual_citations)
    for old, new in zip(source_citations, actual_citations):
        assert sorted({mapping[number] for number in expand(old)}) == expand(new), (old, new)
    directions = ["共享偏振表征与跨任务复用", "偏振信息前处理与物理引导", "可控偏振照明"]
    positions = [actual.index(direction) for direction in directions]
    assert positions == sorted(positions)
    return {
        "editable_source_preserved": True,
        "source": record["source"],
        "citation_groups_checked": len(actual_citations),
        "research_direction_order": directions,
    }


def source_checks() -> tuple[dict, list[str], dict]:
    manifest = load(ASSETS / "manifest.json")
    inputs = snapshot_inputs(manifest)
    markdown = inside(REPORT / (STEM + ".md")).read_text(encoding="utf-8")
    first = manifest["first_chapter"]
    assert sha256(report_input(first["source"])).hexdigest() == first["source_sha256"]
    assert sha256(report_input(first["archived_input"])).hexdigest() == first["archived_input_sha256"]
    assert digest(REPORT / (STEM + ".md")) == manifest["markdown_sha256"]
    headings = re.findall(r"^# (.+)$", markdown, re.M)
    assert headings == CHAPTERS + ["参考文献 {.unnumbered}"], headings
    assert not re.search(r"静电纺丝|纳米纤维|Formhals|胶原|PVA|\{\{", markdown)
    body, bibliography = markdown.split("# 参考文献", 1)
    references = {int(number): entry for number, entry in re.findall(r"^\[(\d+)\]\s+(.+)$", bibliography, re.M)}
    assert list(references) == list(range(1, len(references) + 1))
    first_seen = []
    for group in re.findall(r"\[([\d,-]+)\]", body):
        for number in expand(group):
            assert number in references
            if number not in first_seen:
                first_seen.append(number)
    assert first_seen == list(references), first_seen
    previous = report_input("紧凑偏振三维开题报告-v2.md").decode("utf-8")
    old_entries = {int(number): entry for number, entry in re.findall(r"^\[(\d+)\]\s+(.+)$", previous, re.M)}
    additions = {**manifest["background_revision"]["new_references"],
                 **manifest["research_plan_revision"]["new_references"]}
    assert set(references.values()) == set(old_entries.values()) | set(additions.values())
    for number, entry in additions.items():
        assert references[int(number)] == entry
    for old, new in manifest["reference_mapping_old_to_new"].items():
        assert references[new] == old_entries[int(old)]
    figure_numbers, table_numbers = captions(body, "图"), captions(body, "表")
    for prefix, labels in (("图", figure_numbers), ("表", table_numbers)):
        for chapter, number in re.findall(rf"{prefix}(\d+)-(\d+)", body):
            assert (int(chapter), int(number)) in labels, f"Missing {prefix}{chapter}-{number}"
    images = re.findall(r"!\[[^\]]*\]\((images/opening_v3/[^)]+\.png)\)", body)
    assert len(images) == len(set(images)) == len(figure_numbers) == manifest["figure_count"]
    assert len(table_numbers) == manifest["table_count"]
    assert manifest["figure_table_count"] == len(figure_numbers) + len(table_numbers)
    for target in images:
        image = inside(REPORT / target, ASSETS)
        assert digest(image) == manifest["figures"][image.stem]["sha256"]
    for field, parent in (
        ("evidence_sha256", ROOT),
        ("generation_input_sha256", REPORT),
        ("supporting_artifact_sha256", ASSETS),
        ("hardware_source_sha256", ROOT),
        ("literature_source_sha256", ROOT),
        ("supplementary_evidence_sha256", ROOT),
        ("current_recorded_implementation_sha256", ROOT),
        ("normal_evidence_sha256", ASSETS),
    ):
        for name, expected in manifest[field].items():
            actual = sha256(report_input(name)).hexdigest() if parent == REPORT else digest(parent / name)
            assert actual == expected, (field, name)
    revision = manifest["historical_implementation_revision"]
    assert revision == HISTORICAL_REVISION
    for family in manifest["verified_inference_implementation"].values():
        for name, expected in family.items():
            assert sha256(git_blob(name, revision)).hexdigest() == expected, name
    for name, expected in manifest["historical_evidence_sha256"].items():
        assert sha256(git_blob(name, revision)).hexdigest() == expected, name
    for name, provenance in manifest["integration_provenance"].items():
        assert provenance["source_commit"] == revision and provenance["current_code_revalidated"] is False
        archived = json.loads(git_blob(name, revision))
        current = load(ROOT / name)
        assert current.pop("integration_provenance") == provenance
        assert archived["config"].endswith("/" + current["config"])
        archived["config"] = current["config"]
        assert archived == current, "Historical results changed beyond recorded metadata"
    reuse = manifest["evidence_reuse"]
    assert reuse["historical_metrics_unchanged"] is True
    assert all(reuse[field] is False for field in ("training_performed", "qualitative_inference_replayed", "current_code_revalidated"))
    checkpoint_paths = [checkpoint_location(checkpoint["path"]) for checkpoint in manifest["checkpoints"]]
    available_checkpoints = [path for path in checkpoint_paths if path.is_file()]
    if available_checkpoints and len(available_checkpoints) != len(checkpoint_paths):
        raise AssertionError("Only part of the frozen checkpoint set is available")
    for checkpoint, path in zip(manifest["checkpoints"], checkpoint_paths):
        if path.is_file():
            assert sha256(path.read_bytes()).hexdigest() == checkpoint["sha256"]
    assert manifest["inference_environment"]["training_performed"] is False
    tables = load(ASSETS / "numeric_tables.json")["tables"]
    assert all(table in markdown for table in tables.values()), "A numeric table differs from the saved source"
    physics = load(ROOT / "polar_representation/evidence/simulation_physics_ablation_summary_v1.json")
    deltas = {}
    for scope in ("selected", "final"):
        deltas[scope] = {}
        for task, metric in (("geometry", "mae"), ("dehaze", "psnr")):
            modes = physics["tasks"][task]["modes"]
            old = {row["seed"]: row[scope + "_metrics"][metric] for row in modes["task_only"]["rows"]}
            new = {row["seed"]: row[scope + "_metrics"][metric] for row in modes["measurement_noise_task"]["rows"]}
            assert old.keys() == new.keys()
            deltas[scope][task] = statistics.mean(new[seed] - old[seed] for seed in old)
    assert f"法向MAE增加{deltas['selected']['geometry']:.3f}°" in markdown
    assert f"退化PSNR下降{abs(deltas['selected']['dehaze']):.3f} dB" in markdown
    assert f"法向MAE为+{deltas['final']['geometry']:.3f}°" in markdown
    assert f"散射PSNR为−{abs(deltas['final']['dehaze']):.3f} dB" in markdown
    quality, timing, external = load_normal_evidence()
    assert manifest["normal_evidence_sha256"] == NORMAL_SNAPSHOT_SHA256
    normal = manifest["normal_report"]
    current = quality["selected"]["qu_refine"]
    assert normal["quality_mae_degrees"] == current["metrics"]["mean"]["mean"]
    assert normal["normal_path_parameters"] == current["parameters"]["normal_path_parameters"]
    assert normal["normal_and_confidence_parameters"] == current["parameters"]["normal_and_confidence_parameters"]
    assert normal["normal_latency_ms"] == timing["modes"]["qu_refine"]["normal"]["mean"]
    assert normal["report_build_training_performed"] is False
    assert normal["external_unified_quality_or_latency_measured"] is False
    assert all(normal["external_revisions"][name] == external[name]["revision"] for name in ("DeepSfP", "DSINE"))
    assert all(text in markdown for text in (
        "19.431524°", "5,089,819", "3.8713 ms", "0.086516° ± 0.004445°",
        "0.084213° ± 0.004577°", "0.024993°", "L1／L2匹配", "约10° MAE是研究目标",
        "不能跨数据、mask和聚合方式", "公开real1／sync已被历史查看",
    )), "A frozen normal result or its interpretation boundary is missing"
    ast = json.loads(subprocess.run(
        [find_pandoc(), str(inside(REPORT / (STEM + ".md"))), "--from=markdown+raw_attribute-implicit_figures", "--to=json"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout)
    math_types = []

    def walk(value):
        if isinstance(value, dict):
            if value.get("t") == "Math":
                math_types.append(value["c"][0]["t"])
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(ast)
    all_headings = re.findall(r"^#{1,3} (.+?)(?: \{[^}]*\})?$", markdown, re.M)
    result = {"chapters": headings, "references": len(references), "first_citation_order_verified": first_seen, "original_bibliography_retained": len(old_entries), "first_chapter": first_chapter_check(markdown, manifest), "figure_count": len(figure_numbers), "table_count": len(table_numbers), "numeric_tables_verified": len(tables), "checkpoint_hashes_verified": len(available_checkpoints), "checkpoint_hashes_deferred": len(checkpoint_paths) - len(available_checkpoints), "checkpoint_verification_status": "verified" if available_checkpoints else "deferred_offline_root_unavailable", "extra_loss_deltas_selected_and_final": deltas, "native_equations_expected": len(math_types), "display_equations": math_types.count("DisplayMath"), "input_sha256": inputs}
    result["historical_implementation_revision"] = revision
    result["historical_result_content_unchanged"] = True
    result["current_code_revalidated"] = False
    result["hardware_source_hashes_verified"] = len(manifest["hardware_source_sha256"])
    result["normal_evidence"] = {
        "snapshot_hashes_verified": len(NORMAL_SNAPSHOT_SHA256),
        "quality_runs_numerically_verified": quality["completed_runs"],
        "paired_quality_seeds": quality["paired_seeds"],
        "timing_blocks_numerically_verified": len(timing["rows"]),
        "timing_quality_checkpoints_matched": True,
        "deployment_path_matches_quality_capacity_and_timing": True,
        "external_capacity_only_not_unified_quality_or_latency": True,
        "report_build_training_performed": False,
    }
    return result, all_headings, manifest


def roman(number: int) -> str:
    result = ""
    for value, symbol in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        count, number = divmod(number, value)
        result += symbol * count
    return result


def artifact_checks(source: dict, all_headings: list[str], manifest: dict, render: bool) -> dict:
    stem = manifest.get("artifact_stem", STEM)
    if stem not in (STEM, STEM + "_v7审阅"):
        raise ValueError(f"Unexpected v3 artifact stem: {stem}")
    docx, pdf = inside(REPORT / (stem + ".docx"), REPORT), inside(REPORT / (stem + ".pdf"), REPORT)
    with ZipFile(docx) as archive, ZipFile(BytesIO(report_input("开题报告_v3.docx"))) as original:
        assert archive.testzip() is None
        for name in archive.namelist():
            if name.endswith((".xml", ".rels")):
                ET.fromstring(archive.read(name))
        document = ET.fromstring(archive.read("word/document.xml"))
        relationships = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
        by_id = {item.get("Id"): item for item in relationships}
        assert len(by_id) == len(relationships), "Duplicate Word relationship IDs"
        original_document = ET.fromstring(original.read("word/document.xml"))
        styles = ET.fromstring(archive.read("word/styles.xml"))
        names = {style.get(W + "styleId"): style.find(W + "name").get(W + "val") for style in styles.findall(W + "style") if style.find(W + "name") is not None}
        body = document.find(W + "body")

        def cover_signature(doc):
            blocks = []
            for block in doc.find(W + "body"):
                if block.tag == W + "p" and word_text(block) in {"目录", "填写说明"}:
                    break
                rows = tuple(len(row.findall(W + "tc")) for row in block.findall(W + "tr"))
                blocks.append((block.tag, compact(word_text(block)), rows))
            return blocks

        assert cover_signature(document) == cover_signature(original_document)
        paragraph_headings = []
        for paragraph in body.findall(W + "p"):
            style = paragraph.find(W + "pPr/" + W + "pStyle")
            if style is not None and re.fullmatch(r"heading\s*[123]", names.get(style.get(W + "val"), ""), re.I):
                paragraph_headings.append(word_text(paragraph))
        assert paragraph_headings == all_headings, paragraph_headings
        sections = list(document.iter(W + "sectPr"))
        # Word omits w:fmt after round-tripping the default decimal format.
        formats = [section.find(W + "pgNumType").get(W + "fmt", "decimal") for section in sections]
        starts = [section.find(W + "pgNumType").get(W + "start") for section in sections]
        assert formats == ["decimal", "upperRoman", "decimal"] and starts == ["1", "1", "1"]
        first = next(index for index, block in enumerate(body) if block.tag == W + "p" and word_text(block) == CHAPTERS[0])
        report_tables = [block for block in list(body)[first:] if block.tag == W + "tbl"]
        assert len(report_tables) == source["table_count"]
        assert all(table.find(W + "tr/" + W + "trPr/" + W + "tblHeader") is not None for table in report_tables)
        assert all(row.find(W + "trPr/" + W + "cantSplit") is not None for table in report_tables for row in table.findall(W + "tr"))
        for table in report_tables:
            borders = table.find(W + "tblPr/" + W + "tblBorders")
            assert borders is not None
            expected = {
                "top": ("single", "12"), "bottom": ("single", "12"),
                "left": ("nil", None), "right": ("nil", None),
                "insideH": ("nil", None), "insideV": ("nil", None),
            }
            for name, (value, size) in expected.items():
                border = borders.find(W + name)
                assert border is not None and border.get(W + "val") == value
                if size is not None:
                    assert border.get(W + "sz") == size
            rows = table.findall(W + "tr")
            for cell in rows[0].findall(W + "tc"):
                border = cell.find(W + "tcPr/" + W + "tcBorders/" + W + "bottom")
                assert border is not None and border.get(W + "val") == "single" and border.get(W + "sz") == "6"
            assert all(cell.find(W + "tcPr/" + W + "tcBorders") is None
                       for row in rows[1:] for cell in row.findall(W + "tc"))
        native_math = len(document.findall(".//" + M + "oMath"))
        assert native_math == source["native_equations_expected"], (native_math, source["native_equations_expected"])
        inlines = document.findall(".//" + WP + "inline")
        assert len(inlines) == source["figure_count"]
        for inline in inlines:
            blips = inline.findall(".//" + A + "blip")
            assert len(blips) == 1, "An inline figure has no actual picture"
            relationship = by_id[blips[0].get(R + "embed")]
            assert relationship.get("Type") == R[1:-1] + "/image"
            assert relationship.get("TargetMode", "Internal") == "Internal"
            target = PurePosixPath(relationship.get("Target", ""))
            assert not target.is_absolute() and ".." not in target.parts and target.parts[:1] == ("media",)
            assert "word/" + target.as_posix() in archive.namelist(), "An embedded figure part is missing"
        paragraphs = "\n".join(word_text(block) for block in list(body)[first:] if block.tag == W + "p")
        assert len(captions(paragraphs, "图")) == source["figure_count"]
        assert len(captions(paragraphs, "表")) == source["table_count"]
        caption_texts = [visible_text(block)
                         for block in list(body)[first:] if block.tag == W + "p" and re.match(r"^[图表]\d+-\d+\s", word_text(block))]
        refs = [int(number) for number in re.findall(r"^\[(\d+)\]\s", paragraphs, re.M)]
        assert refs == list(range(1, source["references"] + 1))
        assert "目录将在Word或LibreOffice中更新" not in word_text(document)
        assert "此处填写报告题目" not in word_text(document)

    info = subprocess.run([find_pdf_tool("pdfinfo"), str(pdf)], check=True, capture_output=True).stdout
    expected_pages = int(re.search(rb"^Pages:\s+(\d+)", info, re.M).group(1))
    output = TEMP / "pre_unit_v3_pdf.txt"
    subprocess.run([find_pdf_tool("pdftotext"), "-layout", str(pdf), str(output)], check=True)
    pages = output.read_text(encoding="utf-8").split("\f")
    if not pages[-1].strip():
        pages.pop()
    assert len(pages) == expected_pages and all(page.strip() for page in pages)
    assert "单曝光紧凑可控照明偏振成像与共享技术研究" in compact(pages[0])
    assert "姜睿" in pages[0] and "2025214101" in pages[0]
    assert "2026年12月日" in compact(pages[0])
    body_start = next(index for index, page in enumerate(pages) if any(compact(line) == "1" + CHAPTERS[0] for line in page.splitlines()))
    assert body_start > 1
    for index, page in enumerate(pages[1:body_start], 1):
        assert page.strip().splitlines()[-1].strip() == roman(index)
    for index, page in enumerate(pages[body_start:], 1):
        assert page.strip().splitlines()[-1].strip() == str(index), (index, page[-100:])
    toc_entries = []
    for page in pages[1:body_start]:
        for line in page.splitlines():
            match = re.fullmatch(r"\s*(.*?)\.{3,}\s*(\d+)\s*", line)
            if match:
                toc_entries.append((match.group(1).strip(), int(match.group(2))))
    toc_headings = [re.sub(r"^\d+(?:\.\d+)*\s+", "", label) for label, _ in toc_entries]
    assert [compact(title) for title in toc_headings] == [compact(title) for title in all_headings], (toc_headings, all_headings)
    for label, number in toc_entries:
        assert compact(label) in compact(pages[body_start + number - 1]), (label, number)
    pdf_body = "\n".join(pages[body_start:])
    for value in ("19.431524", "5,089,819", "3.8713", "0.086516", "10,932,171", "72,564,759",
                  "TT03", "0.1959%", "4.9204%", "0.0068206", "98,016", "10/16"):
        assert value in compact(word_text(body)) and value in compact(pdf_body), ("Result missing from an export", value)
    # PDF text extraction inserts spaces between CJK labels and Latin digits.
    # Match complete captions, including inline equation text, rather than
    # accidentally counting narrative references that start with a figure ID.
    # Each complete caption must appear on a single page.
    compact_body_pages = [compact(page) for page in pages[body_start:]]
    for caption in caption_texts:
        assert any(compact(caption) in page for page in compact_body_pages), ("PDF caption missing or split across pages", caption)
    pdf_refs = [int(number) for number in re.findall(r"^\s*\[(\d+)\]\s", pdf_body, re.M)]
    assert pdf_refs == list(range(1, source["references"] + 1)), pdf_refs
    ratio = manifest["figure_table_count"] / len(pages)
    assert 1.5 <= ratio <= 1.75, ("Figure/table density must be between 1.5 and 1.75", ratio)
    result = {"pdf_total_pages": len(pages), "body_starts_on_pdf_page": body_start + 1, "body_page_count": len(pages) - body_start, "toc_entries_and_page_targets_verified": len(toc_entries), "complete_pdf_captions_verified": len(caption_texts), "cover_text_and_tables_preserved": True, "page_formats": formats, "native_word_equations": native_math, "embedded_figure_relationships_verified": len(inlines), "repeated_header_tables": len(report_tables), "three_line_tables": len(report_tables), "figure_table_count": manifest["figure_table_count"], "figure_table_per_total_pdf_page": ratio, "visual_density_upper_bound_met": ratio <= 1.75, "docx_sha256": digest(docx), "pdf_sha256": digest(pdf), "docx_bytes": docx.stat().st_size, "pdf_bytes": pdf.stat().st_size}
    if "artifacts" in manifest:
        assert result == manifest["artifacts"], "Published artifact acceptance is stale"
    if render:
        subprocess.run([find_pdf_tool("pdftoppm"), "-png", "-r", "65", str(pdf), str(TEMP / "pre-unit-v3-page")], check=True)
        from PIL import Image, ImageDraw

        rendered = sorted(TEMP.glob("pre-unit-v3-page-*.png"))
        rendered = [image for image in rendered if 1 <= int(image.stem.rsplit("-", 1)[1]) <= len(pages)]
        assert len(rendered) == len(pages)
        for start in range(0, len(rendered), 12):
            batch = rendered[start:start + 12]
            contact = Image.new("RGB", (1240, 630 * ((len(batch) + 2) // 3)), "#d9dfe5")
            drawing = ImageDraw.Draw(contact)
            for index, path in enumerate(batch):
                with Image.open(inside(path, TEMP)) as image:
                    image.thumbnail((395, 585))
                    x, y = 15 + index % 3 * 410, 30 + index // 3 * 630
                    contact.paste(image, (x, y))
                    drawing.text((x, y - 20), f"PDF page {start + index + 1}", fill="black")
            contact.save(TEMP / f"pre-unit-v3-contact-{start // 12 + 1}.png")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", action="store_true")
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--record", action="store_true", help="After successful binary checks, record artifact acceptance in the manifest")
    args = parser.parse_args()
    if (args.render or args.record) and not args.artifacts:
        parser.error("--render and --record require --artifacts")
    source, headings, manifest = source_checks()
    result = {"source": source}
    if args.artifacts:
        result["artifacts"] = artifact_checks(source, headings, manifest, args.render)
        snapshot_inputs(manifest)
    if args.record:
        manifest["artifacts"] = result["artifacts"]
        manifest["protected_input_revision"] = manifest.get("protected_input_revision", INPUT_REVISION)
        manifest["protected_input_sha256"] = result["source"]["input_sha256"]
        manifest["validator_sha256"] = digest(Path(__file__))
        (ASSETS / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    (TEMP / "pre_unit_v3_checks.json").write_text(serialized, encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
