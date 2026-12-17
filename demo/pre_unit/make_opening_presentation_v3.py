from __future__ import annotations

import argparse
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
from opening_normal_evidence import format_stat, load_normal_evidence


ROOT = Path(__file__).resolve().parent
IMAGE_DIR = ROOT / "images" / "opening_v3"
PROJECT_ROOT = ROOT.parent.parent
VIDEO_DIR = PROJECT_ROOT / "hardware" / "videos"
DEFAULT_TEMPLATE = ROOT / "PPT模板.pptx"
DEFAULT_OUTPUT = ROOT / "单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_细化版.pptx"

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
    add_text(slide, 0.5, 0.18, 1.78, 0.4, f"{number:02d}  {section}", size=18, bold=True, color=PURPLE)
    add_text(slide, 2.28, 0.13, 9.98, 0.52, title, size=28, bold=True, color=INK)
    add_text(slide, 12.35, 0.18, 0.48, 0.35, f"{number:02d}", size=18, bold=True, color=MUTED, align=PP_ALIGN.RIGHT)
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
        "选材围绕单曝光、两类照明与可重复姿态",
        "DoFP相机采偏振；环灯做SNR基线，偏振斜灯检验源偏振增益，转台复现八姿态。",
    )
    hardware = IMAGE_DIR / "hardware_selection.png"
    ring_crop = crops.crop(hardware, (0.51, 0.04, 1.0, 0.43), "device-ring-light")

    device_cards = [
        (1.72, "DoFP相机｜PHX050S-QC", BLUE, IMAGE_DIR / "phoenix_polarized_product.jpg", "2448×2048 / 12 bit\nIMX250MYR DoFP"),
        (3.32, "近轴环灯｜LDR2-90SW2", GREEN, ring_crop, "强度 / SNR基线\n标准环灯无偏振片"),
        (4.92, "偏振斜灯候选｜TSPOT4-POL", ORANGE, IMAGE_DIR / "tspot4_product.jpg", "2头原型试点\n4灯位 / 4通道预留"),
    ]
    for index, (y, title, accent, image, note) in enumerate(device_cards):
        add_box(slide, 0.55, y, 4.02, 1.43, fill=WHITE, line=LINE)
        add_text(slide, 0.74, y + 0.09, 3.64, 0.32, title, size=18, bold=True, color=accent, margin=0)
        add_picture_contain(slide, image, 0.72, y + 0.45, 1.08, 0.84)
        add_text(slide, 1.87, y + 0.49, 2.48, 0.62, note, size=18, bold=True, color=INK, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.TOP)
        if index == 1:
            add_text(slide, 1.87, y + 1.12, 2.48, 0.22, "CAD示意 / 附件选配", size=18, color=GREEN, align=PP_ALIGN.CENTER, margin=0)
        elif index == 2:
            add_text(slide, 1.87, y + 1.12, 2.48, 0.22, "配光 / Stokes待测", size=18, color=ORANGE, align=PP_ALIGN.CENTER, margin=0)

    add_box(slide, 4.82, 1.72, 7.96, 4.92, fill=WHITE, line=LINE)
    add_panel_title(slide, 5.05, 1.84, 7.5, "V7组件讲解视频｜相机、环灯、偏振斜灯与转台", color=PURPLE)
    movie = VIDEO_DIR / "polycamera_concept_v7_mode_a_component_walkthrough.mp4"
    poster = VIDEO_DIR / "polycamera_concept_v7_mode_a_component_walkthrough.poster.png"
    add_movie_with_poster(slide, movie, poster, 5.08, 2.26, 7.44, 4.18)
    add_box(slide, 8.18, 4.02, 1.24, 0.56, fill=PURPLE_DARK, line=WHITE)
    add_text(slide, 8.24, 4.13, 1.12, 0.3, "▶ 48 s", size=18, bold=True, color=WHITE, align=PP_ALIGN.CENTER, margin=0)
    add_footer(slide, "相机/斜灯为厂商图；环灯/视频为CAD概念。Stokes、热稳定与整机精度待验收。")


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
        7,
        "结果①",
        "q/u在合成开发集优于raw4，valid未形成稳定增益",
        "连续有符号q/u是当前合成分布的更好起点，但该结论不能外推为真实DoFP增益。",
    )
    qualitative = crops.crop(IMAGE_DIR / "repr_qualitative.png", (0.0, 0.0, 1.0, 0.5), "repr-qualitative-top")
    add_box(slide, 0.55, 1.72, 8.0, 1.87, fill=WHITE, line=LINE)
    add_picture_contain(slide, qualitative, 0.68, 1.82, 7.74, 1.67)
    add_metric_card(slide, 8.83, 1.72, 3.95, 1.27, "q/u 相对 raw4", "−2.706°", "3 / 3 seed改善", accent=GREEN, fill=GREEN_LIGHT, value_size=30)
    add_metric_card(slide, 8.83, 3.12, 3.95, 1.27, "q/u + valid 相对 q/u", "+0.113°", "固定valid未形成稳定增量", accent=RED, fill=RED_LIGHT, value_size=30)

    add_box(slide, 0.55, 3.84, 8.0, 2.84, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "repr_metrics.png", 0.68, 3.95, 7.74, 2.62)
    add_status_card(
        slide,
        8.83,
        4.52,
        3.95,
        2.16,
        "64组×7扰动｜样本边界",
        "q/u相对raw4均3/3改善\n固定合成开发样本\n非正式test / 非实机",
        accent=ORANGE,
        fill=ORANGE_LIGHT,
    )
    add_footer(slide, "固定SfPUEL development样本展示GT与各输入表示；3000步、3 seeds，均值±标准差仅作描述统计。")


