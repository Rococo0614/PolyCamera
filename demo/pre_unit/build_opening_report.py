#!/usr/bin/env python3
"""Build the opening report DOCX/PDF from Markdown with the Tsinghua reference style."""

from __future__ import annotations

import argparse
from copy import deepcopy
from io import BytesIO
import os
from pathlib import Path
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
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
WORKSPACE = Path(__file__).resolve().parents[2]
TEMP_ROOT = Path("/tmp/bluecode")
REPORT_BODY_HEADINGS = {"选题背景与研究意义", "选题背景、意义"}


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


def size_tables(document_xml: bytes) -> bytes:
    """Give Pandoc tables explicit widths; LibreOffice mishandles empty tblGrid elements."""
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
        # The edited source may already end its cover with a section break. Its
        # header/footer IDs belong to the source package; front-matter sections
        # are rebuilt below using the generated package's own relationships.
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


def prepare_docx(docx: Path) -> None:
    """Define the table-cell style and explicit table widths before LibreOffice opens the DOCX."""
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


def separate_front_matter(document: ET.Element) -> None:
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

    cover_properties = paragraph_properties(blocks[toc_index - 1])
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


def finalize_report_layout(docx: Path, *, number_front_matter: bool = False) -> None:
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

        # Keep an equation's introductory sentence with its displayed expression.
        blocks = list(body)
        for previous, following in zip(blocks, blocks[1:]):
            if (previous.tag == W + "p" and following.tag == W + "p"
                    and word_text(previous).rstrip().endswith(("：", ":"))
                    and following.find(".//" + M + "oMathPara") is not None):
                set_property(paragraph_properties(previous), "keepNext")

        if number_front_matter:
            separate_front_matter(document)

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
        return mathematical_content(numerator) + "/" + mathematical_content(denominator)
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
    elif name == "rad":
        prefix = "√"
    elif name == "bar":
        prefix = "\u0305"
    return prefix + "".join(mathematical_content(item) for item in element)


def equation_signatures(docx: Path) -> list[str]:
    with ZipFile(docx) as archive:
        document = ET.fromstring(archive.read("word/document.xml"))
    return [re.sub(r"[\s\u200b]+", "", mathematical_content(equation))
            for equation in document.iter(M + "oMath")]


def verify_equation_roundtrip(docx: Path, expected: list[str]) -> None:
    actual = equation_signatures(docx)
    if len(actual) != len(expected):
        raise RuntimeError(f"Equation count changed during export: {len(expected)} -> {len(actual)}")
    differences = [f"Equation {number}: {source!r} -> {exported!r}"
                   for number, (source, exported) in enumerate(zip(expected, actual), 1)
                   if source != exported]
    if differences:
        raise RuntimeError("Mathematical content changed during export:\n" + "\n".join(differences))
    print(f"Verified all {len(actual)} native Word equations after conversion", flush=True)


def update_toc_and_export(docx: Path, pdf: Path, libreoffice: str) -> None:
    distro_packages = Path("/usr/lib/python3/dist-packages")
    if distro_packages.exists() and str(distro_packages) not in sys.path:
        sys.path.insert(0, str(distro_packages))
    import uno

    expected_equations = equation_signatures(docx)
    port = free_local_port()
    if not TEMP_ROOT.is_dir():
        raise RuntimeError(f"Temporary parent directory is missing: {TEMP_ROOT}")
    with tempfile.TemporaryDirectory(prefix="opening-report-lo-", dir=TEMP_ROOT) as profile:
        print("Starting LibreOffice...", flush=True)
        process = subprocess.Popen(
            [
                libreoffice,
                f"-env:UserInstallation=file://{Path(profile).resolve()}",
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
            print("Loading the report...", flush=True)
            document = desktop.loadComponentFromURL(
                uno.systemPathToFileUrl(str(docx.resolve())),
                "_blank",
                0,
                (uno_property("Hidden", True),),
            )
            if document is None:
                raise RuntimeError(f"LibreOffice could not load {docx}")
            indexes = document.getDocumentIndexes()
            if indexes.getCount() != 1:
                document.close(True)
                raise RuntimeError("The report must contain exactly one table of contents")
            for cycle in range(2):
                print(f"Updating the contents ({cycle + 1}/2)...", flush=True)
                document.refresh()
                document.getTextFields().refresh()
                for index in range(indexes.getCount()):
                    indexes.getByIndex(index).update()
            print("Saving the editable Word report...", flush=True)
            document.store()
            verify_equation_roundtrip(docx, expected_equations)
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--preserve-cover", type=Path, help="Copy the original Word cover, including its filled tables")
    parser.add_argument("--cover-title", help="Fill only an original placeholder title; leave an already filled title intact")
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
    if args.cover_title and not args.preserve_cover:
        raise ValueError("--cover-title requires --preserve-cover")

    pandoc = shutil.which("pandoc")
    libreoffice = shutil.which("libreoffice")
    if not pandoc or not libreoffice:
        raise RuntimeError("pandoc and libreoffice must both be available")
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
                "--number-sections",
                f"--output={staged_docx}",
            ],
            check=True,
        )
        print("Applying the cover and report layout...", flush=True)
        prepare_docx(staged_docx)
        if args.preserve_cover:
            preserve_cover_and_number_headings(staged_docx, args.preserve_cover, args.cover_title)
        finalize_report_layout(staged_docx, number_front_matter=args.preserve_cover is not None)
        update_toc_and_export(staged_docx, staged_pdf, libreoffice)
        os.replace(staged_docx, args.docx)
        os.replace(staged_pdf, args.pdf)
    print(f"wrote {args.docx}")
    print(f"wrote {args.pdf}")


if __name__ == "__main__":
    main()
