#!/usr/bin/env python3
"""Audit the complete v3 source, preserved inputs, and actual Word/PDF export."""

from __future__ import annotations

import argparse
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import statistics
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
REPORT = (ROOT / "demo/pre_unit").resolve(strict=True)
ASSETS = (REPORT / "images/opening_v3").resolve(strict=True)
TEMP = Path(os.environ.get("POLYCAMERA_REPORT_TEMP", tempfile.gettempdir())).expanduser().resolve(strict=True)
INPUT_REVISION = "1aa6895e861a30096cfb92c9b04bd4a8c5171279"
HISTORICAL_REVISION = "ee664daf088ec3efd173bc2a40661e63f96d3aa5"
STEM = "开题报告_v3_完整版"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
CHAPTERS = ["选题背景、意义", "国内外研究动态综述", "课题研究内容与方案", "已经完成的研究工作", "论文工作的总体安排"]
INPUTS = ["开题报告_v3.docx", "硕士生选题报告样稿-202111修订(2025).docx", "紧凑偏振三维开题报告-v2.md", "紧凑偏振三维开题报告-v2.docx", "紧凑偏振三维开题报告-v2.pdf"]


def inside(path: Path, parent: Path = ROOT) -> Path:
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(parent):
        raise ValueError(f"Path outside allowed parent: {resolved}")
    return resolved


def digest(path: Path, parent: Path = ROOT) -> str:
    return sha256(inside(path, parent).read_bytes()).hexdigest()


def git_blob(name: str, revision: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Evidence revision must be a full lowercase Git commit SHA")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Invalid historical evidence path: {name}")
    inside(ROOT.joinpath(*relative.parts))
    return subprocess.run(["git", "show", f"{revision}:{relative.as_posix()}"],
                          cwd=ROOT, check=True, capture_output=True, timeout=120).stdout


def load(path: Path) -> dict:
    return json.loads(inside(path).read_text(encoding="utf-8"))


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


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
    current = {name: digest(REPORT / name) for name in INPUTS}
    revision = manifest.get("protected_input_revision", INPUT_REVISION)
    expected = {name: sha256(git_blob("demo/pre_unit/" + name, revision)).hexdigest() for name in INPUTS}
    assert current == expected, "An original input changed after the pre-integration commit"
    if "protected_input_sha256" in manifest:
        assert expected == manifest["protected_input_sha256"], "Protected-input manifest changed"
    return current


def first_chapter_check(markdown: str, manifest: dict) -> dict:
    source = TEMP / "pre_unit_v3_original_for_check.md"
    subprocess.run(["pandoc", str(inside(REPORT / "开题报告_v3.docx")), "--from=docx", "--to=markdown+pipe_tables", "--wrap=none", f"--output={source}"], check=True)
    original = source.read_text(encoding="utf-8")
    original = re.search(r"^选题背景、意义\n=+\n(.*?)^国内外研究动态综述\n=+", original, re.M | re.S).group(1)
    actual = markdown.split("# 选题背景、意义\n", 1)[1].split("# 国内外研究动态综述\n", 1)[0]
    for old, new in manifest["first_chapter"]["minor_text_corrections"].items():
        original = original.replace(old, new)

    def prose(text: str) -> str:
        text = text.replace("\\[", "[").replace("\\]", "]")
        text = text.replace("【7-8 19-21】", "[7-8,19-21]").replace("【8】", "[8]")
        text = re.sub(r"\[[\d,\s-]+\]", "", text)
        text = re.sub(r"^\s*\{#section[^\n]*\}\s*$", "", text, flags=re.M)
        text = re.sub(r"^[-=]+$", "", text, flags=re.M)
        text = re.sub(r"^#+\s*", "", text, flags=re.M)
        return compact(text)

    assert prose(actual) == prose(original), "The original first-chapter prose changed beyond recorded corrections"
    mapping = {int(old): new for old, new in manifest["reference_mapping_old_to_new"].items()}
    source_citations = re.findall(r"\[([\d,\s-]+)\]", original.replace("\\[", "[").replace("\\]", "]").replace("【7-8 19-21】", "[7-8,19-21]").replace("【8】", "[8]"))
    actual_citations = re.findall(r"\[([\d,\s-]+)\]", actual)
    assert len(source_citations) == len(actual_citations)
    for old, new in zip(source_citations, actual_citations):
        assert sorted({mapping[number] for number in expand(old)}) == expand(new), (old, new)
    directions = ["共享偏振表征与跨任务复用", "偏振信息前处理与物理引导", "可控偏振照明"]
    positions = [actual.index(direction, actual.index("本文研究工作的意义在于")) for direction in directions]
    assert positions == sorted(positions)
    return {"original_prose_preserved": True, "recorded_corrections": len(manifest["first_chapter"]["minor_text_corrections"]), "citation_groups_checked": len(actual_citations), "research_direction_order": directions}


