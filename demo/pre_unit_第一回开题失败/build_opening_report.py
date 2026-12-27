#!/usr/bin/env python3
"""Build the opening report DOCX/PDF from Markdown with the Tsinghua reference style."""

from __future__ import annotations

import argparse
from copy import deepcopy
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


COMPACT_STYLE = """
<w:style w:type="paragraph" w:styleId="Compact">
  <w:name w:val="Compact"/>
  <w:basedOn w:val="Normal"/>
  <w:uiPriority w:val="99"/>
  <w:unhideWhenUsed/>
  <w:pPr>
    <w:widowControl w:val="false"/>
    <w:spacing w:before="0" w:after="0" w:line="300" w:lineRule="exact"/>
    <w:ind w:firstLine="0" w:left="0" w:right="0"/>
  </w:pPr>
  <w:rPr>
    <w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>
    <w:sz w:val="21"/>
    <w:szCs w:val="21"/>
  </w:rPr>
</w:style>
""".strip().encode("utf-8")


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{WORD_NS}}}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
CORE_PROPERTIES_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
CP = f"{{{CORE_PROPERTIES_NS}}}"
DC = f"{{{DC_NS}}}"
WORKSPACE = Path(__file__).resolve().parents[2]
TEMP_ROOT_ENV = "POLYCAMERA_REPORT_TEMP"
REPORT_BODY_HEADINGS = {"选题背景与研究意义", "选题背景、意义"}


def temporary_parent() -> Path | None:
    value = os.environ.get(TEMP_ROOT_ENV)
    if not value:
        return None
    root = Path(value).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise RuntimeError(f"{TEMP_ROOT_ENV} must name an existing directory: {root}")
    return root


