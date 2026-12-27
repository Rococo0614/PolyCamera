from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from build_opening_report import temporary_parent
from make_illumination_bridge import measurements
from opening_normal_evidence import format_stat, load_normal_evidence


ROOT = Path(__file__).resolve().parent
IMAGE_DIR = ROOT / "images" / "opening_v3"
PROJECT_ROOT = ROOT.parent.parent
VIDEO_DIR = PROJECT_ROOT / "hardware" / "videos"
SPEOS = PROJECT_ROOT / "hardware/simulation/speos"
DEFAULT_TEMPLATE = ROOT / "PPT模板.pptx"
DEFAULT_OUTPUT = ROOT / "开题汇报_15页_照明与融合版.pptx"
SLIDE_COUNT = 15  # Includes the cover and closing slide.

FONT = "Microsoft YaHei"

PURPLE = RGBColor(96, 16, 118)
PURPLE_DARK = RGBColor(55, 11, 71)
PURPLE_LIGHT = RGBColor(247, 240, 249)
CYAN = RGBColor(24, 199, 190)
CYAN_LIGHT = RGBColor(232, 248, 246)
BLUE = RGBColor(43, 118, 178)
BLUE_LIGHT = RGBColor(235, 243, 250)
GREEN = RGBColor(32, 142, 103)
GREEN_LIGHT = RGBColor(232, 247, 239)
ORANGE = RGBColor(227, 145, 39)
ORANGE_LIGHT = RGBColor(255, 246, 229)
RED = RGBColor(190, 65, 78)
RED_LIGHT = RGBColor(253, 237, 240)
INK = RGBColor(31, 36, 48)
MUTED = RGBColor(91, 100, 117)
LINE = RGBColor(214, 218, 226)
PANEL = RGBColor(249, 250, 252)
WHITE = RGBColor(255, 255, 255)

SLIDE_W = 40 / 3
SLIDE_H = 7.5
MIN_FONT_PT = 18


def _set_run_font(run, size: float, *, bold: bool = False, color: RGBColor = INK) -> None:
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color

    rpr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea", "a:cs"):
        node = rpr.find(qn(tag))
        if node is None:
            node = OxmlElement(tag)
            rpr.append(node)
        node.set("typeface", FONT)


def add_text(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    *,
    size: float = 20,
    bold: bool = False,
    color: RGBColor = INK,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.MIDDLE,
    margin: float = 0.04,
    rotation: float = 0,
):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    shape.rotation = rotation
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = Inches(margin)
    frame.margin_right = Inches(margin)
    frame.margin_top = Inches(margin)
    frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = valign
    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    paragraph.space_before = Pt(0)
    paragraph.space_after = Pt(0)
    paragraph.line_spacing = 1.03
    run = paragraph.add_run()
    run.text = text
    _set_run_font(run, size, bold=bold, color=color)
    return shape


def add_multiline(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    lines: list[tuple[str, float, bool, RGBColor]],
    *,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.MIDDLE,
    margin: float = 0.12,
    line_spacing: float = 1.0,
):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = Inches(margin)
    frame.margin_right = Inches(margin)
    frame.margin_top = Inches(margin)
    frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = valign
    for index, (text, size, bold, color) in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = align
        paragraph.space_before = Pt(0)
        paragraph.space_after = Pt(2 if index < len(lines) - 1 else 0)
        paragraph.line_spacing = line_spacing
        run = paragraph.add_run()
        run.text = text
        _set_run_font(run, size, bold=bold, color=color)
    return shape


def add_box(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: RGBColor = WHITE,
    line: RGBColor | None = LINE,
    radius: bool = True,
    line_width: float = 1.0,
):
    kind = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(line_width)
    return shape


def add_rule(slide, x: float, y: float, w: float, h: float, color: RGBColor) -> None:
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()


def add_header(slide, number: int, section: str, title: str, takeaway: str) -> None:
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = WHITE
    add_rule(slide, 0, 0, SLIDE_W, 0.08, PURPLE)
    add_text(slide, 0.5, 0.18, 1.78, 0.4, section, size=18, bold=True, color=PURPLE)
    add_text(slide, 2.05, 0.13, 9.62, 0.52, title, size=28, bold=True, color=INK)
    add_text(slide, 11.68, 0.18, 1.15, 0.35, f"{number:02d} / {SLIDE_COUNT}", size=18, bold=True, color=MUTED, align=PP_ALIGN.RIGHT, margin=0)
    add_rule(slide, 0.5, 0.77, 12.33, 0.012, LINE)
    add_box(slide, 0.55, 0.94, 12.23, 0.57, fill=PURPLE_LIGHT, line=None)
    add_rule(slide, 0.55, 0.94, 0.07, 0.57, PURPLE)
    add_text(slide, 0.78, 0.98, 11.75, 0.49, takeaway, size=20, bold=True, color=PURPLE_DARK)


def add_footer(slide, text: str) -> None:
    add_rule(slide, 0.55, 7.0, 12.23, 0.012, LINE)
    add_text(slide, 0.57, 7.05, 12.15, 0.34, text, size=18, color=MUTED, valign=MSO_ANCHOR.TOP)


def add_panel_title(slide, x: float, y: float, w: float, text: str, *, color: RGBColor = PURPLE) -> None:
    add_text(slide, x, y, w, 0.35, text, size=21, bold=True, color=color)


def add_metric_card(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    label: str,
    value: str,
    note: str,
    *,
    accent: RGBColor = PURPLE,
    fill: RGBColor = WHITE,
    value_size: float = 28,
) -> None:
    add_box(slide, x, y, w, h, fill=fill, line=LINE)
    add_rule(slide, x, y, 0.08, h, accent)
    add_text(slide, x + 0.22, y + 0.12, w - 0.35, 0.33, label, size=18, bold=True, color=MUTED)
    add_text(slide, x + 0.22, y + 0.43, w - 0.35, 0.46, value, size=value_size, bold=True, color=accent)
    if note:
        note_top = y + 0.94
        add_text(
            slide,
            x + 0.22,
            note_top,
            w - 0.35,
            max(0.28, y + h - note_top - 0.1),
            note,
            size=18,
            color=INK,
            valign=MSO_ANCHOR.TOP,
            margin=0.01,
        )


def add_status_card(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    label: str,
    text: str,
    *,
    accent: RGBColor,
    fill: RGBColor,
) -> None:
    add_box(slide, x, y, w, h, fill=fill, line=None)
    add_text(slide, x + 0.18, y + 0.1, w - 0.36, 0.3, label, size=18, bold=True, color=accent)
    add_text(slide, x + 0.18, y + 0.4, w - 0.36, h - 0.48, text, size=18, color=INK, valign=MSO_ANCHOR.TOP, margin=0.01)


def add_progress_pair(
    slide,
    x: float,
    y: float,
    w: float,
    title: str,
    before: float,
    after: float,
    before_label: str,
    after_label: str,
    *,
    better: bool,
) -> None:
    add_box(slide, x, y, w, 1.42, fill=PANEL, line=LINE)
    add_text(slide, x + 0.2, y + 0.1, w - 0.4, 0.3, title, size=18, bold=True, color=INK)
    max_value = max(before, after)
    max_bar = w - 2.18
    before_w = max(0.16, max_bar * before / max_value)
    after_w = max(0.16, max_bar * after / max_value)
    add_text(slide, x + 0.18, y + 0.45, 0.82, 0.3, "基线", size=18, color=MUTED, margin=0)
    add_rule(slide, x + 1.02, y + 0.53, before_w, 0.14, RGBColor(129, 140, 158))
    add_text(slide, x + w - 0.98, y + 0.42, 0.78, 0.3, before_label, size=18, bold=True, color=MUTED, align=PP_ALIGN.RIGHT, margin=0)
    add_text(slide, x + 0.18, y + 0.85, 0.82, 0.3, "附加项", size=18, color=MUTED, margin=0)
    after_color = GREEN if better else RED
    add_rule(slide, x + 1.02, y + 0.93, after_w, 0.14, after_color)
    add_text(slide, x + w - 0.98, y + 0.82, 0.78, 0.3, after_label, size=18, bold=True, color=after_color, align=PP_ALIGN.RIGHT, margin=0)


class Crops:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="opening-ppt-", dir=temporary_parent())
        self.root = Path(self._tmp.name)
        self._cache: dict[tuple[str, tuple[float, float, float, float]], Path] = {}

    def close(self) -> None:
        self._tmp.cleanup()

    def crop(self, source: Path, box: tuple[float, float, float, float], key: str) -> Path:
        cache_key = (str(source), box)
        if cache_key in self._cache:
            return self._cache[cache_key]
        with Image.open(source) as image:
            width, height = image.size
            left, top, right, bottom = box
            pixel_box = (
                max(0, round(left * width)),
                max(0, round(top * height)),
                min(width, round(right * width)),
                min(height, round(bottom * height)),
            )
            cropped = image.crop(pixel_box)
            if cropped.mode not in ("RGB", "RGBA"):
                cropped = cropped.convert("RGB")
            destination = self.root / f"{key}.png"
            cropped.save(destination, optimize=True)
        self._cache[cache_key] = destination
        return destination


def add_picture_contain(slide, path: Path, x: float, y: float, w: float, h: float, *, pad: float = 0.0):
    with Image.open(path) as image:
        pixel_w, pixel_h = image.size
    frame_w = max(0.01, w - 2 * pad)
    frame_h = max(0.01, h - 2 * pad)
    aspect = pixel_w / pixel_h
    if aspect >= frame_w / frame_h:
        draw_w = frame_w
        draw_h = frame_w / aspect
    else:
        draw_h = frame_h
        draw_w = frame_h * aspect
    draw_x = x + pad + (frame_w - draw_w) / 2
    draw_y = y + pad + (frame_h - draw_h) / 2
    return slide.shapes.add_picture(str(path), Inches(draw_x), Inches(draw_y), width=Inches(draw_w), height=Inches(draw_h))


def add_connector(slide, x1: float, y1: float, x2: float, y2: float, *, color: RGBColor = LINE, width: float = 1.0):
    connector = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT,
        Inches(x1),
        Inches(y1),
        Inches(x2),
        Inches(y2),
    )
    connector.line.color.rgb = color
    connector.line.width = Pt(width)
    return connector