def source_checks() -> tuple[dict, list[str], dict]:
    manifest = load(ASSETS / "manifest.json")
    inputs = snapshot_inputs(manifest)
    markdown = inside(REPORT / (STEM + ".md")).read_text(encoding="utf-8")
    assert digest(REPORT / "开题报告_v3.docx") == manifest["first_chapter"]["source_sha256"]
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
    previous = inside(REPORT / "紧凑偏振三维开题报告-v2.md").read_text(encoding="utf-8")
    old_entries = {int(number): entry for number, entry in re.findall(r"^\[(\d+)\]\s+(.+)$", previous, re.M)}
    assert set(references.values()) == set(old_entries.values())
    for old, new in manifest["reference_mapping_old_to_new"].items():
        assert references[new] == old_entries[int(old)]
    figure_numbers, table_numbers = captions(body, "图"), captions(body, "表")
    images = re.findall(r"!\[[^\]]*\]\((images/opening_v3/[^)]+\.png)\)", body)
    assert len(images) == len(set(images)) == len(figure_numbers) == manifest["figure_count"]
    assert len(table_numbers) == manifest["table_count"]
    assert manifest["figure_table_count"] == len(figure_numbers) + len(table_numbers)
    for target in images:
        image = inside(REPORT / target, ASSETS)
        assert digest(image) == manifest["figures"][image.stem]["sha256"]
    for field, parent in (("evidence_sha256", ROOT), ("generation_input_sha256", REPORT), ("supporting_artifact_sha256", ASSETS), ("hardware_source_sha256", ROOT), ("current_recorded_implementation_sha256", ROOT)):
        for name, expected in manifest[field].items():
            assert digest(parent / name) == expected, (field, name)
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
    for checkpoint in manifest["checkpoints"]:
        assert digest(Path(checkpoint["path"]), Path("/mnt/ssd/polycamera_offline/runs")) == checkpoint["sha256"]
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
    ast = json.loads(subprocess.run(["pandoc", str(inside(REPORT / (STEM + ".md"))), "--from=markdown+raw_attribute-implicit_figures", "--to=json"], check=True, capture_output=True, text=True).stdout)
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
    result = {"chapters": headings, "references": len(references), "first_citation_order_verified": first_seen, "original_bibliography_retained": len(old_entries), "first_chapter": first_chapter_check(markdown, manifest), "figure_count": len(figure_numbers), "table_count": len(table_numbers), "numeric_tables_verified": len(tables), "checkpoint_hashes_verified": len(manifest["checkpoints"]), "extra_loss_deltas_selected_and_final": deltas, "native_equations_expected": len(math_types), "display_equations": math_types.count("DisplayMath"), "input_sha256": inputs}
    result["historical_implementation_revision"] = revision
    result["historical_result_content_unchanged"] = True
    result["current_code_revalidated"] = False
    result["hardware_source_hashes_verified"] = len(manifest["hardware_source_sha256"])
    return result, all_headings, manifest


def roman(number: int) -> str:
    result = ""
    for value, symbol in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        count, number = divmod(number, value)
        result += symbol * count
    return result


