#!/usr/bin/env python3
"""Render the v2 opening report's proposed research route using local CJK fonts."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont


IMAGE_ROOT = (Path(__file__).resolve().parent / "images").resolve(strict=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=IMAGE_ROOT / "opening_report_v2_route.png")
    parser.add_argument("--font", type=Path, help="Explicit CJK TrueType/OpenType font; otherwise use fc-match")
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(IMAGE_ROOT) or output.suffix != ".png" or not output.parent.is_dir():
        raise ValueError("The figure must be a PNG inside the report's existing images directory")
    if args.font is not None:
        font_path = args.font.expanduser().resolve(strict=True)
        if not font_path.is_file():
            raise ValueError("--font must name an existing font file")
    else:
        font_match = shutil.which("fc-match")
        if not font_match:
            raise RuntimeError("Pass --font or install fc-match to locate a Chinese font")
        font_path = Path(subprocess.check_output(
            [font_match, "-f", "%{file}", "Noto Sans CJK SC"], text=True,
        ).strip()).resolve(strict=True)
    fonts = {size: ImageFont.truetype(str(font_path), size) for size in (36, 39, 43, 47)}
    image = Image.new("RGB", (1800, 1410), "white")
    draw = ImageDraw.Draw(image)
    ink, border = "#182a3a", "#475d70"

    def label(center: tuple[int, int], text: str, size: int = 43) -> None:
        font = fonts[size]
        bounds = draw.textbbox((0, 0), text, font=font)
        if bounds[2] - bounds[0] > 1610:
            raise ValueError(f"Figure label is too wide: {text}")
        draw.text((center[0] - (bounds[2] - bounds[0]) / 2,
                   center[1] - (bounds[3] - bounds[1]) / 2 - bounds[1]),
                  text, font=font, fill=ink)

    def box(bounds: tuple[int, int, int, int], lines: list[tuple[str, int]], fill: str) -> None:
        draw.rounded_rectangle(bounds, radius=18, fill=fill, outline=border, width=3)
        x0, y0, x1, y1 = bounds
        spacing = (y1 - y0) / (len(lines) + 1)
        for index, (text, size) in enumerate(lines, start=1):
            font = fonts[size]
            measured = draw.textbbox((0, 0), text, font=font)
            if measured[2] - measured[0] > x1 - x0 - 40:
                raise ValueError(f"Label does not fit its box: {text}")
            label(((x0 + x1) // 2, int(y0 + spacing * index)), text, size)

    def arrow(x: int, start: int, end: int) -> None:
        draw.line((x, start, x, end - 14), fill=border, width=4)
        draw.polygon(((x - 10, end - 16), (x + 10, end - 16), (x, end)), fill=border)

    def fork(start: int, end: int) -> None:
        middle = (start + end) // 2
        draw.line((900, start, 900, middle), fill=border, width=4)
        draw.line((470, middle, 1330, middle), fill=border, width=4)
        arrow(470, middle, end)
        arrow(1330, middle, end)

    def join(start: int, end: int) -> None:
        middle = (start + end) // 2
        draw.line((470, start, 470, middle, 1330, middle, 1330, start), fill=border, width=4)
        arrow(900, middle, end)

    box((80, 30, 1720, 120), [("v7模式A＋冻结v6模式B · 一台相机快换 · 统一坐标", 43)], "#edf2f7")
    fork(120, 170)
    box((80, 170, 860, 310), [("模式A：近距可见表面", 43), ("固定斜向相机 · 样件八工位分度", 39)], "#e9f2fb")
    box((940, 170, 1720, 310), [("模式B：远距去散射", 43), ("球顶朝外+Z，长焦与主动补光", 39)], "#eaf5ef")
    arrow(470, 310, 360)
    arrow(1330, 310, 360)
    box((80, 360, 860, 530), [("Scene A＋实测标定", 43), ("近场灯 · 材料 · RAW响应/噪声", 39), ("独立扫描GT与真实尺度锚", 39)], "#e9f2fb")
    box((940, 360, 1720, 530), [("Scene B＋独立恢复参考", 43), ("雾/水分别建模 · 源偏振 · 光程", 39), ("清晰目标与积累背散射", 39)], "#eaf5ef")
    join(530, 580)
    box((80, 580, 1720, 730), [("单帧线性DoFP观测＋采集/标定清单", 43), ("S0/S1/S2 · 带符号q/u · 协方差 · 已知/缺失标记", 39)], "#edf2f7")
    arrow(900, 730, 780)
    box((80, 780, 1720, 930), [("共享偏振编码器 E", 47), ("视觉/偏振双流 · 照明条件 · 物理残差门控 · 四尺度特征", 39)], "#edf2f7")
    fork(930, 980)
    box((80, 980, 860, 1150), [("几何头＋透视积分", 43), ("法向 · 真实锚深度 · 可见点云", 39), ("边界、可信度与失败区", 39)], "#e9f2fb")
    box((940, 980, 1720, 1150), [("去雾/水下任务头", 43), ("最终恢复质量＋任务物理约束", 39), ("几何源完整冻结与同容量新头", 39)], "#eaf5ef")
    join(1150, 1200)
    box((80, 1200, 1720, 1330), [("同协议质量＋物理证据＋参数/显存/分层延迟", 43), ("fit/development选择 · 独立test评价 · 失败与负迁移保留", 39)], "#edf2f7")
    label((900, 1375), "完整实机路线为拟研究方案；已完成的软件与机械证据见第四章", 36)
    image.save(output, dpi=(300, 300))
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