def add_movie_with_poster(slide, movie: Path, poster: Path, x: float, y: float, w: float, h: float):
    slide.shapes.add_picture(str(poster), Inches(x), Inches(y), width=Inches(w), height=Inches(h))
    return slide.shapes.add_movie(
        str(movie),
        Inches(x),
        Inches(y),
        Inches(w),
        Inches(h),
        poster_frame_image=str(poster),
        mime_type="video/mp4",
    )


def remove_all_slides(prs: Presentation) -> None:
    slide_ids = prs.slides._sldIdLst
    for slide_id in list(slide_ids):
        prs.part.drop_rel(slide_id.rId)
        slide_ids.remove(slide_id)


def blank_layout(prs: Presentation):
    for layout in prs.slide_layouts:
        name = (layout.name or "").lower()
        if "blank" in name or "空白" in name:
            return layout
    return prs.slide_layouts[min(6, len(prs.slide_layouts) - 1)]


def new_slide(prs: Presentation, layout):
    slide = prs.slides.add_slide(layout)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = WHITE
    return slide


def slide_cover(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    slide.background.fill.fore_color.rgb = PURPLE_DARK
    add_rule(slide, 0.22, 0, 13.11, 0.12, PURPLE)

    add_text(slide, 0.9, 0.62, 7.2, 0.45, "清华大学｜硕士研究生开题答辩", size=20, bold=True, color=CYAN)
    add_text(
        slide,
        0.9,
        1.55,
        11.55,
        1.85,
        "单曝光紧凑可控照明\n偏振成像与共享技术研究",
        size=36,
        bold=True,
        color=WHITE,
        valign=MSO_ANCHOR.TOP,
    )
    add_text(
        slide,
        0.9,
        3.25,
        11.55,
        0.82,
        "Single-Shot Compact Controlled-Illumination Polarimetric Imaging\nand Shared-Representation Techniques",
        size=18,
        color=RGBColor(219, 205, 225),
        valign=MSO_ANCHOR.TOP,
    )

    add_box(slide, 0.9, 4.72, 11.55, 1.6, fill=RGBColor(68, 18, 82), line=RGBColor(113, 70, 124))
    add_text(slide, 1.18, 4.94, 5.4, 0.42, "答辩人：姜睿｜学号：2025214101", size=21, bold=True, color=WHITE)
    add_text(slide, 1.18, 5.42, 5.4, 0.42, "专业：仪器仪表工程", size=20, color=RGBColor(233, 225, 237))
    add_text(slide, 6.78, 4.94, 5.15, 0.42, "指导教师：周倩 教授", size=21, bold=True, color=WHITE)
    add_text(slide, 6.78, 5.42, 5.15, 0.42, "深圳国际研究生院｜2026年12月", size=20, color=RGBColor(233, 225, 237))


def slide_motivation(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        1,
        "意义",
        "为什么引入偏振、物理先验与共享表征",
        "价值不是简单增加通道，而是把可观测物理线索转成可诊断、可跨任务读取的表示。",
    )

    xs = [0.55, 4.72, 8.89]
    fills = [BLUE_LIGHT, ORANGE_LIGHT, GREEN_LIGHT]
    accents = [BLUE, ORANGE, GREEN]
    titles = ["偏振输入｜增加可观测量", "物理先验｜缩小解空间", "共享表征｜检验可复用性"]
    for x, fill, accent, title in zip(xs, fills, accents, titles):
        add_box(slide, x, 1.72, 3.89, 4.96, fill=WHITE, line=LINE)
        add_rule(slide, x, 1.72, 0.08, 4.96, accent)
        add_box(slide, x + 0.18, 1.9, 3.48, 0.5, fill=fill, line=None)
        add_text(slide, x + 0.3, 1.96, 3.24, 0.36, title, size=20, bold=True, color=accent, align=PP_ALIGN.CENTER)

    # Polarization: product image plus the continuous observables recovered from one DoFP exposure.
    add_picture_contain(slide, IMAGE_DIR / "phoenix_polarized_product.jpg", 0.78, 2.52, 1.55, 2.28)
    add_text(slide, 2.36, 2.56, 1.77, 0.4, "DoFP 2×2", size=20, bold=True, color=BLUE, align=PP_ALIGN.CENTER)
    add_box(slide, 2.43, 3.02, 1.63, 0.68, fill=BLUE_LIGHT, line=None)
    add_text(slide, 2.49, 3.12, 1.51, 0.46, "0°  45°\n90° 135°", size=18, bold=True, color=BLUE, align=PP_ALIGN.CENTER, margin=0)
    add_text(slide, 2.36, 3.83, 1.79, 0.7, "q = S₁/(S₀+ε)\nu = S₂/(S₀+ε)", size=18, color=INK, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.TOP, margin=0)
    add_text(slide, 0.82, 4.65, 3.35, 0.35, "DoLP = √(q²+u²)", size=18, color=INK, align=PP_ALIGN.CENTER, margin=0)
    add_text(slide, 0.82, 5.12, 3.35, 0.36, "四方向同帧 → 方向/幅度", size=18, color=INK, align=PP_ALIGN.CENTER, margin=0)
    add_box(slide, 0.82, 5.76, 3.35, 0.62, fill=BLUE_LIGHT, line=None)
    add_text(slide, 0.95, 5.88, 3.09, 0.36, "同一曝光获得物理增量", size=19, bold=True, color=BLUE, align=PP_ALIGN.CENTER)

    # Physics: three auditable relations rather than an abstract list of priors.
    physics_rows = [
        ("测量", "i = As + b + ε"),
        ("几何", "∂log z = −nᵀr′ / nᵀr"),
        ("散射", "Sobs = tD·Sclean + Sback"),
    ]
    for index, (label, formula) in enumerate(physics_rows):
        y = 2.62 + index * 0.94
        add_box(slide, 5.05, y, 3.23, 0.74, fill=ORANGE_LIGHT if index == 1 else PANEL, line=ORANGE if index == 1 else LINE)
        add_text(slide, 5.18, y + 0.1, 0.64, 0.3, label, size=18, bold=True, color=ORANGE, margin=0)
        add_text(slide, 5.78, y + 0.08, 2.35, 0.48, formula, size=18, color=INK, align=PP_ALIGN.CENTER, margin=0)
        if index < 2:
            add_text(slide, 6.21, y + 0.7, 0.9, 0.2, "↓", size=18, bold=True, color=ORANGE, align=PP_ALIGN.CENTER, margin=0)
    add_text(slide, 5.05, 5.52, 3.23, 0.32, "残差定位失效区域与可靠域", size=18, color=INK, align=PP_ALIGN.CENTER)
    add_box(slide, 4.99, 5.92, 3.35, 0.46, fill=ORANGE_LIGHT, line=None)
    add_text(slide, 5.12, 5.98, 3.09, 0.3, "可审计，但不替代独立GT", size=18, bold=True, color=ORANGE, align=PP_ALIGN.CENTER, margin=0)

    # Sharing: neural-network sketch plus concrete outputs instead of task-name boxes.
    layer_specs = [
        (9.3, [2.72, 3.05, 3.38]),
        (9.88, [2.61, 2.88, 3.15, 3.42]),
        (10.46, [2.72, 3.05, 3.38]),
        (11.04, [2.86, 3.24]),
    ]
    for (x1, ys1), (x2, ys2) in zip(layer_specs, layer_specs[1:]):
        for y1 in ys1:
            for y2 in ys2:
                add_connector(slide, x1 + 0.08, y1 + 0.08, x2 + 0.08, y2 + 0.08, color=RGBColor(179, 210, 196), width=0.75)
    for layer_index, (x, ys) in enumerate(layer_specs):
        for y in ys:
            node = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(0.16), Inches(0.16))
            node.fill.solid()
            node.fill.fore_color.rgb = GREEN if layer_index == len(layer_specs) - 1 else GREEN_LIGHT
            node.line.color.rgb = GREEN
    add_box(slide, 11.45, 2.78, 0.88, 0.56, fill=GREEN_LIGHT, line=GREEN)
    add_text(slide, 11.51, 2.9, 0.76, 0.3, "E", size=22, bold=True, color=GREEN, align=PP_ALIGN.CENTER, margin=0)
    add_connector(slide, 11.2, 3.05, 11.45, 3.05, color=GREEN, width=1.4)
    add_text(slide, 9.23, 3.58, 3.2, 0.3, "网络示意｜共享编码器 E", size=18, bold=True, color=GREEN, align=PP_ALIGN.CENTER, margin=0)

    output_specs = [
        ("法向", IMAGE_DIR / "k1_normals.png", (0.035, 0.1, 0.2, 0.33), "motivation-normal"),
        ("去雾", IMAGE_DIR / "k1_dehaze.png", (0.205, 0.12, 0.375, 0.47), "motivation-dehaze"),
        ("水下", IMAGE_DIR / "k1_underwater.png", (0.205, 0.12, 0.375, 0.47), "motivation-underwater"),
    ]
    for index, (label, source, box, key) in enumerate(output_specs):
        x = 9.16 + index * 1.1
        add_box(slide, x, 4.04, 0.98, 1.18, fill=WHITE, line=LINE)
        crop = crops.crop(source, box, key)
        add_picture_contain(slide, crop, x + 0.04, 4.08, 0.9, 0.78)
        add_text(slide, x + 0.04, 4.88, 0.9, 0.26, label, size=18, bold=True, color=INK, align=PP_ALIGN.CENTER, margin=0)
    add_text(slide, 9.16, 5.32, 3.18, 0.38, "同一E由不同任务头读取", size=18, color=INK, align=PP_ALIGN.CENTER)
    add_box(slide, 9.16, 5.92, 3.35, 0.46, fill=GREEN_LIGHT, line=None)
    add_text(slide, 9.28, 5.98, 3.11, 0.3, "共享 ≠ 仅复用结构", size=18, bold=True, color=GREEN, align=PP_ALIGN.CENTER, margin=0)

    add_footer(slide, "LUCID厂商图；任务图为固定development样本（非test）。最终判断仍看独立质量与成本。")