def slide_normal(prs: Presentation, layout, evidence: tuple[dict, dict, dict]) -> None:
    quality, timing, _ = evidence
    current = quality["selected"]["qu_refine"]
    slide = new_slide(prs, layout)
    add_header(
        slide, 8, "最新法向", "局部Q/U细化：小幅增益与紧凑部署",
        "18/18正式run完成；19.432°开发集MAE，整体与边界均3/3配对seed改善。",
    )
    add_box(slide, 0.55, 1.72, 8.0, 2.16, fill=WHITE, line=LINE)
    add_panel_title(slide, 0.75, 1.85, 7.6, "本次部署：legacy Q/U＋不门控局部细化")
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
    add_panel_title(slide, 0.75, 4.18, 7.6, "同seed配对ΔMAE：负值更好")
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
    add_footer(slide, "SfPUEL synthetic development；3000步×3 seeds，完整512²；已用于checkpoint选择。")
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
        slide, 9, "外部参照", "参数优势已核验，质量与时延待统一验证",
        "完整参数更少、本机推理快速；外部论文MAE是文献参照，统一质量与同硬件时延待补。",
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
        slide, 10, "照明方案", "用L0/L1/L2区分可控照明与入射偏振增量",
        "紧凑软件提供起点；下一阶段通过可标定观测增加几何信息，并由新独立test验证。",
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
    add_text(slide, 0.78, 4.52, 11.77, 0.42, "核心配对：L2 − L1；同照明下再比较 S₀ 与偏振模型的相对收益", size=21, bold=True, color=PURPLE_DARK, align=PP_ALIGN.CENTER, margin=0)
    add_status_card(slide, 0.55, 5.3, 8.0, 1.39, "L1/L2匹配条件与物理审计", "同光谱 / 光源几何 / 到物体辐射预算 / 曝光 / 观测次数\n标定入射Stokes；DeepSfP先验修改与多状态融合明确标为适配", accent=BLUE, fill=BLUE_LIGHT)
    add_metric_card(slide, 8.83, 5.3, 3.95, 1.39, "10° MAE｜研究目标", f"仍需下降{100 * (current_mae - 10) / current_mae:.2f}%", "19.432° → 10°；尚未达到", accent=ORANGE, fill=ORANGE_LIGHT, value_size=25)
    add_footer(slide, "K=1是一个照明状态的一次曝光；四分析器不是四照明状态，法向改善仍需独立尺度评价。")
    slide.notes_slide.notes_text_frame.text = (
        "拟执行设计，非已完成受控照明精度结果。L0环境光被动偏振；L1受控非偏振入射；L2同源几何受控偏振入射。\n"
        "L1/L2固定光谱、光源位置/方向、到达物体辐射预算、曝光和观测次数；标定偏振片透过率及实际入射Stokes，记录环境光、有效强度、饱和与低信号。\n"
        "K=1是一个照明状态的一次捕获；四分析器属于同帧观测。多状态扩展记录真实K、总采集和推理成本。\n"
        "DeepSfP先验的非偏振入射与反射假设须在L2审计，修改先验/训练/多状态融合明确标为适配。\n"
        f"10°是研究目标，当前仍差{current_mae - 10:.6f}°；在新对象身份分组、灯参数和checkpoint规则冻结后的独立test判断。实物三维精度需独立扫描与真实尺度验证。"
    )