def artifact_checks(source: dict, all_headings: list[str], manifest: dict, render: bool) -> dict:
    docx, pdf = inside(REPORT / (STEM + ".docx")), inside(REPORT / (STEM + ".pdf"))
    with ZipFile(docx) as archive, ZipFile(inside(REPORT / "开题报告_v3.docx")) as original:
        assert archive.testzip() is None
        for name in archive.namelist():
            if name.endswith((".xml", ".rels")):
                ET.fromstring(archive.read(name))
        document = ET.fromstring(archive.read("word/document.xml"))
        original_document = ET.fromstring(original.read("word/document.xml"))
        styles = ET.fromstring(archive.read("word/styles.xml"))
        names = {style.get(W + "styleId"): style.find(W + "name").get(W + "val") for style in styles.findall(W + "style") if style.find(W + "name") is not None}
        body = document.find(W + "body")

        def cover_text(doc):
            texts = []
            for block in doc.find(W + "body"):
                if block.tag == W + "p" and word_text(block) in {"目录", "填写说明"}:
                    break
                texts.append(word_text(block))
            return compact("".join(texts))

        assert cover_text(document) == cover_text(original_document)
        paragraph_headings = []
        for paragraph in body.findall(W + "p"):
            style = paragraph.find(W + "pPr/" + W + "pStyle")
            if style is not None and re.fullmatch(r"heading\s*[123]", names.get(style.get(W + "val"), ""), re.I):
                paragraph_headings.append(word_text(paragraph))
        assert paragraph_headings == all_headings, paragraph_headings
        sections = list(document.iter(W + "sectPr"))
        formats = [section.find(W + "pgNumType").get(W + "fmt") for section in sections]
        starts = [section.find(W + "pgNumType").get(W + "start") for section in sections]
        assert formats == ["decimal", "upperRoman", "decimal"] and starts == ["1", "1", "1"]
        first = next(index for index, block in enumerate(body) if block.tag == W + "p" and word_text(block) == CHAPTERS[0])
        report_tables = [block for block in list(body)[first:] if block.tag == W + "tbl"]
        assert len(report_tables) == source["table_count"]
        assert all(table.find(W + "tr/" + W + "trPr/" + W + "tblHeader") is not None for table in report_tables)
        assert all(row.find(W + "trPr/" + W + "cantSplit") is not None for table in report_tables for row in table.findall(W + "tr"))
        native_math = len(document.findall(".//" + M + "oMath"))
        assert native_math == source["native_equations_expected"], (native_math, source["native_equations_expected"])
        assert len(document.findall(".//" + WP + "inline")) == source["figure_count"]
        paragraphs = "\n".join(word_text(block) for block in list(body)[first:] if block.tag == W + "p")
        assert len(captions(paragraphs, "图")) == source["figure_count"]
        assert len(captions(paragraphs, "表")) == source["table_count"]
        caption_texts = [visible_text(block)
                         for block in list(body)[first:] if block.tag == W + "p" and re.match(r"^[图表]\d+-\d+\s", word_text(block))]
        refs = [int(number) for number in re.findall(r"^\[(\d+)\]\s", paragraphs, re.M)]
        assert refs == list(range(1, source["references"] + 1))
        assert "目录将在Word或LibreOffice中更新" not in word_text(document)
        assert "此处填写报告题目" not in word_text(document)

    info = subprocess.run(["pdfinfo", str(pdf)], check=True, capture_output=True, text=True).stdout
    expected_pages = int(re.search(r"^Pages:\s+(\d+)", info, re.M).group(1))
    output = TEMP / "pre_unit_v3_pdf.txt"
    subprocess.run(["pdftotext", "-layout", str(pdf), str(output)], check=True)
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
    assert 1.5 <= ratio <= 2, ("Requested figure/table-to-page ratio failed", ratio)
    result = {"pdf_total_pages": len(pages), "body_starts_on_pdf_page": body_start + 1, "body_page_count": len(pages) - body_start, "toc_entries_and_page_targets_verified": len(toc_entries), "complete_pdf_captions_verified": len(caption_texts), "cover_text_and_tables_preserved": True, "page_formats": formats, "native_word_equations": native_math, "repeated_header_tables": len(report_tables), "figure_table_count": manifest["figure_table_count"], "figure_table_per_total_pdf_page": ratio, "requested_ratio_met": 1.5 <= ratio <= 2, "docx_sha256": digest(docx), "pdf_sha256": digest(pdf), "docx_bytes": docx.stat().st_size, "pdf_bytes": pdf.stat().st_size}
    if "artifacts" in manifest:
        assert result == manifest["artifacts"], "Published artifact acceptance is stale"
    if render:
        subprocess.run(["pdftoppm", "-png", "-r", "65", str(pdf), str(TEMP / "pre-unit-v3-page")], check=True)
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