def slide_literature(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        2,
        "前人工作",
        "两篇2026年 arXiv 分别走向几何与恢复",
        "两项工作都采用“视觉先验 + 偏振观测 + 任务解码”，但仍分别围绕单一任务优化。",
    )

    add_box(slide, 0.55, 1.7, 5.95, 3.08, fill=WHITE, line=LINE)
    add_panel_title(slide, 0.75, 1.82, 5.55, "DINOv3-SfP｜冻结视觉模型 + 偏振分支", color=BLUE)
    geometry = crops.crop(IMAGE_DIR / "literature_2026.png", (0.0, 0.0, 1.0, 0.49), "literature-geometry")
    add_picture_contain(slide, geometry, 0.72, 2.2, 5.62, 2.4)

    add_box(slide, 6.78, 1.7, 6.0, 3.08, fill=WHITE, line=LINE)
    add_panel_title(slide, 6.98, 1.82, 5.6, "通用偏振恢复｜视觉先验 + Stokes", color=GREEN)
    recovery = crops.crop(IMAGE_DIR / "literature_2026.png", (0.0, 0.5, 1.0, 1.0), "literature-restoration")
    add_picture_contain(slide, recovery, 6.95, 2.2, 5.65, 2.4)

    literature_gaps = [
        (
            0.55,
            BLUE,
            BLUE_LIGHT,
            "相对本课题｜缺少跨任务冻结读取",
            "只验证单帧物体法向；未检验训练后的偏振编码器冻结后，能否被恢复任务读取。",
        ),
        (
            6.78,
            GREEN,
            GREEN_LIGHT,
            "相对本课题｜缺少几何与真实尺度",
            "统一多类偏振恢复退化；未检验同一表征能否被独立几何参考读取并恢复真实尺度表面。",
        ),
    ]
    for x, accent, fill, label, note in literature_gaps:
        add_box(slide, x, 5.02, 6.0 if x > 1 else 5.95, 1.48, fill=fill, line=None)
        add_text(slide, x + 0.2, 5.13, 5.55, 0.34, label, size=19, bold=True, color=accent)
        add_text(slide, x + 0.2, 5.56, 5.55, 0.7, note, size=18, color=INK, valign=MSO_ANCHOR.TOP)

    add_footer(slide, "范围差异不等于论文缺陷；两图均为论文原图整理、非本项目结果，比较只用于界定本课题增量。")


def slide_architecture(prs: Presentation, layout) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        3,
        "整体架构",
        "装置先控制变量，再为算法提供可解释观测",
        "可控光源与机械结构用于稳定重现灯态、姿态和几何关系，装置始终服务于算法归因。",
    )

    stages = [
        (0.55, 2.5, "可控光源 + 转台", "灯态 / 姿态 / 工位", PURPLE_LIGHT, PURPLE),
        (3.65, 2.28, "标定偏振观测", "RAW / 响应 / Σ", BLUE_LIGHT, BLUE),
        (6.5, 2.28, "共享偏振编码器", "视觉流 + 偏振流", GREEN_LIGHT, GREEN),
        (9.35, 3.43, "任务头 + 独立评价", "法向 / 恢复 / GT / 成本", ORANGE_LIGHT, ORANGE),
    ]
    for index, (x, w, label, note, fill, accent) in enumerate(stages):
        add_box(slide, x, 1.72, w, 1.05, fill=fill, line=None)
        add_text(slide, x + 0.12, 1.84, w - 0.24, 0.35, label, size=20, bold=True, color=accent, align=PP_ALIGN.CENTER)
        add_text(slide, x + 0.12, 2.23, w - 0.24, 0.3, note, size=18, color=INK, align=PP_ALIGN.CENTER)
        if index < len(stages) - 1:
            arrow_x = x + w + 0.08
            add_text(slide, arrow_x, 1.98, 0.42, 0.35, "→", size=23, bold=True, color=MUTED, align=PP_ALIGN.CENTER, margin=0)

    add_box(slide, 0.55, 3.02, 3.88, 3.62, fill=WHITE, line=LINE)
    add_panel_title(slide, 0.75, 3.14, 3.48, "① 控制采集条件", color=PURPLE)
    add_picture_contain(slide, IMAGE_DIR / "hardware_cad.png", 0.72, 3.55, 3.54, 1.78)
    add_text(slide, 0.82, 5.48, 3.34, 0.77, "固定相机/样件姿态\n固定曝光、功率与灯态", size=18, bold=True, color=INK, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.TOP)
    add_text(slide, 0.82, 6.24, 3.34, 0.27, "机械/光学变量可追溯", size=18, color=PURPLE, align=PP_ALIGN.CENTER, margin=0)

    add_box(slide, 4.72, 3.02, 3.88, 3.62, fill=WHITE, line=LINE)
    add_panel_title(slide, 4.92, 3.14, 3.48, "② 形成规范观测", color=BLUE)
    add_picture_contain(slide, IMAGE_DIR / "measurement.png", 4.88, 3.53, 3.56, 1.85)
    add_text(slide, 4.99, 5.48, 3.34, 0.77, "响应校准 → WLS Stokes\n协方差 / mask / 射线同步", size=18, bold=True, color=INK, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.TOP)
    add_text(slide, 4.99, 6.24, 3.34, 0.27, "算法读取可解释输入", size=18, color=BLUE, align=PP_ALIGN.CENTER, margin=0)

    add_box(slide, 8.89, 3.02, 3.89, 3.62, fill=WHITE, line=LINE)
    add_panel_title(slide, 9.09, 3.14, 3.49, "③ 输出任务证据", color=GREEN)
    output_rows = [
        ("几何主线", "法向→尺度深度→可见点云"),
        ("恢复扩展", "有限去雾 / 水下清晰图"),
        ("共同判据", "质量 / 物理残差 / 成本"),
    ]
    for index, (label, note) in enumerate(output_rows):
        y = 3.63 + index * 0.87
        add_box(slide, 9.18, y, 3.31, 0.7, fill=GREEN_LIGHT if index < 2 else ORANGE_LIGHT, line=None)
        add_text(slide, 9.32, y + 0.06, 3.02, 0.26, label, size=18, bold=True, color=GREEN if index < 2 else ORANGE, margin=0)
        add_text(slide, 9.32, y + 0.37, 3.09, 0.27, note, size=18, color=INK, valign=MSO_ANCHOR.TOP, margin=0)
    add_box(slide, 9.18, 6.24, 3.31, 0.27, fill=PURPLE_LIGHT, line=None)
    add_text(slide, 9.29, 6.22, 3.09, 0.31, "装置是算法的受控前端", size=18, bold=True, color=PURPLE, align=PP_ALIGN.CENTER, margin=0)
    add_footer(slide, "设计原则：装置只负责控制和记录变量，算法结论仍由独立参考与同预算基线决定。")


def slide_device(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        4,
        "装置设计",
        "从装置建模出发，固定视角比较不同照明",
        "v7 近距模型采用 45° 斜视。固定转台和相机，逐灯记录功率、照射方向与偏振轴。",
    )
    add_movie_with_poster(slide, IMAGE_DIR / 'v7_upright.mp4', IMAGE_DIR / 'v7_upright.png',
                          0.53, 1.71, 8.96, 5.04)
    add_status_card(slide, 9.56, 1.78, 3.2, 1.5, '相机｜视角固定',
                    'PHX050S-QC\n同帧四方向采样', accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 9.56, 3.48, 3.2, 1.5, '转台｜改变姿态',
                    'TT 是转台工位编号\nTT00 = 0°，步长45°', accent=GREEN, fill=GREEN_LIGHT)
    add_status_card(slide, 9.56, 5.18, 3.2, 1.5, '照明｜独立斜灯',
                    '标准环灯无偏振片\n偏振对照使用斜灯', accent=PURPLE, fill=PURPLE_LIGHT)
    add_footer(slide, '点击左侧装置图播放 24 秒演示｜按 v7 网格正放显示，紫色球与虚线示意样件和观察方向。')
    slide.notes_slide.notes_text_frame.text = (
        "v7模式A固定相机θ=45°、φ=45°。Zaber X-RST120AK-DE50将样件分度到TT00至TT07，"
        "每站运动结束、无警告并经实测稳定等待后，每个灯态各拍一帧。八个姿态不能当成同一视点的八个灯态。\n"
        "环灯只做强度与信噪比基线。斜灯先表征两头，另两头待评估。L1和L2须保持光源几何一致，不能用环灯与斜灯直接相减。"
    )


def slide_method(prs: Presentation, layout) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        5,
        "网络结构",
        "双流四尺度结构融合视觉与偏振证据",
        "冻结视觉金字塔提供通用先验，可训练偏振金字塔与物理probe在逐尺度门控中修正特征。",
    )
    add_box(slide, 0.55, 1.7, 8.05, 5.15, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "network.png", 0.65, 1.8, 7.85, 4.95)

    add_status_card(slide, 8.88, 1.7, 3.9, 0.9, "统一输入", "3 ch显示｜21 ch偏振/支持", accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 8.88, 2.72, 3.9, 0.9, "集合前端", "4 query｜32维｜4 heads", accent=PURPLE, fill=PURPLE_LIGHT)
    add_status_card(slide, 8.88, 3.74, 3.9, 0.9, "四尺度", "32 / 64 / 160 / 256", accent=GREEN, fill=GREEN_LIGHT)

    add_status_card(slide, 8.88, 4.76, 3.9, 0.96, "逐尺度交互", "Stokes / probe / gate交互", accent=ORANGE, fill=ORANGE_LIGHT)
    add_status_card(slide, 8.88, 5.84, 3.9, 1.01, "任务读取｜迁移待做", "原64宽法向头 / 恢复头", accent=PURPLE, fill=PURPLE_LIGHT)
    add_footer(slide, "本页为历史共享结构；最新19.432° / 5.09M法向路径在“最新法向”页单独展示。")


