"""Summarize paired WSL experiments and draw the Windows optical controls."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image,ImageDraw,ImageFont

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
sys.path.insert(0,str(ROOT/'hardware/simulation'))
import dofp_rgb_control as rgb

DEST=BASE/'dofp_geometry'
ASSETS=BASE/'images/opening_v3'
DATA=ROOT/'cache/dofp_geometry'
MODELS=ROOT/'cache/dofp_network'
META=json.loads((DEST/'training.json').read_text(encoding='utf8'))
SAMPLES=META['protocol']['training_seeds']
FAMILIES=('step','sphere','cup')
NAMES=('台阶','亚克力球','玻璃杯')
BLUE='#235988'; GREEN='#087260'; INK='#172e42'; RED='#ae3f3a'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def label(im,x,y,text,size=38,color=INK,bold=True):
    font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc',size)
    ImageDraw.Draw(im).text((x,y),text,anchor='mm',fill=color,font=font)


def plot_rgb():
    filters=list(rgb.kernels())
    metrics=json.loads((rgb.OUT/'measurements.json').read_text(encoding='utf8'))['measurements']
    def view(obj,pos,light,gain):
        raw=np.load(rgb.CACHE/f'{obj}_{pos}_{light}.npy',allow_pickle=False)
        field=rgb.ndimage.gaussian_filter(raw.mean(axis=0),(0.85,0.85,0,0),mode='reflect')
        s=rgb.sensors(gain*field,filters)
        region=rgb.pt.reference_roi(obj)
        np.testing.assert_allclose(s['Y'][region].mean(),metrics[obj][f'{pos}_{light}_{gain:g}']['region']['Y'],rtol=1e-5)
        image=Image.fromarray(np.uint8(255*np.clip(np.arcsinh(s['rgb']/8)/np.arcsinh(4095/8),0,1)))
        u=rgb.pt.thumbnail(s['s2']/np.maximum(s['s0'],1),'u',s['good'])
        return image,u
    layout=[('right',.5,'功率 0.5×'),('right',2,'功率 2×'),('right',1,'右侧 0°'),
            ('upper',1,'上侧 90°'),('steep',1,'倾角 30°'),('grazing',1,'倾角 60°')]
    for name in ('ordinary_rgb','camera_cross'):
        page=Image.new('RGB',(2140,1030),'white')
        for i,title in enumerate(('光功率','灯位方位','相对竖直方向') if name=='ordinary_rgb' else ('普通光','源偏振轴 45°','源偏振轴 135°')):
            x=228+631*i
            label(page,x+304,45,title,50,BLUE if i==0 else GREEN)
            ImageDraw.Draw(page).line((x,93,x+609,93),fill=BLUE if i==0 else GREEN,width=4)
        for i,(pos,gain,title) in enumerate(layout):
            label(page,378+315*i,149,title if name=='ordinary_rgb' else ('普通 RGB','DoFP 的 u')[i%2],40)
        for j,(obj,subtitle) in enumerate(zip(FAMILIES,NAMES)):
            y=201+272*j
            label(page,105,y+125,subtitle,42)
            if name=='ordinary_rgb':
                tiles=[view(obj,p,'U',g)[0] for p,g,_ in layout]
            else:
                tiles=[tile for source in ('U','P45','P135') for tile in view(obj,'right',source,1)]
            for i,tile in enumerate(tiles):
                page.paste(tile.resize((303,253),Image.Resampling.LANCZOS),(226+315*i,y))
        page.save(ASSETS/(name+'.png'),dpi=(380,380))


def summarize():
    assert sha(DATA/'index.json')==META['input_sha256']
    cases={}
    schedules={}
    for rec in META['records']:
        key=rec['arm'];seed=rec['seed']
        path=MODELS/f'{key}_{seed}.npz'
        assert sha(path)==rec['scores_sha256'] and sha(path.with_suffix('.pt'))==rec['weights_sha256']
        assert schedules.setdefault((key.startswith('K4_'),seed),rec['schedule_sha256'])==rec['schedule_sha256']
        with np.load(path,allow_pickle=False) as d:
            cases.setdefault(key,{})[seed]={s:d[s].astype(float) for s in d.files}
    assert set(cases)==set(META['protocol']['arms'])|{'K4_'+a for a in META['protocol']['group_arms']}
    test=META['splits']['test']
    assert [s.split('_')[1] for s in test]==[k for k in FAMILIES for _ in range(4)]
    assert all(len(v)==3 for v in cases.values())
    def cells(key,split='test'):
        arr=np.stack([cases[key][s][split] for s in SAMPLES])
        if not np.isfinite(arr).all(): raise ArithmeticError(key)
        return arr.reshape(3,arr.shape[1],-1,3,3,4)
    arrays={}
    for key in cases:
        m=cells(key).mean(axis=(2,4))
        u,p=m[:,:,0],m[:,:,1:].mean(axis=2)
        arrays[key]={'U':u,'P':p,'balanced':(u+p)/2}
    summary={}
    for key,seq in arrays.items():
        summary[key]={}
        for light,values in seq.items():
            a=values.mean(axis=(0,1)).tolist()
            if key=='qu_nohead':a[2]=None
            summary[key][light]={'metrics':a,'by_family_h':values[...,0].mean(0).reshape(3,4).mean(1).tolist(),
                                 'per_seed_h':values[...,0].mean(1).tolist()}
    def contrast(diff):
        # Paired, stratified resampling of shape instances, not of frames or seeds.
        obj=diff.mean(0).reshape(3,4)
        draws=np.random.default_rng(1902).integers(0,4,(10000,3,4))
        boot=obj[np.arange(3)[None,:,None],draws].mean(axis=(1,2))
        return {'mean':float(diff.mean()),'interval':np.quantile(boot,[.025,.975]).tolist(),
                'wins':int((obj>0).sum()),'seed_differences':diff.mean(1).tolist()}
    def h(key,state='balanced'):return arrays[key][state][...,0]
    paired={}
    for left,right in [('RGB_L','qu_L'),('J_L','qu_L'),('raw_L','qu_L'),('RGB','RGB_L'),
                       ('qu_blind','qu_L'),('qu_shuffle','qu_L'),('qu_add','qu_L'),('qu_stack','qu_L'),
                       ('qu_noprior','qu_L'),('qu_nohead','qu_L'),('qu_L','qu_phys'),('qu_L','qu_pair'),
                       ('qu_L','qu_full'),('RGB_L','K4_RGB_L'),('qu_L','K4_qu_L'),('K4_qu_blind','K4_qu_L')]:
        paired[f'{left} - {right}']=contrast(h(left)-h(right))
    for light in ('U','P'):
        paired['sensor_'+light]=contrast(h('RGB_L',light)-h('qu_L',light))
    for key in ['RGB_L','J_L','qu_L','K4_qu_L']:
        paired['illumination_'+key]=contrast(h(key,'U')-h(key,'P'))
    paired['interaction']=contrast((h('RGB_L','P')-h('qu_L','P'))-(h('RGB_L','U')-h('qu_L','U')))
    paired['full_system']=contrast(h('RGB_L','U')-h('qu_L','P'))
    # Exploratory single-state optimization. Both sensors receive 12 candidate
    # directions/powers for each fixed source state. Only the dev labels select.
    choice={}
    for key in ('RGB_L','J_L','qu_L'):
        dev=cells(key,'dev').mean(axis=(0,1))[...,0]
        for i,axis in enumerate(('U','P45','P135')):
            pose,power=np.unravel_index(dev[:,i,:].argmin(),(4,3))
            idx=int(9*pose+3*i+power)
            val=cells(key)[:,:,pose,i,power,0]
            choice[key+'_'+axis]=dict(state=META['lights'][idx],dev=float(dev[pose,i,power]),
                                      test=float(val.mean()),objects=val.mean(axis=0).tolist())
    result={'metric_order':META['metrics'],'summary':summary,'paired':paired,'development_selection':choice}
    (DEST/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf8')
    with (DEST/'逐对象评价.csv').open('w',encoding='utf-8-sig',newline='') as fh:
        writer=csv.writer(fh);writer.writerow(['model','seed','object','light',*META['metrics']])
        for name,series in arrays.items():
            for light,score in series.items():
                for j,seed in enumerate(SAMPLES):
                    for k,obj in enumerate(test):
                        row=score[j,k].tolist()
                        if name=='qu_nohead':row[2]=''
                        writer.writerow([name,seed,obj,light,*row])
    print('key: U P balanced-height boundary normal IoU; [step, sphere, cup]')
    for name,d in summary.items():
        print(name,*(round(n,4) if n is not None else '-' for n in [d['U']['metrics'][0],d['P']['metrics'][0],*d['balanced']['metrics']]),np.round(d['balanced']['by_family_h'],3))
    for name,d in paired.items():print(name,round(d['mean'],4),np.round(d['interval'],4),d['wins'],np.round(d['seed_differences'],3))
    for name,d in choice.items():print(name,d['state'],round(d['test'],4))
    return result


if __name__=='__main__':
    summarize()
    plot_rgb()
