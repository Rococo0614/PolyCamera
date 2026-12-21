"""Build the 15-slide THU defence deck from the GT report, then export with WPS.

python -B -X utf8 demo/pre_unit/make_thu_deck.py --template <v3顶边白底16-9.pptx>
Template: Atomie CHEN, THU-PPT-Theme (CC BY-NC-SA 4.0), commit
8cdb9594a57857329052505f9016dff083c6f522. https://github.com/atomiechen/THU-PPT-Theme
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

BASE = Path(__file__).resolve().parent
GT = BASE / '开题报告_v3_斜视重建版_GT对照版.docx'
OUT = BASE / '开题汇报_15页_清华版.pptx'
MOVIE = BASE / 'images/opening_v3/v7_upright.mp4'
THEME_HASH = 'da2f7b9ae7e48105f5bc7e49e1d60050dd51e9a36eed0a9b701b07eaa6f030ec'
TITLE = '单曝光紧凑可控照明偏振成像与共享技术研究'
CREDIT = ('模板：THU-PPT-Theme © 2020 Atomie CHEN，https://github.com/atomiechen/THU-PPT-Theme 。'
          '基于 v3 顶边白底 16:9 母版重排，模板及版式改编沿用 CC BY-NC-SA 4.0：'
          'https://creativecommons.org/licenses/by-nc-sa/4.0/ 。引用文献与数据按各自来源署名。')
PURPLE, DARK, TEAL, GRAY = '660874', '212533', '006C69', '4D5463'
WHITE, LINE, PALE, MINT, FAINT = 'FFFFFF','D5CDDB','F4EDF7','E7F4F1','F2F4F6'
LEFT, MID, RIGHT = PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.RIGHT
FONT = 'Microsoft YaHei'


def color(s):
    return RGBColor.from_string(s)


def paragraph(p, value, size, ink, bold, align):
    p.alignment = align
    p.space_before = p.space_after = Pt(0)
    p.line_spacing = 1.0
    p._p.get_or_add_pPr().append(OxmlElement('a:buNone'))
    for chunk in re.split(r'(\[[0-9,–-]+\]|[₀-₉]+)',value):
        if not chunk:
            continue
        r = p.add_run()
        subscript=bool(re.fullmatch('[₀-₉]+',chunk))
        r.text = chunk.translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉','0123456789')) if subscript else chunk
        r.font.size, r.font.name, r.font.bold = Pt(size), FONT, bold
        r.font.color.rgb = color(ink)
        props = r._r.get_or_add_rPr()
        props.set('lang','zh-CN')
        if chunk.startswith('['):
            props.set('baseline','30000')
        elif subscript:
            props.set('baseline','-22000')
        ea = OxmlElement('a:ea'); ea.set('typeface',FONT); props.append(ea)


def label(s,x,y,w,h,value,size=20,ink=DARK,bold=False,align=LEFT,*,shape=None):
    if shape is None:
        shape = s.shapes.add_textbox(Pt(x),Pt(y),Pt(w),Pt(h))
    else:
        shape.left,shape.top,shape.width,shape.height = map(Pt,(x,y,w,h))
    shape.name = value[:40]
    tf = shape.text_frame
    tf.clear(); tf.auto_size = MSO_AUTO_SIZE.NONE; tf.word_wrap = False
    tf.margin_bottom=tf.margin_top=tf.margin_left=tf.margin_right=0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    for i,line in enumerate(value.split('\n')):
        paragraph(tf.add_paragraph() if i else tf.paragraphs[0],line,size,ink,bold,align)
    return shape


def block(s,x,y,w,h,fill):
    ob = s.shapes.add_shape(MSO_SHAPE.RECTANGLE,Pt(x),Pt(y),Pt(w),Pt(h))
    ob.fill.solid(); ob.fill.fore_color.rgb=color(fill); ob.line.fill.background()
    ob.shadow.inherit=False
    return ob


def arrow(s,start,end):
    ob = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *map(Pt,(*start,*end)))
    ob.line.color.rgb = color(PURPLE); ob.line.width=Pt(1.8)
    arrowhead = OxmlElement('a:tailEnd'); arrowhead.set('type','triangle')
    ob.line._get_or_add_ln().append(arrowhead)


def picture(s,im,x,y,w,h,name):
    f = min(w/im.width,h/im.height)
    dx,dy = f*im.width,f*im.height
    data = BytesIO(); im.save(data,'PNG'); data.seek(0)
    pic = s.shapes.add_picture(data,Pt(x+(w-dx)/2),Pt(y+(h-dy)/2),Pt(dx),Pt(dy))
    pic.name = name
    return pic


def table(s,x,y,widths,rows,heights,*,highlight=(),size=19,left=(0,)):
    """Editable tables; only header, top and bottom rules."""
    if isinstance(heights,int):
        heights=[heights]*len(rows)
    ob = s.shapes.add_table(len(rows),len(widths),Pt(x),Pt(y),Pt(sum(widths)),Pt(sum(heights)))
    t = ob.table; t.first_row = t.horz_banding = False
    for c,width in enumerate(widths):
        t.columns[c].width=Pt(width)
    for r,row in enumerate(rows):
        assert len(row)==len(widths)
        t.rows[r].height=Pt(heights[r])
        for c,value in enumerate(row):
            cell=t.cell(r,c)
            cell.fill.solid(); cell.fill.fore_color.rgb=color(PALE if r==0 else MINT if r in highlight else WHITE)
            cell.vertical_anchor=MSO_ANCHOR.MIDDLE
            cell.margin_left=cell.margin_right=Pt(6); cell.margin_top=cell.margin_bottom=0
            tf=cell.text_frame; tf.clear(); tf.word_wrap=False
            for j,line in enumerate(value.split('\n')):
                paragraph(tf.add_paragraph() if j else tf.paragraphs[0],line,18 if r==0 else size,
                          PURPLE if r==0 else TEAL if r in highlight else DARK,
                          r==0 or r in highlight, LEFT if c in left else MID)
            cp=cell._tc.get_or_add_tcPr()
            for border in ('L','R','T','B'):
                ln=OxmlElement('a:ln'+border)
                if (border=='T' and r==0) or (border=='B' and r in (0,len(rows)-1)):
                    ln.set('w',str(Pt(1.4 if border=='T' or r else .7)))
                    sf=OxmlElement('a:solidFill'); cl=OxmlElement('a:srgbClr');cl.set('val',PURPLE)
                    sf.append(cl);ln.append(sf)
                else:
                    ln.append(OxmlElement('a:noFill'))
                cp.insert(0,ln)
    return ob


def point(s,x,y,w,title,body):
    label(s,x,y,w,31,title,21,PURPLE,True)
    label(s,x,y+37,w,27*len(body.split('\n')),body,18,DARK)


def notes(s,body,source):
    s.notes_slide.notes_text_frame.text = body+'\n\n资料：'+source


def page(prs,title,section,bottom):
    s=prs.slides.add_slide(prs.slide_layouts[6])
    label(s,34,9,695,74,title,30,WHITE,True,shape=s.shapes.title)
    block(s,742,32,1,29,'AF70B8')
    label(s,755,22,109,48,section,18,WHITE,False,MID)
    block(s,36,465,888,1,LINE)
    label(s,36,470,794,43,bottom,19,PURPLE,True)
    label(s,833,470,91,43,f'{len(prs.slides):02d} / 15',18,GRAY,False,RIGHT)
    return s


def bookend(prs,closing=False):
    s=prs.slides.add_slide(prs.slide_layouts[0])
    label(s,466,31,452,57,'硕士学位论文开题答辩',22,PURPLE,False,RIGHT)
    label(s,24,127,912,183,'感谢各位老师，敬请批评指正' if closing else TITLE[:9]+'\n'+TITLE[9:],
          40 if closing else 43,WHITE,True,MID,shape=s.shapes.title)
    label(s,35,337,890,50,'答辩人：姜睿      指导教师：周倩 教授',24,PURPLE,True,MID,shape=s.placeholders[1])
    label(s,28,389,904,42,'清华大学深圳国际研究生院    仪器仪表工程',21,DARK,False,MID)
    if closing:
        label(s,20,463,920,41,'版式改编自 Atomie CHEN 的 THU-PPT-Theme（CC BY-NC-SA 4.0）',18,GRAY,False,MID)
        notes(s,'本课题从一帧偏振观测出发，希望以更小的装置和更短的测量时间，可靠地恢复工件的可见表面。下一步将用独立计量设备验证。我的汇报到这里，谢谢各位老师。',CREDIT)
    else:
        label(s,28,444,904,44,'学号：2025214101      2026 年 12 月',19,GRAY,False,MID)
        notes(s,'各位老师好，我是仪器仪表工程专业的姜睿，指导教师是周倩教授。今天汇报的题目是《'+TITLE+'》。我想回答一个具体问题：在紧凑工位里，一次曝光获得的偏振信息，能否提高表面朝向与三维位置的测量精度？',CREDIT)


def grid(s,im,coords,x,y,width,height,headers):
    """Extract just the measurement panels, keeping all annotations editable."""
    for i,(name,(left,w)) in enumerate(zip(headers,coords['cols'],strict=True)):
        cx = x+i*(width+8)
        label(s,cx,y,width,31,name,18,PURPLE,True,MID)
        for j,(top,h) in enumerate(coords['rows']):
            picture(s,im.crop((left,top,left+w,top+h)),cx,y+40+j*(height+6),width,height,f'{name} 样件 {j+1}')


def background(prs,fig):
    s=page(prs,'抓取透明杯，需要同时知道位置与朝向','研究背景','研究目标：在有限的工位空间内，用一次曝光恢复可见表面的法向与高度。')
    label(s,36,119,486,36,'杯壁在哪里？吸盘应从哪个方向接近？',22,PURPLE,True)
    grid(s,fig[11],dict(cols=[(285+541*i,494)for i in (0,1,2)],rows=[(1005,413)]),36,173,146,122,['模拟强度','参考高度','参考法向'])
    label(s,36,362,482,69,'透射背景会干扰深度判断。\n高度决定接触位置，法向决定接近方向。',20)
    block(s,526,124,1,307,LINE)
    label(s,553,119,375,36,'几何修正如何影响抓取成功率？',22,PURPLE,True)
    label(s,553,167,374,31,'ClearGrasp 透明物体实验[5]',18,GRAY)
    for i,(name,lo,hi) in enumerate([('平行夹爪',12,72),('吸盘',64,86)]):
        y=222+91*i
        label(s,553,y+4,100,46,name,19,DARK,True)
        for j,(v,c) in enumerate([(lo,'8692A1'),(hi,TEAL)]):
            block(s,655,y+j*31,2.28*v,17,c)
            label(s,664+2.28*v,y-7+j*31,62,30,str(v)+'%',19,c,True)
    for x,t,c in [(567,'原始深度','8692A1'),(736,'修正后深度',TEAL)]:
        block(s,x,413,24,13,c); label(s,x+36,401,145,36,t,18,GRAY)
    notes(s,'设想吸盘去拾取一只玻璃杯。即使识别到了杯子的轮廓，深度相机仍可能把桌面当作杯壁。左边是我们仿真的同一只杯子，三个视图分别是强度、高度和表面法向。右边是 ClearGrasp 论文中的抓取结果，每种配置试验五十次。吸盘成功率从 64% 提高到 86%。这说明恢复表面几何对操作有价值，偏振本身的增量还需要单独检验。','GT 对照版图 1-1、图 4-3；Sajjan 等，ClearGrasp，ICRA 2020 [5]。')

    s=page(prs,'已有的偏振方法留下了哪些问题？','研究现状','本课题分别检验照明、接收方式、网络结构和训练约束对测量结果的影响。')
    table(s,36,120,[148,352,388],[
        ['研究方向','已有证据','本课题的验证方法'],
        ['法向恢复','TransSfP 透明件单分支[17]\n强度 24.70°，偏振 18.73°','保持同一帧外观信息，\n单独移除偏振方向分量。'],
        ['三维重建','双目可提供尺度信息[38]，\n法向积分需处理深度断层[42]。','在单相机斜视工位测量台阶，\n分别检查高度、级差和边缘。'],
        ['物理约束','偏振观测可以约束法向，\n但存在方向歧义[13,18]。','逐项加入光学与几何损失，\n同时记录物理残差和几何误差。'],
        ['信息共享','PPFT 等研究将偏振线索\n用于深度补全[54]。','冻结几何特征并替换任务头，\n比较去雾和水下增强的效果。'],
    ],[42,70,70,70,70],left=(0,1,2))
    notes(s,'偏振可以约束方向，但从法向得到绝对高度还需要尺度。已有研究在自己的数据上给出了偏振收益，例如 TransSfP 的单分支消融。不同论文的数据和输入条件不同，所以本课题不据此给模型排名，而是把问题拆成四个可对照的实验：同帧方向信息、斜视积分、训练约束，以及跨任务共享。','报告第二章，表 2-1 至表 2-4；TransSfP [17]、双目偏振 [38]、BiNI [42]、PPFT [54]。')


def method(prs,fig):
    s=page(prs,'一台相机如何分开检验照明和接收方式？','装置设计','主模式为单曝光。换灯和转台分度用于构造对照，推理时只读取当前帧。')
    import cv2
    cap=cv2.VideoCapture(str(MOVIE)); ok,frame=cap.read()
    assert ok and cap.get(7)/cap.get(5)==24
    cap.release(); poster=BytesIO(); Image.fromarray(frame[:,:,::-1]).save(poster,'PNG'); poster.seek(0)
    pos=tuple(map(Pt,(30,114,524,294.75)))
    s.shapes.add_picture(poster,*pos); poster.seek(0)
    s.shapes.add_movie(str(MOVIE),*pos,poster_frame_image=poster,mime_type='video/mp4')
    label(s,30,412,524,35,'装置演示视频（24 秒）：转台分度与偏振轴调节',18,GRAY,False,MID)
    point(s,583,111,351,'相机与工件台','LUCID PHX050S-QC 彩色偏振相机\n底架 680 × 680 mm，载物板直径 160 mm')
    point(s,583,226,351,'近距工位：斜视测量','相机极角、方位角均为 45°\n固定工件，分别改变灯位与偏振轴')
    point(s,583,341,351,'远距工位：介质成像','同一相机换装至顶部，镜头朝外\n分别标定两处安装位置')
    notes(s,'装置的作用是让照明条件可重复。请看演示：先保持相机和灯不动，让工件转动；再固定工件，仅改变两盏灯的偏振轴。两种操作回答不同的问题。视频后半段为早期装置仿真，演示的是光学响应，不用作本轮网络精度证据。近距工位采用斜视，远距工位预留水槽或雾环境，两处安装位分时共用一台相机。','报告图 3-1、图 4-1 和图 4-2，表 4-1；项目自制装置视频 v7_upright.mp4。')

    s=page(prs,'一次曝光如何提取偏振方向信息？','成像原理','方向差保留正负号。低照度和饱和区域用有效性掩膜标记，减少噪声放大。')
    label(s,36,109,890,40,'分焦平面偏振相机（DoFP）在同一传感器上交错采集四个检偏方向。',21)
    for i,name in enumerate(['名义彩色阵列','同帧强度','方向分量 q','方向分量 u']):
        x=36+226*i
        label(s,x,159,210,32,name,20,PURPLE,True,MID)
        if i:
            l=577+(i-1)*534
            picture(s,fig[12].crop((l,116,l+515,547)),x,199,210,176,name)
    for i in range(4):
        for j in range(4):
            k=i//2+j//2; x=36+52.5*j; y=199+i*44
            block(s,x,y,51,42,['FBE6E3','DDF3ED','E4EDF9'][k])
            a=((90,45),(135,0))[i%2][j%2]
            label(s,x,y,51,42,str(a)+'°',18,DARK,False,MID)
    for i,v in enumerate(['2448 × 2048 RAW','解码至 612 × 512','q = (I₀ − I₉₀) / S₀','u = (I₄₅ − I₁₃₅) / S₀']):
        label(s,36+226*i,390,210,42,v,19,DARK,True,MID)
    notes(s,'左图为 LUCID PHX050S-QC 的名义彩色偏振阵列，底色是色带，数字是检偏角。同一色带的两对正交强度分别相减，再除以总强度 S₀，得到 q、u。右边的玻璃杯以绿色通道示例，红色为正、蓝色为负、深灰为无效区域。交错采样在亮暗边界也会产生表观偏振，后面会用清除线偏振再采样的对照来排查。','报告式 (3-1)、图 4-4 和表 4-5。相位与实机响应仍待逐机标定。')

    s=page(prs,'轻量双分支网络如何融合外观与偏振？','算法设计','用同帧强度作对照，可以分辨收益来自方向信息，还是仅来自增加一条支路。')
    def node(x,y,w,h,title,desc,fill=PALE,accent=PURPLE):
        block(s,x,y,w,h,fill);label(s,x,y+6,w,32,title,20,accent,True,MID)
        label(s,x,y+40,w,h-48,desc,18,DARK,False,MID)
    node(36,123,282,91,'外观特征 V','冻结 MiT-B0，融合局部纹理')
    node(36,244,282,91,'偏振特征 P','逐色 q、u、偏振度和有效位',MINT,TEAL)
    node(378,156,287,146,'空间与通道门控','G = sigmoid(W [V, P] + b)\nF = V + G ⊙ P',FAINT)
    node(727,123,197,91,'法向任务','单位表面法向')
    node(727,244,197,91,'联合任务','法向、高度和掩膜')
    for y in [168,289]:
        arrow(s,(318,y),(376,195 if y==168 else 265));arrow(s,(665,195 if y==168 else 265),(725,y))
    label(s,36,353,889,44,'门控权重 G 决定每个位置、每个通道需要补充多少偏振特征 P。',20)
    label(s,36,399,890,41,'训练时还可以加入检偏强度、偏振方位和三维切向约束。',20,TEAL,True)
    notes(s,'视觉分支从冻结的 MiT 主干提取多尺度特征，再加入浅层纹理，得到外观特征 V。方向特征 P 和 V 都投影到四十个通道。拼接后用逐点卷积和 sigmoid 计算权重，按位置和通道进行残差融合。另一条路径仅在训练时通过物理损失利用偏振。只估计法向和联合估计高度采用不同目标和训练实例，后面分别报告。','报告图 3-3、3-4，式 (3-4) 至 (3-7)。')


def evidence(prs,fig):
    s=page(prs,'偏振照明和偏振接收，哪一项带来改善？','照明对照','普通光下换用 DoFP，法向误差降低 0.264°。再换偏振光，误差反而增加 0.083°。')
    label(s,36,109,887,40,'45° 斜视仿真：固定工件与视角，交叉改变入射光和接收方式。',21)
    table(s,36,172,[147,112,126,136],[
        ['入射光','相机','法向 MAE','高度 MAE'],
        ['普通光','RGB','10.983°','2.766 mm'],['偏振光','RGB','11.027°','2.845 mm'],
        ['普通光','DoFP','10.719°','2.758 mm'],['偏振光','DoFP','10.802°','2.814 mm'],
    ],[39,46,46,46,46],highlight=(3,))
    label(s,36,407,528,37,'联合训练，每步 16 帧；按工件和三次训练取平均。',18,GRAY)
    point(s,591,164,340,'实验范围','57 件模拟工件，12 件留出\n4 个灯位、3 档功率，视场宽 180 mm')
    point(s,591,284,340,'为什么偏振照明收益有限？','固定灯位下，两种正交入射的\n平均响应与普通光接近，\n部分观测信息重复。')
    notes(s,'这里的四组是不同采集条件，网络在推理时每次只读一帧。对同一工件、同一视角和相同物面辐射预算，先比较两种接收方式，再比较光源。57 件按对象拆成 36 件训练、6 件开发、12 件留出和 3 件展示。普通光换相机，高度只改善 0.008 毫米，区间跨零。线性传输下正交输入对平均等价于普通光，但换灯位能改变阴影，仍可能提供互补信息。','报告表 4-4、4-7、4-9 与图 4-6；matrix16.json、mueller.json。')

    s=page(prs,'单帧偏振改善法向估计，收益主要来自台阶','法向恢复','同帧强度换成完整偏振，平均误差降低 0.821°，按工件配对的 95% 区间为 0.417° 至 1.508°。')
    grid(s,fig[18],dict(cols=[(251+395*k,369) for k in (0,1,3)],rows=[(116+385*j,309) for j in range(3)]),36,114,112,81,['参考法向','B0 预测','角误差'])
    label(s,36,419,375,34,'角误差由暗至亮：0° 至 20°',18,GRAY)
    label(s,418,111,508,36,'固定普通光，仅训练法向任务',21,PURPLE,True)
    table(s,418,167,[129,87,100,90,100],[['输入','台阶','亚克力球','玻璃杯','平均'],
        ['RGB','9.500°','3.227°','5.082°','5.936°'],['同帧强度','8.349°','3.187°','5.379°','5.639°'],
        ['清除线偏振','8.121°','3.340°','5.706°','5.722°'],['完整偏振','6.076°','3.312°','5.066°','4.818°']],
        [39,39,39,39,39],highlight=(4,),size=18)
    label(s,418,376,506,72,'球面误差略有上升，玻璃杯变化较小。\n形状与材质仍需独立控制。',19)
    notes(s,'这页改为固定灯位、普通光、只训练法向，因此不能把这里的数值与上一页的联合任务直接排名。为区分相机采样和真实偏振信号，增加了同帧强度和采样前清除线偏振的对照。完整偏振相对普通 RGB 平均降低 1.118 度，主要来自黑色台阶。每类只有四件，透明球略差，不能据此推断所有透明件都有收益。左图为固定种子下每类首件。','报告图 4-10，表 4-10；fixed.json。95% 区间按类别分层、工件配对重采样。')

    s=page(prs,'公开数据上，小主干节省多少推理时间？','轻量模型','B0 比 B2 少 85.6% 的参数，前向时延缩短 37.6%，法向误差增加约 1.15°。')
    grid(s,fig[17],dict(cols=[(192+400*k,350)for k in (0,1,3,4)],rows=[(102+418*j,350) for j in range(3)]),36,114,91,81,['强度','参考','B0','B2'])
    label(s,36,418,400,30,'SfPUEL 开发样例：鞋、茶壶、海星',18,GRAY)
    label(s,458,112,468,35,'同一开发集，2,007 幅图像',21,PURPLE,True)
    table(s,458,164,[85,128,116,137],[['主干','总参数','法向 MAE','前向时延'],
        ['B0','3.526 M','20.434°','5.977 ms'],['B2','24.409 M','19.282°','9.586 ms']],
        [40,48,48],highlight=(1,))
    label(s,458,310,468,37,'RTX 5080，512 × 512，单帧 BF16',18,GRAY)
    label(s,458,363,465,81,'B0 使用同帧强度时，误差为 24.446°。\n加入偏振后，368 个来源组中有 347 组改善。',19)
    notes(s,'换到形状更多样的 SfPUEL 数据，我们按来源拆分，从 17,970 幅训练图中抽样，分别重训两套模型。右表是开发集的来源组等权平均。与同帧强度相比，B0 加入偏振后降低 4.012 度。B2 精度更高，B0 则更适合计算资源受限的工位。时延是同一台 RTX 5080 上重新计算主干特征的结果，不包含采集、传输或积分。','报告图 4-9、表 4-12、4-13；公开数据 SfPUEL [26]，public_full.json、public_timing.json。')

    s=page(prs,'物理残差变小，三维误差也会变小吗？','物理约束','切向约束使高度误差降低 0.017 mm，但法向误差增加 0.266°。两项指标需要分别检验。')
    label(s,36,110,888,43,'在同一个门控网络上逐项加入损失，比较固定普通光下的联合任务。',21)
    table(s,36,173,[155,334,195,204],[['训练配置','约束的物理关系','法向 MAE','高度 MAE'],
        ['门控基线','仅任务监督','11.483°','2.908 mm'],
        ['＋重投影','能否复现四向检偏强度','11.434°','2.931 mm'],
        ['＋方位','保留平行与正交两种候选方向','11.401°','2.916 mm'],
        ['＋切向','法向与相邻表面切向正交','11.749°','2.891 mm'],
        ['三项同时启用','共同约束观测与几何','11.675°','2.947 mm']],
        [38,39,39,39,39,39],left=(0,1),highlight=(4,))
    label(s,36,412,888,37,'切向点积残差从 0.502 降至 0.403。三项损失同时启用时，两项几何误差均高于基线。',18,GRAY)
    notes(s,'光学损失引导网络复现观测，几何损失约束法向和表面之间的关系。这里固定输入和网络，只改变训练时的损失。以切向约束为例，法向与局部切向的点积更接近零，高度也略有改善，但法向误差反而增加。后续将按材料和边界拆分，确认问题是来自反射假设、有效区域，还是权重设置。','报告式 (3-5) 至 (3-7)，图 4-8 和表 4-11；fixed.json。')

    s=page(prs,'怎样把局部法向转化为有尺度的表面？','三维重建','同一网络的法向可将高度误差从 2.908 降至 2.780 mm，台阶棱边与杯沿仍有缺口。')
    grid(s,fig[20],dict(cols=[(244+465*i,443)for i in range(3)],rows=[(115+415*i,384) for i in (0,2)]),36,114,139,121,['首界面参考','普通 RGB','偏振门控'])
    label(s,36,405,444,45,'原生采样仿真，工位高度由蓝至红',18,GRAY,False,MID)
    label(s,507,112,420,33,'透视积分：先确定深度，再求高度',20,PURPLE,True)
    label(s,507,157,420,64,'以预测深度固定尺度，用法向约束\n邻点深度差，遇到断层就停止连接。',19)
    table(s,507,241,[165,119,133],[['处理方式','高度 MAE','边缘 MAE'],
            ['直接回归','2.908','6.445'],['同网络积分','2.780','6.299'],['独立法向网络','2.735','6.153']],
          [37,39,39,39],highlight=(2,))
    label(s,507,401,426,50,'单位：mm。独立法向网络需额外推理一次。',18,GRAY)
    notes(s,'斜视相机的光轴深度和相对台面的高度并不相同。先由内参确定射线，用法向和相邻射线的点积关系估计对数深度差，结合网络的初始预测求解。最后通过外参恢复工位高度。左侧是直接回归的点云，右侧才是积分结果，均未按测试真值拟合。高度误差虽有改善，杯沿和台阶边缘仍明显偏大。','报告图 4-12、4-13，表 4-15，式 (3-8) 至 (3-10)；integration.json。')


def next_steps(prs,fig):
    s=page(prs,'用 HyperScan Max 建立实物几何参考','实物验证','若要证明精度超过扫描仪，需用不确定度更低的三坐标测量机独立复核两套系统。')
    picture(s,fig[22].crop((0,0,800,1067)),29,112,262,330,'实验室 HyperScan Max 实拍')
    for i,(a,b,name) in enumerate([(0,320,'H-Track 跟踪器'),(454,1067,'手持扫描头')]):
        picture(s,fig[22].crop((900,a,2040,b)),301,115+i*131,213,72 if not i else 116,name)
        label(s,292,187 if not i else 369,230,32,name,18,GRAY,False,MID)
    point(s,549,109,388,'高精度参考[70–71]','系列标称精度最高 0.02 mm\n本机以校准证书和标准件复测为准')
    point(s,549,221,388,'同件、同基准、同可见区域','重复测量 90 × 50 × 40 mm 台阶\n比较高度、级差误差和有效覆盖率')
    point(s,549,332,388,'记录整件测量代价[72]','总质量、占地、校准次数和用时\n分别计时首次架设与连续换件')
    notes(s,'这是实验室的海克斯康 HyperScan Max，作为我们的几何参考和对比设备。公开的 HyperScan 系列规格为数十微米，当前仿真误差仍为毫米级，二者不能直接换算。扫描头本身采样很快，但展开跟踪器、保持视线通畅、逐面补扫和融合都要计时。转场先核查，温度变化较大或超差时再校准。实物比较以相同台阶和夹具为基准；若要宣称超过它，则两套系统都必须接受第三方计量复核。','图 4-14、表 4-16；海克斯康与中观公开的 HyperScan 系列规格 [70–71]、培训指南 [72]。照片由课题组提供。')

    s=page(prs,'几何特征能否用于去雾和水下增强？','信息共享','冻结特征后可以更换任务头。水下实验中屏蔽偏振反而更好，跨任务收益还不稳定。')
    grid(s,fig[23],dict(cols=[(198+565*i,536)for i in range(3)],rows=[(120+485*i,448)for i in (0,2)]),36,113,140,117,['退化输入','换头结果','清晰参考'])
    label(s,36,405,436,41,'上：合成雾       下：UMPD 水下实拍[73–74]',18,GRAY,False,MID)
    label(s,505,113,420,38,'只训练图像恢复头',21,PURPLE,True)
    table(s,505,173,[183,120,116],[['特征配置','合成雾','水下'],['退化输入','17.061','16.768'],
        ['冻结几何特征','35.558','19.988'],['屏蔽偏振','34.544','20.223'],['未训练几何分支','35.641','19.924']],
        [37,39,39,39,39],highlight=(2,))
    label(s,505,383,436,60,'指标：峰值信噪比（PSNR，dB）\n数值越高，越接近清晰参考。',18,GRAY)
    notes(s,'这是对共享能力的小规模验证。保留冻结的编码器和解码器，只训练相同容量的残差恢复头。上面是斜视仿真件合成的雾，下面是 UMPD 实测水下数据。两项任务各自训练。与输入相比图像确实有所恢复，但几何分支没训练时，合成雾的 PSNR 也可以很高。水下屏蔽偏振甚至略好。因此目前只确认接口可以复用。','报告图 4-15、表 4-17；UMPD V1，赵宇博、占杰、于涛，Science Data Bank 2026，CC BY 4.0，https://doi.org/10.57760/sciencedb.019z3 。水下图旋转 180° 展示。')

    s=page(prs,'下一步：用实物验证精度、速度与部署成本','研究计划','目标是在相同工件体积和相当覆盖率下，提高测量精度，同时缩短单件重建时间。')
    label(s,36,109,887,42,'研究周期：2026 年 12 月至 2028 年 6 月',22,PURPLE,True)
    origin=298; unit=599/18
    for n in (0,4,9,14,18):
        x=origin+unit*n
        block(s,x,194,1,193,LINE)
        label(s,x-27,156,54,31,'M'+str(n),18,GRAY,False,MID)
    for i,(a,z,title,short) in enumerate([(0,4,'装置标定与试采','视场复核'),(4,9,'照明与网络对照','固定主模型'),(9,14,'实物几何与独立计量','同件复测'),(14,18,'系统复核与论文答辩','论文定稿')]):
        y=197+i*49
        label(s,36,y,260,39,title,19,DARK,True)
        block(s,origin+a*unit,y+2,(z-a)*unit,35,PURPLE if i%2==0 else TEAL)
        label(s,origin+a*unit,y,(z-a)*unit,39,short,18,WHITE,True,MID)
    label(s,36,407,888,37,'实机目标：法向平均角误差约 10°。同时报告级差误差、覆盖率、整机质量和端到端时延。',18)
    notes(s,'前四个月先标定实际 RAW 相位、镜头与照明，解决模拟视场和参考镜头不匹配的问题。第九个月前固定主模型和测量条件。接着在独立实物上开展同形异材、同轮廓异曲率的对照，报告不确定度和失败样本。约十度是实物法向目标，还要同时检验高度、级差、处理节拍及现场部署成本。最后四个月完成系统复核和论文。','第五章，图 5-1、表 5-1。M0 为 2026 年 12 月。')
    bookend(prs,True)


def build(template, path):
    assert sha256(template.read_bytes()).hexdigest()==THEME_HASH, 'Expected v3顶边白底16-9.pptx'
    prs=Presentation(template)
    for sid in list(prs.slides._sldIdLst):
        prs.part.drop_rel(sid.rId)
        prs.slides._sldIdLst.remove(sid)
    prs.core_properties.title=TITLE
    prs.core_properties.subject='硕士学位论文开题答辩｜清华大学深圳国际研究生院'
    prs.core_properties.author=prs.core_properties.last_modified_by='姜睿'
    prs.core_properties.comments=CREDIT
    with ZipFile(GT) as z:
        fig={k:Image.open(BytesIO(z.read(f'word/media/image{k}.png'))).convert('RGB')
             for k in [11,12,17,18,20,22,23]}
    bookend(prs)
    background(prs,fig)
    method(prs,fig)
    evidence(prs,fig)
    next_steps(prs,fig)
    assert len(prs.slides)==15
    prs.save(path)


def export(pptx):
    script = r'''$ErrorActionPreference='Stop'
    $app=New-Object -ComObject KWPP.Application
    $deck=$null
    try {
        $deck=$app.Presentations.Open($env:THU_PPT,-1,0,0)
        if ($deck.Slides.Count -ne 15) { throw 'Incorrect slide count' }
        $deck.SaveAs($env:THU_PDF,32)
    } finally {
        if ($null -ne $deck) {$deck.Close()}
        if ($app.Presentations.Count -eq 0) {$app.Quit()}
    }'''
    import os
    env=dict(os.environ,THU_PPT=str(pptx),THU_PDF=str(pptx.with_suffix('.pdf')))
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env=env,check=True,timeout=150)


def preview(path):
    import pymupdf as pdf
    sheet=Image.new('RGB',(1650,1670),'#ECE9F0');d=ImageDraw.Draw(sheet)
    with pdf.open(path.with_suffix('.pdf')) as doc:
        assert len(doc)==15
        for i,p in enumerate(doc):
            x=10+550*(i%3);y=334*(i//3)
            d.text((x,y+4),f'{i+1:02}',font=ImageFont.truetype('msyhbd.ttc',17),fill='#660874')
            pix=p.get_pixmap(matrix=pdf.Matrix(1.5,1.5),alpha=False)
            im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
            if i==0:
                thumb=BytesIO()
                im.resize((640,360),Image.Resampling.LANCZOS).save(thumb,'JPEG',quality=90)
            sheet.paste(im.resize((530,298),Image.Resampling.LANCZOS),(x,y+26))
    sheet.save(path.with_name(path.stem+'_预览.png'))
    # The upstream document contains a cached preview and demo slide titles.
    clean=path.with_suffix('.clean.pptx')
    with ZipFile(path) as src, ZipFile(clean,'w',ZIP_DEFLATED) as dst:
        for n in src.namelist():
            data=src.read(n)
            if n=='docProps/thumbnail.jpeg':data=thumb.getvalue()
            if n=='docProps/app.xml':
                app=ET.fromstring(data)
                for e in list(app):
                    local=ET.QName(e).localname
                    if local in ('TitlesOfParts','HeadingPairs','Company','Manager','Words','Paragraphs'):app.remove(e)
                    if local in ('Slides','Notes'):e.text='15'
                data=ET.tostring(app,encoding='utf-8',xml_declaration=True,standalone=True)
            dst.writestr(n,data)
    clean.replace(path)


def check(path):
    import pymupdf as pdf
    prs=Presentation(path)
    assert len(prs.slides)==15
    with ZipFile(path) as z:
        assert z.testzip() is None
        for n in z.namelist():
            if n.endswith(('.xml','.rels')):
                ET.fromstring(z.read(n))
        assert [z.read(n) for n in z.namelist() if n.endswith('.mp4')]==[MOVIE.read_bytes()]
    with ZipFile(GT) as z:
        report=''.join(ET.fromstring(z.read('word/document.xml')).xpath('//*[local-name()="t"]/text()'))
    def norm(t):return re.sub(r'\s+','',t)
    # Differences on slide 10 are computed from the two rows of Table 4-11.
    changes={f'{abs(a-b):.3f}' for a,b in [(11.749,11.483),(2.891,2.908)]}
    with pdf.open(path.with_suffix('.pdf')) as doc:
        assert len(doc)==len(prs.slides)
        small=[]; missing=[];tables=0
        for i,(p,slide) in enumerate(zip(doc,prs.slides),1):
            assert len(slide.notes_slide.notes_text_frame.text)>80
            assert slide.slide_layout.name==('标题幻灯片' if i in (1,15) else '仅标题')
            content=norm(p.get_text())
            for shape in slide.shapes:
                assert 0<=shape.left and shape.left+shape.width<=prs.slide_width+Pt(1),(i,shape.name)
                assert 0<=shape.top and shape.top+shape.height<=prs.slide_height+Pt(1),(i,shape.name)
                frames=[]
                if shape.has_text_frame:frames.append(shape.text_frame)
                if shape.has_table:
                    tables+=1
                    frames.extend(c.text_frame for c in shape.table.iter_cells())
                for tf in frames:
                    for para in tf.paragraphs:
                        for r in para.runs:
                            if r.text and (not r.font.size or r.font.size.pt<18):small.append((i,r.text))
                            if norm(r.text) not in content:missing.append((i,r.text))
            for val in re.findall(r'(?<!\d)\d+\.\d{3}(?!\d)',p.get_text()):
                assert val in report or (i==10 and val in changes),(i,val)
        print('Pages and speaker notes: 15; native tables:',tables,'; MP4 verified.')
        assert not small,small
        assert not missing,missing


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--template',type=Path)
    args=cli.parse_args()
    if args.template:
        with tempfile.TemporaryDirectory(prefix='.thu-',dir=BASE) as work:
            staged=Path(work)/OUT.name
            build(args.template,staged)
            export(staged)
            preview(staged)
            for item in (staged,staged.with_suffix('.pdf'),staged.with_name(staged.stem+'_预览.png')):
                item.replace(BASE/item.name)
    check(OUT)
