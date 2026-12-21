"""Publish and audit the oblique edition independently of the earlier short report."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image,ImageDraw

import brief_report as brief
import verify_opening_report_v3 as v
from oblique_evidence import DEST, BASE, load, dump, sha


STEM='开题报告_v3_斜视重建版'
MD,WORD,PDF=[BASE/(STEM+x) for x in ('.md','.docx','.pdf')]
BREAKS=('选题及意义','总装、视场与仿真预筛','单帧表面法向恢复与物理消融','斜视三维重建与局部形貌')


def audit():
    text=MD.read_text(encoding='utf8')
    body,refs=text.split('# 参考文献',1)
    citations=re.findall(r'^\[\d+\] (.+)$',refs,re.M)
    assert len(citations)==len(set(citations))==71
    prev=brief.MD.read_text(encoding='utf8').split('# 参考文献',1)[1]
    assert set(re.findall(r'^\[\d+\] (.+)$',prev,re.M))<=set(citations)
    for topic in ['基于偏振的表面法向恢复','基于偏振的三维重建','物理约束对网络训练的指导','偏振信息共享与任务迁移','现有研究的局限与本课题的切入点']:
        assert '## '+topic in body
    assert not any(x in body for x in ('@','\\rm ','顶视','96×80','images/opening_brief/shoe_star','dofp_resolution/','v7_glass_comparison'))
    raw=load(DEST/'fixed.json');light=load(DEST/'matrix16.json');time=load(DEST/'timing.json')
    assert raw['config']['native_wh']==[2448,2048] and raw['config']['camera']['theta']==45
    assert len(raw['runs'])==99 and raw['replay_max']<.01 and len(light['runs'])==51
    assert len(load(DEST/'matrix.json')['runs'])==51
    inputs=load(DEST/'optical_inputs.json')
    assert len(inputs['hashes'])==723 and len(inputs['truth'])==57 and inputs['complete']['plan_sha256']==raw['hash']
    published=v.load(v.ROOT/'polar_representation/evidence/sfpuel_training_release_metadata_v1.json')
    assert published['dataset']['archive_lfs_sha256'] in (DEST/'README.md').read_text(encoding='utf8')
    pilot=load(BASE/'dofp_geometry/training.json')
    for item in pilot['records']:
        k='4' if item['arm'].startswith('K4_') else '1'
        assert item['schedule_sha256']==light['schedules'][k+'_'+str(item['seed'])]
    assert len(load(DEST/'equal_objects.json')['weights'])==12
    assert sum(len(row['records']) for row in load(DEST/'transfer.json').values())==18
    public='public_full' if 'public_full.png' in body else 'public_sub'
    info=load(DEST/(public+'.json'))
    assert len(info['runs'])==3 and len(info['summary'])==6
    assert public=='public_full' and [info['fit'],info['development'],info['groups']]==[17970,2007,368]
    metric=load(DEST/'public_timing.json')
    assert metric['max_delta']<.003 and metric['replayed']==18
    for a,row in metric['summary'].items():
        assert f"{row['mean_median']:.3f} ms" in body
        assert row['parameters']==time['counts']['B0' if a=='polar' else a]
    assert set(r['seed'] for r in info['runs'])=={601,602,603}
    for key,row in info['summary'].items():
        assert f"{row['average']:.3f}" in body
        assert all(f'{x:.3f}' in body for x in row['example_means'])
    def table(number):
        pattern=rf'^表4-{number} [^\n]+\n\n((?:\|[^\n]+\n)+)'
        return re.search(pattern,text,re.M)[1]
    for a in ['rgb','rgb_grad','intensity','polar','null']:
        t=raw['model']['2448_N_'+a]
        assert all(f"{r['normal_deg']:.3f}" in table(10) for r in (t['mean'],*t['families']))
    for a in ('intensity','physics_only','polar','optical','phase','tangent','attn_physics'):
        assert all(f"{raw['model']['2448_J_'+a]['mean'][m]:.3f}" in table(11) for m in ('normal_deg','height_mm','mae_drop4_mm','iou'))
    for k in ('K1_RGB_L','K1_qu_L'):
        for u in ('U','P'):
            assert all(f"{light['models'][k][u][m]:.3f}" in table(7) for m in ('normal_deg','height_mm','mae_drop4_mm','iou'))
    for k in ('B0','B2'):
        assert f"{time['counts'][k]/1e6:.3f} M" in table(13)
        for scope in ('raw','model'):
            values=np.array([r['ms'] for r in time['timing'] if r['key']==k and r['scope']==scope])
            assert values.shape==(9,60) and np.isfinite(values).all()
            assert f'{np.median(values,1).mean():.3f}' in table(13)
            if scope=='raw':assert f'{np.percentile(values,95):.3f}' in table(13)
    mu=load(DEST/'mueller.json');ps=load(DEST/'photometric.json')
    assert len(mu['cases'])==12 and len(ps['rows'])==12
    assert all(f"{x:.3f}" in table(15) for row in load(DEST/'integration.json')['summary'].values() for x in row.values())
    supports=[p.relative_to(BASE).as_posix() for p in sorted(DEST.iterdir()) if p.suffix in ('.csv','.json','.md') and p.name!='validation.json']
    return dict(references=71,paired=dict(timing=time['summary'],raw=raw['hash'],public=public),record=DEST/'validation.json',
                required=('SuctionNet','4,147','TransSfP','Mueller','4.818','5.144','6.92倍','12.636','2.735','35.558','19.988',
                          '17,970','2,007','4.012°','5.977','9.586','20.434','19.282','24.446','Plug-and-Play'),supporting=supports)


def verify_math():
    ast=json.loads(subprocess.check_output([v.find_pandoc(),str(MD),'--from=markdown+raw_attribute-implicit_figures','--to=json']))
    def count(o):
        if isinstance(o,dict):return int(o.get('t')=='Math')+count(o.get('c'))
        if isinstance(o,list):return sum(map(count,o))
        return 0
    result=load(DEST/'validation.json')
    assert result['equations']==count(ast['blocks'])
    pages=subprocess.check_output([v.find_pdf_tool('pdftotext'),'-layout',str(PDF),'-']).decode().split('\f')
    assert '$' not in ''.join(pages) and '\\frac' not in ''.join(pages)
    print('All formula objects verified. Sections:',[(k,i)for k,i in result['toc'].items() if k[0].isdigit() or '切入点' in k or '公开样本' in k or '信息共享与任务头' in k])


def preview():
    result=load(DEST/'validation.json')
    prefix=v.TEMP/'oblique-final'
    subprocess.run([v.find_pdf_tool('pdftoppm'),'-png','-scale-to','930',str(PDF),str(prefix)],check=True)
    for start in range(1,result['pages']+1,12):
        sheet=Image.new('RGB',(1600,1710),'#D4DFE6');draw=ImageDraw.Draw(sheet)
        for j in range(12):
            if start+j>result['pages']:break
            with Image.open(v.TEMP/f'oblique-final-{start+j:02d}.png') as im:
                x,y=400*(j%4),570*(j//4)
                draw.text((x+8,y+1),f'PDF {start+j}',fill='#182B43')
                sheet.paste(im.resize((386,546),Image.Resampling.LANCZOS),(x+7,y+18))
        sheet.save(v.TEMP/f'overview-{start}.png')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--build',action='store_true');cli.add_argument('--render',action='store_true')
    args=cli.parse_args()
    edition=audit()
    if args.build:brief.build(MD,WORD,PDF,BREAKS)
    brief.check(MD,WORD,PDF,edition)
    verify_math()
    if args.render:preview()
