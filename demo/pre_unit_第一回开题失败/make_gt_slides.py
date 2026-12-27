"""Build the illustrated THU presentation from the GT comparison report.

    python -B -X utf8 demo/pre_unit/make_gt_slides.py --template <v3顶边白底16-9.pptx>

The template revision, credits and WPS exporter are shared with make_thu_deck.
Use --check for a read-only comparison of the released deck and source report.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import posixpath
import re
import tempfile
from zipfile import ZipFile

from lxml import etree as ET
from PIL import Image
from pptx import Presentation
from pptx.util import Pt

import make_thu_deck as thu
from make_thu_deck import (BASE, GT, MOVIE, DARK, GRAY, LINE, MID, PURPLE, RIGHT,
                           TEAL, WHITE, block, label, notes, table)

OUT = BASE / '开题汇报_15页_清华版_GT图表版.pptx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def text(el):
    return ''.join(t.text or '' for t in el.iter(W+'t')).strip()


class Report:
    """Resolve visible captions to parts. Word can reassign all image numbers on save."""
    def __init__(self, source):
        self.images, self.tables, self.captions = {}, {}, {}
        with ZipFile(source) as z:
            body = ET.fromstring(z.read('word/document.xml')).find(W+'body')
            rels = {r.get('Id'):r.get('Target') for r in ET.fromstring(z.read('word/_rels/document.xml.rels'))}
            blocks = [p for p in body if text(p) or p.find('.//'+A+'blip') is not None]
            self.meanings = []
            for i,p in enumerate(blocks):
                s = text(p)
                if re.match('^（[一二三]）',s):
                    self.meanings.append(s[3:].split('。')[0]+'。')
                cap = re.match(r'^([图表]\d+-\d+)\s+(.+)$',s)
                if cap is None:
                    continue
                key = cap[1]
                assert key not in self.captions, key
                self.captions[key] = cap[2]
                if key.startswith('图'):
                    blip, = blocks[i-1].iter(A+'blip')
                    target = rels[blip.get(R+'embed')]
                    name = posixpath.normpath(posixpath.join('word',target)).lstrip('/')
                    assert name.startswith('word/media/')
                    self.images[key] = z.read(name)
                else:
                    assert blocks[i+1].tag == W+'tbl',key
                    self.tables[key] = [[text(c) for c in row.findall(W+'tc')] for row in blocks[i+1].findall(W+'tr')]
        assert len(self.meanings)==3 and len(self.images)==24 and len(self.tables)==28

    def show(self, slide, key, x, y, w, h, *, video=False):
        """Embed whole original image bytes, with proportional scaling and no clipping."""
        data = self.images[key]
        with Image.open(BytesIO(data)) as image:
            scale = min(w/image.width,h/image.height)
            width,height = image.width*scale,image.height*scale
        pos = tuple(map(Pt,(x+(w-width)/2,y+(h-height)/2,width,height)))
        ob = slide.shapes.add_picture(BytesIO(data),*pos)
        ob.name = key
        ob._element.nvPicPr.cNvPr.set('descr', key+'  '+self.captions[key])
        if video:
            # Letterbox the unchanged illustration to match the 16:9 movie.
            with Image.open(BytesIO(data)) as src:
                poster=Image.new('RGB',(round(16*src.height/9),src.height),'white')
                poster.paste(src,((poster.width-src.width)//2,0))
            stream=BytesIO(); poster.save(stream,'PNG'); stream.seek(0)
            mw=height*16/9
            rect=tuple(map(Pt,(x+(w-mw)/2,y+(h-height)/2,mw,height)))
            movie = slide.shapes.add_movie(str(MOVIE),*rect,poster_frame_image=stream,mime_type='video/mp4')
            movie.name = '装置演示（24 秒）'

    def delta(self,key,first,second,col):
        rows=self.tables[key]
        return abs(Decimal(rows[first][col])-Decimal(rows[second][col]))


def start(prs, title, section):
    slide=prs.slides.add_slide(prs.slide_layouts[6])
    label(slide,33,8,710,76,title,30,WHITE,True,shape=slide.shapes.title)
    block(slide,748,27,1,39,'B088BB')
    label(slide,755,20,112,52,section,18,WHITE,False,MID)
    label(slide,832,472,94,40,f'{len(prs.slides):02d} / 15',18,GRAY,False,RIGHT)
    return slide


def sub(slide,x,y,w,value):
    label(slide,x,y,w,34,value,20,PURPLE,True)


def bullet(slide,x,y,w,value,*,size=19,accent=TEAL):
    block(slide,x,y+14,8,8,accent)
    label(slide,x+18,y,w-18,36,value,size,DARK,True)


def finding(slide,value):
    block(slide,34,462,892,1,LINE)
    bullet(slide,35,473,793,value,size=20,accent=PURPLE)


def opening(prs,doc):
    thu.bookend(prs)
    prs.slides[0].shapes.title.text_frame.paragraphs[0].space_after=Pt(10)
    s=start(prs,'三维重建确定接触位置，表面法向指导抓取姿态','选题与意义')
    sub(s,34,106,472,'物体尺度与透明件抓取成功率[4–5]')
    doc.show(s,'图1-1',32,143,466,163)
    sub(s,526,106,407,'反射模型可解释单曝光偏振的方向线索')
    table(s,526,146,[134,266],[['测量方式','主要限制或观测优势'],
        ['普通 RGB','高光和透射干扰深度估计'],
        ['线激光','逐线扫查需要运动行程'],
        ['单曝光偏振','四向强度可约束法向方位']],
        [36,39,39,39],size=18,highlight=(3,),left=(0,1))
    block(s,34,319,892,1,LINE)
    sub(s,34,326,900,'选题意义')
    for i,sentence in enumerate(doc.meanings):
        label(s,32,366+i*45,66,38,('（一）','（二）','（三）')[i],20,PURPLE,True)
        label(s,103,366+i*45,718,38,sentence,21,DARK,True)
    notes(s,'吸盘抓杯子，既要知道接触点的位置，也要知道杯壁朝向。装配时两个台阶能有相同法向，却有不同高度。图中的 ClearGrasp 实验说明修复几何信息能提高抓取成功率，特别是平行夹爪从 12% 提高到 72%。这是几何修正的证据。透明件会透出背景，抛光表面会反射光源；逐线扫描还要给运动留出空间。分焦平面偏振相机在同一时刻记录四个检偏方向，反射模型把强度差与表面朝向联系起来。因此我会先把光源和接收端分开检验，再研究轻量融合和物理约束，最后验证特征能否复用。',
          'GT 对照版第一章，图1-1、表1-1，1.2 节三项选题意义首句。YCB [4]；ClearGrasp [5]。')

    s=start(prs,'偏振表面法向恢复与三维重建','国内外现状')
    sub(s,34,111,422,'偏振法向：从解析求解到学习消歧')
    doc.show(s,'图2-1',32,151,427,288)
    sub(s,494,111,433,'三维重建：补充观测与尺度约束')
    t=doc.tables['表2-2']
    table(s,488,158,[173,118,147],[['研究路线','补充信息','几何输出'],
        [t[1][0],'深度观测','有尺度的表面'],[t[2][0],'标定基线','视差与法向'],
        [t[3][0],'光源方向','深度与法向'],[t[4][0],'跨视角观测','表面与材料']],
        [40,46,46,46,46],size=18)
    label(s,494,392,432,55,'单视点法向积分仍需尺度与断层约束[41–44]。',18,TEAL,True)
    r=doc.tables['表2-1'][1]
    finding(s,f'TransSfP 透明件实验[17]：用偏振替换强度输入，法向误差从 {r[2]} 降至 {r[3]}。')
    notes(s,'左上是 Atkinson 与 Hancock 从偏振反射模型恢复形状的工作，左下是 DeepSfP 选择物理候选法向的网络。国内方面，清华深圳国际研究生院的 TransSfP 在同一单分支架构下比较了强度和偏振；于智超等也研究了基于稀疏自注意力的偏振法向估计。右边是三维重建所用的其他信息。例如香港中文大学等单位的 Huang 等引入双目基线，而 BiNI 关注法向积分时怎样保留断层。单目斜视条件下还需要独立的尺度参考，不能把法向角误差直接转换成毫米误差。',
          '报告第 2.1、2.2 节，图2-1、表2-1、表2-2。Atkinson 和 Hancock [13]，TransSfP [17]，DeepSfP [18]，于智超等 [25]，Huang 等 [38]，BiNI [42]。')

    s=start(prs,'物理引导训练与偏振信息共享','国内外现状')
    sub(s,34,109,424,'物理引导：从特征输入到测试修正')
    table(s,34,158,[145,124,142],[['代表工作','作用环节','物理信息'],
        ['DeepSfP[18]','网络输入','候选法向'],['TransSfP[17]','训练损失','偏振方位'],
        ['NeISF[39]','逆渲染','偏振反射'],['Poppy[45]','测试修正','观测一致性']],
        [40,45,45,45,45],size=18)
    r=doc.tables['表2-1'][2]
    label(s,34,389,428,55,f'偏振角监督使法向误差从 {r[2]} 降至 {r[3]}[17]。',18,TEAL,True)
    sub(s,476,109,450,'偏振共享：提示融合与共享编码[54–55]')
    doc.show(s,'图2-3',474,150,453,300)
    finding(s,'光学一致性需要几何精度验证，跨任务共享需要冻结特征对照。')
    notes(s,'物理知识可以进入输入、损失函数或推理阶段。以 TransSfP 的多分支消融为例，加入偏振角损失后，平均角误差降低了 0.88 度。NeISF 从逆渲染角度建模；Poppy 则在测试时根据偏振观测修正预测。右图展示 PPFT 如何将方向特征作为深度补全的提示，ShareCMP 如何在 RGB 和偏振分支间共享参数。这两项工作说明共享有可行的接口。我们要进一步确认的是，几何任务已经学到的特征冻结后，还能否给去散射任务提供净收益。',
          '报告第 2.3、2.4 节，图2-3，表2-1、表2-3、表2-4；[17–18,39,45,54–55]。')


def methods(prs,doc):
    s=start(prs,'装置结构：单相机、双工位与可控照明','研究方案')
    sub(s,34,110,489,'近距工位总装与转台演示（24 秒）')
    sub(s,565,110,360,'工位切换与器件选型')
    doc.show(s,'图4-2',23,149,513,301,video=True)
    doc.show(s,'图3-1',565,145,366,177)
    doc.show(s,'图4-1',565,326,366,130)
    finding(s,'单相机分时换装，灯位、偏振轴与工件姿态可独立调节。')
    notes(s,'左侧为近距工位，点击总装图播放演示。底架是 680 毫米见方，转台载物板直径 160 毫米。LUCID 彩色偏振相机以 45 度极角观察工件。实验时可以单独改变光源位置、功率、入射偏振轴或者工件姿态。视频展示转台和偏振轴的调节，两段动作对应不同的实验。右上图是同一台相机的两个安装位置，顶部位置朝外用于介质成像，换装后分别标定。',
          '报告图3-1、图4-1、图4-2、表4-1。演示视频 v7_upright.mp4 为早期装置演示，后续定量结果使用新斜视仿真。')

    s=start(prs,'前置实验：分开检验照明与接收方式','研究方案')
    doc.show(s,'图3-2',79,103,802,257)
    t=doc.tables['表3-2']
    table(s,34,368,[104,258,251,279],t,[33,35,35],size=18,left=(0,1,2,3))
    bullet(s,35,477,798,'同一工件、同一视角、相同辐射预算，分别比较 A 与 C、C 与 D。')
    notes(s,'沿上方流程，一帧原生 RAW 经标定、解码，生成总强度和归一化方向分量，再估计表面法向，用标定射线恢复可见三维表面。下排对应每个环节的对照。A 和 C 使用普通光，改变的是接收端；C 和 D 保持偏振相机不变，只改变入射状态。偏振片造成的理想透光损失需补偿。同一工件的全部灯态放在同一数据划分中。另设清除线偏振、方向错位和相同训练预算等对照。',
          '报告图3-2、表3-2，式 (3-1) 至 (3-3)。A、B、C、D 对应第 8 页的四组联合训练结果。')

    s=start(prs,'模型训练：双分支门控融合与物理约束','研究方案')
    sub(s,34,111,469,'单帧前向：外观与偏振融合')
    sub(s,501,111,424,'物理监督：观测与几何约束')
    doc.show(s,'图3-3',24,161,462,219)
    doc.show(s,'图3-4',498,161,444,219)
    bullet(s,34,398,445,'冻结视觉主干，训练偏振分支和任务头。',size=18)
    bullet(s,501,398,422,'逐项检验重投影、方位与切向约束。',size=18)
    finding(s,'偏振信息的三种用法：仅参与前向融合、仅引导训练、两者并用。')
    notes(s,'左图是整个网络。外观分支由冻结的 MiT 和浅层卷积构成；偏振分支读取逐色 q、u、线偏振度和有效位。两路投影到四十个通道，用逐点卷积和 sigmoid 产生逐位置、逐通道门控，残差相加后分别解码法向、高度和前景。右图是训练路径。三个损失分别检查观测能否重现、法向方位是否符合偏振以及法向是否与局部切向垂直。在配对灯态组另加同点法向一致性，推理始终用一帧。最后冻结几何表征，单独验证换头效果。',
          '报告图3-3、图3-4，式 (3-4) 至 (3-7)、表3-3 和表3-4。法向、计算代价、物理消融、积分与共享分别对应第 9—13 页。')


def results(prs,doc):
    # 8 — group identifiers match the four conditions on slide 6.
    s=start(prs,'照明与接收方式的交叉实验','实验结果')
    sub(s,34,111,486,'图4-5   斜视仿真：同工件、同视角')
    doc.show(s,'图4-5',27,157,472,275)
    sub(s,523,111,406,'表4-7   联合训练：12 件留出工件')
    t=doc.tables['表4-7']
    table(s,523,157,[53,138,102,111],[[r[0],r[1],r[2],r[3]] for r in t],
          [40,44,44,44,44],highlight=(3,),size=18,left=(1,))
    label(s,523,387,410,58,'4 个灯位     3 档功率     每步 16 帧',19,GRAY,True,MID)
    finding(s,f'普通光下换用 DoFP，法向误差降低 {doc.delta("表4-7",1,3,2)}°；偏振照明未带来额外改善。')
    notes(s,'对应第六页的四个条件。左图前三列展示普通光的功率和灯位变化，后两列是不同入射偏振轴下的方向差。57 件模拟工件按对象划分，36 件训练、6 件开发、12 件留出、3 件展示。A 与 C 相比，法向改善 0.264 度，高度仅改善 0.008 毫米，区间跨零。C 换成 D 后，法向和高度误差分别增加 0.083 度和 0.056 毫米。在固定光路和线性传输下，两种等强正交入射的平均响应等同普通光；切换灯位仍可能提供不同的阴影线索。',
          '报告图4-5，表4-7 的组别、入射与接收、法向和高度列。照明机制见图4-6、表4-9。')

    # 9 — keep all five columns, all nine single-object numbers and the source legend.
    s=start(prs,'SfPUEL 公开开发集的单帧法向恢复','实验结果')
    sub(s,34,104,550,'图4-9   鞋、茶壶与海星（种子 601）')
    doc.show(s,'图4-9',22,141,559,314)
    sub(s,603,104,324,'表4-12   三种子均值')
    t=doc.tables['表4-12']
    table(s,603,149,[185,138],[['输入或主干','整体 MAE']]+[[r[0],r[1]+'°'] for r in t[1:]],
          [35,38,38,38,38,38,38],highlight=(5,6),size=18)
    label(s,595,416,340,34,'2,007 幅图像   ·   368 个来源组',18,GRAY,False,MID)
    finding(s,f'B0 加入偏振后，法向误差降低 {doc.delta("表4-12",2,5,1)}°，368 个来源组中有 347 组改善。')
    notes(s,'左边是报告中鞋、茶壶和海星的完整结果。从左到右依次为同帧强度、参考法向、强度对照、偏振 B0 与偏振 B2。图片下方的误差来自种子 601。例如海星的强度对照为 30.19 度，B0 为 19.25 度，B2 为 16.24 度。右表按三个种子、全部开发来源组统计，所以不能和左边单件数字混用。偏振门控相对直接相加只改善约 0.15 度，主要收益来自偏振观测及表示。B0、B2 在同一台 RTX 5080 上的前向时延为 5.977 和 9.586 毫秒。',
          'GT 对照版 PDF 第 31 页，图4-9 原图、表4-12 整体列；SfPUEL [26]。样例属于开发集。')

    s=start(prs,'斜视工件的法向精度与推理速度','实验结果')
    sub(s,34,109,446,'图4-10   参考法向、预测与角误差')
    doc.show(s,'图4-10',24,147,474,300)
    sub(s,512,109,410,'表4-10   固定普通光下的法向 MAE（°）')
    t=doc.tables['表4-10']
    rows=[['工件','RGB','同帧强度','完整偏振']]+[[t[0][j],t[1][j],t[3][j],t[5][j]] for j in range(1,5)]
    table(s,512,151,[106,92,106,110],rows,[33,32,32,32,32],size=18,highlight=(4,))
    doc.show(s,'图4-11',512,323,414,128)
    finding(s,'法向改善主要来自台阶；斜视仿真中 B0 前向时延为 4.738 ms。')
    notes(s,'这一页回到斜视工位，固定普通光，只训练法向，和第八页的联合监督不同。三类物体各四件。完整偏振相对同帧强度平均改善 0.821 度，按对象分层配对的区间为 0.417 度到 1.508 度。相对 RGB，台阶改善最明显，球面略差，杯子接近。右下为两种主干在斜视输入上的比较，B0 参数量 3.526 百万，B2 为 24.409 百万。时延是单帧网络前向；相机读出、传输与积分还要另计。',
          '报告图4-10、图4-11、表4-10 所选输入行转置；表4-13。左图标注为种子 601 样例，表中为三种子平均。')

    s=start(prs,'物理约束消融：残差与几何误差','实验结果')
    sub(s,34,105,900,'图4-8   各约束的物理残差与相对门控基线的误差变化')
    doc.show(s,'图4-8',68,141,824,314)
    finding(s,'三项约束都降低了自身残差，但法向与高度误差没有同步下降。')
    notes(s,'对应第七页的三条物理训练路径。固定输入、网络和训练预算，分别只加重投影、方位或切向损失。每一列上半部分是对应残差，下半部分是相对同一门控基线的误差变化。切向残差从 0.502 降至 0.403，高度改善 0.017 毫米，法向却多了 0.266 度。检偏重投影还引入了辅助预测头，其残差降低也不能独立证明三维精度提高。三项全开时法向为 11.675 度，高度为 2.947 毫米。',
          '报告图4-8 原图、表4-11。负值表示误差降低，正值表示误差增加。')

    s=start(prs,'斜视三维重建：点云、剖面与高度误差','实验结果')
    sub(s,34,108,452,'图4-12   单曝光可见表面')
    doc.show(s,'图4-12',20,146,460,310)
    sub(s,505,108,422,'图4-13   第 256 行高度剖面')
    doc.show(s,'图4-13',501,146,427,151)
    sub(s,505,301,422,'表4-15   高度 MAE（mm）')
    t=doc.tables['表4-15']
    table(s,505,338,[187,117,117],[['处理方式','整体','边缘']]+[
        [key,r[1],r[2]] for key,r in zip(['直接回归','同网络法向积分','独立法向网络积分'],t[1:],strict=True)],
        [29,29,29,29],size=18,highlight=(2,))
    finding(s,'同网络法向积分将高度误差从 2.908 降至 2.780 mm，台阶棱边和杯沿仍有缺口。')
    notes(s,'左图由上至下是台阶、亚克力球和玻璃杯，四列使用相同观察方向。按斜视相机外参将预测深度转换到台面高度。右上取相同图像行比较，台阶的级差被平滑，杯沿仍有缺口。右下是另一项积分试验：用预测深度提供尺度约束，利用连续区域内的法向修正相邻像素深度差。12 件留出工件的高度误差从 2.908 降到 2.780 毫米；另加一次独立法向推理可以达到 2.735 毫米。没有使用测试真值配准或补点。',
          '报告图4-12、图4-13、表4-15 的整体和边缘列，式 (3-8) 至 (3-10)。')

    s=start(prs,'偏振信息共享：合成去雾与水下增强','实验结果')
    sub(s,34,112,409,'图4-15   冻结几何特征后的换头结果')
    doc.show(s,'图4-15',30,146,404,307)
    sub(s,456,112,471,'表4-17   图像恢复质量（按场景平均）')
    t=doc.tables['表4-17']
    headers=['输入或特征','去雾\nPSNR','去雾\nSSIM','水下\nPSNR','水下\nSSIM']
    table(s,456,164,[157,80,76,80,77],[headers]+t[1:],[59,45,45,45,45],highlight=(2,),size=18)
    label(s,453,409,477,38,'PSNR 单位：dB    ·    水下数据：UMPD[73–74]',18,GRAY,False,MID)
    finding(s,'更换任务头可以恢复图像；水下场景中，屏蔽偏振后的得分更高。')
    notes(s,'对应第四页的信息共享问题。冻结几何编码器和解码特征，保留相同的强度跳连，两项任务分别训练新的恢复头。图的第一行为仿真雾，另两行为公开水下样例。右表对比保留、屏蔽偏振和几何适配层未经训练时的效果。水下验证按四个场景统计，屏蔽偏振后的 PSNR 和 SSIM 反而更高。因此这组结果支持接口可替换，尚不足以说明冻结的偏振特征有稳定的跨任务净收益。',
          '报告图4-15、表4-17 全部数据；UMPD V1 [73–74]，赵宇博、占杰、于涛，Science Data Bank，CC BY 4.0，https://doi.org/10.57760/sciencedb.019z3 。水下图旋转 180° 展示。')


def closing(prs,doc):
    s=start(prs,'实物对照与研究进度安排','研究计划')
    sub(s,34,110,442,'图4-14   HyperScan Max 实物参考')
    doc.show(s,'图4-14',28,163,428,241)
    sub(s,481,110,448,'图5-1   2026 年 12 月至 2028 年 6 月')
    doc.show(s,'图5-1',478,167,452,211)
    bullet(s,34,414,437,'同一工件、同一基准、同一可见区域。',size=18)
    bullet(s,481,414,451,'实物法向平均角误差目标约为 10°。',size=18)
    finding(s,'在相同工件体积与相当覆盖率下，比较级差误差、单件耗时和装置占地。')
    notes(s,'下一步用实验室的 HyperScan Max 扫描同一批台阶等实物。厂商公布的 HyperScan 系列精度达数十微米，Max 实机还要按校准证书和标准件复测确定不确定度。首次装调和连续换件分别计时，同时记录总质量、占地、重复标定和补扫成本。若要判定精度优于扫描仪，需要由不确定度更低的三坐标测量机独立复核。时间上前四个月完成标定，第九个月前固定实验方案，随后开展独立评价和论文写作。',
          '报告图4-14、表4-16 [70–72]、图5-1、表5-1。实拍照片来自课题组。')
    thu.bookend(prs,True)


def build(template,doc,path):
    assert sha256(template.read_bytes()).hexdigest()==thu.THEME_HASH
    prs=Presentation(template)
    for sid in list(prs.slides._sldIdLst):
        prs.part.drop_rel(sid.rId)
        prs.slides._sldIdLst.remove(sid)
    props=prs.core_properties
    props.title=thu.TITLE
    props.subject='硕士学位论文开题答辩｜GT 图表版'
    props.author=props.last_modified_by='姜睿'
    props.comments=thu.CREDIT
    opening(prs,doc)
    methods(prs,doc)
    results(prs,doc)
    closing(prs,doc)
    prs.save(path)


def check(path,doc):
    thu.check(path)
    prs=Presentation(path)
    # Verify the actual embedded media after PPTX serialization, not the input paths.
    expected={2:['图1-1'],3:['图2-1'],4:['图2-3'],5:['图4-2','图3-1','图4-1'],
              6:['图3-2'],7:['图3-3','图3-4'],8:['图4-5'],9:['图4-9'],
              10:['图4-10','图4-11'],11:['图4-8'],12:['图4-12','图4-13'],
              13:['图4-15'],14:['图4-14','图5-1']}
    for n,keys in expected.items():
        page=prs.slides[n-1]
        pictures={s.name:s for s in page.shapes if s.name in doc.images}
        assert set(pictures)==set(keys),(n,list(pictures))
        for key,pic in pictures.items():
            assert pic.image.blob==doc.images[key],(n,key)
            assert not any([pic.crop_left,pic.crop_top,pic.crop_right,pic.crop_bottom]),(n,key)
            assert abs(pic.width/pic.height-pic.image.size[0]/pic.image.size[1])<.001
    captions=''.join(s.text for s in prs.slides[1].shapes if s.has_text_frame)
    assert all(first in captions for first in doc.meanings)
    print(f'{sum(map(len,expected.values()))} complete report images checked against DOCX parts, including Fig. 4-9.')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    act=cli.add_mutually_exclusive_group(required=True)
    act.add_argument('--template',type=Path)
    act.add_argument('--check',action='store_true')
    args=cli.parse_args()
    doc=Report(GT)
    if args.check:
        check(OUT,doc)
    else:
        with tempfile.TemporaryDirectory(prefix='.thu-gt-',dir=BASE) as tmp:
            staged=Path(tmp)/OUT.name
            build(args.template,doc,staged)
            thu.export(staged)
            thu.preview(staged)
            check(staged,doc)
            for item in (staged,staged.with_suffix('.pdf'),staged.with_name(staged.stem+'_预览.png')):
                item.replace(BASE/item.name)
