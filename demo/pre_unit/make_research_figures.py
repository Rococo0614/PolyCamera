"""Illustrations for the literature review and the proposed single-frame experiments."""
from __future__ import annotations

import argparse
from math import atan2, cos, radians, sin
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent / 'images'
OUT = ROOT / 'opening_v3'
BLUE, GREEN, AMBER, INK = '#225782', '#00695f', '#994214', '#233951'
TINT = {BLUE: '#eaf3fc', GREEN: '#e3f5f1', AMBER: '#fff2e4', INK: '#eff2f6'}


class Figure:
    def __init__(self, height):
        self.image = Image.new('RGB', (2000, height), 'white')
        self.draw = ImageDraw.Draw(self.image)

    def label(self, x, y, text, size=42, color=INK, strong=False, width=1980):
        font = ImageFont.truetype(str(args.bold if strong else args.font), size)
        if self.draw.textlength(text, font=font) > width:
            raise ValueError(f'Label too wide: {text}')
        self.draw.text((x, y), text, font=font, fill=color, anchor='mm')

    def panel(self, x, y, w, h, title, note, color):
        self.draw.rounded_rectangle((x,y,x+w,y+h), 19, fill=TINT[color], outline=color, width=3)
        self.label(x+w/2, y+h*0.31, title, 46, color, True, w-22)
        self.label(x+w/2, y+h*0.7, note, 39, INK, False, w-22)

    def arrow(self, start, end, color=INK):
        x, y = end
        a = atan2(y-start[1], x-start[0])
        self.draw.line((start, end), fill=color, width=6)
        self.draw.polygon([end] + [(x-28*cos(a+t), y-28*sin(a+t)) for t in (-0.47,0.47)], fill=color)

    def save(self, name):
        self.image.save(OUT / (name+'.png'), dpi=(350,350))


def controls():
    f = Figure(660)
    for x, title, color in [(335,'强度：改变辐射功率',BLUE), (1000,'方向：移动光源',GREEN), (1665,'偏振轴：旋转偏振片',AMBER)]:
        f.label(x,60,title,46,color,True,625)
        f.draw.line((x-292,116,x+292,116),fill=color,width=5)
    for x, power in [(185,1),(480,3)]:
        f.draw.rounded_rectangle((x-83,176,x+83,236),12,fill=BLUE)
        for j in range(power):
            xx=x+(j-(power-1)/2)*63
            f.arrow((xx,265),(xx,460),BLUE)
        f.draw.line((x-106,475,x+106,475),fill=INK,width=8)
    f.label(335,579,'固定灯位与偏振轴',42)
    f.draw.line((760,475,1240,475),fill=INK,width=8)
    f.arrow((1000,465),(1000,175))
    f.label(1060,194,'法向',34)
    for xx, yy in [(775,285),(1150,212)]:
        f.draw.ellipse((xx-30,yy-30,xx+30,yy+30),fill=GREEN)
        f.arrow((xx,yy),(1000,465),GREEN)
    f.label(1000,579,'局部入射角随灯位变化',42)
    for x, angle in [(1515,45),(1815,135)]:
        f.draw.ellipse((x-113,180,x+113,406),outline=AMBER,width=5,fill=TINT[AMBER])
        for d in (-1,1):
            f.arrow((x,293),(x+d*92*cos(radians(angle)),293-d*92*sin(radians(angle))),AMBER)
        f.label(x,466,f'{angle}°',43,AMBER,True)
    f.label(1665,579,'同一灯位，匹配物面功率',42)
    f.save('illumination_controls')


