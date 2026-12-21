"""Build the 15-slide single-frame edition. Use --check after WPS PDF export."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
import make_opening_presentation_v3 as p
import verify_opening_report_v3 as v


OUT = p.ROOT/'开题汇报_15页_单帧重建版.pptx'
RESULTS = p.ROOT/'dofp_resolution'
COLORS = [(p.BLUE,p.BLUE_LIGHT),(p.GREEN,p.GREEN_LIGHT),(p.PURPLE,p.PURPLE_LIGHT)]


def build():
    prs = p.Presentation(p.DEFAULT_TEMPLATE)
    p.remove_all_slides(prs)
    prs.slide_width, prs.slide_height = p.Inches(p.SLIDE_W), p.Inches(p.SLIDE_H)
    prs.core_properties.title = '单曝光紧凑可控照明偏振成像与共享技术研究｜单帧重建版'
    prs.core_properties.author = '姜睿'
    layout = p.blank_layout(prs)
    summary = v.load(RESULTS/'summary.json')['results']
    times = v.load(RESULTS/'single_frame_timing.json')
    params = times['backbone']+times['network']
    ratio = v.load_normal_evidence()[2]['DSINE']['parameters']/params
    light = v.load(p.ROOT/'dofp_geometry/summary.json')['summary']

    def note(text):
        prs.slides[-1].notes_slide.notes_text_frame.text = text

    def start(section,title,lead):
        slide = p.new_slide(prs,layout)
        p.add_header(slide,len(prs.slides),section,title,lead)
        return slide

    def image(section,title,lead,path,cards,footer,notes):
        slide = start(section,title,lead)
        p.add_picture_contain(slide,p.IMAGE_DIR/path,.55,1.71,8.57,5.03)
        for i,((heading,text),(accent,fill)) in enumerate(zip(cards,COLORS,strict=True)):
            p.add_status_card(slide,9.31,1.76+1.68*i,3.48,1.55,heading,text,accent=accent,fill=fill)
        p.add_footer(slide,footer)
        note(notes)

    def wide(section,title,lead,path,cards,footer,notes):
        p.illustrated_slide(prs,layout,section,title,lead,path,cards,footer)
        note(notes)

    p.slide_cover(prs,layout,None)
    note('老师们好。我研究的是如何由一帧彩色偏振图像估计局部朝向，再恢复当前相机看得到的三维表面。我会先讲单帧算法的证据，再解释装置为什么选择斜视，以及可调照明怎样帮助判断方法的适用条件。')
    wide('选题背景','抓取透明杯，识别轮廓之后还需要什么？',
         '夹爪要知道杯壁在哪里，吸盘还需要接触面的朝向。透射背景可能误导深度判断。',
         'background_scale_grasp.png',[('测量对象','百毫米级工件\n高光、薄壁与透明表面'),('几何需求','接触面的法向\n与工位坐标中的位置'),('采集约束','有限安装空间\n运动时尽量只曝光一次')],
         '左：YCB 物体集 [1]。右：ClearGrasp 的 RGB-D 抓取实验 [2]，两图来自不同研究。',
         '透明物体已有多种恢复方法。ClearGrasp说明，修复几何信息可以改善抓取。我们的切入点是有限空间和单曝光条件下，怎样以较低的计算成本同时取得方向与位置。')
    wide('研究路线','从一帧偏振图像到斜视可见表面',
         '先估计局部朝向，再借助标定射线和尺度参考恢复位置。可调装置用于检验工作条件。',
         'surface_route.png',[('已有依据｜DeepSfP','偏振响应约束候选法向\n仍须解决方向歧义'),('模型选择｜DINOv3-SfP','视觉先验可与偏振结合\n本课题研究小模型的代价'),('测量目标｜工位几何','检查台阶级差和曲面剖面\n以独立参考验证精度')],
         '报告图3-1｜单次曝光对应一个视角的可见表面。多灯态用于扩展试验。',
         'DeepSfP利用反射模型给出候选法向，DINOv3-SfP用视觉先验改善泛化。我们希望把视觉先验和局部方向信息放进较小的模型。方向估计后还需要尺度和外参，因此要单独检验三维恢复。')
    image('单帧网络','同一帧中，外观和偏振各提供什么？',
          '保留彩色强度的视觉先验，用有符号方向差修正局部朝向。推理只读取当前帧。',
          'normal_path.png',[('外观分支','冻结 MiT-B0 主干\n提取四尺度形状特征'),('方向分支','同一时刻的检偏观测\n经轻量适配器注入'),('法向细化','在切平面内修正方向\n再归一化为单位向量')],
          '报告图4-4｜SfPUEL 公开开发集上的局部细化模型。后续原生采样试验使用另一套双分支结构。',
          '图中四幅图是同一组方向观测的文件表示。外观告诉网络哪里是物体，方向差可能补充局部朝向。此处是公开开发集上带64宽法向头的版本，含冻结主干约509万参数。')
    image('输入对照','归一化方向差改善了单帧法向估计',
          '固定主干、法向头与训练预算，归一化 q/u 比直接输入四方向强度降低 2.706°。',
          'repr_qualitative.png',[('重复强度','24.499°\n保留相同外观信息'),('四方向强度','22.224°\n直接输入方向观测'),('归一化 q/u','19.519°\n三个种子均改善')],
          '报告表4-2、图4-1｜左图为固定样本，右侧为 SfPUEL 合成开发集组等权均值。',
          '这里是同一组观测换表示，不能解释成换相机的收益。进一步保留已经使用偏振的编码器，仅替换同容量的局部细化输入，Q/U比RGB再低约0.084度。两组试验基线不同，不叠加改善量。')

    slide = start('轻量化','单帧法向模型有多小、算得多快？',
                  '原生采样试验的双分支模型，完整参数量约为 DSINE 的 1/20.58。')
    metrics = [('整网参数（含冻结主干）',f'{params/1e6:.3f} M','DSINE：72.565 M'),
               ('模型段 · 每帧',f"{times['summary']['model']['mean_median']:.3f} ms",'含 MiT-B0 在线特征提取'),
               ('RAW 解码及网络',f"{times['summary']['raw_and_model']['mean_median']:.3f} ms",'从显存内线性计数开始')]
    assert round(ratio,2)==20.58
    for j,((label,value,desc),(color,fill)) in enumerate(zip(metrics,COLORS,strict=True)):
        p.add_metric_card(slide,.55+4.15*j,1.82,3.92,1.70,label,value,desc,accent=color,fill=fill)
    p.add_panel_title(slide,.58,3.94,12,'两套单帧网络各自的测量条件')
    for row,vals in enumerate([['模型 / 数据','网络输入','法向 MAE','参数量','模型段'],
            ['局部细化 / SfPUEL 开发集','512×512','19.432°','5.090 M','3.871 ms'],
            ['双分支 / 顶视仿真留出','612×512','3.536°','3.526 M','4.740 ms']]):
        y=4.48+.66*row
        p.add_box(slide,.57,y,12.17,.62,fill=[p.PURPLE_LIGHT,p.BLUE_LIGHT,p.GREEN_LIGHT][row],line=None,radius=False)
        for j,(t,x,w) in enumerate(zip(vals,[.7,4.95,7.08,9.23,10.95],[4.23,1.98,2.1,1.6,1.78],strict=True)):
            p.add_text(slide,x,y+.03,w,.55,t,size=18,bold=row==0 or j==2,color=p.INK)
    p.add_footer(slide,'报告表4-7、4-11｜两行硬件分别为 RTX 5090 D v2 和 5080。外部模型仅比较参数。')
    note('20.58来自DSINE的72564759个参数除以本组3525647个参数。后者含3319392个冻结主干参数与206255个其余参数。三组权重重载，batch 1，每种计时范围共9个分段，每段预热12次、同步计时60次。完整采集、传输、深度积分和显示仍待实测。外部精度保持和速度倍数需要同一协议。')

    image('采样与监督','同一光场下，采样密度和训练目标都很重要',
          '普通光下，将 DoFP 采样提高到 2448×2048，联合训练法向误差由 11.342° 降至 7.716°。',
          RESULTS/'单帧法向对照.png',[('原生采样 · 联合训练','RGB  7.767°\nDoFP  7.716°'),('原生采样 · 仅法向','RGB  3.391°\nDoFP  3.536°'),('同一 DoFP · 仅法向','强度  3.652°\n完整方向  3.536°')],
          '报告图4-8、表4-10｜正顶视采样对照，12 件留出、3 个种子。图示为独立展示件。',
          '原生RAW是指仿真采用LUCID名义采样，几何输出统一为612乘512。仅法向时，同一偏振相机加入方向特征后平均改善0.117度，但未稳定超过普通RGB。这里三类形状很规则，不能与公开复杂数据直接排名。')
    image('几何恢复','法向相同的两级踏面，高度可以不同',
          '斜视重建需把法向与标定射线、断层边界和尺度锚结合，才能计算工位高度。',
          'integration.png',[('已知条件','合成台阶 50 mm\n法向噪声 5°，3 个锚'),('中心射线局部平面','恢复级差 52.14 mm\n全域 RMSE 2.063 mm'),('拟执行的斜视验证','标定外参与支撑平面\n独立测量级差和覆盖率')],
          '报告表4-12、图4-9｜合成法向积分控制。每个不连通区域需要可靠尺度依据。',
          '绝对位置不是由局部朝向唯一确定的。这里用已知法向加噪，先隔离积分误差。斜视相机的轴向深度不等于工位高度，要通过外参把点投到台面法向上。52.14毫米是独立合成控制，不是网络或实机的测量精度。')

    p.slide_device(prs,layout,None)
    for shape in prs.slides[-1].shapes:
        if shape.has_text_frame:
            for para in shape.text_frame.paragraphs:
                for run in para.runs:
                    if run.text=='04 / 15': run.text='09 / 15'
                    if run.text.startswith('从装置建模出发'): run.text='斜视相机同时观察部分顶面与侧壁'
    note('三维重建使用斜视相机，极角和方位角均为45度。转台改变样件姿态；固定姿态后可以单独调整照明。画面来自结构模型，点击可播放。相机旁的标准环灯没有偏振片，独立斜灯负责源轴对照。')
    wide('装置预筛','先用投影找出样机可能漏看的表面',
         '同一台阶旋转到八个姿态，只有 TT03 和 TT07 满足每边至少 5% 的视场余量。',
         'v7_field_comparison.png',[('视场检查','球体 8 / 8，台阶 2 / 8\n合计 10 / 16 通过'),('定位风险','TT01 投影遮挡约 24.58%\n还需计入夹具和线缆'),('样机设计决策','复核工作距离、镜头和包络\n再固定可用测量区域')],
         '报告图4-14｜角度为转台姿态。绿色为达到视场要求的姿态，百分数为最小边距占比。',
         '80例求解通过只表示数值计算完成，不能据此验收视场。仿真在样机加工前就发现了受限姿态。后续要检查夹具和实际安装空间，并在固定可用范围后再评价算法。')
    image('重建进度','顶视试验定位误差，斜视工位检验级差',
          '单帧点云能辨认球冠，台阶仍有跨边平滑。下一步将斜视法向与独立扫描剖面对照。',
          'predicted_surfaces.png',[('已完成 · 顶视','按相机内参反投影\n检查参考与预测的偏差'),('发现的误差','台阶断层被平滑\n玻璃杯沿高度被低估'),('下一步 · 斜视','区分踏面、立面与遮挡\n比较已知锚与预测深度')],
          '报告图4-10｜早期顶视展示件，直接回归高度；正式三维验证采用第 9 页的斜视工位。',
          '这里沿用之前的单帧顶视探索，判断错误在哪里发生。点云展示使用预测前景，未用真值补点或尺度对齐。正式斜视实验将独立评价可见表面，不把转台八个姿态视为一次曝光。')
    image('照明扩展','固定物体，检验源偏振轴能改变哪些观测',
          '斜视玻璃球固定在 TT03。仅交换两灯偏振轴，积分线偏振度由 6.1% 变为 97.0%。',
          'v7_glass_comparison.png',[('固定相机与灯位','工件转台角为 135°\n双斜灯位置保持不变'),('比较第 2、4 行','灯 A、B：45° 与 135°\n交换为 135° 与 45°'),('装置用途','逐灯复核检偏响应\n筛选待验证的工作条件')],
          '报告图4-15｜Speos 四组源轴，共 20 次独立求解。通道响应变化仍要接受几何检验。',
          '这一页说明控制条件确实能改变到达相机的信号。每个检偏角独立求解，不能当成真实的交错RAW。若进一步解释方向信息的冗余，可在扩展试验中用Mueller矩阵分析线偏振可观测量。')

    slide=start('增量检验','增加灯态后，法向和高度是否一起改善？',
                '三种操作的结果不同。现有证据支持保留固定照明、单次曝光的工作方式。')
    for j,(t,x,w) in enumerate([('条件变化',.73,4),('法向 MAE',4.96,3.4),('高度 MAE',8.94,3.5)]):
        p.add_text(slide,x,1.9,w,.38,t,size=21,bold=True,color=p.PURPLE)
    for i,(title,a,b) in enumerate([('普通光 → 偏振光',('qu_L','U'),('qu_L','P')),
                                   ('隐藏 → 提供灯态',('qu_blind','balanced'),('qu_L','balanced')),
                                   ('单帧 → 静态四帧',('qu_L','balanced'),('K4_qu_L','balanced'))]):
        x,y = [light[k][state]['metrics'] for k,state in (a,b)]
        top = 2.5+i*.97
        p.add_box(slide,.58,top,12.16,.84,fill=COLORS[i][1],line=None)
        for j,(text,left) in enumerate([(title,.72),(f'{x[2]:.3f}° → {y[2]:.3f}°',4.94),
                                        (f'{x[0]:.3f} → {y[0]:.3f} mm',8.93)]):
            p.add_text(slide,left,top+.13,4.06 if j!=2 else 3.72,.55,text,size=21,bold=True,color=COLORS[i][0])
    p.add_text(slide,.67,5.69,12.0,.85,'四帧平均高度误差降低 0.340 mm，但法向误差增加，且需要静止和切灯。',
               size=21,bold=True,color=p.PURPLE_DARK)
    p.add_footer(slide,'表4-18、4-19、4-21｜192×160 顶视先导；后两行按两类光源等权，均为 DoFP。')
    note('第一行改变入射光，第二行只改变网络是否读入灯位、功率和偏振轴，第三行增加曝光次数。第二行法向略好但高度略差。普通RGB四帧高度也改善0.410毫米。因此可调装置有助于筛选条件，现阶段没有证据要求部署时增加这些输入。')
    wide('研究计划','在新工件上检验精度、覆盖与节拍',
         '重点验证斜视重建和外部模型的同条件比较。以独立工件和测量参考确定适用范围。',
         'geometry_schedule.png',[('单帧模型','同图、同设备测精度和速度\n固定可接受误差与覆盖率'),('三维可见面','对照独立扫描及接触测量\n检验曲面、级差和薄壁'),('装置与部署','确定可用视场和工作照明\n连续采集测量全链时延')],
         '报告第五章｜约 10° 是独立实物法向 MAE 目标；高度公差与节拍按工位需求另行验收。',
         '开题阶段已有单帧网络、模拟数据和工位预筛。后续先做同形异材和同轮廓异曲率，再以新工件锁定实机评价。参数量差异、法向精度与端到端时延将分别验收。')
    p.slide_thanks(prs,layout)
    note('本课题希望用一次曝光得到局部朝向和有尺度的可见形貌。已有结果说明了单帧轻量估计的可行性，也给出了需要验证的尺度与视场问题。请各位老师批评指正。')
    errors = p.validate_deck(prs)
    if errors: raise ValueError(errors)
    prs.save(OUT)
    print(OUT,len(prs.slides))


def check():
    prs = p.Presentation(OUT)
    assert not p.validate_deck(prs)
    with ZipFile(OUT) as z:
        assert z.testzip() is None
        for path in z.namelist():
            if path.endswith(('.xml','.rels')): ET.fromstring(z.read(path))
        assert [z.read(n) for n in z.namelist() if n.endswith('.mp4')] == [(p.IMAGE_DIR/'v7_upright.mp4').read_bytes()]
    pdf = OUT.with_suffix('.pdf')
    pages = subprocess.run([v.find_pdf_tool('pdftotext'),'-layout',str(pdf),'-'],capture_output=True,check=True).stdout.decode('utf8').strip().split('\f')
    assert len(pages)==15
    for i,(page,slide) in enumerate(zip(pages,prs.slides,strict=True),1):
        for shape in slide.shapes:
            if shape.has_text_frame:
                for line in shape.text.splitlines():
                    assert v.compact(line) in v.compact(page),(i,line)
    with tempfile.TemporaryDirectory(dir=v.TEMP) as temp:
        prefix=Path(temp)/'frame'
        subprocess.run([v.find_pdf_tool('pdftoppm'),'-png','-scale-to','1080',str(pdf),str(prefix)],check=True)
        sheet=Image.new('RGB',(1650,1650),'#EEEAF2')
        draw=ImageDraw.Draw(sheet)
        font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',17)
        for i in range(15):
            x,y=10+(i%3)*550,3+(i//3)*330
            draw.text((x,y),f'{i+1:02d}',font=font,fill='#511468')
            with Image.open(Path(temp)/f'frame-{i+1:02d}.png') as shot:
                sheet.paste(shot.resize((530,298),Image.Resampling.LANCZOS),(x,y+22))
        sheet.save(OUT.with_name(OUT.stem+'_预览.png'))
    print('Verified notes, timings, pages, editable text, embedded MP4 and all XML.')
    print(v.digest(OUT),v.digest(pdf))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    if parser.parse_args().check:
        check()
    else:
        build()