def slide_shared(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        11,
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
        12,
        "结果③",
        "物理残差显著下降，但最终任务质量反而下降",
        "物理规则可执行、可微和可审计；当前附加损失的最终质量Gate没有通过。",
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
        "最终质量 Gate",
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


def slide_hardware(prs: Presentation, layout, crops: Crops) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        10,
        "成熟度",
        "当前完成的是软件与概念装配，不是已验收成像系统",
        "接口、历史软件证据、选型和CAD可审计；实机、完整光学场景与正式迁移仍未闭环。",
    )
    add_box(slide, 0.55, 1.72, 7.9, 2.48, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "hardware_cad.png", 0.67, 1.82, 7.66, 2.25)
    add_box(slide, 0.75, 3.65, 3.18, 0.38, fill=PURPLE_LIGHT, line=None)
    add_text(slide, 0.83, 3.68, 3.02, 0.3, "CAD概念图｜非实物照片", size=18, bold=True, color=PURPLE, align=PP_ALIGN.CENTER)

    add_box(slide, 8.72, 1.72, 4.06, 4.96, fill=PANEL, line=LINE)
    add_text(slide, 8.95, 1.86, 3.6, 0.35, "已完成 / 可审计", size=20, bold=True, color=GREEN)
    add_text(slide, 8.95, 2.23, 3.6, 1.15, "104 / 105项CPU测试通过\n1项CUDA测试跳过\nCAD / STEP与接口状态可追溯", size=18, color=INK, valign=MSO_ANCHOR.TOP)
    add_rule(slide, 8.95, 3.48, 3.6, 0.02, LINE)
    add_text(slide, 8.95, 3.66, 3.6, 0.35, "未闭环 / 未通过", size=20, bold=True, color=RED)
    add_text(slide, 8.95, 4.05, 3.6, 2.25, "48项CAD重叠仍待清理\n23 mm镜头的G0 / G3未通过\n整机≤0.05°尚未带载验收\n3个完整Speos场景均not_run", size=18, color=INK, valign=MSO_ANCHOR.TOP)

    hardware = IMAGE_DIR / "hardware_selection.png"
    thumbs = [
        ("相机｜2448×2048", (0.0, 0.04, 0.49, 0.43), "hardware-camera"),
        ("环灯｜强度基线", (0.51, 0.04, 1.0, 0.43), "hardware-light"),
        ("转台｜0.01°目录值", (0.2, 0.49, 0.8, 1.0), "hardware-stage"),
    ]
    for index, (label, box, key) in enumerate(thumbs):
        x = 0.55 + index * 2.64
        add_box(slide, x, 4.45, 2.38, 2.23, fill=WHITE, line=LINE)
        crop = crops.crop(hardware, box, key)
        add_picture_contain(slide, crop, x + 0.08, 4.54, 2.22, 1.52)
        add_text(slide, x + 0.12, 6.08, 2.14, 0.46, label, size=18, bold=True, color=INK, align=PP_ALIGN.CENTER, margin=0.01)
    add_footer(slide, "边界：硬件图均为CAD/视频渲染；本轮未运行SolidWorks、完整Speos或实机验收。")