def slide_physics_intro(prs: Presentation, layout) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        6,
        "物理约束",
        "从测量一致性到任务物理，约束必须可审计",
        "物理项负责暴露不一致与缩小解空间，最终模型选择仍由独立参考下的任务质量决定。",
    )
    add_box(slide, 0.55, 1.72, 12.23, 0.72, fill=PURPLE_LIGHT, line=None)
    add_text(
        slide,
        0.82,
        1.84,
        11.69,
        0.42,
        "L = Ltask + λm Lmeasure + λg Lgeometry + λs Lscatter",
        size=24,
        bold=True,
        color=PURPLE,
        align=PP_ALIGN.CENTER,
    )

    card_specs = [
        (0.55, "测量一致性", BLUE, BLUE_LIGHT),
        (4.72, "几何物理", GREEN, GREEN_LIGHT),
        (8.89, "散射形成", ORANGE, ORANGE_LIGHT),
    ]
    for x, title, accent, fill in card_specs:
        add_box(slide, x, 2.68, 3.89, 3.7, fill=WHITE, line=LINE)
        add_box(slide, x + 0.18, 2.86, 3.53, 0.5, fill=fill, line=None)
        add_text(slide, x + 0.28, 2.93, 3.33, 0.34, title, size=21, bold=True, color=accent, align=PP_ALIGN.CENTER)

    measurement_steps = [
        ("输入", "Iθ / A / b / Σ"),
        ("投影", "Ŝ = WLS(I,A,b,Σ)"),
        ("残差", "(Îθ−Iθ)/σθ + mask"),
    ]
    geometry_steps = [
        ("输出", "单位法向n\n轴向深度z"),
        ("联系", "n↔∇z / curl\n透视可积性"),
        ("边界", "断层权重\n每连通域真实尺度锚"),
    ]
    scatter_steps = [
        ("形成", "I = T+B\n目标 / 背景分量"),
        ("参考", "同场景清晰图\n介质 / 灯态控制"),
        ("评价", "形成残差\nPSNR/SSIM/保真"),
    ]
    for x, steps, accent, fill in [
        (0.55, measurement_steps, BLUE, BLUE_LIGHT),
        (4.72, geometry_steps, GREEN, GREEN_LIGHT),
        (8.89, scatter_steps, ORANGE, ORANGE_LIGHT),
    ]:
        for index, (label, text) in enumerate(steps):
            y = 3.5 + index * 0.93
            add_box(slide, x + 0.3, y, 3.29, 0.74, fill=fill if index == 1 else PANEL, line=None)
            add_text(slide, x + 0.45, y + 0.1, 0.68, 0.28, label, size=18, bold=True, color=accent, margin=0)
            add_text(slide, x + 1.12, y + 0.07, 2.29, 0.61, text, size=18, color=INK, valign=MSO_ANCHOR.TOP, margin=0.01)
            if index < 2:
                add_text(slide, x + 1.48, y + 0.73, 0.95, 0.2, "↓", size=18, bold=True, color=accent, align=PP_ALIGN.CENTER, margin=0)
        add_box(slide, x + 0.3, 6.12, 3.29, 0.16, fill=accent, line=None)

    add_box(slide, 0.55, 6.52, 12.23, 0.35, fill=RED_LIGHT, line=None)
    add_text(slide, 0.76, 6.55, 11.81, 0.28, "判定顺序：任务质量Gate优先；物理残差用于解释原因，不能替代最终质量。", size=18, bold=True, color=RED, align=PP_ALIGN.CENTER, margin=0)
    add_footer(slide, "物理项覆盖测量重投影、几何可积性与散射形成；权重、mask和参考条件均需冻结。")


def slide_representation(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        9,
        "输入对照",
        "同一帧偏振观测，哪种表示更适合预测法向？",
        "合成开发集：四方向强度改为归一化 q/u 后，法向平均角误差降低 2.706°。",
    )
    qualitative = crops.crop(IMAGE_DIR / "repr_qualitative.png", (0.0, 0.0, 1.0, 0.5), "repr-qualitative-top")
    add_box(slide, 0.55, 1.72, 8.0, 1.87, fill=WHITE, line=LINE)
    add_picture_contain(slide, qualitative, 0.68, 1.82, 7.74, 1.67)
    add_metric_card(slide, 8.83, 1.72, 3.95, 1.27, "q/u 相对四方向强度", "−2.706°", "三个随机种子均改善", accent=GREEN, fill=GREEN_LIGHT, value_size=30)
    add_metric_card(slide, 8.83, 3.12, 3.95, 1.27, "再加入固定有效标记", "+0.113°", "平均误差略有上升", accent=RED, fill=RED_LIGHT, value_size=30)

    add_box(slide, 0.55, 3.84, 8.0, 2.84, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "repr_metrics.png", 0.68, 3.95, 7.74, 2.62)
    add_status_card(
        slide,
        8.83,
        4.52,
        3.95,
        2.16,
        "64组样本，7种扰动",
        "各条件下 q/u 均优于 raw4。\n模糊和错位仍会使\n法向估计明显退化。",
        accent=ORANGE,
        fill=ORANGE_LIGHT,
    )
    add_footer(slide, "报告表4-7｜SfPUEL合成开发集，每组训练3000步。上图为单一样本，下图为整体统计。")


def slide_normal(prs: Presentation, layout, evidence: tuple[dict, dict, dict]) -> None:
    quality, timing, _ = evidence
    current = quality["selected"]["qu_refine"]
    slide = new_slide(prs, layout)
    add_header(
        slide, 10, "局部细化", "同容量下，偏振引导的法向细化能改善多少？",
        "主干均使用偏振输入。只将细化器的引导信息从 RGB 换成 Q/U，平均角误差再降 0.084°。",
    )
    add_box(slide, 0.55, 1.72, 8.0, 2.16, fill=WHITE, line=LINE)
    add_panel_title(slide, 0.75, 1.85, 7.6, "已有模型：MiT-B0 与不门控 Q/U 细化")
    nodes = [
        (0.76, 1.66, "四幅RGB\nappearance\n有符号Q/U", BLUE, BLUE_LIGHT),
        (2.64, 1.73, "MiT-B0\n冻结主干\n12ch适配", PURPLE, PURPLE_LIGHT),
        (4.56, 1.62, "原64宽头\nFP32单位\n粗法向", GREEN, GREEN_LIGHT),
        (6.40, 1.94, "Q/U局部细化\n切向残差\n再归一化", ORANGE, ORANGE_LIGHT),
    ]
    for index, (x, w, text, accent, fill) in enumerate(nodes):
        add_box(slide, x, 2.43, w, 1.03, fill=fill, line=None)
        add_text(slide, x + 0.05, 2.47, w - 0.1, 0.95, text, size=18, bold=True, color=accent, align=PP_ALIGN.CENTER, margin=0)
        if index < len(nodes) - 1:
            add_text(slide, x + w + 0.01, 2.72, 0.2, 0.35, "→", size=18, bold=True, color=MUTED, align=PP_ALIGN.CENTER, margin=0)
    add_text(slide, 0.76, 3.55, 7.57, 0.3, "四尺度32 / 64 / 160 / 256；教师和投影器仅训练", size=18, color=MUTED, margin=0)

    add_box(slide, 0.55, 4.05, 8.0, 2.64, fill=WHITE, line=LINE)
    add_panel_title(slide, 0.75, 4.18, 7.6, "配对法向误差差值（负值表示改善）")
    pairs = [
        ("qu_refine_minus_baseline", "Q/U − 基线"),
        ("qu_minus_rgb_guidance", "Q/U − 同容量RGB"),
        ("confidence_minus_ungated_qu", "门控 − 不门控Q/U"),
    ]
    add_rule(slide, 4.08, 4.73, 0.015, 1.55, LINE)
    for index, (key, label) in enumerate(pairs):
        y = 4.73 + index * 0.54
        pair = quality["paired_selected"][key]
        stat = pair["delta"]["mean"]
        accent = GREEN if stat["mean"] < 0 else RED
        width = abs(stat["mean"]) / 0.1 * 0.68
        start = 4.08 - width if stat["mean"] < 0 else 4.095
        add_text(slide, 0.77, y, 2.64, 0.42, label, size=18, color=INK, margin=0)
        add_rule(slide, start, y + 0.17, width, 0.12, accent)
        add_text(slide, 4.92, y, 2.4, 0.42, f"{stat['mean']:+.3f}° ± {stat['sample_sd']:.3f}°", size=18, bold=True, color=accent, margin=0)
        add_text(slide, 7.52, y, 0.72, 0.42, f"{pair['overall_improved_seeds']}/3", size=18, bold=True, color=accent, align=PP_ALIGN.RIGHT, margin=0)
    add_text(slide, 0.77, 6.38, 7.5, 0.3, "3个质量seed；±为配对差值sample SD，非显著性区间", size=18, color=MUTED, margin=0)

    add_metric_card(slide, 8.83, 1.72, 3.95, 1.65, "整体 group-macro MAE ↓", f"{current['metrics']['mean']['mean']:.3f}°", "基线19.518° → 19.432°\n3/3配对seed改善", accent=GREEN, fill=GREEN_LIGHT, value_size=32)
    add_metric_card(slide, 8.83, 3.54, 3.95, 1.65, "完整法向部署", "5.090M · 3.87 ms", "含冻结backbone；校准另计\n细化+1,972参数 / +0.2533 ms", accent=BLUE, fill=BLUE_LIGHT, value_size=25)
    add_status_card(slide, 8.83, 5.36, 3.95, 1.33, "保留负结果", "门控相对Q/U +0.025°\n蒸馏仅2/3改善；增量有限", accent=RED, fill=RED_LIGHT)
    add_footer(slide, "报告表4-9至4-11｜合成开发集已用于选权重。时延只含模型推理，未计入采集与积分。")
    slide.notes_slide.notes_text_frame.text = (
        "来源：images/opening_v3/normal_optimization_summary_v1.json 与 normal_interleaved_latency_v1.json。\n"
        "实际模型：legacy C5_qu MiT-B0编码器、原64宽法向头、不门控局部Q/U细化；不是共享物理gate结构。\n"
        f"质量：{format_stat(current['metrics']['mean'], 6)}°；完整法向参数5,089,819，带共同校准5,091,740。\n"
        f"法向交错测速：{format_stat(timing['modes']['qu_refine']['normal'], 4)} ms；RTX5090 D v2，BF16/FP32单位法向，batch1、512²。\n"
        "每模式9个block median（3质量seed×3轮），每block10 warmup＋50同步host-wall调用；不含IO、教师、投影器。\n"
        "三seed描述重复性；development不是独立test；法向改善不等于实物三维精度提高。"
    )


