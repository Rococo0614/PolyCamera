"""Draw Fig. 1-1 from Calli et al. (Table II) and Sajjan et al. (robot trials)."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


OUTPUT = Path(__file__).resolve().parent / 'images/opening_v3/background_scale_grasp.png'
INK, MUTED, BLUE, TEAL = '#172d41', '#43576a', '#255889', '#00746c'


def draw_figure(font: Path, bold: Path, *, painter=None):
    canvas = Image.new('RGB', (2020, 690), 'white')
    draw = ImageDraw.Draw(canvas)

    def label(x, y, text, size=43, color=INK, anchor='lm', strong=False):
        if painter is not None:
            painter(canvas, x, y, text, color, anchor)
            return
        face = ImageFont.truetype(str(bold if strong else font), size)
        draw.text((x, y), text, font=face, anchor=anchor, fill=color)

    label(15, 46, '（a）典型抓取对象的外形尺寸', 51, BLUE, strong=True)
    label(1015, 46, '（b）透明物体抓取成功率', 51, BLUE, strong=True)
    draw.line((977, 15, 977, 670), fill='#cdd8e2', width=3)
    for x in (15, 1015):
        draw.line((x, 102, x + 920, 102), fill=BLUE, width=4)

    # Side views share a horizontal millimetre scale. Handles are illustrative.
    for i, (name, width, height) in enumerate([('杯', 80, 82), ('碗', 159, 53), ('盘', 258, 24)]):
        cy = 225 + i * 172
        label(40, cy, name, 47, strong=True)
        label(132, cy, f'{width} × {height}', 43, MUTED)
        x0, x1 = 645 - width, 645 + width
        y0, y1 = cy - height, cy + height
        if i == 0:
            draw.ellipse((x1 - 50, y0 + 19, x1 + 62, y1 - 25), outline=BLUE, width=12)
            draw.rounded_rectangle((x0, y0, x1, y1), radius=14, fill='#dceaf6', outline=BLUE, width=5)
        else:
            base = int(width * (0.36 if i == 1 else 0.64))
            edge = [(x0, y0), (x1, y0), (x1 - 22, cy + 3), (645 + base, y1),
                    (645 - base, y1), (x0 + 22, cy + 3), (x0, y0)]
            draw.polygon(edge, fill='#dceaf6')
            draw.line(edge, fill=BLUE, width=5, joint='curve')
        draw.ellipse((x0, y0 - 8, x1, y0 + 8), fill='white', outline=BLUE, width=4)
    label(40, 653, '单位：mm，按 YCB 所列尺寸示意', 38, MUTED)

    for x, title, color in [(1050, '原始深度', '#74889d'), (1480, '深度修正后', TEAL)]:
        draw.rectangle((x, 157, x + 53, 191), fill=color)
        label(x + 75, 174, title, 42, MUTED)
    for y, name, before, after in [(303, '平行夹爪', 12, 72), (481, '吸盘', 64, 86)]:
        label(1040, y + 11, name, 42, strong=True)
        for offset, value, color in ((-30, before, '#74889d'), (45, after, TEAL)):
            end = 1250 + 6 * value
            draw.rectangle((1250, y + offset - 23, end, y + offset + 23), fill=color)
            label(end + 18, y + offset, f'{value}%', 44, color, strong=True)
    for value in (0, 50, 100):
        x = 1250 + 6 * value
        draw.line((x, 599, x, 612), fill=MUTED, width=3)
        label(x, 651, f'{value}%', 36, MUTED, anchor='mm')
    draw.line((1250, 599, 1850, 599), fill=MUTED, width=3)
    if painter is not None:
        return canvas
    canvas.save(OUTPUT, dpi=(350, 350))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--font', type=Path, default=Path('C:/Windows/Fonts/msyh.ttc'))
    parser.add_argument('--bold', type=Path, default=Path('C:/Windows/Fonts/msyhbd.ttc'))
    args = parser.parse_args()
    draw_figure(args.font, args.bold)
