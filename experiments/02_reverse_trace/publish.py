"""Produce a Chinese design report from an immutable numerical run."""
from diagnostics import *
from figures import render,decision_plot,native_figure,NAMES

def table(head,rows):
    return '\n'.join(['| '+' | '.join(map(str,line))+' |' for line in [head,['---']*len(head),*rows]])
def f2(n):return f'{float(n):.2f}'
def f3(n):return f'{float(n):.3f}'
def triple(r,k):return '('+', '.join(f'{float(r[k+"_"+i]):.3f}' for i in 'xyz')+')'
def optics_text(out,frames,spots,pol):
    if not frames:return '本次未获得可回读的原生图。请检查 [求解日志](solver.log)。几何结果不计作光学信号。'
    rows=[];power=[]
    for r in frames:
        tag=r['group'];k=r['id']
        req={'full55':16,'scan':128,'retry':1024,'new1024':1024,'new2048':2048}[tag]
        cc=[t for t in spots if t['id']==k and t['group']==tag]
        near=min(cc,key=lambda u:u['front_delta']) if cc else None
        rows.append([k,tag,str(req)+' / '+r['passes'],len(cc),f3(cc[0]['front_delta']) if cc else '空帧',
                     f3(near['front_delta']) if near else '—',near['rank'] if near else '—',r['error_pct']])
        if tag.startswith('new'):power.append(r)
    new=[r for r in power if r['group']=='new1024']
    multi=[r['id'] for r in new if int(r['candidates'])>1]
    sample=[s for s in spots if s['id']=='101' and s['group']=='new1024']
    message=''
    if [s['nearest_chords'] for s in sample]==[2,2,0] and all(s['matched_1px'] for s in sample):
        message=f"101 号的两个强斑与球内两段弦、一次内反射的两条路径分别相差 {f3(sample[0]['nearest_delta'])} 和 {f3(sample[1]['nearest_delta'])} px。第三个候选与前反射相差 {f3(sample[2]['front_delta'])} px。用最强斑会错 {f2(sample[0]['front_delta'])} px。"
    rest='、'.join(r['id']+' 号第 '+r['rank']+' 斑' for r in spots if not r['matched_1px']) or '无'
    report=f"""
![原生光斑及参考位置](native_peaks.png)

**原生求解范围**　只验证无遮挡 PMMA 球与小圆片。复用实验 01 的 55、6、56 号，原路径记录在 [frames.csv](native/frames.csv)。新增 101 和 102 号在 290 mm、(β, φ) = (20°, 180°) 和 (80°, 0°)，103 至 106 号依次在 200 mm 的 A、B、C、D。每个中心均在原灯带外。本轮没有对整块屏、机架或复杂件做 Speos 信号仿真。

Speos 261 和 PySpeos 0.10.0。球半径 40 mm，折射率 1.49，光学抛光、无吸收、无色散。直径 1 mm 圆片朝 O，黑背，1 W 余弦发射。Inverse 使用 549、550、551 nm 的 0、1、0 采样谱，传感器 540、550、560 nm，检查两侧通道为零。针孔中心、像面基向量和灯坐标对照 [输入记录](native/settings.json)。虚拟像距 175 mm，采样间距 0.0367647 mm，等效 4760 px。原图底行先存，翻转后对所有非零像素做八邻域分组和辐亮度加权质心，按积分信号降序存档。全图以外的帧使用包含整个球投影的 1184² 裁切，恢复坐标加 (632,432)。

**先检出、后评分**　CPU 全图 16 次与 GPU 128 次用 7 级球网格。GPU 1024 次起用 8 级。表中 passes 前者为设置，后者为 HTML 记录。误差列单位 px，最近候选仅做事后比较。最后一列为求解器报告的错误光线比例，含体积传播及交互次数超限，不能解释为像素误差。

{table(['灯号','组','passes','候选数','最强斑偏差','最近偏差','最近斑排名','错误光线 %'],rows)}

6 号在 128 次时空帧，1024 次并加密网格后检出，两个因素同时改变。56 号低档有远处强斑。新增 {len(new)} 帧中有 {len(multi)} 帧多峰（{'、'.join(multi) or '无'}）。{message}用实验 01 的独立解析程序逐斑核对前反射及最多八段内部弦，1 px 内无对应的有 {rest}。仅位置接近不能断定传播次序，也不能排除同一斑内混叠。见 [所有实测候选](native/candidates.csv)、[解析路径](native/analytic_paths.csv)、[逐峰核对](native/path_scores.csv)。

"""
    if not pol:return report+'没有可用的原生偏振记录。保留辐亮度结果，DoLP 待验证。'
    air=[r for r in pol if r['role']=='air']
    rev=[r for r in pol if r['role']=='reverse']
    if not air or not rev:return report+'偏振对照不完整，未给出距离判断。'
    solutions=read(out/'native/solution_scores.csv')
    ptab=table(['灯号','圆内光线数','原生 DoLP','解析 DoLP','偏差'],
        [[r['id'],r['region_count'],f"{float(r['rho']):.7f}",f"{float(r['rho_ref']):.7f}",f"{float(r['delta_rho']):+.2e}"] for r in rev])
    stab=table(['灯号','低角 mm','高角 mm','正解数','评分真值 mm','唯一正解有符号误差 mm'],
        [[r['id'],f3(r['low_mm']),f3(r['high_mm']),r['positive_solutions'],f3(r['front_truth_mm']),
          f"{float(r['signed_error_mm']):+.4f}" if r.get('signed_error_mm') else '保留歧义'] for r in solutions])
    return report+f"""
### 单峰的独立偏振复核

仅对新增单峰，从实测质心周围 3×3 px 反向发射 32,768 对同方向等能量反旋圆偏振光，550 nm。逐对检查 [输入光线](native/inputs/)，在空气对照接收面先非相干求和 Stokes，最大 DoLP 为 {max(float(r['rho']) for r in air):.2e}，最大 |S3/S0| 为 {max(abs(float(r['circular_ratio'])) for r in air):.2e}。求解器实际发射数与文件记录数略有差异，详见 [polar.csv](native/polar.csv)。球体互易求解在原灯面位置用 32² 格接收，按格心选择 1 mm 圆内区域，整区求和后计算 hypot(S1,S2)/S0。使用 XMP 分量，RAY 独立核对计数和功率。辐亮度图只提供位置。

{ptab}

**交叉核对**　只用灯坐标、相机、原生质心、互易 DoLP 和折射率求两支斜距。仅保留唯一正值，然后比对解析前反射距离。见 [未评分解](native/independent_solutions.csv) 和 [独立评分](native/solution_scores.csv)。

{stab}

这项对照把 Inverse 的质心与同一局部光束的互易偏振合用。光路可逆、分离的单次反射、圆片积分和偏振参考轴是解释前提。它不提供相机端逐像素 Stokes 实测，也不代表多峰灯位、真实屏幕、DoFP 采样或重复装夹精度。已保留空帧、原生 XMP、RAY、HTML、[运行日志](solver.log) 及 [原生目录](native/)。
"""