def response():
    f = Figure(760)
    def xy(a, v): return (165+a*9.4,555-v*380)
    f.label(520,65,'灯态甲：偏振度 0.60，偏振角 20°',42,BLUE,True)
    f.label(1480,65,'灯态乙：偏振度 0.35，偏振角 80°',42,GREEN,True)
    for value in (0,0.25,0.5,0.75,1):
        y=xy(0,value)[1]
        f.draw.line((165,y,1857,y),fill='#cedae3',width=3)
        f.label(83,y,f'{value:g}',35)
    for a in range(0,181,45):
        f.label(xy(a,0)[0],604,f'{a}°',37)
    for rho, psi, color in [(0.6,20,BLUE),(0.35,80,GREEN)]:
        points=[xy(a,(1+rho*cos(2*radians(a-psi)))/2) for a in range(181)]
        f.draw.line(points,fill=color,width=7)
        for x,y in points[:180:45]:
            f.draw.ellipse((x-14,y-14,x+14,y+14),fill=color,outline='white',width=2)
    f.label(1000,698,'横轴：相机检偏角　　纵轴：光强 / S₀　　圆点：一次曝光的四个检偏方向',39)
    f.save('analyzer_response')


def diagrams():
    f=Figure(705)
    for i,(title, a, b, c, color) in enumerate([
        ('照明与装置','功率、灯位与偏振轴','同视角切换灯态','比较误差与可用范围',BLUE),
        ('轻量偏振融合','同一帧分成两路','RGB主干与偏振分支','比较表示、尺度与时延',GREEN),
        ('物理引导重建','逐帧重算检偏强度','跨灯态约束法向','恢复有尺度的可见表面',AMBER)]):
        x=20+i*700
        f.panel(x,34,560,196,title,a,color)
        f.arrow((x+280,238),(x+280,307),color)
        f.panel(x,316,560,190,b,c,color)
        if i<2:f.arrow((x+578,127),(x+682,127))
    f.panel(20,545,1960,145,'统一评价：在新物体上固定照明与模型','独立扫描参考　｜　法向与深度误差　｜　有效覆盖率　｜　完整系统成本',INK)
    f.save('research_route')

    f=Figure(635)
    f.panel(15,192,380,190,'单帧 DoFP','校准、空间对齐',INK)
    for y,title,note,color in [(35,'外观分支','三通道彩色强度 → 预训练主干',BLUE), (347,'偏振分支','方向强度或归一化分量 → 轻量编码',GREEN)]:
        f.arrow((400,286),(509,y+99),color)
        f.panel(520,y,710,198,title,note,color)
        f.arrow((1238,y+99),(1344,286),color)
    f.panel(1355,192,625,190,'分层融合与法向预测','测量不可靠时回退至外观特征',AMBER)
    f.label(1000,593,'共享采集条件：灯位、功率、源偏振轴与标定版本',41)
    f.save('single_frame_fusion')

    f=Figure(725)
    f.label(1000,55,'训练：固定视角，分别重算各自的检偏强度',48,INK,True)
    for y,state,color in [(125,'甲',BLUE),(340,'乙',GREEN)]:
        f.panel(20,y,400,165,'灯态'+state,'单帧观测'+state,color)
        f.arrow((428,y+80),(522,y+80),color)
        f.panel(530,y,605,165,'同一网络，独立前向','预测偏振状态'+state+'与法向'+state,color)
        f.arrow((1144,y+80),(1285,318),color)
    f.panel(1295,212,685,214,'仅约束对应点的法向','两帧的偏振响应可以不同',AMBER)
    f.panel(20,550,1960,154,'推理：一帧、一次前向','当前灯态与DoFP观测 → 法向与可信度 → 透视积分与尺度约束 → 可见表面',GREEN)
    f.save('paired_normal_training')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--font',type=Path,default=Path('C:/Windows/Fonts/msyh.ttc'))
    parser.add_argument('--bold',type=Path,default=Path('C:/Windows/Fonts/msyhbd.ttc'))
    args=parser.parse_args()
    controls()
    response()
    diagrams()
    with Image.open(ROOT / '03-dino-sfp-architecture.webp') as image:
        image.save(OUT / 'dino_polar_review.png')