def slide_external_normal(prs: Presentation, layout, evidence: tuple[dict, dict, dict]) -> None:
    quality, _, external = evidence
    parameters = quality["selected"]["qu_refine"]["parameters"]["normal_path_parameters"]
    slide = new_slide(prs, layout)
    add_header(
        slide, 11, "外部参照", "参数量已核验，精度和时延需同条件复测",
        "当前法向模型含 509 万参数。下方误差来自不同数据集，后续将用同一批对象和设备比较。",
    )
    add_box(slide, 0.55, 1.72, 8.0, 2.98, fill=WHITE, line=LINE)
    add_panel_title(slide, 0.75, 1.85, 7.6, "完整参数：包含冻结backbone")
    rows = [
        ("当前Q/U", parameters, BLUE),
        ("DeepSfP", external["DeepSfP"]["parameters"], PURPLE),
        ("DSINE", external["DSINE"]["parameters"], ORANGE),
    ]
    maximum = max(count for _, count, _ in rows)
    for index, (label, count, accent) in enumerate(rows):
        y = 2.34 + index * 0.72
        add_text(slide, 0.78, y, 1.6, 0.4, label, size=20, bold=True, color=accent, margin=0)
        add_rule(slide, 2.55, y + 0.15, 3.46 * count / maximum, 0.17, accent)
        add_text(slide, 6.28, y - 0.04, 2.0, 0.3, f"{count / 1e6:.3f}M", size=21, bold=True, color=accent, margin=0)
        add_text(slide, 6.28, y + 0.28, 2.0, 0.3, f"{count / parameters:.2f}× 当前路径", size=18, color=MUTED, margin=0)
    add_status_card(slide, 8.83, 1.72, 3.95, 2.98, "官方容量审计完成", "DeepSfP：结构 / 发布配置\n预训练权重未取得\n\nDSINE：v02官方checkpoint\n键 / 形状 / 容量已核验", accent=PURPLE, fill=PURPLE_LIGHT)

    add_metric_card(slide, 0.55, 4.94, 3.9, 1.75, "本项目｜SfPUEL开发集", "19.432°", "synthetic development\n逐图→组内→组等权", accent=BLUE, fill=BLUE_LIGHT, value_size=30)
    add_metric_card(slide, 4.72, 4.94, 3.9, 1.75, "DeepSfP｜论文参照", "18.52°", "Whole Set，原论文真实对象\n统一development质量待测", accent=PURPLE, fill=PURPLE_LIGHT, value_size=30)
    add_metric_card(slide, 8.89, 4.94, 3.89, 1.75, "DSINE｜论文参照", "16.4 / 16.2 / 17.1°", "NYUv2 / ScanNet / iBims-1\npixel-pooled，各自论文协议", accent=ORANGE, fill=ORANGE_LIGHT, value_size=22)
    add_footer(slide, "MAE来自不同数据与聚合口径，不是共同榜单；外部完整推理成本需包含先验、裁块与迭代。")
    slide.notes_slide.notes_text_frame.text = (
        "来源：images/opening_v3/external_normal_baselines_v1.json。参数含全部实例参数（冻结backbone在内），不计buffers。\n"
        f"DeepSfP：官方SfPNet＋experiments/deepsfp.yaml，10,932,171参数，revision {external['DeepSfP']['revision']}。\n"
        "官方4灰度＋9物理先验通道，32次错位裁块平均；完整计时包含先验、所有patch调用与重组。官方预训练权重尚未取得。\n"
        "https://github.com/UCLA-VMG/DeepSfP\nhttps://www.ecva.net/papers/eccv_2020/papers_ECCV/papers/123690545.pdf\n"
        f"DSINE：v02、EfficientNet-B5、decoder NF2048、5次测试迭代，72,564,759参数，revision {external['DSINE']['revision']}。\n"
        "exp001_cvpr2024 checkpoint全部键与形状已核验。https://github.com/baegwangbin/DSINE\nhttps://arxiv.org/html/2403.00712v1\n"
        "表中MAE属于各论文原数据／mask／聚合，不能跨协议宣称同等精度；同development外部质量和同硬件速度均尚未执行。"
    )


def slide_lighting_levels(prs: Presentation, layout, evidence: tuple[dict, dict, dict]) -> None:
    quality, _, _ = evidence
    current_mae = quality["selected"]["qu_refine"]["metrics"]["mean"]["mean"]
    slide = new_slide(prs, layout)
    add_header(
        slide, 5, "照明对照", "同一视角下，怎样区分补光和入射偏振的作用？",
        "拟分别调节功率、照射方向与光源偏振轴。每次比较只改变一个因素。",
    )
    levels = [
        (0.55, "L0｜被动环境光", "环境光", "被动条件基线", BLUE, BLUE_LIGHT),
        (4.72, "L1｜受控非偏振", "非偏振\n入射", "L1−L0：照明可控性", PURPLE, PURPLE_LIGHT),
        (8.89, "L2｜同源偏振入射", "偏振\n入射", "L2−L1：入射偏振增量", ORANGE, ORANGE_LIGHT),
    ]
    for x, label, source, purpose, accent, fill in levels:
        add_box(slide, x, 1.72, 3.89, 2.45, fill=WHITE, line=LINE)
        add_text(slide, x + 0.16, 1.89, 3.57, 0.38, label, size=21, bold=True, color=accent, align=PP_ALIGN.CENTER, margin=0)
        for offset, w, text in ((0.18, 0.92, source), (1.47, 0.86, "同一\n对象"), (2.7, 0.98, "DoFP\n相机")):
            add_box(slide, x + offset, 2.62, w, 0.85, fill=fill, line=None)
            add_text(slide, x + offset + 0.02, 2.66, w - 0.04, 0.77, text, size=18, bold=True, color=accent, align=PP_ALIGN.CENTER, margin=0)
        for offset in (1.13, 2.37):
            add_text(slide, x + offset, 2.85, 0.27, 0.34, "→", size=18, bold=True, color=MUTED, align=PP_ALIGN.CENTER, margin=0)
        add_text(slide, x + 0.16, 3.64, 3.57, 0.35, purpose, size=18, bold=True, color=accent, align=PP_ALIGN.CENTER, margin=0)

    add_box(slide, 0.55, 4.43, 12.23, 0.63, fill=PURPLE_LIGHT, line=None)
    add_text(slide, 0.78, 4.52, 11.77, 0.42, "偏振收益 G = 强度模型误差 − 偏振模型误差　｜　比较 G(L2) 与 G(L1)", size=20, bold=True, color=PURPLE_DARK, align=PP_ALIGN.CENTER, margin=0)
    add_status_card(slide, 0.55, 5.3, 8.0, 1.39, "L1 / L2 保持一致的条件", "光谱、灯位、物面辐射预算、曝光和观测次数\n逐灯标定偏振片透过率与入射 Stokes 分量", accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 8.83, 5.3, 3.95, 1.39, "判断依据", "同一物体的法向误差\n与可用表面覆盖率", accent=GREEN, fill=GREEN_LIGHT)
    add_footer(slide, "K=1是一个照明状态的一次曝光；四分析器不是四照明状态，法向改善仍需独立尺度评价。")
    slide.notes_slide.notes_text_frame.text = (
        "拟执行设计，非已完成受控照明精度结果。L0环境光被动偏振；L1受控非偏振入射；L2同源几何受控偏振入射。\n"
        "L1/L2固定光谱、光源位置/方向、到达物体辐射预算、曝光和观测次数；标定偏振片透过率及实际入射Stokes，记录环境光、有效强度、饱和与低信号。\n"
        "K=1是一个照明状态的一次捕获；四分析器属于同帧观测。多状态扩展记录真实K、总采集和推理成本。\n"
        "DeepSfP先验的非偏振入射与反射假设须在L2审计，修改先验/训练/多状态融合明确标为适配。\n"
        "表3-9的五组对照仍待执行。每个灯态下用NC与PC区分中性输入和真实测量，用PC与PA比较学习门控与物理门控，IC与IA检查强度回退。\n"
        f"10°是研究目标，当前仍差{current_mae - 10:.6f}°；在新对象身份分组、灯参数和checkpoint规则冻结后的独立test判断。实物三维精度需独立扫描与真实尺度验证。"
    )


def slide_shared(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        13,
        "结果②",
        "同一结构能接入三任务，但不能据此宣称共享成功",
        "恢复PSNR有小幅上升，几何、清晰保真和执行成本却共同否定“整体更优”。",
    )
    add_box(slide, 0.55, 1.72, 7.35, 2.95, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "k1_primary.png", 0.7, 1.84, 7.05, 2.71)

    add_box(slide, 8.18, 1.72, 4.6, 2.95, fill=WHITE, line=LINE)
    add_text(slide, 8.4, 1.84, 4.16, 0.3, "固定development定性样本", size=18, bold=True, color=PURPLE, align=PP_ALIGN.CENTER, margin=0)
    normals = crops.crop(IMAGE_DIR / "k1_normals.png", (0.0, 0.0, 0.72, 0.34), "shared-normals-row")
    dehaze = crops.crop(IMAGE_DIR / "k1_dehaze.png", (0.0, 0.0, 0.72, 0.5), "shared-dehaze-row")
    add_picture_contain(slide, normals, 8.38, 2.2, 4.2, 0.99)
    add_picture_contain(slide, dehaze, 8.38, 3.28, 4.2, 0.99)
    add_text(slide, 8.4, 4.34, 4.16, 0.22, "上：法向｜下：去雾；非正式test", size=18, color=MUTED, align=PP_ALIGN.CENTER, margin=0)

    add_metric_card(slide, 0.55, 4.92, 3.9, 1.73, "几何", "+0.301° MAE", "仅1 / 3 seed改善", accent=RED, fill=RED_LIGHT, value_size=25)
    add_metric_card(slide, 4.72, 4.92, 3.9, 1.73, "清晰保真", "−4.845 dB", "清晰SSIM −0.28284", accent=RED, fill=RED_LIGHT, value_size=25)
    add_metric_card(slide, 8.89, 4.92, 3.89, 1.73, "执行成本", "3.56 → 11.17 ms", "峰值302 → 966 MiB", accent=RED, fill=RED_LIGHT, value_size=24)
    add_footer(slide, "18 runs＝3任务×2结构×3 seeds；图为固定development样本，三套独立权重不等于联合共享。")