def publish(out,plots=True):
    rows=read(out/'summary.csv')
    index={(r['shape'],r['layout']):r for r in rows if r['scale']=='1'}
    rank={r['layout']:r for r in read(out/'ranking.csv')}
    layout=read(out/'layouts.csv')
    cfg_run=json.loads((out/'run.json').read_text(encoding='utf8'))['configuration']
    assert cfg_run==cfg,'Reopen this run with its original config.json'
    frames,spots,pol=analyse_native(out)
    sweep,pairs,exclusions=check_mechanics(out)
    if plots:render(out,index)
    decision_plot(out,index)
    if frames:native_figure(out,frames,spots)
    def value(shape,k,field='coverage'):return float(index[shape,k][field])
    cases={'arc100':'原灯组，中心采样','arc_v7':'原灯组加机架','band':'连续原灯带','belt360':'同 β，φ 全周','hemisphere':'相机侧半球','above':'只限 Qz ≥ 0','shell':'理想球壳','shell_v7':'球壳加 v7 遮挡',
           'band_mount':'原灯带，限高加 v7','belt360_mount':'全周带，限高加 v7','hemi_mount':'前半球，限高加 v7',
           'baseline_one':'指定单屏，裸场','baseline_move':'指定三姿态，裸场','baseline_fixed':'指定三固定，裸场','bare_move':'290 mm 脱离机架，贪心','v7_move':'290 mm 加 v7，仅一姿态',
           'retro_one':'200 mm 单姿态 A','retro_move2':'200 mm 移动 AB','retro_move':'200 mm 移动 ABC','retro_fixed':'200 mm 三屏 ABD','retro_fixed_as_move':'200 mm 移动 ABD'}
    def num(k,x):return f"{float(rank[k][x]):.4f}" if k.startswith('arc') else f2(rank[k][x])
    t1=table(['布局 / %',*NAMES.values(),'等权均值','最差样件','最小值'],
             [[desc,*[num(k,x) for x in NAMES],num(k,'mean_pct'),NAMES[rank[k]['worst']],num(k,'minimum_pct')] for k,desc in cases.items()])
    ds=read(out/'disk_summary.csv')
    disk=table(['圆片直径 mm','每轴采样','命中灯数','触及像素并集','等效像素面积'],
        [[r['diameter_mm'],r['k'],r['hit_lamps'],r['union_px'],f"{float(r['equivalent_px']):.4f}"] for r in ds])
    missing=next(r['zero_ids'] for r in ds if r['diameter_mm']==r['k']=='1')
    reg=read(out/'regression.csv')
    ref=table(['分辨率','可见','连续原灯带','相机侧半球','Qz ≥ 0','球壳残差 mm','反射方向误差 °','回投误差 px'],
        [[r['width']+'×'+r['height'],*[r[k] for k in ['visible','band','hemisphere','above']],
          *[f"{float(r[k]):.2e}" for k in ['shell_max_mm','reflection_max_deg','reprojection_max_px']]] for r in reg])
    holes=table(['孔径 mm','球体因孔损失 px','球体可达 %','通视受挡 px','凹坑球可达 %'],
        [[d,index['sphere',k]['hole'],f"{value('sphere',k):.4f}",index['sphere',k]['view'],f2(value('pit',k))]
         for d in cfg['holes'] for k in ['hole_opaque_'+str(d)]])
    poses=[r for r in layout if r['layout']=='retro_move' or (r['layout']=='retro_fixed' and r['step']=='3')]
    pt=table(['位姿','β / φ (°)','中心 mm','发光法向','水平单位向量','最低 z mm'],
        [[k,r['beta']+' / '+r['phi'],triple(r,'center'),triple(r,'normal'),triple(r,'horizontal'),f2(r['bottom_mm'])] for k,r in zip('ABCD',poses)])
    inc=read(out/'increments.csv')
    new=table(['布局','样件','第 1 步新增 / 重复','第 2 步新增 / 重复','第 3 步新增 / 重复','总覆盖 %'],
        [[label,NAMES[sh],*[f"{r['new']} / {r['repeat']}" for r in inc if r['scale']=='1' and r['shape']==sh and r['layout']==lay],
            f2(value(sh,lay))] for lay,label in [('baseline_move','指定移动'),('baseline_fixed','指定固定'),('retro_move','ABC'),('retro_fixed','ABD')] for sh in ['sphere','free']])
    rr=read(out/'regions.csv')
    tags={'steep':'陡坡','depression':'坑区','concave':'凹','convex':'凸','saddle':'鞍形'}
    regions=table(['样件','分区','区域像素数','自身阻断 %','ABC 可达 %','ABD 可达 %','ABD 稳定单正解 %'],
        [[NAMES[r['shape']],tags[r['region']],r['pixels'],f2(r['self_pct']),f2(s['coverage']),f2(r['coverage']),f2(r['stable_unique_pct'])]
         for r in rr if r['scale']=='1' and r['layout']=='retro_fixed'
         for s in rr if s['scale']=='1' and s['layout']=='retro_move' and s['shape']==r['shape'] and s['region']==r['region']])
    blind=table(['样件','可见 px','无发光区 px','二次碰撞 px','面元无效 px','视线 / 机架 / 他屏挡光 px','最大连通盲区 px','占可见 %'],
         [[NAMES[k],r['visible'],r['absent'],x['confirmed_rehit'],x['face_invalid'],' / '.join(r[p] for p in ['view','fixture','other_panel']),r['largest_blind_px'],f2(r['largest_blind_pct'])]
            for x in exclusions for k in [x['shape']] for r in [index[k,'retro_fixed']]])
    pred=table(['样件','可达 px','高角 px','近法向 / 近布儒斯特 px','双正解 px','条件 σ 中位 / P95 mm','稳定单正解 px','占可见 %'],
        [[NAMES[k],r['hit'],r['high_branch'],r['near_normal']+' / '+r['near_brewster'],r['two_positive'],f3(r['sigma_p50_mm'])+' / '+f3(r['sigma_p95_mm']),r['stable_unique_px'],f2(r['stable_unique_pct'])]
           for k in NAMES for r in [index[k,'retro_fixed']]])
    ax=table(['样件','140 mm 命中','200 mm 命中','共同命中','交集 %','夹角 P05 / 中位 °','低于 10° px'],
        [[NAMES[r['shape']],r['near_px'],r['far_px'],r['both_px'],f2(r['pct']),f2(r['angle_p05'])+' / '+f2(r['angle_median']),r['under10']] for r in read(out/'axial.csv') if r['scale']=='1'])
    cv=table(['样件','加密前 → 后','法向差 P95 °','自身阻断变化 pp','ABC 变化 pp','ABD 变化 pp','ABD 分类改变 %'],
        [[NAMES[r['shape']],r['reference']+' → '+r['refined'],f3(r['p95_deg']),f3(float(r['self_fine'])-float(r['self_coarse'])),f3(r['retro_move_diff_pp']),f3(r['retro_fixed_diff_pp']),f3(r['retro_fixed_changed_pct'])] for r in read(out/'convergence.csv')])
    figs=table(['样件','几何','偏振分区','偏振连续量','理想光位','局部分区','真值'],
        [[NAMES[k],*[f'[{label}](full/{k}/{file})' for label,file in [('可达与盲区','coverage_blind.png'),('各布局','polar_layouts.png'),('灵敏度','sensitivity.png'),('热力图','directions.png'),('陡坡和交集','regions.png'),('NPZ','truth.npz')]]] for k in NAMES])
    comparison=table(['设计条件','球体几何 %','球体稳定单正解 %','自由曲面几何 %','自由曲面稳定单正解 %','圆柱稳定单正解 %'],
        [[cases[k],f2(value('sphere',k)),f2(value('sphere',k,'stable_unique_pct')),f2(value('free',k)),f2(value('free',k,'stable_unique_pct')),f2(value('cylinder',k,'stable_unique_pct'))]
          for k in ['band','belt360','band_mount','belt360_mount','hemi_mount','retro_move','retro_fixed_as_move']])
    sweep_total=len(sweep)
    sweep_bad=sum(bool(r['collision'] or r['rejected']) for r in sweep)
    native_report=optics_text(out,frames,spots,pol)
    text=(HERE/'report_template.md').read_text(encoding='utf8').format_map(locals())
    (out/'report.md').write_text(text.strip()+'\n',encoding='utf8')
    print('Report',out/'report.md',flush=True)

if __name__=='__main__':
    publish(Path(sys.argv[1]).resolve(),'--tables-only' not in sys.argv)
