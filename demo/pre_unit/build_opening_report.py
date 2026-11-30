#!/usr/bin/env python3
"""Build the opening report DOCX/PDF from Markdown with the Tsinghua reference style."""

from __future__ import annotations

import argparse
from io import BytesIO
import os
from pathlib import Path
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


def table_widths(column_count: int, total: int = 8500) -> list[int]:
    presets = {
        2: [2000, 6500],
        3: [1100, 3200, 4200],
        4: [1900, 2600, 2700, 1300],
    }
    return presets.get(column_count, [total // column_count] * column_count)


def size_tables(document_xml: bytes) -> bytes:
    """Give Pandoc tables explicit widths; LibreOffice mishandles empty tblGrid elements."""
    for prefix, uri in ET.iterparse(BytesIO(document_xml), events=("start-ns",)):
        ET.register_namespace(prefix, uri)
    root = ET.fromstring(document_xml)
    for table in root.iter(W + "tbl"):
        rows = table.findall(W + "tr")
        column_count = max((len(row.findall(W + "tc")) for row in rows), default=0)
        if not column_count:
            continue
        widths = table_widths(column_count)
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
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def prepare_docx(docx: Path) -> None:
    """Define the table-cell style and explicit table widths before LibreOffice opens the DOCX."""
    temporary = docx.with_suffix(".styled.docx")
    with ZipFile(docx, "r") as source, ZipFile(temporary, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/styles.xml" and b'w:styleId="Compact"' not in data:
                closing = b"</w:styles>"
                if closing not in data:
                    raise RuntimeError("word/styles.xml has no w:styles closing tag")
                data = data.replace(closing, COMPACT_STYLE + closing, 1)
            elif item.filename == "word/document.xml":
                data = size_tables(data)
            target.writestr(item, data)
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


def update_toc_and_export(docx: Path, pdf: Path, libreoffice: str) -> None:
    distro_packages = Path("/usr/lib/python3/dist-packages")
    if distro_packages.exists() and str(distro_packages) not in sys.path:
        sys.path.insert(0, str(distro_packages))
    import uno

    port = free_local_port()
    with tempfile.TemporaryDirectory(prefix="opening-report-lo-", dir="/tmp/opencode") as profile:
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
            document = desktop.loadComponentFromURL(
                uno.systemPathToFileUrl(str(docx.resolve())),
                "_blank",
                0,
                (uno_property("Hidden", True),),
            )
            if document is None:
                raise RuntimeError(f"LibreOffice could not load {docx}")
            indexes = document.getDocumentIndexes()
            for index in range(indexes.getCount()):
                indexes.getByIndex(index).update()
            document.store()
            pdf.parent.mkdir(parents=True, exist_ok=True)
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    args = parser.parse_args()

    pandoc = shutil.which("pandoc")
    libreoffice = shutil.which("libreoffice")
    if not pandoc or not libreoffice:
        raise RuntimeError("pandoc and libreoffice must both be available")
    args.docx.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            pandoc,
            str(args.markdown),
            "--from=markdown+raw_attribute",
            "--to=docx",
            f"--reference-doc={args.reference}",
            "--number-sections",
            f"--output={args.docx}",
        ],
        check=True,
    )
    prepare_docx(args.docx)
    update_toc_and_export(args.docx, args.pdf, libreoffice)
    print(f"wrote {args.docx}")
    print(f"wrote {args.pdf}")


if __name__ == "__main__":
    main()
