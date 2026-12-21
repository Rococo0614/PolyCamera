"""Route figure and evidence checks for the single-frame edition, alongside the pilot."""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import verify_opening_report_v3 as v


STEM = '开题报告_v3_单帧重建版'
RESULTS = v.REPORT/'dofp_resolution'
ROUTE = v.ASSETS/'surface_route.png'


def draw_route():
    im = Image.new('RGB',(2140,720),'white')
    d = ImageDraw.Draw(im)
    ink, blue, teal, purple = '#192E45','#215887','#006F66','#633B81'
    def text(x,y,t,s,c=ink,b=False):
        font = ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc' if b else 'C:/Windows/Fonts/msyh.ttc',s)
        assert d.textlength(t,font=font) < 640
        d.text((x,y),t,font=font,fill=c,anchor='mm')
    for i,(label,topic,a,b,c,fill) in enumerate([
        ('单次曝光','斜视彩色偏振采样','同帧强度与方向差','已知内参及相机位姿',blue,'#EAF2FA'),
        ('局部朝向','轻量法向估计','共享视觉先验与局部细化','角误差、完整参数与时延',teal,'#E6F5F1'),
        ('可见形貌','带尺度的三维重建','透视射线、边界与尺度锚','级差、点面误差与覆盖率',purple,'#F3EEF9')]):
        x = 340+730*i
        d.rounded_rectangle((x-315,20,x+315,418),radius=27,fill=fill)
        text(x,86,label,44,c,True)
        text(x,180,topic,55,c,True)
        text(x,285,a,42)
        text(x,355,b,42)
        if i<2:
            d.line((x+327,213,x+382,213),fill=ink,width=9)
            d.polygon([(x+378,191),(x+406,213),(x+378,235)],fill=ink)
    d.rounded_rectangle((25,459,2115,703),radius=27,fill='#F3F6F9')
    for i,(a,b) in enumerate([('工位预筛','视场余量与遮挡'),('照明对照','灯位、功率与源偏振轴'),('独立评价','扫描参考与重复装夹')]):
        text(340+730*i,535,a,46,ink,True)
        text(340+730*i,630,b,43)
    im.save(ROUTE,dpi=(350,350))


def check_numbers(md):
    info = v.load(RESULTS/'summary.json')
    timed = v.load(RESULTS/'single_frame_timing.json')
    assert timed['source_sha256']==v.digest(v.ROOT/'polar_representation/scripts/time_lucid_normal.py')
    params = timed['backbone']+timed['network']
    _,_,external = v.load_normal_evidence()
    assert f'{params:,}' in md and f"{external['DSINE']['parameters']/params:.2f}倍" in md
    assert len(info['models']) == 66 and info['max_replay_delta']==0
    for r in timed['seed_records']:
        model = next(x for x in info['models'] if x['name']==timed['arm'] and x['seed']==r['seed'])
        assert model['weights_sha256']==r['weights_sha256']
        assert max(abs(x-y) for x,y in zip(r['measured_deg'],r['recorded_deg'],strict=True)) < .04
    for key, blocks in timed['timing_ms'].items():
        assert len(blocks)==9 and all(len(b)==60 for b in blocks)
        value = statistics.mean(map(statistics.median,blocks))
        assert abs(value-timed['summary'][key]['mean_median'])<1e-8 and f'{value:.3f} ms' in md
    for key in ('normal_2448_polar','normal_2448_rgb','2448_polar','2448_rgb','192_polar','192_rgb'):
        assert f"{info['results'][key]['normal_deg']:.3f}" in md
    for s in ('19.431524°','3.8713 ms','5,089,819','0.084213°','2.706°','10／16','98,016',
              'Mueller矩阵','3.890','10.567','法向MAE增加6.330°','退化PSNR下降0.428 dB'):
        assert s in md,s
    return timed['summary']


def check_report(artifacts):
    # The predecessor's audit verifies the frozen evidence, archived inputs and published tables.
    prior, _, inherited = v.source_checks()
    src = v.REPORT/(STEM+'.md')
    md = src.read_text(encoding='utf8')
    original = (v.REPORT/(v.STEM+'.md')).read_text(encoding='utf8')
    assert md.split('## 选题及意义')[0] == original.split('## 选题及意义')[0]
    body, refs = md.split('# 参考文献',1)
    assert refs == original.split('# 参考文献',1)[1]
    first_seen = dict.fromkeys(i for g in re.findall(r'\[([\d,-]+)\]',body) for i in v.expand(g))
    assert list(first_seen)==prior['first_citation_order_verified']
    assert re.findall(r'^# (.+)$',md,re.M)==prior['chapters']
    assert re.findall(r'^## (E\d)　',body,re.M)==['E1','E2','E3','E4','E5','E6']*2
    assert all(t in md for t in v.load(v.ASSETS/'numeric_tables.json')['tables'].values())
    images = re.findall(r'!\[[^\]]*\]\(([^)]+\.png)\)',body)
    image_hashes = {p:v.digest(v.REPORT/p) for p in images}
    assert len(images)==len(image_hashes)==len(v.captions(body,'图'))
    for kind in '图表':
        labels = v.captions(body,kind)
        for a,b in re.findall(kind+r'(\d+)-(\d+)',body):
            assert (int(a),int(b)) in labels, (kind,a,b)
    ast = json.loads(subprocess.run([v.find_pandoc(),str(src),'--from=markdown+raw_attribute-implicit_figures',
                                     '--to=json'],capture_output=True,check=True).stdout)
    def count(node,kind):
        if isinstance(node,dict):
            return int(node.get('t')==kind)+count(node.get('c'),kind)
        return sum(count(x,kind) for x in node) if isinstance(node,list) else 0
    n_tables = len(v.captions(body,'表'))
    assert count(ast['blocks'],'Table')==n_tables
    source = dict(figure_count=len(images),table_count=n_tables,references=prior['references'],
                  native_equations_expected=count(ast['blocks'],'Math'),
                  checkpoint_hashes_deferred=prior['checkpoint_hashes_deferred'],
                  numeric_tables_verified=prior['numeric_tables_verified'],timing=check_numbers(md))
    result = dict(source=source,files={p:v.digest(v.REPORT/p) for p in [src.name,'surface_report.py',
        'dofp_resolution/summary.json','dofp_resolution/single_frame_timing.json',*images]})
    if artifacts:
        headings = re.findall(r'^#{1,3} (.+?)(?: \{[^}]*\})?$',md,re.M)
        manifest = dict(inherited,artifact_stem=STEM,figure_table_count=len(images)+n_tables)
        manifest.pop('artifacts')
        v.STEM = STEM
        result['artifacts'] = v.artifact_checks(source,headings,manifest,False)
        path = RESULTS/'report_validation.json'
        path.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        print(result['artifacts'])
    print(source)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--draw',action='store_true')
    cli.add_argument('--artifacts',action='store_true')
    args = cli.parse_args()
    if args.draw:
        draw_route()
    check_report(args.artifacts)
