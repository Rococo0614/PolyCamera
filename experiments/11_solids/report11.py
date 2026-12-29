"""Build the final run report and the two ablation tables only after all checks."""
from collect11 import *
def pct(x):return f'{x:.1%}' if np.isfinite(x) else '—'
def mm(x):return f'{x:.3f}' if np.isfinite(x) else '—'
def delta(x):return f'{100*x:+.1f}'
labels={'angle_all':'取消种子复核，按最小方向残差选灯','angle_kept':'固定光斑，只改用最小方向残差的灯','constant':'固定光斑和灯号，向周围复制轴向深度','original':'原流程，邻域复核和切平面'}
def comparisons():
    groups={k:[] for k in labels}
    for s in ORDER:
        r=load(ROOT/'results'/s/'controls.csv')
        assert len(r)==4 and set(x['mode'] for x in r)==set(labels)
        for item in r:groups[item['mode']].append(item)
    save(ROOT/'controls.csv',sum(groups.values(),[]))
    rows=[]
    for k,rec in groups.items():
        count=lambda name:sum(int(i[name]) for i in rec)
        avg=lambda name:np.nanmean([float(i[name]) for i in rec])
        rows.append(dict(mode=k,accepted=count('accepted'),anchor_ok1=count('anchor_ok1'),anchor_bad10=count('anchor_bad10'),miss=count('anchor_miss'),
            case_p95=avg('anchor_p95'),coverage=avg('coverage'),precision=avg('precision'),mean=avg('mean'),p95=avg('p95')))
    save(ROOT/'control_summary.csv',rows)
    return rows
