"""Draw the proposed geometry research timeline shared by the report and presentation."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


OUTPUT = Path(__file__).resolve().parent / 'images/opening_v3/geometry_schedule.png'
STAGES = (
    (0, 4, '装置标定与试采', '#255889'),
    (4, 9, '照明与轻量融合', '#00746c'),
    (9, 14, '物理引导与独立评价', '#693b82'),
    (14, 18, '系统复核与学位论文', '#984318'),
)


def render(font_path, *, painter=None):
    image = Image.new('RGB', (2000, 810), 'white')
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype(str(font_path), 51)
    note = ImageFont.truetype(str(font_path), 45)
    ink = '#233951'
    def paint(xy, text, font=note, fill=ink, anchor='mm'):
        if painter is not None:
            painter(image, *xy, text, fill, anchor)
        else:
            draw.text(xy, text, font=font, fill=fill, anchor=anchor)
    x = lambda m: 570 + 74 * m
    for month in (0, 4, 9, 14, 18):
        draw.line((x(month), 112, x(month), 668), fill='#bccbd8', width=3)
        paint((x(month), 58), f'M{month}')
    for row, (start, end, label, color) in enumerate(STAGES):
        y = 182 + 138 * row
        paint((24, y), label, font=title, anchor='lm')
        draw.rounded_rectangle((x(start), y - 44, x(end), y + 44), radius=12, fill=color)
        paint(((x(start) + x(end)) // 2, y), f'{end-start}个月', fill='white')
    paint((1000, 747), '2026年12月起　｜　M9前固定主实验方案　｜　2028年6月完成答辩准备')
    if painter is not None:
        return image
    image.save(OUTPUT, dpi=(350, 350))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--font', type=Path, default=Path('C:/Windows/Fonts/msyh.ttc'))
    render(parser.parse_args().font)