def slide_plan(prs: Presentation, layout) -> None:
    slide = new_slide(prs, layout)
    add_header(
        slide,
        13,
        "研究规划",
        "从紧凑软件起点走向受控采集与真实几何",
        "先补统一外部基线，再完成装置、标定与L0/L1/L2；有限恢复扩展后置。",
    )
    add_box(slide, 0.55, 1.72, 8.35, 3.65, fill=WHITE, line=LINE)
    add_picture_contain(slide, IMAGE_DIR / "gantt.png", 0.72, 1.85, 8.0, 3.37)

    plan_rows = [
        (1.72, "M0—4", "统一外部对比；标定与L0/L1/L2 pilot", BLUE, BLUE_LIGHT),
        (2.95, "M4—10", "独立test与照明归因；真实尺度几何", PURPLE, PURPLE_LIGHT),
        (4.18, "M10—14", "主线成立后：有限恢复与冻结读取", GREEN, GREEN_LIGHT),
        (5.41, "M14—18", "投稿、学位论文与答辩准备", ORANGE, ORANGE_LIGHT),
    ]
    for y, label, text, accent, fill in plan_rows:
        add_status_card(slide, 9.17, y, 3.61, 1.15, label, text, accent=accent, fill=fill)

    add_box(slide, 0.55, 5.63, 8.35, 1.1, fill=PURPLE_LIGHT, line=None)
    add_text(slide, 0.82, 5.8, 1.12, 0.7, "阶段\nGate", size=19, bold=True, color=PURPLE, margin=0)
    add_text(slide, 1.92, 5.72, 6.72, 0.76, "先通过装置/标定与真实几何质量门槛；负结果保留并用于收缩后续范围。", size=20, bold=True, color=PURPLE_DARK, valign=MSO_ANCHOR.TOP)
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


def validate_deck(prs: Presentation) -> list[str]:
    errors: list[str] = []
    if len(prs.slides) != 15:
        errors.append(f"expected 15 slides, found {len(prs.slides)}")

    for slide_index, slide in enumerate(prs.slides, start=1):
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
        "hardware_cad.png",
        "literature_2026.png",
        "measurement.png",
        "network.png",
        "repr_metrics.png",
        "robustness.png",
        "k1_primary.png",
        "physics_quality.png",
        "hardware_selection.png",
        "gantt.png",
        "phoenix_polarized_product.jpg",
        "tspot4_product.jpg",
        "repr_qualitative.png",
        "k1_normals.png",
        "k1_dehaze.png",
        "k1_underwater.png",
        "physics_dehaze.png",
    ]
    missing = [name for name in required if not (IMAGE_DIR / name).exists()]
    if missing:
        raise FileNotFoundError(f"Missing slide assets: {', '.join(missing)}")
    video_required = [
        "polycamera_concept_v7_mode_a_component_walkthrough.mp4",
        "polycamera_concept_v7_mode_a_component_walkthrough.poster.png",
    ]
    missing_video = [name for name in video_required if not (VIDEO_DIR / name).exists()]
    if missing_video:
        raise FileNotFoundError(f"Missing video assets: {', '.join(missing_video)}")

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
        slide_motivation(prs, layout, crops)
        slide_literature(prs, layout, crops)
        slide_architecture(prs, layout)
        slide_device(prs, layout, crops)
        slide_method(prs, layout)
        slide_physics_intro(prs, layout)
        slide_representation(prs, layout, crops)
        slide_normal(prs, layout, evidence)
        slide_external_normal(prs, layout, evidence)
        slide_lighting_levels(prs, layout, evidence)
        slide_shared(prs, layout, crops)
        slide_physics(prs, layout, crops)
        slide_plan(prs, layout)
        slide_thanks(prs, layout)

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
    parser = argparse.ArgumentParser(description="Build the 15-slide v3 opening-report presentation.")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    build(args.template.resolve(), args.output.resolve())
