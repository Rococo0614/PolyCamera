"""Build the 15-slide controlled experiment edition from the existing v3 cover and rig."""
import json

import make_opening_presentation_v3 as p

OUT = p.ROOT/'开题汇报_15页_对照实验版.pptx'
RESULTS = json.loads((p.ROOT/'dofp_geometry/summary.json').read_text(encoding='utf-8'))
DATA = RESULTS['summary']
COLORS = [(p.BLUE,p.BLUE_LIGHT),(p.GREEN,p.GREEN_LIGHT),(p.PURPLE,p.PURPLE_LIGHT)]


def h(key,light='balanced'):
    return DATA[key][light]['metrics'][0]


def comparison(prs,layout,section,title,summary,figure,points,footer,note):
    slide=p.new_slide(prs,layout)
    p.add_header(slide,len(prs.slides),section,title,summary)
    p.add_picture_contain(slide,p.IMAGE_DIR/figure,.55,1.64,8.57,5.14)
    for j,((heading,body),(accent,fill)) in enumerate(zip(points,COLORS,strict=True)):
        p.add_status_card(slide,9.31,1.77+j*1.68,3.48,1.55,heading,body,accent=accent,fill=fill)
    p.add_footer(slide,footer)
    slide.notes_slide.notes_text_frame.text=note