def main():
    proof=json.loads((ROOT/'verification.json').read_text())
    summary,t=tally(ORDER)
    tests=comparisons()
    c=t['counts'];e=t['effect'];w=t['attribution'];t0=t['macro'];sen=t['sensitivity']
    by={q['case']:q for q in summary};st={r['stage']:r for r in t['pooled']}
    a=st['accepted'];b=st['same_spots_angle'];g=st['supported_grid']
    assert c['nonzero']==proof['nonzero'] and c['received']==proof['xmp_integrated'] and a['total']==tests[-1]['accepted']==w['kept']
    assert a['ok1']==tests[-1]['anchor_ok1']
    assert all(r['with_surface']==len(ORDER) for r in t0)
    assert np.allclose([tests[-1]['mean'],tests[-1]['p95']],[t0[-1]['mean'],t0[-1]['mean_case_p95']])
    cmp1=sum(x['coverage14']>x['coverage12']+1e-9 for x in summary)
    cmp2=sum(x['p9514']<x['p9512']-1e-9 for x in summary)
    table='\n'.join(f"| [{r['object_cn']}](viewer.html#{r['case']}) | {r['views_with_faces']} | [{r['accepted']:,}](results/{r['case']}/anchors.csv) | {pct(r['anchor_ok1'])} | {mm(r['anchor_p95'])} | {pct(r['coverage12'])} | {pct(r['coverage14'])} | {pct(r['precision14'])} | {mm(r['mean14'])} | {mm(r['p9514'])} | [面片](results/{r['case']}/surface.ply) |" for r in summary)
    macro='\n'.join(f"| {label} | {pct(r['coverage'])} | {pct(r['precision'])} | {pct(r['top'])} | {mm(r['mean'])} | {mm(r['mean_case_p95'])} | {mm(r['median_case_p95'])} |" for r,label in zip(t0,['水平 12 个','再加斜上 45°','再加正上方']))
    controls='\n'.join(f"| {labels[r['mode']]} | {r['accepted']:,} | {r['anchor_bad10']:,} | {pct(r['coverage'])} | {pct(r['precision'])} | {mm(r['mean'])} | {mm(r['p95'])} |" for r in tests)
    footprint=[r for r in load(ROOT/'footprint.csv') if r['shape']=='pooled']
    distance='\n'.join(f"| {label} | {int(r['paired']):,} | {int(r['good_anchor']):,} | {int(r['good_to_bad']):,} | {pct(frac(int(r['good_to_bad']),int(r['good_anchor'])))} | {mm(float(r['output_p95']))} |" for label,r in zip(['≤ 20','20 到 40','40 到 60','60 到 80','> 80','总计'],footprint))
    title='20 个实心透明样件的多视角偏振重建'
    report=f"""# {title}

[逐个旋转、点选高光](viewer.html) · [跟算兔子高光](spot.html) · [高光和深度的关系](mechanism.md) · [逐件数据](summary.csv) · [图册上册](atlas1.png) · [图册下册](atlas2.png)

2026-12-28　|　Speos 2026 R1 Direct　|　同轴单屏，水平 12 个机位、斜上 45° 一个、正上方一个　|　未运行或训练神经网络

**测到一个高光与重建整个物体是两项检验。** 全部保留高光的斜距绝对误差中位数为 **{a['med']:.3f} mm**，P95 为 **{a['p95']:.3f} mm**，{a['ok1']:,} / {a['total']:,} 在 1 mm 内。对 20 个场景分别计算后等权平均，14 机位的 GT 毫米覆盖率为 **{pct(t0[-1]['coverage'])}**，双向平均表面距离为 **{t0[-1]['mean']:.3f} mm**。每件的双向 P95 见下表。底部保留原始观测，主评分排除近似接触底区。

![六件样件的实际三角面片与 GT 上的缺口](overview.png)

## 1　高光如何变成表面

**先测亮斑，再让空间关系选择灯号。** 在每帧原生 Stokes 图中找连通亮斑，按强度算质心，对每个亮斑先加总 I、Q、U 再算线偏振度与方向角。像素确定视线，方向角将该帧的 30 盏灯限制到一条窄带。已知折射率 1.49 时，以单次前反射的 Fresnel 关系求入射角的低角解。每盏候选灯都能给出一个三维点和法向。邻域的深度与法向支持决定保留哪一个候选。没有足够证据、或多个候选同时通过时放弃这个亮斑。

**距离和深度可以彼此换算。** 斜距 d 沿像素视线，轴向深度 Z 沿相机光轴，两者相差视线与光轴夹角的余弦因子。它们来自同一个观测。在每个视角内部，程序再用其他曝光的深度中位数复核，必要时用跨帧法向和局部平面一致性救回候选。这一步可以改变接受哪些点，保留的光学距离不做平均或改写。

**只有灯号确定，才知道这条视线上的哪一点可以作为表面支撑。** 转姿兔子第 1 个机位第 2 帧的高光，假设 41 号灯会得到 298.162 mm，假设 60 号灯则为 329.935 mm。方向角残差稍小的是 41 号，空间支持分别只有 1 个和 38 个。程序选用 60 号。事后对照 GT 的首交点斜距 329.992 mm。这个例子只说明几何歧义，未验证真实光路唯一性。[两像素原始记录](spot.csv) · [候选灯与切平面计算](spot.html)

**周围网格的深度还依赖法向。** 每个保留高光提供一个局部切平面。在邻近像素射线上求各个平面的交点，用距离加权中位数取深度。80 像素内至少 3 个不同灯号的预测需和中位数相差不超过 1 mm。一个高光可以参与很多次投票，只有部分位置最终取到它的预测。网格点数无法当作独立测距次数。不同机位使用已知位姿直接叠合。没有用完成的表面反向重定位亮斑、修改偏振度或调整相机位姿。

## 2　逐件结果

每行包含 14 个计划机位，成面数只计产生有效三角形的机位。各高光和网格的斜距误差在本机位按该像素到 CAD 首交点计算。表中“高光达标”指全部保留高光中绝对误差不超过 1 mm 的比例。覆盖按 GT 到最近重建三角形不超过 1 mm 的参考面积计算，面片达标按反方向的重建面积计算。平均和 P95 采用这两个面积分布等权合并后的距离，单位均为 mm。表面指标与同像素斜距是不同的量。

| 样件 | 成面数 | 高光数 | 高光达标 | 高光 P95 | 水平覆盖 | 14 机位覆盖 | 面片达标 | 双向平均 | 双向 P95 | 14 机位 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
{table}

[逐视角记录](views.csv) · [逐帧发射和接收](jobs.csv) · [所有区域与方向](surface.csv) · [分阶段斜距](stages.csv)

这 20 个场景来自实验 07 和 08 的主组，包括转姿、尺寸和轮廓变体，不能当作 20 个独立几何类别。圆环为实心材料形成的通孔，不含夹层。没有包含 08 中另做的四个平板台阶专项场景。

## 3　斜上和正上方补到了什么

| 拍摄方案 | GT 覆盖 | 面片达标 | 向上表面覆盖 | 双向平均 mm | 逐件 P95 的均值 mm | 逐件 P95 的中位数 mm |
|---|---:|---:|---:|---:|---:|---:|
{macro}

相对水平一圈，补拍使 {cmp1} 个场景的 GT 覆盖增加，{cmp2} 个场景的双向 P95 降低。保留既有面片时，GT 到面片的最近距离只能不变或降低。但新加入的面片也可能是错的，反方向的偏差会变大。向上表面指法线与竖直向上夹角小于 45° 的区域。[逐件逐方案对照](surface.csv)

## 4　选灯和法向分别改变了什么

主流程输出先锁定，再做三种独立对照。下表前两列计数按所有样件合并，覆盖和表面误差按 20 个场景等权，最后一列为各场景双向 P95 的平均值。所有对照都保留后续三灯支持和相邻网格连面条件。

| 对照 | 保留高光 | 斜距偏差 > 10 mm | GT 覆盖 | 面片达标 | 双向平均 mm | 逐件 P95 均值 mm |
|---|---:|---:|---:|---:|---:|---:|
{controls}

**更准确的灯号关联没有稳定地改善整件表面。** 相对第 1 行，主流程在全部 20 个场景都减少了超过 10 mm 的误测，但双向平均距离只有 12 件减小，8 件增大。逐件双向 P95 恰好 10 件减小、10 件增大。按场景等权，双向平均距离从 1.340 增至 1.440 mm。对照第 3 行，使用法向做局部切平面外推则在 20 件上都提高了覆盖并降低了双向平均距离。当前最值得保留的是局部法向，最需要复查的是哪些亮斑被合并、哪些点被拒绝，以及一个点能可靠地向外推多远。

- **选灯时的反馈。** 第 1 行让每个有可行灯号的光斑直接取最小角残差的候选，去掉唯一种子的邻域复核，从头执行同样的去重和跨帧筛点，保留点集会改变。第 2 行只在主流程最终留下的 {a['total']:,} 个光斑上重选灯号，按新灯号更新距离和法向，允许三灯支持区改变。它回答同一批光斑上的问题，不能评价检出率。
- **复核的代价。** 对倾斜台阶，从第 1 行改回主流程后，超过 10 mm 的测点从 43 个降至 6 个，但 1 mm 内的正确点也从 237 个降至 172 个。GT 毫米覆盖从 31.3% 降至 22.9%，双向 P95 从 8.98 增至 11.52 mm。当前规则在这件样品上牺牲了覆盖。
- **同点结果。** 第 2 行与主流程相比，共有 {e['changed']:,} 个灯号不同。引入邻域复核后，其中 {e['better']:,} 个点的绝对误差减小超过 0.1 mm，{e['worse']:,} 个点增大超过 0.1 mm。合并全部保留光斑，斜距 P95 从 {b['p95']:.3f} 降到 {a['p95']:.3f} mm，超过 10 mm 的从 {b['bad10']:,} 个变为 {a['bad10']:,} 个。
- **传到网格。** 只比较两个分支都通过三灯支持且命中 GT 的 {e['grid_shared_hits']:,} 个网格位置，同像素斜距 P95 从 {e['grid_p95_a']:.3f} 变为 {e['grid_p95_b']:.3f} mm。改善超过 0.1 mm 的有 {e['grid_better']:,} 个，反向变化的有 {e['grid_worse']:,} 个。部分误测点原本就很少成为加权中位数的取值来源。换灯也会改变法向、投票和可输出区域，单点改善未必等比例传到成面效果。
- **切平面的贡献。** 第 3 行保留主流程的全部光斑、灯号和距离，把每个平面改成与像面平行，其余投票方式不变。转姿兔子从这个对照恢复到原切平面后，GT 毫米覆盖从 79.7% 提高至 89.3%，双向平均距离从 0.817 降至 0.533 mm。斜面更需要法向来预测周围高度。结论随物体和评价指标而变。
- **测量灵敏度。** 固定已选灯号，对每一个保留点单独施加小扰动。u 加 0.1 像素、v 加 0.1 像素、DoLP 加 0.001 后的斜距改变量绝对值中位数分别为 {sen['u+.1']['med']:.4f}、{sen['v+.1']['med']:.4f}、{sen['rho+.001']['med']:.4f} mm。这些数值只反映局部敏感性，未加入真实噪声，未重新选灯。

[逐件对照](controls.csv) · [合并斜距](pooled_stages.csv) · [同位置结果](propagation.csv) · [对照代码](controls11.py)

## 5　从单个高光到一片网格，误差在哪里变大

逐个复算加权中位数取值来源，与保存的轴向深度在 0.00000001 mm 内一致。{w['kept']:,} 个高光中有 {w['unused']:,} 个从未成为输出中位数的来源，仍可能提供过一致性支持。共 {w['patches']:,} 个三灯支持网格点，其中 {w['missing_patch']:,} 条射线落在 GT 外。把未命中计为不达标时，全体网格有 {pct(g['ok1']/g['total'])} 在 1 mm 内。下表仅计源高光和目标射线均命中 GT 的位置。

| 距提供中位数的高光，像素 | 可比网格数 | 其中源高光 ≤ 1 mm | 源达标但网格失准 | 源达标后的失准率 | 网格斜距 P95 mm |
|---|---:|---:|---:|---:|---:|
{distance}

原规则只限制支持票在 80 像素内。给出中位数的那一票有时更远，因此表中保留 > 80 的分组。同一高光可贡献多个相关网格点，边缘、曲率和采样密度也随距离变化。以上分组不能单独证明缩小半径就能提升整件效果。

转姿兔子的 60 号高光是一个具体例子。它的测距偏差为 −0.057 mm。[距高光 11.67 像素的网格点](viewer.html#bunny2/2976)偏差为 −0.136 mm，[距它 42.62 像素的网格点](viewer.html#bunny2/3590)偏差为 −2.602 mm。共 [58 个网格位置](spot_region.csv)取用了这个高光的预测，其中 23 条射线没有命中 GT。没有轮廓限制时，数个切平面可能共同延伸到物体之外。

固定像素、已估法向和中位数来源，记 K 为输出斜距除以源点斜距，则输出带符号误差可精确写为 K 乘源点误差，加上 K 乘源点 GT 斜距与目标 GT 斜距之差。后项包含曲率、法向误差、跨边缘外推和可见性变化。二者相关且可能抵消，不能相加各自的 P95。[来源追踪](winner11.py) · [逐件统计](attribution.csv) · [外推距离分组](footprint.csv)

## 6　三类失效需要区分

1. **平板前后反光粘连。** 8 mm 平板的水平 0° 视角中，64 个保留高光有 54 个连通区同时覆盖前、后两种理论反射位置，斜距中位偏深 4.332 mm。另 10 个只覆盖前反射范围，中位偏差 −0.005 mm。几何相容性由已知平板事后计算，未作为解码输入。[原始像素和推导](mechanism.md)
2. **圆柱顶面缺少跨帧证据。** 正上方的 60 个亮斑去重后剩 30 个候选，全部来自第 1 帧，其余帧没有独立深度可复核。这一面完全没有输出。三级台阶正上方还保留了 3 个高光，但没有网格位置通过三灯支持。平面不一定比连续曲面更容易。
3. **正确高光也会推错邻域。** 转姿兔子有 57,526 个网格点所用源高光在 1 mm 内，自身却超出 1 mm。反过来，多个错误测点也可能相互支持。[在三维图中点选检查](viewer.html#bunny2)

![平板上两层反射合为一个质心](plate.png)

## 7　数据边界与复核

- **运行规模。** 280 个样件机位组合，2,800 个计划曝光。{proof['empty']:,} 帧在正向重要性采样时没有发射方向，未启动求解。获得 {c['native']:,} 份原生 XMP，其中新增 {c['new_xmp']:,} 份，另 {c['native']-c['new_xmp']:,} 份从旧实验重读。{proof['zero']} 份积分为零，{proof['nonzero']:,} 份非零。{c['state'].get('patch',0)} 个机位有三角面片。没有用理论数据补空帧。[逐帧原始文件索引与摘要](evidence.csv)
- **光路。** 相机距标称中心 350 mm，焦距 4760 px，原图中心裁区 1184 × 1184。单块 240 × 160 mm 面板在相机前 250 mm，同轴孔半径 32 mm。每帧 30 个直径 1 mm 的非偏振发光区，10 帧共 300 个灯位，550 nm。空气折射率 1，均匀实心材料折射率 1.49。每 30° 取水平一帧组，仰角 +45° 与 +90° 各一个机位，方位均取 0°。未用仰拍。[灯表](../07_reconstruction/panel.csv)
- **独立性。** [发射采样](../07_reconstruction/emit.py)从相机像素逆向枚举能连到发光区的方向，再将偏振配对的光线交给 Speos Direct。CAD 仅用于生成正向输入和锁定结果后的评价。解码只用检测图、曝光、采样归一化和装置标定。无法由此推出真实相机全场的发现概率或硬件精度。未加入转台位姿误差、支架遮挡、微偏振阵列的读出和去马赛克误差。没有 RGB 网络推理、训练、微调、跨视角优化或填洞。
- **原生检查。** 共发射 {c['emitted']:,} 条，Speos 报告光线错误 {c['ray_errors']:,} 条，占 {c['ray_errors']/c['emitted']:.4%}。XMP 像素计数与内嵌积分数一致，总强度和求解报告通量一致。另有 {proof['files_different']} 帧的接收光线文件记录数与 XMP 积分数不完全相同，合计相差 {proof['extra_records']:,} 条，单帧最大相差 {proof['max_discrepancy']} 条。未确定差异的具体来源。测距仅采用 XMP 中实际积分的 Stokes 图。[核验](verification.json)
- **面片和底区。** 已知刚性变换配准，各视角内相邻网格深度跨度不超过 1 mm 才连三角形。视角间面片重叠保留，不焊接、不封口，重复表面会计入输出面积。排除的底区由 GT 最低点起，在法线与竖直向下夹角小于 45° 的表面上取连通区域。曲面底部可能排除较大区域，逐件面积占比见 [summary.csv](summary.csv) 的 excluded_gt。含底对照保存在 [surface.csv](surface.csv) 的 whole_coverage 和 whole_precision。未使用实物蓝激光扫描作 GT。
- **采样。** 每件 GT 按面积抽 200,000 个表面点。输出的水平 12 机位合计抽 200,000 点，每个有面片的上方机位另抽 50,000 点，按该组总面积除以样本数加权。每点取到对方三角形的最近欧氏距离。两个方向各占一半的分布上计算均值和 P95。微小差异受面积抽样影响。无 GT 首交点的观测单列，不进入斜距分位数。
- **文件。** 各样件在 [results](results) 下保存 anchors.ply、surface.ply、anchors.csv、views.csv、locked.json 和逐项评分。PLY 坐标单位 mm，原点为装置标称中心，轴沿第一个视角的右、上、朝向相机。view 为 0 到 13。三维页位置按 0.01 mm 量化，仅影响显示。40 份 PLY 逐项回读，全部 280 个机位的解码文件与锁定摘要一致。

[运行步骤与文件定义](RUN.md) · [评分代码](evaluate11.py) · [原生解码代码](decode11.py) · [数值汇总](totals.json)
"""
    (ROOT/'README.md').write_text(report,encoding='utf8')
    print(t0);print(tests)
if __name__=='__main__':main()