def slide_physics(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        13,
        "损失消融",
        "测量残差下降，法向误差却增加了 6.330°",
        "历史仿真中，测量拟合与几何精度变化方向相反。跨灯态法向约束还需单独检验。",
    )
    add_box(slide, 0.55, 1.72, 7.7, 2.94, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "physics_quality.png", 0.7, 1.84, 7.4, 2.7)

    add_progress_pair(slide, 8.53, 1.72, 4.25, "几何probe RMS ↓", 95.284, 10.940, "95.3", "10.9", better=True)
    add_progress_pair(slide, 8.53, 3.24, 4.25, "最终形成RMS ↓", 6.029, 6.455, "6.03", "6.46", better=False)

    qualitative = crops.crop(IMAGE_DIR / "physics_dehaze.png", (0.0, 0.0, 0.775, 0.475), "physics-dehaze-top")
    add_box(slide, 0.55, 4.92, 8.25, 1.73, fill=WHITE, line=LINE)
    add_picture_contain(slide, qualitative, 0.68, 5.02, 7.99, 1.53)
    add_metric_card(
        slide,
        9.08,
        4.92,
        3.7,
        1.73,
        "法向 MAE / 散射 PSNR",
        "+6.330° / −0.428 dB",
        "两任务均0 / 3 seed改善\n残差 ≠ 最终质量",
        accent=RED,
        fill=RED_LIGHT,
        value_size=21,
    )
    add_footer(slide, "24 runs＝2任务×4模式×3 seeds；定性图为固定受控仿真development样本，非正式test、非实机。")


def slide_diagnostics(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        9,
        "诊断",
        "低信号、边缘采样和尺度锚是实机首要风险",
        "三组合成诊断用于确定实机优先级，不替代真实SKU标定或毫米级精度验收。",
    )
    chart_specs = [
        ("低信号", IMAGE_DIR / "uncertainty.png", (0.54, 0.0, 1.0, 1.0), "diag-uncertainty", BLUE),
        ("边缘采样", IMAGE_DIR / "sampling.png", (0.515, 0.0, 1.0, 1.0), "diag-sampling", PURPLE),
        ("尺度积分", IMAGE_DIR / "integration.png", (0.0, 0.0, 0.53, 1.0), "diag-integration", GREEN),
    ]
    xs = [0.55, 4.72, 8.89]
    for x, (label, source, box, key, color) in zip(xs, chart_specs):
        add_box(slide, x, 1.72, 3.89, 3.18, fill=WHITE, line=LINE)
        add_panel_title(slide, x + 0.18, 1.82, 3.53, label, color=color)
        crop = crops.crop(source, box, key)
        add_picture_contain(slide, crop, x + 0.14, 2.2, 3.61, 2.52)

    add_status_card(slide, 0.55, 5.12, 3.89, 1.25, "DoLP=0.1, AoLP=30°", "S₀ 0.03 → 0.5：AoLP MAE 23.90° → 5.06°", accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 4.72, 5.12, 3.89, 1.25, "tent / 原生", "无噪边缘：19.19° / 9.44°\n低光：28.50° / 25.92°", accent=PURPLE, fill=PURPLE_LIGHT)
    add_status_card(slide, 8.89, 5.12, 3.89, 1.25, "50 mm台阶，3锚", "RMSE 2.063 / 2.182 mm；估计52.14 mm", accent=GREEN, fill=GREEN_LIGHT)
    add_box(slide, 0.55, 6.53, 12.23, 0.35, fill=RED_LIGHT, line=None)
    add_text(slide, 0.75, 6.55, 11.83, 0.3, "边界：合成诊断 ≠ 实机标定 ≠ 已达到毫米级实机精度", size=18, bold=True, color=RED, align=PP_ALIGN.CENTER)
    add_footer(slide, "来源：报告表4-9、4-10、4-14；三图均为限定条件下的合成诊断。")


def slide_field_screen(prs: Presentation, layout, crops: Crops) -> None:
    summary = json.loads((SPEOS / "v7_mode_a_l0_matrix_engineering_summary_v1.json").read_text(encoding="utf-8"))
    screen = summary["field_and_occlusion_screen"]
    poses = screen["pose_results"]
    if len(poses) != 8 or summary["case_coverage"]["numerical_pass_case_count"] != 80:
        raise ValueError("Unexpected v7 field screen coverage")
    slide = new_slide(prs, layout)
    add_header(slide, 6, '视场仿真', '① 转动样件：哪些角度能拍全台阶？',
               '固定相机和环灯，转台每次转 45°。TT00 至 TT07 是同一台转台的八个角度。')
    add_picture_contain(slide, IMAGE_DIR/'v7_field_comparison.png', 0.49, 1.62, 12.35, 4.16)
    add_status_card(slide, 0.55, 5.86, 5.93, 1.02, '哑光球体 Ø80 mm｜8 / 8 达标',
                    '球体绕中心转动，投影轮廓基本不变。', accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 6.7, 5.86, 6.08, 1.02, '哑光台阶 90 × 50 × 40 mm｜2 / 8 达标',
                    '仅 135° 和 315° 四边均留足 5% 余量。', accent=GREEN, fill=GREEN_LIGHT)
    add_footer(slide, '表4-3｜按针孔模型重绘台阶投影。橙框为5%余量线，负值表示超出画面；未画夹具和遮挡。')
    slide.notes_slide.notes_text_frame.text = (
        "要比较L1和L2，先确认两次测量能看到同一片表面。仿真代号L0指工程初筛，与照明L0环境光无关。\n"
        "16例视场初筛均为20%哑光塑料、固定环灯。球体全过，台阶仅TT03和TT07通过。TT01另有约24.58%的投影遮挡，图中仅画名义投影。\n"
        "另64例比较两种目标、八个角度、哑光塑料与光滑N-BK7玻璃、环灯与双斜灯。按555 nm、每灯态1 W归一化。以上两组都没有扫描光源偏振轴。"
    )


def slide_speos_matrix(prs: Presentation, layout) -> None:
    audit = json.loads((SPEOS / "v7_tt03_camera_polarization_matrix_validation_v1.json").read_text(encoding="utf-8"))
    q = audit["quantitative_validation"]
    if audit["status"] != "passed" or audit["failures"] or not all(q["acceptance_gates"].values()):
        raise ValueError("TT03 independent validation failed")
    dolp = q["source_summed_integrated_linear_dolp"]
    slide = new_slide(prs, layout)
    add_header(slide, 5, '光学仿真', 'Speos：两灯交换偏振轴后，检偏响应改变',
               '玻璃球固定在 TT03（转台 135°），两盏斜灯位置不变。对比第 2 行与第 4 行。')
    add_picture_contain(slide, IMAGE_DIR/'v7_glass_comparison.png', 0.5,1.68,8.98,5.16)
    add_status_card(slide,9.62,1.84,3.18,1.48,'看行：灯 A 与灯 B',
                    '两灯的位置不换，\n只交换偏振轴角度。',accent=BLUE,fill=BLUE_LIGHT)
    add_status_card(slide,9.62,3.48,3.18,1.48,'看列：相机检偏角',
                    '同一组照明下，\n分别求四个方向。',accent=PURPLE,fill=PURPLE_LIGHT)
    add_metric_card(slide,9.62,5.12,3.18,1.55,'第2行与第4行',
                    f'{dolp[1]:.1%} → {dolp[3]:.1%}','整球积分线偏振度',accent=GREEN,fill=GREEN_LIGHT,value_size=22)
    add_footer(slide, '报告图4-3｜各方向独立求解，含无检偏参考共20次。下一步用单灯分别考察三个变量。')
    slide.notes_slide.notes_text_frame.text = (
        "TT03是135°样件姿态。500 nm下固定光滑N-BK7玻璃球与灯位，按光源编号读每一行。对比第二行与第四行，交换两灯偏振角后，90°通道明显变亮。\n"
        "每行含NONE及四检偏状态。规范0°、45°、90°、135°依次映射DA090、DA045、DA000、DA135。NONE移除相机检偏器，不能充当非偏振入射L1。\n"
        "图积分与原生通量最大相对差2.06×10⁻¹⁵。前三组只作诊断；第四组强通道最大差0.1959%，弱DA090差4.9204%，积分DoLP差0.0002323，物理性违规比例差0.0068206。\n"
        "积分重复性不能保证逐像素可靠。通道未覆盖微阵列、串扰、QE/CFA、噪声、MTF和去马赛克。仿真几何标签用于核对投影；法向收益仍需独立扫描和新对象验证。"
    )


def slide_illumination_evidence(prs, layout):
    data = measurements()['diagnostics']
    step = data['step']
    slide = new_slide(prs, layout)
    add_header(slide, 6, '单灯对照', '光功率改变亮度，灯位改变高光和阴影',
               '正顶视单灯模型：每两列只改变一个因素。相机、样件与曝光固定，未使用环形偏振光。')
    add_picture_contain(slide, IMAGE_DIR/'dofp_power_direction.png', 0.58, 1.6, 9.0, 5.22)
    for i, (head, body, ink, fill) in enumerate([
        ('功率 0.5 → 2 倍',
         f"台阶亮度中位数\n{step['half']['roi_median_intensity_dn']:.1f} → {step['double']['roi_median_intensity_dn']:.1f} DN", BLUE, BLUE_LIGHT),
        ('方位 0° → 90°', '球面方形高光\n从右侧移到上方', GREEN, GREEN_LIGHT),
        ('倾角 30° → 60°',
         f"台阶亮度中位数\n{step['tilt30']['roi_median_intensity_dn']:.1f} → {step['tilt60']['roi_median_intensity_dn']:.1f} DN", PURPLE, PURPLE_LIGHT),
    ]):
        add_status_card(slide, 9.68, 1.83 + i*1.64, 3.1, 1.48, head, body, accent=ink, fill=fill)
    add_footer(slide, '报告图3-3｜Mitsuba 单色 DoFP 模拟。倾角从竖直方向量起；功率组在交错采样前线性缩放。')

    slide = new_slide(prs, layout)
    add_header(slide, 7, '方向差异', '平均亮度几乎相同，两个检偏通道却明暗互换',
               '只把光源偏振轴从 45° 转到 135°。比较同一位置的四方向均值和两路检偏强度。')
    add_picture_contain(slide, IMAGE_DIR/'dofp_axis_swap.png', 0.55, 1.67, 9.08, 5.05)
    a,b = (data['sphere'][key]['patch_mean_and_analyzer_dn'] for key in ('pol45','pol135'))
    add_status_card(slide, 9.75, 1.82, 3.06, 1.46, '球面高光｜均值',
                    f'{a[0]:.1f} → {b[0]:.1f} DN\n相差约 {abs(a[0]-b[0])/a[0]:.1%}', accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 9.75, 3.46, 3.06, 1.46, '45° 检偏通道',
                    f'{a[2]:.1f} → {b[2]:.1f} DN\n由亮变暗', accent=PURPLE, fill=PURPLE_LIGHT)
    add_status_card(slide, 9.75, 5.10, 3.06, 1.46, '135° 检偏通道',
                    f'{a[4]:.1f} → {b[4]:.1f} DN\n由暗变亮', accent=GREEN, fill=GREEN_LIGHT)
    add_footer(slide, '报告图3-4、表3-4｜Mitsuba 局部示例。若只保留平均强度，就会丢掉方向差的正负信息。')


