from __future__ import annotations

import argparse
import base64
import html
from pathlib import Path

from pptx import Presentation
from pptx.enum.dml import MSO_FILL_TYPE
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN


WIDTH = 1920
HEIGHT = 1080


def color_hex(color_format, default: str) -> str:
    try:
        rgb = color_format.rgb
    except (AttributeError, TypeError, ValueError):
        return default
    return f"#{rgb}" if rgb is not None else default


def length_px(value, scale: float) -> float:
    return float(value) * scale


def text_html(shape, x_scale: float, y_scale: float) -> str:
    frame = shape.text_frame
    vertical = {
        MSO_ANCHOR.TOP: "flex-start",
        MSO_ANCHOR.MIDDLE: "center",
        MSO_ANCHOR.BOTTOM: "flex-end",
    }.get(frame.vertical_anchor, "center")
    paragraphs: list[str] = []
    for paragraph in frame.paragraphs:
        align = {
            PP_ALIGN.CENTER: "center",
            PP_ALIGN.RIGHT: "right",
            PP_ALIGN.JUSTIFY: "justify",
        }.get(paragraph.alignment, "left")
        runs: list[str] = []
        for run in paragraph.runs:
            if not run.text:
                continue
            font = run.font
            size = (font.size.pt if font.size is not None else 18.0) * 2.0
            weight = 700 if font.bold else 400
            color = color_hex(font.color, "#1f2430")
            family = html.escape(font.name or "Microsoft YaHei")
            text = html.escape(run.text).replace("\n", "<br>")
            runs.append(
                f'<span style="font-family:{family};font-size:{size:.2f}px;'
                f'font-weight:{weight};color:{color};">{text}</span>'
            )
        if runs:
            paragraphs.append(
                f'<div style="text-align:{align};line-height:1.03;white-space:pre-wrap;">'
                + "".join(runs)
                + "</div>"
            )
    if not paragraphs:
        return ""

    left = length_px(shape.left, x_scale)
    top = length_px(shape.top, y_scale)
    width = length_px(shape.width, x_scale)
    height = length_px(shape.height, y_scale)
    margin_left = length_px(frame.margin_left, x_scale)
    margin_right = length_px(frame.margin_right, x_scale)
    margin_top = length_px(frame.margin_top, y_scale)
    margin_bottom = length_px(frame.margin_bottom, y_scale)
    rotation = float(shape.rotation or 0)
    return (
        f'<div style="position:absolute;left:{left:.2f}px;top:{top:.2f}px;'
        f'width:{width:.2f}px;height:{height:.2f}px;box-sizing:border-box;'
        f'padding:{margin_top:.2f}px {margin_right:.2f}px {margin_bottom:.2f}px {margin_left:.2f}px;'
        f'display:flex;flex-direction:column;justify-content:{vertical};overflow:visible;'
        f'transform:rotate({rotation:.2f}deg);transform-origin:center;">'
        + "".join(paragraphs)
        + "</div>"
    )


def shape_html(shape, x_scale: float, y_scale: float) -> str:
    left = length_px(shape.left, x_scale)
    top = length_px(shape.top, y_scale)
    width = length_px(shape.width, x_scale)
    height = length_px(shape.height, y_scale)
    rotation = float(shape.rotation or 0)

    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        extension = shape.image.ext.lower()
        mime = "image/jpeg" if extension in {"jpg", "jpeg"} else f"image/{extension}"
        encoded = base64.b64encode(shape.image.blob).decode("ascii")
        return (
            f'<img src="data:{mime};base64,{encoded}" style="position:absolute;'
            f'left:{left:.2f}px;top:{top:.2f}px;width:{width:.2f}px;height:{height:.2f}px;'
            f'object-fit:fill;transform:rotate({rotation:.2f}deg);transform-origin:center;">'
        )

    parts: list[str] = []
    if shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
        fill = "transparent"
        if shape.fill.type == MSO_FILL_TYPE.SOLID:
            fill = color_hex(shape.fill.fore_color, "transparent")
        border_color = "transparent"
        border_width = 0.0
        try:
            if shape.line.fill.type == MSO_FILL_TYPE.SOLID:
                border_color = color_hex(shape.line.color, "transparent")
                border_width = max(0.0, shape.line.width.pt * 2.0)
        except (AttributeError, TypeError, ValueError):
            pass
        radius = 24 if shape.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE else 0
        parts.append(
            f'<div style="position:absolute;left:{left:.2f}px;top:{top:.2f}px;'
            f'width:{width:.2f}px;height:{height:.2f}px;box-sizing:border-box;'
            f'background:{fill};border:{border_width:.2f}px solid {border_color};'
            f'border-radius:{radius}px;transform:rotate({rotation:.2f}deg);transform-origin:center;"></div>'
        )

    if getattr(shape, "has_text_frame", False):
        parts.append(text_html(shape, x_scale, y_scale))
    return "".join(parts)


def slide_background(slide) -> str:
    try:
        if slide.background.fill.type == MSO_FILL_TYPE.SOLID:
            return color_hex(slide.background.fill.fore_color, "#ffffff")
    except (AttributeError, TypeError, ValueError):
        pass
    return "#ffffff"


def render_html(pptx_path: Path, output_dir: Path) -> None:
    presentation = Presentation(str(pptx_path))
    output_dir.mkdir(parents=True, exist_ok=True)
    x_scale = WIDTH / presentation.slide_width
    y_scale = HEIGHT / presentation.slide_height

    for index, slide in enumerate(presentation.slides, start=1):
        shapes = "".join(shape_html(shape, x_scale, y_scale) for shape in slide.shapes)
        document = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:{WIDTH}px;height:{HEIGHT}px;overflow:hidden;background:#fff;}}
*{{box-sizing:border-box;}}
</style></head><body>
<div style="position:relative;width:{WIDTH}px;height:{HEIGHT}px;overflow:hidden;background:{slide_background(slide)};">
{shapes}
</div></body></html>
"""
        (output_dir / f"slide-{index:02d}.html").write_text(document, encoding="utf-8")
    print(f"HTML previews: {len(presentation.slides)} -> {output_dir}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render a basic HTML preview of a generated PPTX.")
    parser.add_argument("pptx", type=Path)
    parser.add_argument("output_dir", type=Path)
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    render_html(arguments.pptx.resolve(), arguments.output_dir.resolve())