def main():
    if not p.DEFAULT_OUTPUT.is_file():
        p.build(p.DEFAULT_TEMPLATE,p.DEFAULT_OUTPUT)
    prs=p.Presentation(p.DEFAULT_OUTPUT)
    if len(prs.slides)!=15:
        raise ValueError('Expected the lighting and fusion edition')
    # Retain pages 1–5 with embedded media. Rebuild everything after Speos.
    ids=prs.slides._sldIdLst
    for item in list(ids)[5:]:
        prs.part.drop_rel(item.rId)
        ids.remove(item)
    layout=p.blank_layout(prs)
    comparison(prs,layout,'普通光对照','只有普通光和 RGB，能看到什么？',
               '即使移除光源偏振片和相机检偏阵列，改变照明方向也能移动阴影与高光。',
               'ordinary_rgb.png',[
                   ('功率 0.5 → 2 倍','台阶踏面平均亮度\n19.06 → 76.23 DN'),
                   ('方位 0° → 90°','球面高光由右移到上方\n台阶阴影改变方向'),
                   ('倾角 30° → 60°','台阶踏面平均亮度\n65.46 → 16.13 DN')],
               '图4-4｜Windows · Mitsuba 光谱模拟。正顶视、单盏普通面光源、同曝光，统一显示映射。',
               '先看最简单的反例。即使没有偏振控制，改变照明也能明显改变结果。因此，看到亮度差和高光迁移，并不能说明偏振提高了几何精度。')
    comparison(prs,layout,'交叉对照','分别更换光源和相机，分清两种偏振效应',
               '同一入瞳光场分别生成 Bayer 与 DoFP 图像。普通光经物体反射后，也能产生偏振。',
               'camera_cross.png',[
                   ('普通光｜球面选区','RGB 亮度 1011.60 DN\nDoFP 的 q 为 −0.280'),
                   ('源轴 45° → 135°','RGB 亮度变化很小\nu 从 +0.954 到 −0.955'),
                   ('待检验的问题','方向变化能否降低\n独立样件的高度误差？')],
               '图4-5｜u 为有符号偏振分量，红正蓝负，深灰为低信号或裁剪。读数为局部示例。',
               '第一个对照比较普通光下两种相机。第二个对照只转光源偏振轴。保持透射功率一致并分别读取普通RGB与DoFP响应。相机测出方向差之后，还要用几何参考判断这些差异是否有用。')
    p.illustrated_slide(prs,layout,'实际网络','每帧单独编码外观、偏振与光源条件',
        'Windows 生成模拟 RAW 和几何参考；WSL 用冻结的 MiT-B0 主干训练双分支和恢复头。',
        'conditional_encoder.png',[
            ('训练划分','36件训练、6件开发\n12件留出测试，另3件展示'),
            ('照明组','4个灯位 × 3种源状态\n× 3档功率，逐工件分组'),
            ('训练预算','14种单帧、3种四帧模型\n各3个种子，每次500步')],
        '图3-6｜几何、掩膜和工件身份不作为模型输入。单帧预测与静态四帧融合分别报告。')
    prs.slides[-1].notes_slide.notes_text_frame.text='一帧输入先恢复三通道外观，另一支读取各色带的归一化偏振分量、偏振度和有效性。灯态编码七个量：方向、对数功率、偏振标记及轴角的双角编码。配对损失在两次独立预测后计算。四帧模式另行训练，先在相同空间位置汇合条件特征，再解码。'
    slide=p.new_slide(prs,layout)
    p.add_header(slide,9,'重建结果','普通光下的 DoFP 有潜力，主动偏振未进一步改善',
                 '比较同一批留出实例的单帧高度 MAE。横向换相机，纵向换光源，数值越小越好。')
    for j,(model,title) in enumerate([('RGB_L','普通 RGB'),('qu_L','DoFP 双分支')]):
        x=2.17+3.03*j
        p.add_text(slide,x,1.87,2.92,.44,title,size=22,bold=True,color=p.INK,align=p.PP_ALIGN.CENTER)
        for i,light in enumerate(('U','P')):
            y=2.55+1.39*i
            if not j:p.add_text(slide,.54,y+.36,1.6,.45,['普通光','偏振光'][i],size=21,bold=True)
            color,fill=COLORS[j]
            p.add_box(slide,x,y,2.9,1.22,fill=fill,line=None)
            p.add_text(slide,x,y+.21,2.9,.75,f'{h(model,light):.3f} mm',size=25,bold=True,color=color,align=p.PP_ALIGN.CENTER)
    p.add_status_card(slide,8.55,1.9,4.22,1.53,'只换接收系统',
        '普通光下平均改善 0.320 mm\n对象区间跨零，仍有不确定性',accent=p.BLUE,fill=p.BLUE_LIGHT)
    p.add_status_card(slide,8.55,3.65,4.22,1.53,'仅给 DoFP 换偏振光源',
        '平均误差增加 0.116 mm\n未见主动偏振的稳定收益',accent=p.RED,fill=p.RED_LIGHT)
    p.add_box(slide,.55,5.65,12.23,.95,fill=p.PURPLE_LIGHT,line=None)
    p.add_text(slide,.76,5.73,11.81,.73,'普通光下各自用开发集选灯：RGB 4.031 mm，DoFP 4.039 mm。',size=22,bold=True,color=p.PURPLE_DARK,align=p.PP_ALIGN.CENTER)
    p.add_footer(slide,'表4-7｜表内按全部预设灯位与功率平均；下方为各自从12个候选中选一个配置的探索性复核。')
    slide.notes_slide.notes_text_frame.text='两种传感器都使用已知灯态。在全条件平均下，DoFP有一定优势，但对象间变化较大。允许两套方案各自用开发集选普通灯后，RGB选了半功率，DoFP选了单位功率，两者留出误差很接近。选灯复核是补充分析，需要用新对象复验。'
    comparison(prs,layout,'软件消融','固定同一帧，方向特征是否比强度更有用？',
        '同一 DoFP 输入从重复强度换成归一化偏振组合后，12个对象中有10个高度误差下降。',
        'paired_height_effects.png',[
            ('前处理｜高度 MAE','4.434 → 4.230 mm\n平均改善 0.205 mm'),
            ('已知灯态与隐藏灯态','4.230 与 4.203 mm\n单帧没有稳定优势'),
            ('融合方式','早期拼接 4.138 mm\n门控双分支 4.230 mm')],
        '表4-8、图4-10｜95%区间按对象分层重采样。图中正值为误差降低，未校正多重比较。',
        '测量信息的对照使用同一传感器。输入还包括偏振度和有效标记，所以不能把全部改善归给归一化。固定网络后打乱灯态时误差上升，说明模型确实读取了条件；但隐去灯态重新训练后并未落后。')
    p.illustrated_slide(prs,layout,'物理引导','辅助头改善高度，物理约束未同步改善法向',
        '每帧拟合自己的方向强度，跨灯态只约束共同可靠点的法向。高度头直接预测台面相对高度。',
        'paired_normal_training.png',[
            ('加入法向与边界监督','高度 4.453 → 4.230 mm\n边缘 5.951 → 5.699 mm'),
            ('仅再加配对约束','高度 4.250 mm\n未优于双分支参照'),
            ('联合加入物理与配对','高度降至 4.182 mm\n法向误差升至 9.902°')],
        '表4-9｜图示为配对监督原则；本轮以直接高度头反投影，透视积分为另一路对照。')
    prs.slides[-1].notes_slide.notes_text_frame.text='训练时测量项由Stokes预测四方向光强。几何项检查法向与相邻表面切向是否正交。两项联合与跨灯态监督只使高度小幅改善，法向误差反而上升。台阶处不能强制跨断层平滑。'
    comparison(prs,layout,'三维展示','预测点云能恢复球冠，但台阶仍被平滑',
        '左列是独立几何参考，其余三列为单帧预测。每个模型只显示自己预测的前景。',
        'predicted_surfaces.png',[
            ('台阶','阶梯被抹成斜坡\n高处有明显高估'),('亚克力球','可辨认球冠形状\n边缘曲率仍有偏差'),
            ('玻璃杯','杯底与杯沿可以区分\n杯沿高度仍偏低')],
        '图4-8｜固定展示样件，种子601。可打开配套“三维重建演示.html”旋转点云、切换光源与模型。',
        '模拟透明材料的参考是相机射线遇到的第一个界面。这里没有用参考深度对预测做缩放或补点。三件展示样品均不计入十二件的平均结果，展示了球面、断层和薄壁的不同困难。')
    p.illustrated_slide(prs,layout,'帧数对照','普通 RGB 增加照明帧数，同样能改善高度估计',
        '以下剖面显示单帧的误差位置。下方比较留出样件的单帧与四帧平均高度误差。',
        'predicted_profiles.png',[
            ('普通 RGB ＋ 灯态','1帧 4.555 mm\n4帧 4.145 mm'),
            ('DoFP ＋ 灯态','1帧 4.230 mm\n4帧 3.890 mm'),
            ('四帧 DoFP','隐藏灯态 3.970 mm\n已知灯态 3.890 mm')],
        '图4-9、表4-10｜普通光与偏振光等权。四帧需静止、切灯及额外曝光，不计入单曝光性能。')
    prs.slides[-1].notes_slide.notes_text_frame.text='四帧按相同功率选四个方向，在同一视角融合。两种接收系统的高度误差都下降，法向却有退化。若任务允许额外拍摄，应将多帧普通光加RGB作为基线，而不能把所有改善都归于偏振。'
    p.slide_plan(prs,layout)
    p.slide_thanks(prs,layout)
    prs.slides[-1].notes_slide.notes_text_frame.text='当前先导数据支持继续研究同帧偏振信息和辅助头。是否必须增加源偏振与复杂融合，下一步用新材料、独立扫描和同预算选灯检验。谢谢各位老师。'
    errors=p.validate_deck(prs)
    if errors:raise ValueError(errors)
    prs.save(OUT)
    print(OUT,len(prs.slides))


if __name__=='__main__':main()