def slide_plan(prs: Presentation, layout) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        14,
        "研究规划",
        "先固定实验方案，再用新物体评价重建质量",
        "法向平均角误差约10°是研究目标。实机还需验证表面精度、有效覆盖率和持续帧率。",
    )
    add_box(slide, 0.55, 1.72, 8.35, 3.65, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "geometry_schedule.png", 0.72, 1.85, 8.0, 3.37)

    plan_rows = [
        (1.72, "M0—4", "视场复筛、逐灯标定\n同视角配对试采", BLUE, BLUE_LIGHT),
        (2.95, "M4—9", "确定照明与模型\n固定训练和评价方案", GREEN, GREEN_LIGHT),
        (4.18, "M9—14", "独立物体测试\n扫描剖面与时延评价", PURPLE, PURPLE_LIGHT),
        (5.41, "M14—18", "关键结果复核\n投稿与答辩准备", ORANGE, ORANGE_LIGHT),
    ]
    for y, label, text, accent, fill in plan_rows:
        add_status_card(slide, 9.17, y, 3.61, 1.15, label, text, accent=accent, fill=fill)

    add_box(slide, 0.55, 5.63, 8.35, 1.1, fill=PURPLE_LIGHT, line=None)
    add_text(slide, 0.82, 5.8, 1.12, 0.7, "最终\n交付", size=19, bold=True, color=PURPLE, margin=0)
    add_text(slide, 1.92, 5.72, 6.72, 0.76, "可标定照明装置、单帧轻量融合模型\n与独立参考下的三维形貌评价流程", size=20, bold=True, color=PURPLE_DARK, valign=MSO_ANCHOR.TOP)
    slide.notes_slide.notes_text_frame.text = "先解决六个阶梯姿态的视场问题，并补齐DeepSfP和DSINE统一对照。逐灯标定、转台带载和RAW验收后再确定试采规模。独立test和扫描参考支持几何主线后，再做有限恢复与冻结迁移。"
    add_footer(slide, "计划窗口：M0=2026.12，M18=2028.6；时间表是拟执行窗口，不是成果承诺。")


