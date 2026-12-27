"""Windows: object-paired summaries and fixed demo views for the LUCID sampling study."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT/'cache/dofp_lucid_native'
MODELS = ROOT/'cache/dofp_lucid_models'
NORMAL = MODELS/'normal_only'
OUT = ROOT/'demo/pre_unit/dofp_resolution'
FAMILIES = ('step','sphere','cup')
BLUE, GREEN, GOLD, INK = '#265686', '#007D6A', '#B76328', '#18304A'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def paired(delta):
    obj = delta.mean(0).reshape(3,4)
    draws = np.random.default_rng(1902).integers(0,4,(10000,3,4))
    boot = obj[np.arange(3)[None,:,None],draws].mean((1,2))
    return dict(mean=float(obj.mean()), interval=np.quantile(boot,[.025,.975]).tolist(),
                wins=int((obj>0).sum()), by_seed=delta.mean(1).tolist())


def summarize():
    settings = read(MODELS/'settings.json')
    check = read(NORMAL/'settings.json')
    cfg = settings['config']
    assert sha(MODELS/'settings.json') == check['original']
    assert sha(DATA/'index.json') == settings['index_sha256']
    records = read(DATA/'index.json')['records']
    test = [o['id'] for o in records if o['split']=='test']
    assert [k.split('_')[1] for k in test] == [k for k in FAMILIES for _ in range(4)]
    replay = read(NORMAL/'replay.json')
    summary = dict(settings=settings, normal_only=check, test=test, family_order=FAMILIES,
                   results={}, paired={}, diagnostics={}, models=[], max_replay_delta=max(replay.values()))
    arrays, schedule, rows = {}, {}, []
    for folder, grids, arms, metrics in [(MODELS,cfg['raw_wh'],cfg['arms'],settings['metrics']),
                                         (NORMAL,cfg['raw_wh'][-1:],check['arms'],check['metrics'])]:
        for w,h in grids:
            for arm in arms:
                name = ('normal_' if folder==NORMAL else '')+f'{w}_{arm}'
                runs, repeat = [], []
                for seed in cfg['seeds']:
                    path = folder/f'{w}_{arm}_{seed}.json'
                    rec = read(path)
                    assert [rec['wh'],rec['arm'],rec['seed']] == [[w,h],arm,seed]
                    assert sha(path.with_suffix('.pt')) == rec['weights_sha256']
                    assert schedule.setdefault(seed,rec['schedule_sha256']) == rec['schedule_sha256']
                    assert name+f'_{seed}' in replay
                    summary['models'].append(dict(name=name, seed=seed, scores_sha256=sha(path),
                                                  weights_sha256=rec['weights_sha256']))
                    scores = rec['scores']
                    runs.append([scores[key] for key in test])
                    repeat.append([abs(scores[k][0]-scores[k+'_repeat'][0]) for k in scores
                                   if k.startswith('demo_') and not k.endswith('_repeat')])
                    for k in test:
                        row = dict(model=name,seed=seed,object=k,**dict(zip(metrics,scores[k],strict=True)))
                        rows.append(row)
                arr = np.array(runs,dtype=float)
                assert np.isfinite(arr[:,:,:3]).all()
                arrays[name] = arr
                agg = dict(zip(metrics,np.nanmean(arr,(0,1)).tolist(),strict=True))
                agg['normal_by_family'] = arr[...,0].mean(0).reshape(3,4).mean(1).tolist()
                agg['normal_by_seed'] = arr[...,0].mean(1).tolist()
                agg['demo_repeat_abs_mae_change_deg'] = np.mean(repeat,0).tolist()
                summary['results'][name] = agg
                print(name, {m:round(agg[m],4) for m in metrics})
    assert len(replay)==len(summary['models'])==66
    summary['schedule_sha256'] = schedule
    for a,b in [('192_rgb','2448_rgb'),('192_polar','2448_polar'),('1224_polar','2448_polar'),
                ('2448_rgb','2448_polar'),('2448_rgb_grad','2448_polar'),('2448_intensity','2448_polar'),
                ('2448_null','2448_polar'),('normal_2448_rgb','normal_2448_polar'),
                ('normal_2448_intensity','normal_2448_polar'),('normal_2448_null','normal_2448_polar'),
                ('normal_2448_coincident_J','normal_2448_coincident_qu')]:
        delta = arrays[a] - arrays[b]
        metrics = ['normal_deg'] if a.startswith('normal_') else ['normal_deg','height_mm']
        summary['paired'][a+' - '+b] = {m:paired(delta[...,i]) for i,m in enumerate(metrics)}
    for w,h in cfg['raw_wh']:
        sensor = read(MODELS/f'{w}_sensor.json')
        summary['diagnostics'][w] = {k:np.mean([sensor[o][k] for o in test],0).item()
                                     for k in ('fraction','qu_error','pseudo_dolp')}
    dark = []
    for key in test:
        with np.load(DATA/(key+'.npz')) as z:
            dark.append((z['optical'][z['mask']][:,0,:]*4095/.16<12).mean())
    summary['optical_subthreshold_by_family'] = np.reshape(dark,(3,4)).mean(1).tolist()
    with (OUT/'逐对象评价.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.DictWriter(f,fieldnames=['model','seed','object',*settings['metrics']])
        writer.writeheader()
        writer.writerows(rows)
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n',encoding='utf8')
    return summary


def overview(summary):
    values = summary['results']
    fig, axes = plt.subplots(1,3,figsize=(15.8,5.3))
    fig.subplots_adjust(left=.052,right=.978,wspace=.26,top=.74,bottom=.21)
    fig.text(.05,.89,'普通光单曝光  |  采样密度对几何恢复的影响',fontsize=21,weight='bold')
    labels = ['192×160','1224×1024','2448×2048']
    for ax,key,title in zip(axes[:2],['normal_deg','height_mm'],['法向 MAE（°）','高度 MAE（mm）']):
        ax.set_title(title,loc='left',pad=12)
        for arm,color,name,marker in [('rgb',BLUE,'普通 RGB','o'),('intensity',GOLD,'DoFP 仅强度','s'),
                                      ('polar',GREEN,'DoFP 完整偏振','^')]:
            y = [values[f'{w}_{arm}'][key] for w in (192,1224,2448)]
            ax.plot(range(3),y,color=color,label=name,lw=2.4,marker=marker,ms=8)
        ax.set_xticks(range(3),labels)
        ax.set_xlim(-.15,2.18)
        ax.set_ylim((6.7,12.8) if key=='normal_deg' else (3.4,5.2))
    axes[0].legend(frameon=False,fontsize=9,loc='upper right')
    ax = axes[2]
    ax.set_title('杯口剖面（mm）· 单个展示件',loc='left',pad=12)
    x = np.arange(430,494)
    gt = np.load(DATA/'demo_cup_00.npz')['height']
    ax.plot(x,gt[256,x],lw=2.8,color=INK,label='参考高度')
    for tag,color,name in [('192_polar',GOLD,'低采样偏振'),('2448_rgb',BLUE,'原生 RGB'),
                           ('2448_polar',GREEN,'原生偏振')]:
        z = np.load(MODELS/f'{tag}_601_cup.npz')['height']
        ax.plot(x,z[256,x],lw=2,color=color,label=name)
    ax.set_ylim(0,92)
    ax.set_xlabel('输出列号（第 256 行）')
    ax.legend(loc='upper left',fontsize=9,frameon=False)
    for ax in axes:
        ax.grid(axis='y',color='#dce2e7',lw=.85)
        ax.spines[['top','right']].set_visible(False)
    fig.text(.05,.048,'左、中：三档 RAW 均预测 612×512，12 件留出、3 个种子等权。右：固定种子 601，真值前景内取样，未对齐高度。',fontsize=11)
    fig.savefig(OUT/'分辨率与几何误差.png',dpi=150)
    plt.close(fig)


def views():
    fig, axs = plt.subplots(3,6,figsize=(17.5,8.7))
    fig.subplots_adjust(left=.065,right=.986,wspace=.05,hspace=.08,top=.84,bottom=.081)
    fig.text(.064,.93,'可见表面法向  |  同一视角、同一普通光源',fontsize=21,weight='bold')
    heads = ['参考法向','低采样 DoFP','原生 RGB','原生 DoFP','原生 RGB · 仅法向','原生 DoFP · 仅法向']
    for i,(key,name) in enumerate(zip(FAMILIES,['台阶','球体','玻璃杯'])):
        with np.load(DATA/f'demo_{key}_00.npz') as gt:
            truth, fg = gt['normal'], gt['mask']
        y,x = np.nonzero(fg)
        crop = np.s_[max(0,y.min()-14):y.max()+15,max(0,x.min()-14):x.max()+15]
        for j,(folder,tag) in enumerate([(None,None),(MODELS,'192_polar'),(MODELS,'2448_rgb'),
                                         (MODELS,'2448_polar'),(NORMAL,'2448_rgb'),(NORMAL,'2448_polar')]):
            ax=axs[i,j]
            if j==0:
                n=truth
                ax.text(-.04,.5,name,transform=ax.transAxes,ha='right',va='center',fontsize=12)
            else:
                with np.load(folder/f'{tag}_601_{key}.npz') as pred:
                    n=pred['normal'].transpose(1,2,0)
            rgb=np.where(fg[...,None],np.clip((n+1)*.5,0,1),[.95,.96,.97])
            ax.imshow(rgb[crop])
            ax.axis('off')
            if i==0:
                ax.set_title(heads[j],fontsize=13,pad=10)
    fig.text(.064,.035,'固定展示件与种子 601。各列用同一参考前景裁切，仅比较法向；颜色对应 (X,Y,Z)。低采样 192×160，原生 2448×2048。',fontsize=11)
    fig.savefig(OUT/'单帧法向对照.png',dpi=130)
    plt.close(fig)


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,
                         'text.color':INK,'axes.labelcolor':INK,'axes.edgecolor':'#adb8c1',
                         'xtick.color':INK,'ytick.color':INK})
    overview(summarize())
    views()
