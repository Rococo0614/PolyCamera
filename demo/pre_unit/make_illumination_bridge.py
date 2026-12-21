"""Link the single-panel DoFP preview to the proposed RGB/P model in chapter 3."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPORT = Path(__file__).resolve().parent
REPO = REPORT.parents[1]
PREVIEW = REPORT / 'dofp_topview'
OUT = REPORT / 'images/opening_v3'
INK, BLUE, GREEN, PLUM = '#192f45', '#225c94', '#007060', '#651c79'
OBJECTS = {'step': '低反射台阶', 'sphere': '亚克力球', 'cup': '空玻璃杯'}


def measurements():
    base = json.loads((PREVIEW / 'preview.json').read_text(encoding='utf-8'))
    repeat = json.loads((PREVIEW / 'repeat.json').read_text(encoding='utf-8'))
    if base['angle_order'] != [0, 45, 90, 135] or base['size'] != [612, 512]:
        raise ValueError('Unexpected DoFP channel layout')
    for obj in OBJECTS:
        for angle, sign in ((45, 1), (135, -1)):
            current = base['diagnostics'][obj][f'pol{angle}']['patch_mean_and_analyzer_dn']
            check = repeat['patch_mean_and_analyzer_dn'][obj][str(angle)]
            for values in (current, check):
                if abs(sum(values[1:])/4 - values[0]) > 1e-6 or sign*(values[2]-values[4]) <= 0:
                    raise ValueError(f'Unexpected channel response for {obj} at {angle}°')
    return base


def label(image, x, y, line, size=42, color=INK, max_width=2100):
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc', size)
    if draw.textlength(line, font=font) > max_width:
        raise ValueError(f'Label too wide: {line}')
    draw.text((x, y), line, font=font, fill=color, anchor='mm')


def render_grid(raw, info, pairs, headings, name, *, crop=False):
    image = Image.new('RGB', (2200, 1020), 'white')
    draw = ImageDraw.Draw(image)
    for i, heading in enumerate(headings):
        count = len(pairs)//len(headings)
        left = 255 + i*count*321
        right = left + count*321 - 18
        color = [BLUE, GREEN, PLUM][i]
        label(image, (left+right)/2, 47, heading, 50, color, right-left)
        draw.line((left, 97, right, 97), fill=color, width=6)
    for col, (key, idx, title) in enumerate(pairs):
        x = 255 + col*321
        label(image, x+151, 150, title, 43, INK, 305)
        for row, (obj, obj_name) in enumerate(OBJECTS.items()):
            y = 201 + 273*row
            if col == 0:
                label(image, 122, y+95, obj_name, 41, INK, 244)
                detail = info['patch_xy_halfwidth_name'][obj][3] if crop else ('四级踏面', '直径 80 mm', '杯口朝上')[row]
                label(image, 122, y+157, detail, 33, BLUE, 244)
            values = raw[obj, key]
            pixels = values.mean(axis=2) if idx is None else values[:, :, idx]
            if crop:
                cx, cy, _, _ = info['patch_xy_halfwidth_name'][obj]
                dx, dy = [(96,80), (58,48), (49,41)][row]
                pixels = pixels[cy-dy:cy+dy, cx-dx:cx+dx]
            mapped = 255*np.arcsinh(pixels/4)/np.arcsinh(4095/4)
            cell = Image.fromarray(np.clip(mapped, 0, 255).astype('uint8'))
            image.paste(cell.resize((303, 253), Image.Resampling.LANCZOS), (x, y))
    image.save(OUT / name, dpi=(380, 380))


def network():
    image = Image.new('RGB', (2200, 862), 'white')
    draw = ImageDraw.Draw(image)

    def box(x, y, w, h, title, notes, color, tint):
        draw.rounded_rectangle((x, y, x+w, y+h), radius=20, fill=tint, outline=color, width=4)
        label(image, x+w/2, y+62, title, 47, color, w-20)
        for i, note in enumerate(notes):
            label(image, x+w/2, y+148+i*65, note, 38, INK, w-18)

    def link(start, end):
        x,y = end
        draw.line([start,(x,y)], fill=INK, width=6)
        draw.polygon([(x,y),(x-25,y-14),(x-25,y+14)], fill=INK)

    box(10, 206, 383, 256, '一帧彩色 DoFP', ['线性化与方向对齐', '每个色带四路观测'], INK, '#f1f5fa')
    box(509, 14, 930, 266, '外观分支｜保留三通道接口', ['逐色带取半总强度，组成 RGB', '按预训练要求归一化 → 视觉主干'], BLUE, '#eaf3fc')
    box(509, 383, 930, 266, '偏振分支｜保留方向差异', ['有符号 q、u 与可靠性标记', '轻量编码 → 对齐主干的空间尺度'], GREEN, '#e3f5f1')
    box(1553, 203, 632, 262, '按可靠度融合', ['外观特征 + 偏振修正', '法向 → 带尺度的可见表面'], PLUM, '#f5eefa')
    for x1,x2 in ((393,509),(1439,1553)):
        mid = (x1+x2)//2
        draw.line((mid,147,mid,516), fill=INK, width=6)
        if x1==393:
            draw.line((x1,334,mid,334),fill=INK,width=6)
            for y in (147,516):
                link((mid,y),(x2,y))
        else:
            for y in (147,516):
                draw.line((x1,y,mid,y),fill=INK,width=6)
            link((mid,334),(x2,334))
    draw.rounded_rectangle((10,700,2185,849),radius=19,fill='#f1f5fa')
    label(image,1098,745,'灯态单独编码：功率、照射方向、源偏振轴的双角表示',43,INK)
    label(image,1098,807,'两种灯态分别前向，仅训练时比较对应法向；推理只需当前帧与已知灯态。',38,BLUE)
    image.save(OUT/'dofp_rgb_bridge.png',dpi=(380,380))


def main():
    sys.path.insert(0, str(REPO/'polar_representation/src'))
    from polrep.color_dofp import reconstruct_angle_rgb_tent
    info = measurements()
    power = [('half',None,'0.5 倍'), ('double',None,'2 倍'), ('base',None,'右侧 0°'),
             ('az90',None,'上侧 90°'), ('tilt30',None,'30°'), ('tilt60',None,'60°')]
    polar = [(key,idx,title) for key in ('pol45','pol135') for idx,title in
             ((None,'平均强度'),(1,'检偏 45°'),(3,'检偏 135°'))]
    raw = {}
    for obj in OBJECTS:
        with np.load(REPO/'cache/dofp_topview'/f'{obj}_raw12.npz',allow_pickle=False) as frames:
            for key in sorted({k for k,_,_ in power+polar}):
                data = reconstruct_angle_rgb_tent(frames[key]).mean(axis=-1)
                if key.startswith('pol'):
                    x,y,r,_ = info['patch_xy_halfwidth_name'][obj]
                    patch = data[y-r:y+r, x-r:x+r].mean(axis=(0,1))
                    expected = info['diagnostics'][obj][key]['patch_mean_and_analyzer_dn']
                    np.testing.assert_allclose(np.r_[patch.mean(),patch], expected, atol=1e-5)
                raw[obj,key] = data.astype('f')
    render_grid(raw, info, power, ['相对光功率','灯位方位角','灯位倾角（相对竖直）'],'dofp_power_direction.png')
    render_grid(raw, info, polar, ['光源偏振轴 45°','光源偏振轴 135°'],'dofp_axis_swap.png',crop=True)
    network()


if __name__ == '__main__':
    main()
