#!/usr/bin/env python3
"""Export the rendered HTML deck to a high-fidelity image-based PPTX."""

from __future__ import annotations

import argparse
from pathlib import Path
import re

from PIL import Image
from pptx import Presentation
from pptx.util import Inches


HEADING = re.compile(r"^## 第(\d+)页：(.+)$", re.MULTILINE)


def parse_speaker_script(path: Path) -> dict[int, str]:
    text = path.read_text(encoding="utf-8")
    matches = list(HEADING.finditer(text))
    notes: dict[int, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end() : end].strip()
        notes[int(match.group(1))] = f"{match.group(2)}\n\n{body}".strip()
    return notes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shots-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "shots",
    )
    parser.add_argument(
        "--script",
        type=Path,
        default=Path(__file__).resolve().parent / "开题汇报讲稿.md",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "单曝光偏振计算成像系统开题汇报.pptx",
    )
    args = parser.parse_args()

    images = sorted(args.shots_dir.glob("slide-??-1920.png"))
    if not images:
        raise FileNotFoundError(f"No 1920×1080 slide renders in {args.shots_dir}")
    expected = list(range(1, len(images) + 1))
    observed = [int(path.stem.split("-")[1]) for path in images]
    if observed != expected:
        raise RuntimeError(f"Non-contiguous slide renders: {observed}")
    for image_path in images:
        with Image.open(image_path) as image:
            if image.size != (1920, 1080):
                raise RuntimeError(f"Unexpected render size {image.size}: {image_path}")

    notes = parse_speaker_script(args.script)
    presentation = Presentation()
    presentation.slide_width = Inches(13.333333)
    presentation.slide_height = Inches(7.5)
    blank = presentation.slide_layouts[6]
    for slide_number, image_path in enumerate(images, start=1):
        slide = presentation.slides.add_slide(blank)
        slide.shapes.add_picture(
            str(image_path),
            0,
            0,
            width=presentation.slide_width,
            height=presentation.slide_height,
        )
        note = notes.get(slide_number, "")
        if note:
            slide.notes_slide.notes_text_frame.text = note

    presentation.core_properties.title = (
        "单曝光偏振计算成像系统的Stokes物理建模与跨任务共享表征研究"
    )
    presentation.core_properties.subject = "开题汇报"
    presentation.core_properties.comments = (
        "由单文件HTML演示文档的1920×1080渲染结果导出；每页为全幅图像，演讲备注来自开题汇报讲稿。"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(args.output)
    print(f"wrote {args.output} ({len(images)} slides, {len(notes)} notes)")


if __name__ == "__main__":
    main()