def table_widths(column_count: int, total: int = 8306) -> list[int]:
    presets = {
        2: [2000, 6500],
        3: [1100, 3200, 4200],
        4: [1800, 2300, 2300, 2100],
        5: [2200, 1800, 1800, 1400, 1300],
    }
    weights = presets.get(column_count, [1] * column_count)
    widths = [total * weight // sum(weights) for weight in weights]
    widths[-1] += total - sum(widths)
    return widths


def xml_root(data: bytes) -> tuple[ET.Element, dict[str, str]]:
    namespaces = {prefix: uri for _, (prefix, uri)
                  in ET.iterparse(BytesIO(data), events=("start-ns",))}
    for prefix, uri in namespaces.items():
        if not re.fullmatch(r"ns\d+", prefix):
            ET.register_namespace(prefix, uri)
    return ET.fromstring(data), namespaces


def xml_bytes(root: ET.Element, namespaces: dict[str, str]) -> bytes:
    """Keep namespaces referenced only by markup-compatibility attributes."""
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    for prefix in root.get(MC + "Ignorable", "").split():
        if f"xmlns:{prefix}=".encode() not in data and prefix in namespaces:
            root.set(f"xmlns:{prefix}", namespaces[prefix])
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def word_text(element: ET.Element) -> str:
    return "".join(item.text or "" for item in element.iter(W + "t"))


def paragraph_properties(paragraph: ET.Element) -> ET.Element:
    properties = paragraph.find(W + "pPr")
    if properties is None:
        properties = ET.Element(W + "pPr")
        paragraph.insert(0, properties)
    return properties


def set_property(properties: ET.Element, name: str, **attributes: str) -> ET.Element:
    matches = properties.findall(W + name)
    element = matches[0] if matches else ET.SubElement(properties, W + name)
    for duplicate in matches[1:]:
        properties.remove(duplicate)
    element.attrib.update({W + key: value for key, value in attributes.items()})
    return element


def set_border(borders: ET.Element, name: str, value: str, *, size: str | None = None) -> ET.Element:
    element = ET.SubElement(borders, W + name)
    element.set(W + "val", value)
    if size is not None:
        element.set(W + "sz", size)
        element.set(W + "space", "0")
        element.set(W + "color", "auto")
    return element


def size_tables(document_xml: bytes) -> bytes:
    """Give Pandoc tables explicit widths and direct-format standard three-line borders."""
    root, namespaces = xml_root(document_xml)
    section = root.find(W + "body/" + W + "sectPr")
    total = 8306
    if section is not None:
        page, margins = section.find(W + "pgSz"), section.find(W + "pgMar")
        if page is not None and margins is not None:
            total = int(page.get(W + "w")) - int(margins.get(W + "left", "0")) - int(margins.get(W + "right", "0"))
    for table in root.iter(W + "tbl"):
        rows = table.findall(W + "tr")
        column_count = max((len(row.findall(W + "tc")) for row in rows), default=0)
        if not column_count:
            continue
        widths = table_widths(column_count, total)
        table_properties = table.find(W + "tblPr")
        if table_properties is None:
            table_properties = ET.Element(W + "tblPr")
            table.insert(0, table_properties)
        table_width = table_properties.find(W + "tblW")
        if table_width is None:
            table_width = ET.SubElement(table_properties, W + "tblW")
        table_width.set(W + "w", str(sum(widths)))
        table_width.set(W + "type", "dxa")
        layout = table_properties.find(W + "tblLayout")
        if layout is None:
            layout = ET.SubElement(table_properties, W + "tblLayout")
        layout.set(W + "type", "fixed")
        borders = table_properties.find(W + "tblBorders")
        if borders is None:
            borders = ET.Element(W + "tblBorders")
            table_properties.insert(list(table_properties).index(layout), borders)
        for child in list(borders):
            borders.remove(child)
        set_border(borders, "top", "single", size="12")
        set_border(borders, "left", "nil")
        set_border(borders, "bottom", "single", size="12")
        set_border(borders, "right", "nil")
        set_border(borders, "insideH", "nil")
        set_border(borders, "insideV", "nil")

        grid = table.find(W + "tblGrid")
        if grid is None:
            grid = ET.Element(W + "tblGrid")
            table.insert(list(table).index(table_properties) + 1, grid)
        for child in list(grid):
            grid.remove(child)
        for width in widths:
            column = ET.SubElement(grid, W + "gridCol")
            column.set(W + "w", str(width))

        for row in rows:
            row_properties = row.find(W + "trPr")
            if row_properties is None:
                row_properties = ET.Element(W + "trPr")
                row.insert(0, row_properties)
            if row is rows[0]:
                set_property(row_properties, "tblHeader")
            if row_properties.find(W + "cantSplit") is None:
                ET.SubElement(row_properties, W + "cantSplit")
            cells = row.findall(W + "tc")
            for index, cell in enumerate(cells):
                cell_properties = cell.find(W + "tcPr")
                if cell_properties is None:
                    cell_properties = ET.Element(W + "tcPr")
                    cell.insert(0, cell_properties)
                cell_width = cell_properties.find(W + "tcW")
                if cell_width is None:
                    cell_width = ET.SubElement(cell_properties, W + "tcW")
                cell_width.set(W + "w", str(widths[min(index, len(widths) - 1)]))
                cell_width.set(W + "type", "dxa")
                for old_borders in cell_properties.findall(W + "tcBorders"):
                    cell_properties.remove(old_borders)
                if row is rows[0]:
                    cell_borders = ET.SubElement(cell_properties, W + "tcBorders")
                    set_border(cell_borders, "bottom", "single", size="6")
    return xml_bytes(root, namespaces)


def preserve_cover_and_number_headings(docx: Path, cover: Path, title: str | None) -> None:
    """Retain the user's cover tables and typography while rebuilding the report body."""
    with ZipFile(docx) as generated, ZipFile(cover) as original:
        document, namespaces = xml_root(generated.read("word/document.xml"))
        source, _ = xml_root(original.read("word/document.xml"))
        styles, style_namespaces = xml_root(generated.read("word/styles.xml"))
        source_styles, _ = xml_root(original.read("word/styles.xml"))
        numbering, numbering_namespaces = xml_root(generated.read("word/numbering.xml"))
        body, source_body = document.find(W + "body"), source.find(W + "body")

        first_heading = next((index for index, item in enumerate(body)
                              if item.tag == W + "p" and word_text(item) in REPORT_BODY_HEADINGS), None)
        cover_end = next((index for index, item in enumerate(source_body)
                          if item.tag == W + "p" and word_text(item) in {"目录", "填写说明"}), None)
        if first_heading is None or cover_end is None:
            raise RuntimeError("Could not locate the report body or the end of the original cover")
        cover_blocks = [deepcopy(item) for item in list(source_body)[:cover_end]]
        # Source section relationships belong to the input package. Rebuild
        # front-matter sections below using the generated package's own IDs.
        for block in cover_blocks:
            for properties in block.iter(W + "pPr"):
                for original_section in properties.findall(W + "sectPr"):
                    properties.remove(original_section)
        if any(attribute.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}")
                for block in cover_blocks for item in block.iter() for attribute in item.attrib):
            raise RuntimeError("This cover contains related objects; a relationship-aware copy is required")

        # Clone cover styles under distinct IDs so numeric reference-style IDs cannot collide.
        source_style_map = {item.get(W + "styleId"): item for item in source_styles.findall(W + "style")}
        normal = next(item.get(W + "styleId") for item in source_style_map.values()
                      if item.get(W + "type") == "paragraph" and item.get(W + "default") == "1")
        used = {normal}
        references = {W + "pStyle", W + "rStyle", W + "tblStyle", W + "basedOn", W + "next", W + "link"}
        used.update(item.get(W + "val") for block in cover_blocks for item in block.iter() if item.tag in references)
        pending = list(used)
        while pending:
            style_id = pending.pop()
            if style_id not in source_style_map:
                raise RuntimeError(f"Missing original cover style: {style_id}")
            for item in source_style_map[style_id].iter():
                linked = item.get(W + "val") if item.tag in references else None
                if linked and linked not in used:
                    used.add(linked)
                    pending.append(linked)
        style_ids = {style_id: "Cover_" + re.sub(r"[^A-Za-z0-9_]", "_", style_id) for style_id in used}
        for style_id in sorted(used):
            cloned = deepcopy(source_style_map[style_id])
            cloned.set(W + "styleId", style_ids[style_id])
            cloned.attrib.pop(W + "default", None)
            name = cloned.find(W + "name")
            if name is not None:
                name.set(W + "val", "Original cover " + name.get(W + "val", style_id))
            for item in cloned.iter():
                if item.tag in references and item.get(W + "val") in style_ids:
                    item.set(W + "val", style_ids[item.get(W + "val")])
            styles.append(cloned)
        for block in cover_blocks:
            for paragraph in block.iter(W + "p"):
                properties = paragraph_properties(paragraph)
                if properties.find(W + "pStyle") is None:
                    properties.insert(0, ET.Element(W + "pStyle", {W + "val": normal}))
            if block.tag == W + "p" and not word_text(block).strip():
                set_property(paragraph_properties(block), "spacing", before="0", after="0", line="200", lineRule="exact")
            for item in block.iter():
                if item.tag in references and item.get(W + "val") in style_ids:
                    item.set(W + "val", style_ids[item.get(W + "val")])
        if title:
            title_block = next((block for block in cover_blocks if word_text(block) == "此处填写报告题目"), None)
            if title_block is None:
                raise RuntimeError("The cover title is already filled; preserve it instead of replacing it")
            text_nodes = list(title_block.iter(W + "t"))
            text_nodes[0].text = title
            for node in text_nodes[1:]:
                node.text = ""

        for item in list(body)[:first_heading]:
            body.remove(item)
        toc_title = ET.fromstring(f'<w:p xmlns:w="{WORD_NS}"><w:pPr><w:pageBreakBefore/><w:jc w:val="center"/><w:spacing w:before="240" w:after="240"/><w:ind w:firstLine="0"/></w:pPr><w:r><w:rPr><w:rFonts w:eastAsia="黑体"/><w:b/><w:sz w:val="32"/></w:rPr><w:t>目录</w:t></w:r></w:p>')
        toc = ET.fromstring(f'<w:p xmlns:w="{WORD_NS}"><w:r><w:fldChar w:fldCharType="begin" w:dirty="true"/></w:r><w:r><w:instrText xml:space="preserve">TOC \\o "1-3" \\h \\z \\u</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>目录将在Word或LibreOffice中更新</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
        for index, item in enumerate(cover_blocks + [toc_title, toc]):
            body.insert(index, item)

        # Use one fresh multilevel list only for headings; references are unnumbered.
        style_levels = {}
        for style in styles.findall(W + "style"):
            name = style.find(W + "name")
            match = re.fullmatch(r"heading\s*([123])", name.get(W + "val", "").lower()) if name is not None else None
            if match:
                style_levels[style.get(W + "styleId")] = int(match.group(1)) - 1
        abstract_id = 1 + max((int(item.get(W + "abstractNumId")) for item in numbering.findall(W + "abstractNum")), default=-1)
        num_id = 1 + max((int(item.get(W + "numId")) for item in numbering.findall(W + "num")), default=0)
        abstract = ET.Element(W + "abstractNum", {W + "abstractNumId": str(abstract_id)})
        ET.SubElement(abstract, W + "multiLevelType", {W + "val": "multilevel"})
        for level in range(3):
            definition = ET.SubElement(abstract, W + "lvl", {W + "ilvl": str(level)})
            ET.SubElement(definition, W + "start", {W + "val": "1"})
            ET.SubElement(definition, W + "numFmt", {W + "val": "decimal"})
            if level:
                ET.SubElement(definition, W + "lvlRestart", {W + "val": str(level)})
            ET.SubElement(definition, W + "lvlText", {W + "val": ".".join(f"%{index + 1}" for index in range(level + 1))})
            ET.SubElement(definition, W + "suff", {W + "val": "space"})
            ET.SubElement(definition, W + "lvlJc", {W + "val": "left"})
            properties = ET.SubElement(definition, W + "pPr")
            ET.SubElement(properties, W + "ind", {W + "left": "0", W + "hanging": "0"})
        numbering.insert(len(numbering.findall(W + "abstractNum")), abstract)
        number = ET.SubElement(numbering, W + "num", {W + "numId": str(num_id)})
        ET.SubElement(number, W + "abstractNumId", {W + "val": str(abstract_id)})

        for paragraph in body.findall(W + "p"):
            properties = paragraph_properties(paragraph)
            style = properties.find(W + "pStyle")
            level = style_levels.get(style.get(W + "val")) if style is not None else None
            text = word_text(paragraph)
            if level is not None:
                previous = properties.find(W + "numPr")
                if previous is not None:
                    properties.remove(previous)
                numbers = ET.SubElement(properties, W + "numPr")
                ET.SubElement(numbers, W + "ilvl", {W + "val": str(level)})
                ET.SubElement(numbers, W + "numId", {W + "val": "0" if text == "参考文献" else str(num_id)})
                if level == 0 and properties.find(W + "pageBreakBefore") is None:
                    ET.SubElement(properties, W + "pageBreakBefore")
            if re.match(r"[表图]\d+-\d+\s", text):
                set_property(properties, "ind", firstLine="0")
                set_property(properties, "jc", val="center")
                if text.startswith("表") and properties.find(W + "keepNext") is None:
                    ET.SubElement(properties, W + "keepNext")
            if paragraph.find(".//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline") is not None:
                set_property(properties, "jc", val="center")
                set_property(properties, "ind", firstLine="0")
                set_property(properties, "keepNext")

        replacements = {
            "word/document.xml": xml_bytes(document, namespaces),
            "word/styles.xml": xml_bytes(styles, style_namespaces),
            "word/numbering.xml": xml_bytes(numbering, numbering_namespaces),
        }
        temporary = docx.with_suffix(".covered.docx")
        with ZipFile(temporary, "w", ZIP_DEFLATED) as target:
            for item in generated.infolist():
                target.writestr(item, replacements.get(item.filename, generated.read(item.filename)))
    os.replace(temporary, docx)


def repair_pandoc_image_relationships(docx: Path) -> None:
    """Disambiguate old Pandoc image IDs colliding with template footers."""
    with ZipFile(docx) as source:
        document, document_ns = xml_root(source.read("word/document.xml"))
        relationships, relationship_ns = xml_root(source.read("word/_rels/document.xml.rels"))
        groups = {}
        for item in relationships:
            groups.setdefault(item.get("Id"), []).append(item)
        next_id = max((int(value[3:]) for value in groups if re.fullmatch(r"rId\d+", value)), default=0) + 1
        repaired = 0
        for identifier, items in groups.items():
            if len(items) == 1:
                continue
            images = [item for item in items if item.get("Type") == R[1:-1] + "/image"]
            references = [item for item in items if item.get("Type") in {
                R[1:-1] + "/header", R[1:-1] + "/footer",
            }]
            if len(items) != 2 or len(images) != 1 or len(references) != 1:
                raise RuntimeError(f"Unexpected duplicate Pandoc relationship ID: {identifier}")
            blips = [item for item in document.iter(A + "blip") if item.get(R + "embed") == identifier]
            if not blips:
                raise RuntimeError(f"The colliding image relationship has no picture: {identifier}")
            replacement = f"rId{next_id}"
            next_id += 1
            images[0].set("Id", replacement)
            for blip in blips:
                blip.set(R + "embed", replacement)
            repaired += 1
        by_id = {item.get("Id"): item for item in relationships}
        if len(by_id) != len(relationships):
            raise RuntimeError("The document relationship IDs are still ambiguous")
        for blip in document.iter(A + "blip"):
            item = by_id.get(blip.get(R + "embed"))
            if item is None or item.get("Type") != R[1:-1] + "/image" or item.get("TargetMode", "Internal") != "Internal":
                raise RuntimeError("A report picture does not reference an embedded image")
            target = PurePosixPath(item.get("Target", ""))
            if target.is_absolute() or ".." in target.parts or target.parts[:1] != ("media",):
                raise RuntimeError("A report image relationship has an invalid target")
            if "word/" + target.as_posix() not in source.namelist():
                raise RuntimeError("An embedded report image part is missing")
        if not repaired:
            return
        replacements = {
            "word/document.xml": xml_bytes(document, document_ns),
            "word/_rels/document.xml.rels": xml_bytes(relationships, relationship_ns),
        }
        temporary = docx.with_suffix(".relationships.docx")
        with ZipFile(temporary, "w", ZIP_DEFLATED) as target:
            for item in source.infolist():
                target.writestr(item, replacements.get(item.filename, source.read(item.filename)))
    os.replace(temporary, docx)
    print(f"Repaired {repaired} Pandoc image/template relationship ID collisions", flush=True)


def prepare_docx(docx: Path) -> None:
    """Define table-cell style, widths and three-line borders before Office opens the DOCX."""
    temporary = docx.with_suffix(".styled.docx")
    with ZipFile(docx, "r") as source, ZipFile(temporary, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/styles.xml":
                styles, namespaces = xml_root(data)
                if not any(style.find(W + "name") is not None and style.find(W + "name").get(W + "val") == "Compact"
                           for style in styles.findall(W + "style")):
                    compact = COMPACT_STYLE.replace(b"<w:style ", f'<w:style xmlns:w="{WORD_NS}" '.encode(), 1)
                    styles.append(ET.fromstring(compact))
                data = xml_bytes(styles, namespaces)
            elif item.filename == "word/document.xml":
                data = size_tables(data)
            target.writestr(item, data)
    os.replace(temporary, docx)


def report_cover_blocks(document: ET.Element) -> list[ET.Element]:
    blocks = []
    for block in document.find(W + "body"):
        if block.tag == W + "p" and word_text(block) == "目录":
            return blocks
        blocks.append(block)
    raise RuntimeError("Could not locate the report cover boundary")


def restore_libreoffice_cover_paragraph(document: ET.Element, expected: list[ET.Element]) -> None:
    """Restore only an empty trailing cover paragraph consumed by Writer."""
    def signatures(blocks):
        return [(block.tag, re.sub(r"\s+", "", word_text(block)),
                 tuple(len(row.findall(W + "tc")) for row in block.findall(W + "tr")))
                for block in blocks]

    actual = report_cover_blocks(document)
    wanted = signatures(expected)
    if signatures(actual) == wanted:
        return
    if (signatures(actual) != wanted[:-1] or wanted[-1] != (W + "p", "", ())
            or actual[-1].tag != W + "p" or word_text(actual[-1]).strip()):
        raise RuntimeError("LibreOffice changed the preserved cover beyond an empty boundary paragraph")
    paragraph = deepcopy(actual[-1])
    properties = paragraph_properties(paragraph)
    section = properties.find(W + "sectPr")
    if section is None:
        raise RuntimeError("The preserved cover has no section boundary")
    properties.remove(section)
    body = document.find(W + "body")
    body.insert(len(actual) - 1, paragraph)
    if signatures(report_cover_blocks(document)) != wanted:
        raise RuntimeError("Could not restore the preserved cover paragraph")


def canonicalize_libreoffice_table_borders(docx: Path, expected_cover: list[ET.Element] | None = None) -> None:
    """Move Writer's equivalent cell borders back to direct three-line tables."""
    with ZipFile(docx) as source:
        document, namespaces = xml_root(source.read("word/document.xml"))
        if expected_cover is not None:
            restore_libreoffice_cover_paragraph(document, expected_cover)
        body = document.find(W + "body")
        first = next((index for index, block in enumerate(body)
                      if block.tag == W + "p" and word_text(block) in REPORT_BODY_HEADINGS), None)
        if first is None:
            raise RuntimeError("Could not locate the report tables after LibreOffice export")
        tables = [block for block in list(body)[first:] if block.tag == W + "tbl"]
        for table in tables:
            rows = table.findall(W + "tr")
            properties = table.find(W + "tblPr")
            if properties is None or len(rows) < 2 or properties.find(W + "tblBorders") is not None:
                raise RuntimeError("Unexpected LibreOffice table border representation")
            for index, row in enumerate(rows):
                expected = {}
                if index == 0:
                    expected = {"top": ("single", "12"), "bottom": ("single", "6")}
                elif index == len(rows) - 1:
                    expected = {"bottom": ("single", "12")}
                for cell in row.findall(W + "tc"):
                    borders = cell.find(W + "tcPr/" + W + "tcBorders")
                    actual = {} if borders is None else {
                        border.tag.rsplit("}", 1)[-1]: (border.get(W + "val"), border.get(W + "sz"))
                        for border in borders if border.get(W + "val") not in {"nil", "none"}
                    }
                    if actual != expected or (borders is not None and any(
                        border.get(W + "color", "auto") not in {"auto", "000000"}
                        for border in borders if border.get(W + "val") not in {"nil", "none"}
                    )):
                        raise RuntimeError("LibreOffice changed the visible three-line table borders")
            borders = ET.Element(W + "tblBorders")
            layout = properties.find(W + "tblLayout")
            properties.insert(list(properties).index(layout) if layout is not None else len(properties), borders)
            for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
                set_border(borders, name, "single" if name in {"top", "bottom"} else "nil",
                           size="12" if name in {"top", "bottom"} else None)
            for row in rows:
                for cell in row.findall(W + "tc"):
                    properties = cell.find(W + "tcPr")
                    for borders in properties.findall(W + "tcBorders"):
                        properties.remove(borders)
                    if row is rows[0]:
                        borders = ET.SubElement(properties, W + "tcBorders")
                        set_border(borders, "bottom", "single", size="6")
        temporary = docx.with_suffix(".tables.docx")
        with ZipFile(temporary, "w", ZIP_DEFLATED) as target:
            for item in source.infolist():
                data = xml_bytes(document, namespaces) if item.filename == "word/document.xml" else source.read(item.filename)
                target.writestr(item, data)
    os.replace(temporary, docx)
    print(f"Canonicalized {len(tables)} equivalent three-line table borders", flush=True)


def sanitize_docx_metadata(docx: Path) -> None:
    """Remove local author and WPS device identifiers from a report package."""
    temporary = docx.with_suffix(".sanitized.docx")
    with ZipFile(docx, "r") as source, ZipFile(temporary, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "docProps/core.xml":
                root, namespaces = xml_root(data)
                for tag in (DC + "creator", CP + "lastModifiedBy"):
                    value = root.find(tag)
                    if value is None:
                        value = ET.SubElement(root, tag)
                    value.text = "PolyCamera"
                data = xml_bytes(root, namespaces)
            elif item.filename == "docProps/custom.xml":
                root, namespaces = xml_root(data)
                for child in list(root):
                    root.remove(child)
                data = xml_bytes(root, namespaces)
            target.writestr(item, data)
    os.replace(temporary, docx)


def separate_front_matter(document: ET.Element, *, libreoffice_boundary: bool = False) -> None:
    """Keep the cover unnumbered, number the TOC in Roman numerals, and start the body at 1."""
    body = document.find(W + "body")
    section = body.find(W + "sectPr")
    blocks = list(body)
    toc_index = next(index for index, block in enumerate(blocks)
                     if block.tag == W + "p" and word_text(block) == "目录")
    heading = next(block for block in blocks[toc_index + 1:]
                   if block.tag == W + "p" and word_text(block) in REPORT_BODY_HEADINGS)
    if section is None or toc_index == 0 or blocks[toc_index - 1].tag != W + "p":
        raise RuntimeError("Could not locate the cover, TOC, and body section boundaries")

    def configured_section(page_format: str, numbered: bool) -> ET.Element:
        result = deepcopy(section)
        for reference in list(result):
            if reference.tag in {W + "headerReference", W + "footerReference"}:
                if not numbered or reference.get(W + "type") == "first":
                    result.remove(reference)
            elif reference.tag == W + "titlePg":
                result.remove(reference)
        section_type = result.find(W + "type")
        if section_type is None:
            section_type = ET.Element(W + "type")
            page_size = result.find(W + "pgSz")
            result.insert(list(result).index(page_size), section_type)
        section_type.set(W + "val", "nextPage")
        set_property(result, "pgNumType", fmt=page_format, start="1")
        return result

    cover_end = blocks[toc_index - 1]
    if libreoffice_boundary:
        # Writer consumes an empty paragraph carrying a section break on DOCX
        # import/export. Give it a separate boundary so every original cover
        # paragraph survives; Word retains the original boundary directly.
        cover_end = ET.Element(W + "p")
        properties = paragraph_properties(cover_end)
        set_property(properties, "spacing", before="0", after="0", line="20", lineRule="exact")
        set_property(properties, "snapToGrid", val="0")
        body.insert(toc_index, cover_end)
    cover_properties = paragraph_properties(cover_end)
    cover_properties.append(configured_section("decimal", False))
    toc_boundary = ET.Element(W + "p")
    boundary_properties = paragraph_properties(toc_boundary)
    set_property(boundary_properties, "spacing", before="0", after="0", line="20", lineRule="exact")
    set_property(boundary_properties, "snapToGrid", val="0")
    boundary_properties.append(configured_section("upperRoman", True))
    body.insert(list(body).index(heading), toc_boundary)
    body.remove(section)
    body.append(configured_section("decimal", True))
    for paragraph in (blocks[toc_index], heading):
        properties = paragraph_properties(paragraph)
        for page_break in properties.findall(W + "pageBreakBefore"):
            properties.remove(page_break)


def finalize_report_layout(
    docx: Path, *, number_front_matter: bool = False, libreoffice_boundary: bool = False
) -> None:
    """Use the template's 20 pt body spacing and add page fields to non-cover footers."""
    with ZipFile(docx) as source:
        document, document_ns = xml_root(source.read("word/document.xml"))
        styles, style_ns = xml_root(source.read("word/styles.xml"))
        normal_id = next(style.get(W + "styleId") for style in styles.findall(W + "style")
                         if style.get(W + "type") == "paragraph" and style.get(W + "default") == "1")
        if not any(style.get(W + "styleId") == "FirstParagraph" for style in styles.findall(W + "style")):
            first = ET.SubElement(styles, W + "style", {W + "type": "paragraph", W + "styleId": "FirstParagraph"})
            ET.SubElement(first, W + "name", {W + "val": "First Paragraph"})
            ET.SubElement(first, W + "basedOn", {W + "val": normal_id})
            ET.SubElement(first, W + "next", {W + "val": normal_id})
        for style in styles.findall(W + "style"):
            name = style.find(W + "name")
            if name is None or name.get(W + "val", "").casefold() not in {"normal", "body text", "first paragraph"}:
                continue
            properties = style.find(W + "pPr")
            if properties is None:
                properties = ET.Element(W + "pPr")
                run_properties = style.find(W + "rPr")
                style.insert(list(style).index(run_properties) if run_properties is not None else len(style), properties)
            set_property(properties, "spacing", before="0", after="0", line="400", lineRule="exact")
            set_property(properties, "snapToGrid", val="0")
            run_properties = style.find(W + "rPr")
            if run_properties is None:
                run_properties = ET.SubElement(style, W + "rPr")
            set_property(run_properties, "lang", val="en-US", eastAsia="zh-CN")
        for paragraph in document.iter(W + "p"):
            properties = paragraph_properties(paragraph)
            set_property(properties, "snapToGrid", val="0")
        body = document.find(W + "body")
        for paragraph in body.findall(W + "p"):
            properties = paragraph_properties(paragraph)
            set_property(properties, "wordWrap", val="1")
            if re.match(r"^[图表]\d+-\d+\s", word_text(paragraph)):
                set_property(properties, "keepLines")
                if word_text(paragraph).startswith("表"):
                    set_property(properties, "keepNext")
            if re.match(r"^\[\d+\]\s", word_text(paragraph)):
                set_property(properties, "keepLines")
                indent = set_property(properties, "ind", left="400", hanging="400")
                indent.attrib.pop(W + "firstLine", None)
                indent.attrib.pop(W + "firstLineChars", None)
            if paragraph.find(".//{http://schemas.openxmlformats.org/officeDocument/2006/math}oMathPara") is not None:
                set_property(properties, "spacing", before="100", after="100", line="240", lineRule="auto")
                set_property(properties, "ind", firstLine="0")
                set_property(properties, "keepLines")
            if paragraph.find(".//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline") is not None:
                set_property(properties, "spacing", before="0", after="0", line="240", lineRule="auto")
                set_property(properties, "keepNext")

        # Keep an equation's introductory sentence with its displayed expression.
        blocks = list(body)
        for previous, following in zip(blocks, blocks[1:]):
            if (previous.tag == W + "p" and following.tag == W + "p"
                    and word_text(previous).rstrip().endswith(("：", ":"))
                    and following.find(".//" + M + "oMathPara") is not None):
                set_property(paragraph_properties(previous), "keepNext")

        if number_front_matter:
            separate_front_matter(document, libreoffice_boundary=libreoffice_boundary)

        relationships = ET.fromstring(source.read("word/_rels/document.xml.rels"))
        targets = {item.get("Id"): item.get("Target") for item in relationships}
        replacements = {}
        relationship_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
        for reference in document.iter(W + "footerReference"):
            if reference.get(W + "type") == "first":
                continue
            target = targets[reference.get(relationship_ns + "id")]
            if not re.fullmatch(r"footer\d+\.xml", target):
                raise RuntimeError(f"Unexpected footer target: {target}")
            part = "word/" + target
            footer, footer_ns = xml_root(source.read(part))
            if any(re.search(r"\bPAGE\b", item.text or "") for item in footer.iter(W + "instrText")):
                continue
            if any(re.search(r"\bPAGE\b", item.get(W + "instr", "")) for item in footer.iter(W + "fldSimple")):
                continue
            paragraph = footer.find(W + "p") if not word_text(footer).strip() else None
            if paragraph is None:
                paragraph = ET.SubElement(footer, W + "p")
            properties = paragraph_properties(paragraph)
            set_property(properties, "ind", firstLine="0", left="0", right="0")
            set_property(properties, "jc", val="center")
            set_property(properties, "snapToGrid", val="0")
            field = ET.SubElement(paragraph, W + "fldSimple", {W + "instr": " PAGE "})
            run = ET.SubElement(field, W + "r")
            ET.SubElement(run, W + "t").text = "1"
            replacements[part] = xml_bytes(footer, footer_ns)
        replacements["word/document.xml"] = xml_bytes(document, document_ns)
        replacements["word/styles.xml"] = xml_bytes(styles, style_ns)
        temporary = docx.with_suffix(".layout.docx")
        with ZipFile(temporary, "w", ZIP_DEFLATED) as target:
            for item in source.infolist():
                target.writestr(item, replacements.get(item.filename, source.read(item.filename)))
    os.replace(temporary, docx)


def uno_property(name: str, value: object):
    from com.sun.star.beans import PropertyValue

    result = PropertyValue()
    result.Name = name
    result.Value = value
    return result


def free_local_port() -> int:
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return int(handle.getsockname()[1])


def mathematical_content(element: ET.Element) -> str:
    """Read mathematical symbols, including OMML delimiters, accents and operators."""
    name = element.tag.rsplit("}", 1)[-1]
    if name == "t":
        return element.text or ""
    if name.endswith("Pr"):
        return ""
    if name == "f":
        numerator, denominator = element.find(M + "num"), element.find(M + "den")
        return "fraction(" + mathematical_content(numerator) + ";" + mathematical_content(denominator) + ")"
    script_slots = {
        "sSub": ("e", "sub"),
        "sSup": ("e", "sup"),
        "sSubSup": ("e", "sub", "sup"),
        "sPre": ("sub", "sup", "e"),
        "limLow": ("e", "lim"),
        "limUpp": ("e", "lim"),
    }
    if name in script_slots:
        parts = []
        for slot in script_slots[name]:
            child = element.find(M + slot)
            parts.append(f"{slot}={mathematical_content(child) if child is not None else ''}")
        return name + "(" + ";".join(parts) + ")"
    if name == "rad":
        degree, base = element.find(M + "deg"), element.find(M + "e")
        return ("radical(deg=" + (mathematical_content(degree) if degree is not None else "")
                + ";e=" + (mathematical_content(base) if base is not None else "") + ")")
    if name == "d":
        def delimiter(property_name: str, default: str) -> str:
            item = element.find(M + "dPr/" + M + property_name)
            return item.get(M + "val", default) if item is not None else default

        return (delimiter("begChr", "(")
                + delimiter("sepChr", "|").join(mathematical_content(item) for item in element.findall(M + "e"))
                + delimiter("endChr", ")"))
    symbols = {"acc": ("accPr", "\u0302"), "nary": ("naryPr", "∫"),
               "groupChr": ("groupChrPr", "⏞")}
    prefix = ""
    if name in symbols:
        properties, default = symbols[name]
        item = element.find(M + properties + "/" + M + "chr")
        prefix = item.get(M + "val", default) if item is not None else default
        if name == "acc":
            # LibreOffice stores the same accents using spacing ASCII glyphs.
            prefix = {"^": "\u0302", "~": "\u0303", "¯": "\u0305"}.get(prefix, prefix)
    elif name == "bar":
        prefix = "\u0305"
    if name == "nary":
        lower, upper, base = element.find(M + "sub"), element.find(M + "sup"), element.find(M + "e")
        return (prefix + "nary(sub=" + (mathematical_content(lower) if lower is not None else "")
                + ";sup=" + (mathematical_content(upper) if upper is not None else "")
                + ";e=" + (mathematical_content(base) if base is not None else "") + ")")
    return prefix + "".join(mathematical_content(item) for item in element)


def equation_signatures(docx: Path) -> list[str]:
    with ZipFile(docx) as archive:
        document = ET.fromstring(archive.read("word/document.xml"))
    return [re.sub(r"[\s\u200b]+", "", mathematical_content(equation))
            for equation in document.iter(M + "oMath")]


def verify_equation_roundtrip(
    docx: Path, expected: list[str], *, glyph_equivalences: dict[str, str] | None = None
) -> None:
    actual = equation_signatures(docx)
    if len(actual) != len(expected):
        raise RuntimeError(f"Equation count changed during export: {len(expected)} -> {len(actual)}")
    def canonicalize(value: str) -> str:
        for source, replacement in (glyph_equivalences or {}).items():
            value = value.replace(source, replacement)
        return value

    differences = [f"Equation {number}: {source!r} -> {exported!r}"
                    for number, (source, exported) in enumerate(zip(expected, actual), 1)
                    if canonicalize(source) != canonicalize(exported)]
    if differences:
        raise RuntimeError("Mathematical content changed during export:\n" + "\n".join(differences))
    normalized = sum(source != exported for source, exported in zip(expected, actual))
    suffix = f" ({normalized} equations contain backend-normalized glyphs)" if normalized else ""
    print(f"Verified all {len(actual)} native Word equations after conversion{suffix}", flush=True)


def update_toc_and_export_libreoffice(
    docx: Path, pdf: Path, libreoffice: str, *, preserve_cover: bool = False
) -> None:
    distro_packages = Path("/usr/lib/python3/dist-packages")
    if distro_packages.exists() and str(distro_packages) not in sys.path:
        sys.path.insert(0, str(distro_packages))
    try:
        import uno
    except ImportError as error:
        raise RuntimeError(
            "LibreOffice Python UNO bindings are required; run with a Python environment that can import uno"
        ) from error

    expected_equations = equation_signatures(docx)
    expected_cover = None
    if preserve_cover:
        with ZipFile(docx) as source:
            cover = report_cover_blocks(ET.fromstring(source.read("word/document.xml")))
        # The final empty block is the transient Writer save boundary added
        # by separate_front_matter, not part of the original cover.
        if not cover or word_text(cover[-1]).strip() or cover[-1].find(W + "pPr/" + W + "sectPr") is None:
            raise RuntimeError("The LibreOffice cover save boundary is missing")
        expected_cover = cover[:-1]
    port = free_local_port()
    with tempfile.TemporaryDirectory(prefix="opening-report-lo-", dir=temporary_parent()) as profile:
        print("Starting LibreOffice...", flush=True)
        process = subprocess.Popen(
            [
                libreoffice,
                f"-env:UserInstallation={Path(profile).resolve().as_uri()}",
                "--headless",
                f"--accept=socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext",
                "--norestore",
                "--nodefault",
                "--nofirststartwizard",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            local_context = uno.getComponentContext()
            resolver = local_context.ServiceManager.createInstanceWithContext(
                "com.sun.star.bridge.UnoUrlResolver", local_context
            )
            context = None
            for _ in range(100):
                try:
                    context = resolver.resolve(
                        f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
                    )
                    break
                except Exception:
                    time.sleep(0.1)
            if context is None:
                raise RuntimeError("Could not connect to the headless LibreOffice process")
            desktop = context.ServiceManager.createInstanceWithContext(
                "com.sun.star.frame.Desktop", context
            )
            # Writer can repaginate after a DOCX save/reload. Converge the
            # cached TOC against the actual canonical package before export.
            for roundtrip in range(4):
                print(f"Loading the report (layout pass {roundtrip + 1}/4)...", flush=True)
                document = desktop.loadComponentFromURL(
                    uno.systemPathToFileUrl(str(docx.resolve())),
                    "_blank", 0, (uno_property("Hidden", True),),
                )
                if document is None:
                    raise RuntimeError(f"LibreOffice could not load {docx}")
                indexes = document.getDocumentIndexes()
                if indexes.getCount() != 1:
                    document.close(True)
                    raise RuntimeError("The report must contain exactly one table of contents")
                index = indexes.getByIndex(0)
                cached_contents = index.getAnchor().getString()
                for cycle in range(2):
                    print(f"Updating the contents ({cycle + 1}/2)...", flush=True)
                    document.refresh()
                    document.getTextFields().refresh()
                    index.update()
                if roundtrip and index.getAnchor().getString() == cached_contents:
                    print("Verified stable contents after DOCX reload", flush=True)
                    break
                print("Saving the editable Word report...", flush=True)
                document.store()
                document.close(True)
                canonicalize_libreoffice_table_borders(docx, expected_cover)
                verify_equation_roundtrip(docx, expected_equations)
            else:
                raise RuntimeError("The table of contents did not converge after four DOCX reloads")
            # This final load has the same TOC as the saved DOCX. Do not save
            # through Writer again: it redistributes the equivalent borders.
            pdf.parent.mkdir(parents=True, exist_ok=True)
            print("Exporting the PDF...", flush=True)
            document.storeToURL(
                uno.systemPathToFileUrl(str(pdf.resolve())),
                (uno_property("FilterName", "writer_pdf_Export"),),
            )
            document.close(True)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def find_pandoc() -> str | None:
    """Return Pandoc from PATH or its standard Windows installation directories."""
    executable = shutil.which("pandoc")
    if executable:
        return executable
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Pandoc" / "pandoc.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Pandoc" / "pandoc.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def find_word() -> str | None:
    """Return the installed Microsoft Word executable on Windows, if available."""
    if os.name != "nt":
        return None
    executable = shutil.which("WINWORD.EXE")
    if executable:
        return executable
    try:
        import winreg

        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(
                    hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\WINWORD.EXE"
                ) as key:
                    value, _ = winreg.QueryValueEx(key, None)
            except OSError:
                continue
            if Path(value).is_file():
                return value
    except ImportError:
        pass
    return None


def word_processes(powershell: str) -> set[tuple[int, int]]:
    """Return Word process IDs paired with their UTC start-time ticks."""
    command = (
        "$processes = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue); "
        "$processes | ForEach-Object { \"$($_.Id),$($_.StartTime.ToUniversalTime().Ticks)\" }; exit 0"
    )
    result = subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=30,
        check=True,
    )
    identities = set()
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        pid_text, ticks_text = line.strip().split(",", 1)
        identities.add((int(pid_text), int(ticks_text)))
    return identities


def automation_word_processes(powershell: str) -> set[tuple[int, int]]:
    """Return only Word processes launched through the COM automation command line."""
    command = (
        "$items = @(Get-CimInstance Win32_Process -Filter \"Name = 'WINWORD.EXE'\" "
        "-ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match '(?i)/Automation\\s+-Embedding' }); "
        "$items | ForEach-Object { $p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; "
        "if ($null -ne $p) { \"$($p.Id),$($p.StartTime.ToUniversalTime().Ticks)\" } }; exit 0"
    )
    result = subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=30,
        check=True,
    )
    identities = set()
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        pid_text, ticks_text = line.strip().split(",", 1)
        identities.add((int(pid_text), int(ticks_text)))
    return identities


def stop_word_process(powershell: str, identity: tuple[int, int]) -> None:
    """Stop a Word process only when both its PID and start time still match."""
    pid, ticks = identity
    command = (
        f"$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
        f"if ($null -ne $p -and $p.ProcessName -eq 'WINWORD' "
        f"-and $p.StartTime.ToUniversalTime().Ticks -eq {ticks}) {{ "
        f"Stop-Process -Id {pid} -Force; Wait-Process -Id {pid} -Timeout 30 -ErrorAction SilentlyContinue }}"
    )
    subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=45,
        check=False,
    )


def stop_failed_word_processes(
    powershell: str, record: Path, processes_before: set[tuple[int, int]]
) -> None:
    """Clean up the recorded instance, or the unique new Word process if recording never completed."""
    recorded = None
    if record.is_file():
        try:
            pid_text, ticks_text = record.read_text(encoding="ascii").strip().split(",", 1)
            recorded = (int(pid_text), int(ticks_text))
        except (OSError, ValueError):
            pass
    if recorded is not None:
        stop_word_process(powershell, recorded)
        return
    new_processes = automation_word_processes(powershell) - processes_before
    if len(new_processes) == 1:
        stop_word_process(powershell, new_processes.pop())


def update_toc_and_export_word(docx: Path, pdf: Path) -> None:
    """Update fields and export PDF through Microsoft Word COM automation."""
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        raise RuntimeError("PowerShell is required for the Microsoft Word export backend")
    expected_equations = equation_signatures(docx)
    pdf.parent.mkdir(parents=True, exist_ok=True)
    script_text = r'''
param(
    [Parameter(Mandatory = $true)][string]$Docx,
    [Parameter(Mandatory = $true)][string]$Pdf,
    [Parameter(Mandatory = $true)][string]$WordPidFile
)
$ErrorActionPreference = "Stop"
$word = $null
$document = $null
$cleanupError = $null
$wordProcessesBefore = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $newWordProcesses = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue | Where-Object {
        $_.Id -notin $wordProcessesBefore
    })
    if ($newWordProcesses.Count -ne 1) {
        throw "Could not identify the dedicated Word automation process"
    }
    $wordProcess = $newWordProcesses[0]
    $wordProcessRecord = "$($wordProcess.Id),$($wordProcess.StartTime.ToUniversalTime().Ticks)"
    [IO.File]::WriteAllText($WordPidFile, $wordProcessRecord, [Text.Encoding]::ASCII)
    $document = $word.Documents.Open($Docx, $false, $false, $false)
    if ($document.TablesOfContents.Count -ne 1) {
        throw "The report must contain exactly one table of contents"
    }
    for ($cycle = 0; $cycle -lt 2; $cycle++) {
        $document.Fields.Update() | Out-Null
        for ($index = 1; $index -le $document.TablesOfContents.Count; $index++) {
            $document.TablesOfContents.Item($index).Update()
        }
        $document.Repaginate()
    }
    $document.Save()
    $document.ExportAsFixedFormat($Pdf, 17)
} finally {
    if ($null -ne $document) {
        try {
            $document.Close($false)
        } catch {
            $cleanupError = $_
        }
        try {
            [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($document)
        } catch {
        }
        $document = $null
    }
    if ($null -ne $word) {
        try {
            $word.Quit()
        } catch {
            if ($null -eq $cleanupError) {
                $cleanupError = $_
            }
        }
        try {
            [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($word)
        } catch {
        }
        $word = $null
    }
    if ($null -ne $cleanupError) {
        throw $cleanupError
    }
}
'''.strip()
    with tempfile.TemporaryDirectory(prefix="opening-report-word-", dir=temporary_parent()) as directory:
        script = Path(directory) / "export_report.ps1"
        word_process_record = Path(directory) / "word-process.txt"
        script.write_text(script_text, encoding="ascii")
        print("Updating the contents and exporting with Microsoft Word...", flush=True)
        processes_before = word_processes(powershell)
        process = subprocess.Popen(
            [
                powershell,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Docx",
                str(docx),
                "-Pdf",
                str(pdf),
                "-WordPidFile",
                str(word_process_record),
            ],
        )
        try:
            return_code = process.wait(timeout=300)
        except subprocess.TimeoutExpired as error:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=30)
            stop_failed_word_processes(powershell, word_process_record, processes_before)
            raise RuntimeError("Microsoft Word export exceeded the 300 second timeout") from error
        if return_code:
            stop_failed_word_processes(powershell, word_process_record, processes_before)
            raise subprocess.CalledProcessError(return_code, process.args)
    verify_equation_roundtrip(
        docx,
        expected_equations,
        glyph_equivalences={"\u2212": "-", "\u2113": "l", "\u2032": "'"},
    )


def publish_artifact_pair(staged_docx: Path, staged_pdf: Path, docx: Path, pdf: Path) -> None:
    """Publish the two report artifacts together, restoring the old pair on partial failure."""
    pairs = ((staged_docx, docx), (staged_pdf, pdf))
    backup_root = Path(tempfile.mkdtemp(prefix=".opening-report-backup-", dir=docx.parent))
    retain_backups = False
    try:
        backups: dict[Path, Path] = {}
        for index, (_, target) in enumerate(pairs):
            if target.exists():
                backup = backup_root / f"{index}-{target.name}"
                shutil.copy2(target, backup)
                backups[target] = backup
        published: list[Path] = []
        try:
            for staged, target in pairs:
                os.replace(staged, target)
                published.append(target)
        except Exception as publish_error:
            rollback_errors = []
            for target in reversed(published):
                try:
                    backup = backups.get(target)
                    if backup is None:
                        target.unlink(missing_ok=True)
                    else:
                        os.replace(backup, target)
                except Exception as rollback_error:
                    rollback_errors.append(f"{target}: {rollback_error}")
            if rollback_errors:
                retain_backups = True
                raise RuntimeError(
                    f"Report publication failed and rollback was incomplete; backups remain in {backup_root}: "
                    + "; ".join(rollback_errors)
                ) from publish_error
            raise
    finally:
        if not retain_backups:
            shutil.rmtree(backup_root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--preserve-cover", type=Path, help="Copy the original Word cover, including its filled tables")
    parser.add_argument("--cover-title", help="Fill only an original placeholder title; leave an already filled title intact")
    parser.add_argument(
        "--office-backend",
        choices=("auto", "libreoffice", "word"),
        default="auto",
        help="Office suite used to update the TOC and export PDF (default: auto)",
    )
    args = parser.parse_args()

    for name in ("markdown", "reference", "docx", "pdf", "preserve_cover"):
        path = getattr(args, name)
        if path is None:
            continue
        resolved = path.resolve(strict=name in {"markdown", "reference", "preserve_cover"})
        if not resolved.is_relative_to(WORKSPACE):
            raise ValueError(f"{name} must be inside the workspace")
        if not resolved.parent.is_dir():
            raise ValueError(f"Parent directory is missing: {resolved.parent}")
        setattr(args, name, resolved)
    inputs = {args.markdown, args.reference, args.preserve_cover}
    if args.docx in inputs or args.pdf in inputs or args.docx == args.pdf:
        raise ValueError("Output files must be distinct from every input")
    if args.docx.suffix != ".docx" or args.pdf.suffix != ".pdf":
        raise ValueError("Output extensions must be .docx and .pdf")
    if args.docx.parent != args.pdf.parent:
        raise ValueError("DOCX and PDF outputs must use the same directory for paired publication")
    if args.cover_title and not args.preserve_cover:
        raise ValueError("--cover-title requires --preserve-cover")

    pandoc = find_pandoc()
    libreoffice = shutil.which("libreoffice") or shutil.which("soffice")
    word = find_word()
    if not pandoc:
        raise RuntimeError("pandoc must be available")
    backend = args.office_backend
    if backend == "auto":
        if os.name == "nt" and word:
            backend = "word"
        elif libreoffice:
            backend = "libreoffice"
        else:
            backend = "word" if word else ""
    if backend == "libreoffice" and not libreoffice:
        raise RuntimeError("LibreOffice (libreoffice or soffice) is not available")
    if backend == "word" and not word:
        raise RuntimeError("Microsoft Word is not available")
    if not backend:
        raise RuntimeError("LibreOffice or Microsoft Word must be available")
    print(f"Using {backend} as the office export backend", flush=True)
    # Publish both artifacts only after the whole conversion succeeds.
    with tempfile.TemporaryDirectory(prefix=".opening-report-build-", dir=args.docx.parent) as directory:
        staged_docx = Path(directory) / args.docx.name
        staged_pdf = Path(directory) / args.pdf.name
        print("Generating the report with Pandoc...", flush=True)
        subprocess.run(
            [
                pandoc,
                str(args.markdown),
                "--from=markdown+raw_attribute-implicit_figures",
                "--to=docx",
                f"--reference-doc={args.reference}",
                f"--resource-path={args.markdown.parent}",
                "--metadata=lang:zh-CN",
                f"--output={staged_docx}",
            ],
            check=True,
        )
        print("Applying the cover and report layout...", flush=True)
        repair_pandoc_image_relationships(staged_docx)
        prepare_docx(staged_docx)
        if args.preserve_cover:
            preserve_cover_and_number_headings(staged_docx, args.preserve_cover, args.cover_title)
        finalize_report_layout(
            staged_docx,
            number_front_matter=args.preserve_cover is not None,
            libreoffice_boundary=backend == "libreoffice",
        )
        sanitize_docx_metadata(staged_docx)
        if backend == "libreoffice":
            update_toc_and_export_libreoffice(
                staged_docx, staged_pdf, libreoffice, preserve_cover=args.preserve_cover is not None
            )
        else:
            update_toc_and_export_word(staged_docx, staged_pdf)
        sanitize_docx_metadata(staged_docx)
        publish_artifact_pair(staged_docx, staged_pdf, args.docx, args.pdf)
    print(f"wrote {args.docx}")
    print(f"wrote {args.pdf}")


if __name__ == "__main__":
    main()