def slide_thanks(prs: Presentation, layout) -> None:
    slide = new_slide(prs, layout)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = PURPLE_DARK
    add_text(slide, 0.9, 0.66, 5.8, 0.42, "清华大学｜硕士研究生开题答辩", size=20, bold=True, color=CYAN)
    add_text(slide, 0.9, 2.05, 11.55, 0.9, "感谢聆听", size=44, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    add_text(slide, 0.9, 3.52, 11.55, 0.55, "请各位老师批评指正", size=26, bold=True, color=RGBColor(233, 225, 237), align=PP_ALIGN.CENTER)
    add_box(slide, 2.05, 5.15, 9.23, 1.0, fill=RGBColor(68, 18, 82), line=RGBColor(113, 70, 124))
    add_text(slide, 2.28, 5.3, 8.77, 0.3, "单曝光紧凑可控照明偏振成像与共享技术研究", size=20, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    add_text(slide, 2.28, 5.7, 8.77, 0.3, "答辩人：姜睿｜指导教师：周倩 教授", size=18, color=CYAN, align=PP_ALIGN.CENTER)


def illustrated_slide(prs, layout, section, title, takeaway, figure, cards, footer):
    slide = new_slide(prs, layout)
    add_header(slide, len(prs.slides), section, title, takeaway)
    add_picture_contain(slide, IMAGE_DIR / figure, 0.58, 1.66, 12.17, 3.48)
    accents = ((BLUE, BLUE_LIGHT), (GREEN, GREEN_LIGHT), (PURPLE, PURPLE_LIGHT))
    for index, ((label, detail), (color, fill)) in enumerate(zip(cards, accents, strict=True)):
        add_status_card(slide, 0.55 + index * 4.15, 5.27, 3.92, 1.49,
                        label, detail, accent=color, fill=fill)
    add_footer(slide, footer)


def slide_related_work(prs, layout):
    slide = new_slide(prs, layout)
    add_header(slide, 3, '研究路线', '从获取偏振信息到恢复可见表面',
               '固定视角改变照明，高光和偏振响应随之变化，而同一表面点的真实法向保持不变。')
    rows = [
        ('照明设计', 'Ma 等｜球面梯度照明', '借助多种照明图案分离反射分量',
         '调节功率、方向与偏振轴，\n选择适于单曝光的灯态。', BLUE, BLUE_LIGHT),
        ('先验融合', 'DINOv3-SfP / PPFT', '预训练分支；PPFT另用深度图',
         '保留三通道视觉输入，\n用轻量分支补充局部朝向。', GREEN, GREEN_LIGHT),
        ('物理引导', 'DeepSfP / 法向积分', '反射模型提供候选，积分恢复表面',
         '跨灯态约束对应点法向，\n用独立剖面检验重建高度。', PURPLE, PURPLE_LIGHT),
    ]
    for x, label in [(0.72, '研究方向'), (3.05, '已有方法与输入条件'), (8.15, '本课题的研究方案')]:
        add_panel_title(slide, x, 1.81, 4.38, label)
    for i, (label, method, detail, question, accent, fill) in enumerate(rows):
        y = 2.35 + 1.48 * i
        add_box(slide, 0.55, y, 12.23, 1.31, fill=fill, line=None)
        add_text(slide, 0.72, y+0.34, 2.0, 0.61, label, size=22, color=accent, bold=True)
        add_text(slide, 3.05, y+0.12, 4.96, 0.46, method, size=20, color=accent, bold=True)
        add_text(slide, 3.05, y+0.61, 4.96, 0.48, detail, size=18)
        add_text(slide, 8.15, y+0.11, 4.5, 1.08, question, size=19)
    add_footer(slide, '报告第二章｜偏振梯度照明[28]、DINOv3-SfP[24]、PPFT[38]、DeepSfP[14]、法向积分[52–55]。')


def slide_paired_geometry(prs, layout):
    slide = new_slide(prs, layout)
    add_header(slide, 12, '物理引导', '训练时改变照明，重建时只拍一帧',
               '历史实验中，测量残差下降而法向误差上升。新方案将分别检验光强拟合和几何一致性。')
    add_picture_contain(slide, IMAGE_DIR / 'paired_normal_training.png', 0.55, 1.82, 8.12, 3.04)
    add_status_card(slide, 8.88, 1.8, 3.9, 1.42, '历史仿真｜测量残差',
                    '中间偏振量的拟合误差\n95.284 → 10.940', accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 8.88, 3.38, 3.9, 1.48, '同一实验｜法向误差',
                    '20.623° → 26.953°\n平均角误差增加 6.330°', accent=RED, fill=RED_LIGHT)
    for index, (label, detail, color, fill) in enumerate([
        ('① 同帧光强', '由 Stokes 分量重算\n四个检偏方向的光强', BLUE, BLUE_LIGHT),
        ('② 跨灯态法向', '仅约束可靠对应点\n保留独立法向监督', GREEN, GREEN_LIGHT),
        ('③ 表面几何', '连续区域约束深度梯度\n台阶与遮挡处断开连接', PURPLE, PURPLE_LIGHT),
    ]):
        add_status_card(slide, 0.55 + index*4.15, 5.22, 3.92, 1.48,
                        label, detail, accent=color, fill=fill)
    add_footer(slide, '左图：报告图3-10，拟执行的配对训练。右侧：表4-15、4-16，历史实验未使用跨灯态监督。')


def slide_step_test(prs, layout):
    slide = new_slide(prs, layout)
    add_header(slide, 13, '三维评价', '法向相近的两个平面，高度差仍可能估错',
               '合成台阶：固定50 mm高度、5°法向噪声与三个无噪声锚点，单独比较积分方法。')
    add_panel_title(slide, 0.6, 1.84, 7.6, '估计高度（mm）｜竖线为真实高度 50 mm')
    x0, unit = 3.55, 0.056
    for i, (name, value) in enumerate([('透视最小二乘',54.12), ('已知边界加权',56.92),
                                        ('中心射线控制',52.14), ('BiNI',65.72)]):
        y = 2.54 + i * 0.8
        color = GREEN if i == 2 else BLUE
        add_text(slide, 0.65, y, 2.8, 0.48, name, size=19, bold=True)
        add_rule(slide, x0, y+0.09, unit*value, 0.3, color)
        add_text(slide, 7.38, y, 1.23, 0.48, f'{value:.2f}', size=20, color=color, bold=True)
    add_rule(slide, x0+50*unit, 2.32, 0.035, 3.2, RED)
    add_status_card(slide, 8.83, 1.83, 3.95, 1.71, '局部误差下降',
                    '加入已知边界后，边缘RMSE\n10.05 → 9.52 mm', accent=BLUE, fill=BLUE_LIGHT)
    add_status_card(slide, 8.83, 3.75, 3.95, 1.71, '高度偏差反而增大',
                    '台阶高度绝对误差\n4.12 → 6.92 mm', accent=RED, fill=RED_LIGHT)
    add_box(slide, 0.55, 5.83, 12.23, 0.82, fill=PURPLE_LIGHT, line=None)
    add_text(slide, 0.73, 5.89, 11.87, 0.68, '实机验证：球面测法向，平面测漂移，台阶测高度与断层保持。',
             size=21, bold=True, color=PURPLE_DARK, align=PP_ALIGN.CENTER)
    add_footer(slide, '报告表4-18｜合成积分控制。无真实尺度锚的连通区域只报告相对形状。')


def attach_talk(prs):
    talks = [
        '我的研究关注百毫米级物体的单目形貌恢复。今天主要回答三个问题：如何布光，怎样把偏振信息送进轻量网络，以及怎样检验重建出来的形状是否可靠。',
        '抓透明杯时，即使识别出杯口，深度相机也可能返回杯后的桌面。左图说明典型操作对象的尺度，右图来自另一项RGB-D研究ClearGrasp。修正深度后，平行夹爪的成功率从12%提高到72%，吸盘从64%提高到86%。这些数据说明了几何信息的实际价值。',
        '线激光和双目能提供尺度，但高反、透明表面容易缺线或误匹配。偏振梯度照明利用多种图案，PPFT还使用深度传感器。我们希望在单次曝光下补充几何信息。先用固定模型比较灯态，再用同一帧比较偏振融合方法，最后在相同训练预算下检验物理约束。',
        '先从机械总装确定相机和灯的位置。蓝色组件是相机和标准环灯，绿色台面带动样件旋转。视场筛选是为了避免边缘被裁掉。真正比较照明条件时，锁住转台，让同一个表面点落在同一像素附近。',
        'Speos双斜灯实验中，第二行灯A为45度、灯B为135度，第四行正好交换。积分线偏振度由6.1%变为97.0%。这说明每盏灯的位置与偏振轴需要一起记录。为了分清各因素的影响，下面换到单光源、正顶视的独立模拟。',
        'Mitsuba单灯预览用低反射四级台阶、实心亚克力球和直立空玻璃杯。先看每一行最左两格，仅增加光功率会提高亮度。中间两格改变方位，高光位置移动。右边两格改变相对竖直方向的倾角，台阶阴影明显变化。这里没有使用环形偏振光，也没有做实机噪声标定。',
        '现在固定功率和入射方向，只旋转光源偏振片。看第二行：球面高光的平均强度几乎一样，两个方向的亮暗却交换。台阶和杯沿也有同样的趋势。改变灯态并没有改变物体形状，因此要同时保留偏振响应和灯态条件。这里验证了观测差异，重建增益还需要独立参考。',
        '上一页是单色模拟。实机拟从同一帧彩色DoFP数据逐色带恢复强度，形成三通道RGB，沿用预训练主干的归一化。另一路编码有符号的q、u和可信度。灯位、功率与偏振轴单独输入。分别比较仅RGB、RGB加灯态和再加同帧偏振观测，并用表3-11的中性分支控制新增容量。实际照明对照需在同一灯位匹配光谱、物面功率和曝光。',
        '先看输入表示。网络结构和训练步数相同，改用有符号的归一化分量后，三组种子的误差都下降了。追加固定有效标记并未继续改善，因此可信度如何进入模型仍需对照。',
        '接下来换一个问题：在主干已经使用偏振输入的条件下，局部修正还能否获益？与同容量RGB细化相比，不门控Q/U细化改善约0.084度。这个差值与上一页的2.706度来自不同对照，不能相加。',
        '这页可以直接比较的是完整参数量。三组误差来自不同数据集和汇总方式。统一精度和时延要在同一批对象、同一有效区域和同一设备上重测。',
        '右侧是已完成的历史仿真。测量残差明显下降，法向误差却增加了6.330度。为此，下一步固定相机和样件，只改变光源偏振轴。每帧通过同一个网络，独立估计Stokes分量并重算四个检偏方向的光强。允许反射偏振状态变化，只约束可靠对应点的法向一致。保留独立扫描监督，避免两次预测得到同一个错误答案。推理时只需当前帧。',
        '台阶的两个平面可以有相同的法向，却处在不同高度。加入边界权重后，局部边缘误差下降，台阶高度反而更不准。我要同时检查剖面、点到面误差和覆盖率，并用标准件测量扫描本身的误差。',
        'M9前固定照明配置、模型和评价规则，再开放独立测试。系统性能从曝光开始计时，到输出完整表面为止。只有精度、有效覆盖率和速度共同达到要求，才能讨论连续作业。',
        '归纳起来，本课题用可控照明提供额外观测，用轻量分支提取几何信息，并用独立参考检验物理约束的价值。感谢各位老师。',
    ]
    for slide, talk in zip(prs.slides, talks, strict=True):
        frame = slide.notes_slide.notes_text_frame
        detail = frame.text.strip()
        frame.text = talk + ('\n\n补充说明：\n' + detail if detail else '')


def validate_deck(prs: Presentation) -> list[str]:
    errors: list[str] = []
    if len(prs.slides) != SLIDE_COUNT:
        errors.append(f"expected {SLIDE_COUNT} slides, found {len(prs.slides)}")

    for slide_index, slide in enumerate(prs.slides, start=1):
        if not slide.has_notes_slide or not slide.notes_slide.notes_text_frame.text.strip():
            errors.append(f"slide {slide_index}: missing speaker notes")
        if 1 < slide_index < SLIDE_COUNT and not any(
            shape.has_text_frame and shape.text == f"{slide_index:02d} / {SLIDE_COUNT}"
            for shape in slide.shapes
        ):
            errors.append(f"slide {slide_index}: page number does not match deck order")
        for shape in slide.shapes:
            if shape.left < 0 or shape.top < 0 or shape.left + shape.width > prs.slide_width or shape.top + shape.height > prs.slide_height:
                errors.append(f"slide {slide_index}: shape outside slide: {shape.name}")
            if not getattr(shape, "has_text_frame", False):
                continue
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if not run.text.strip():
                        continue
                    if run.font.size is None:
                        errors.append(f"slide {slide_index}: run has inherited font size: {run.text[:24]!r}")
                    elif run.font.size.pt + 1e-6 < MIN_FONT_PT:
                        errors.append(f"slide {slide_index}: font below {MIN_FONT_PT} pt: {run.font.size.pt:g} pt {run.text[:24]!r}")
    return errors


def build(template: Path, output: Path) -> None:
    template, output = template.resolve(strict=True), output.resolve()
    if not template.is_relative_to(ROOT) or template.suffix != ".pptx":
        raise ValueError("The presentation template must be inside the report directory")
    if output.parent != ROOT or output.suffix != ".pptx":
        raise ValueError("The presentation output must be a .pptx in the report directory")
    protected = {template, DEFAULT_TEMPLATE, ROOT / "单曝光偏振计算成像系统开题汇报.pptx",
                 ROOT / "单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报.pptx",
                 ROOT / "单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_重构版.pptx"}
    if output in protected:
        raise ValueError("The output would overwrite a protected presentation input")
    evidence = load_normal_evidence()
    if not template.exists():
        raise FileNotFoundError(f"Template not found: {template}")
    required = [
        "background_scale_grasp.png",
        "dofp_rgb_bridge.png",
        "dofp_power_direction.png",
        "dofp_axis_swap.png",
        "paired_normal_training.png",
        "v7_glass_comparison.png",
        "v7_upright.png",
        "v7_upright.mp4",
        "repr_metrics.png",
        "geometry_schedule.png",
        "repr_qualitative.png",
    ]
    missing = [name for name in required if not (IMAGE_DIR / name).exists()]
    if missing:
        raise FileNotFoundError(f"Missing slide assets: {', '.join(missing)}")

    prs = Presentation(str(template))
    remove_all_slides(prs)
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    layout = blank_layout(prs)

    properties = prs.core_properties
    properties.title = "单曝光紧凑可控照明偏振成像与共享技术研究｜开题汇报"
    properties.subject = "硕士研究生选题报告及论文工作计划"
    properties.author = "姜睿"
    properties.keywords = "偏振成像, DoFP, 共享表征, 可控照明, 可见表面"
    properties.comments = "基于v3开题报告及2026-12-17冻结法向证据；外部统一质量和受控照明为拟执行。"

    crops = Crops()
    try:
        slide_cover(prs, layout, crops)
        illustrated_slide(prs, layout, '选题背景', '抓取透明杯，识别轮廓之后还需要什么？',
            '夹爪需要杯壁的位置，吸盘还需要接触面的朝向。透过杯壁测到的背景深度会误导抓取。',
            'background_scale_grasp.png', [
                ('工作范围', '约350 mm工作距离\n120 mm级目标为设计起点'),
                ('希望恢复', '局部法向、台阶高度\n与相机可见的表面'),
                ('应用约束', '有限安装空间\n运动中尽量减少曝光次数')],
            '左：YCB物体集[1]。右：ClearGrasp的RGB-D实验[2]，两图来自不同研究。')
        slide_related_work(prs, layout)
        slide_device(prs, layout, crops)
        slide_speos_matrix(prs, layout)
        slide_illumination_evidence(prs, layout)
        illustrated_slide(prs, layout, '融合方案', '保留 RGB 预训练主干，另一路接收方向差异',
            '拟从同一帧提取外观和偏振特征。用灯态解释响应变化，再检验偏振能否改善表面形貌。',
            'dofp_rgb_bridge.png', [
                ('对照 1｜RGB', '逐色带恢复强度\n保留轮廓和形状先验'),
                ('对照 2｜RGB ＋ 灯态', '加入功率、方向和轴角\n测量已知照明条件的作用'),
                ('对照 3｜再加偏振', '补充同帧 q、u 与可信度\n核对法向和深度误差')],
            '报告图3-7、表3-11｜拟先用MiT-B0筛选，再在DINO候选主干上复核。')
        slide_representation(prs, layout, crops)
        slide_normal(prs, layout, evidence)
        slide_external_normal(prs, layout, evidence)
        slide_paired_geometry(prs, layout)
        slide_step_test(prs, layout)
        slide_plan(prs, layout)
        slide_thanks(prs, layout)
        attach_talk(prs)

        errors = validate_deck(prs)
        if errors:
            raise RuntimeError("Deck validation failed:\n" + "\n".join(f"- {error}" for error in errors))

        output.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(output))
    finally:
        crops.close()

    print(f"Saved: {output}")
    print(f"Slides: {len(prs.slides)}")
    print(f"Minimum editable font: {MIN_FONT_PT} pt")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=f"Build the {SLIDE_COUNT}-slide v3 opening-report presentation.")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    build(args.template.resolve(), args.output.resolve())
