"""Object-level verification of the native oblique study. No arrays from the top-view pilot."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import numpy as np

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
DATA,MODELS,REPLAY,MATRIX,HEADS=[ROOT/'cache'/x for x in ('dofp_oblique','oblique_models','oblique_replay','oblique_matrix','oblique_restore')]
DEST=BASE/'oblique_results'
FIGS=BASE/'images/opening_research'
FAMILIES=('step','sphere','cup')
NAMES=('黑色台阶','亚克力球','玻璃杯')


def load(path):return json.loads(path.read_text(encoding='utf8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,r):path.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')


def avg(a,axis):
    n=np.isfinite(a).sum(axis=axis)
    return np.nansum(a,axis=axis)/np.maximum(n,1)


PLAN=load(DATA/'plan.json')
CFG=PLAN['config']
SEEDS=CFG['seeds']
OBJECTS=[o for o in PLAN['records'] if o['split']=='test']
assert [o['obj'] for o in OBJECTS]==[k for k in FAMILIES for _ in range(4)]
METRICS=['normal_deg','height_mm','mae_drop4_mm','acc11','acc22','iou','rise_mm','rim_mm','axial_mm','point_mm']


def row(values):
    return {m:float(values[...,i][np.isfinite(values[...,i])].mean()) for i,m in enumerate(METRICS) if np.isfinite(values[...,i]).any()}


def contrast(values):
    assert values.shape==(3,12) and np.isfinite(values).all()
    obj=values.mean(0).reshape(3,4)
    rng=np.random.default_rng(1902)
    boot=obj[np.arange(3)[None,:,None],rng.integers(0,4,(10000,3,4))].mean((1,2))
    return dict(mean=float(obj.mean()),interval=np.percentile(boot,[2.5,97.5]).tolist(),wins=int((obj>0).sum()),
                seeds=values.mean(1).tolist(),families=obj.mean(1).tolist())


def fixed():
    replay=load(REPLAY/'replay.json')
    assert len(replay)==99 and max(replay.values())<.01
    arrays={};runs={};schedules={};rows=[]
    for tag in replay:
        key,seed=tag.rsplit('_',1)
        seed=int(seed)
        with np.load(MODELS/(tag+'.npz')) as z:
            assert sha(MODELS/(tag+'.pt'))==str(z['weights'])
            assert schedules.setdefault(seed,str(z['schedule']))==str(z['schedule'])
            assert list(z['metrics'])==METRICS
            arr=z['test'].astype(float)
            assert arr.shape==(12,10) and np.isfinite(arr[:,0]).all()
            arrays.setdefault(key,{})[seed]=arr
            runs[tag]=dict(weights=str(z['weights']),scores=sha(MODELS/(tag+'.npz')))
            for o,a in zip(OBJECTS,arr):rows.append(dict(model=key,seed=seed,object=o['id'],**row(a)))
    arrays={key:np.stack([v[s] for s in SEEDS]) for key,v in arrays.items()}
    assert len(arrays)==33
    data={k:dict(mean=row(a),families=[row(a[:,4*i:4*i+4]) for i in range(3)],seed=[row(v) for v in a]) for k,a in arrays.items()}
    paired={}
    for a,b in [('192_J_polar','2448_J_polar'),('1224_J_polar','2448_J_polar'),('2448_N_B2','2448_N_polar')]+[
             ('2448_N_'+x,'2448_N_polar') for x in ('rgb','intensity','null','rgb_grad')]+[
             ('2448_J_'+x,'2448_J_polar') for x in ('rgb','intensity','neutral','attn_off','qu_shuffled','null','phase','tangent','optical','attn_physics','physics_only')]:
        d=arrays[a]-arrays[b]
        paired[a+' - '+b]={METRICS[i]:contrast(d[:,:,i]) for i in (0,1) if np.isfinite(d[:,:,i]).all()}
    sensors={}
    for w,h in CFG['scales']:
        sensor=np.load(MODELS/f'quality_{w}.npz')['sensor']
        sensors[str(w)]={k:sensor[[i for i,o in enumerate(PLAN['records']) if o['obj']==k and o['split']=='test']].mean(0).tolist() for k in FAMILIES}
    res={}
    for arm in ('polar','phase','optical','tangent','attn_physics'):
        res[arm]=np.stack([np.load(REPLAY/f'2448_J_{arm}_{s}_residual.npz')['loss'] for s in SEEDS]).mean((0,1)).tolist()
    with (DEST/'fixed.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=['model','seed','object',*METRICS]);writer.writeheader();writer.writerows(rows)
    dump(DEST/'fixed.json',dict(config=CFG,hash=sha(DATA/'plan.json'),replay_max=max(replay.values()),model=data,
                                  runs=runs,schedules=schedules,paired=paired,sensor=sensors,residual_meas_geom_phase=res))
    for k,v in data.items():print(k,' '.join(f'{v["mean"][m]:.4f}' for m in METRICS if m in v['mean']))
    print('sensor',sensors['2448'],'loss',res)


def lights(original_budget=False):
    folder=ROOT/'cache/oblique_budget16' if original_budget else MATRIX
    prefix='matrix16' if original_budget else 'matrix'
    rows=[];models={};runs={};schedules={};paired={};choice={};swap={}
    for frames,arms in ((1,CFG['single']),(4,CFG['multi'])):
        for arm in arms:
            key=f'K{frames}_{arm}'
            runs_by_seed=[]
            for seed in SEEDS:
                tag=f'{key}_{seed}'
                with np.load(folder/(tag+'.npz')) as z:
                    assert sha(folder/(tag+'.pt'))==str(z['weights']) and list(z['metrics'])==METRICS
                    assert schedules.setdefault(f'{frames}_{seed}',str(z['schedule']))==str(z['schedule'])
                    runs_by_seed.append({k:z[k].astype(float) for k in z.files if k not in ('metrics','schedule','weights')})
                    runs[tag]=dict(weights=str(z['weights']),scores=sha(folder/(tag+'.npz')))
            def array(split):
                a=np.stack([r[split] for r in runs_by_seed]);return a.reshape(3,a.shape[1],-1,3,3,10)
            full=array('test');a=full.mean((2,4))
            u=a[:,:,0];pol=a[:,:,1:].mean(2)
            models[key]=dict(U=u,P=pol,balanced=.5*(u+pol))
            if frames==1:
                dev=array('dev')[:,:,:,0,:,1].mean((0,1))
                p,g=np.unravel_index(dev.argmin(),dev.shape)
                choice[key]=dict(position=CFG['lamp']['positions'][p],gain=CFG['lamp']['gain'][g],
                                 dev_mm=float(dev[p,g]),test=row(full[:,:,p,0,g]))
            if key=='K1_qu_L':
                for label in ('axis','position','gain'):
                    d=array(label)-full
                    if label=='axis':d=d[:,:,:,1:]
                    if label=='gain':d=d[:,:,:,:,[0,2]]
                    swap[label]=row(d)
            for kind,vals in models[key].items():
                for seed,items in zip(SEEDS,vals):
                    for obj,m in zip(OBJECTS,items):rows.append(dict(model=key,light=kind,seed=seed,object=obj['id'],**row(m)))
    def compare(name,left,right):
        d=left-right
        paired[name]={METRICS[i]:contrast(d[:,:,i]) for i in (0,1)}
    compare('U_sensor',models['K1_RGB_L']['U'],models['K1_qu_L']['U'])
    compare('P_source',models['K1_qu_L']['U'],models['K1_qu_L']['P'])
    for a,b in [('K1_qu_blind','K1_qu_L'),('K1_RGB_L','K4_RGB_L'),('K1_qu_L','K4_qu_L'),('K1_J_L','K1_qu_L'),
                ('K1_qu_L','K1_qu_full'),('K1_qu_L','K1_qu_pair'),('K1_qu_L','K1_qu_phys')]:
        compare(a+' - '+b,models[a]['balanced'],models[b]['balanced'])
    with (DEST/(prefix+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
        wr=csv.DictWriter(f,fieldnames=['model','light','seed','object',*METRICS]);wr.writeheader();wr.writerows(rows)
    summary={name:{k:row(v) for k,v in splits.items()} for name,splits in models.items()}
    dump(DEST/(prefix+'.json'),dict(models=summary,paired=paired,selection=choice,swap=swap,runs=runs,schedules=schedules))
    for key,v in summary.items():print(key,[(round(x.get('normal_deg',0),4),round(x['height_mm'],4)) for x in v.values()])


def transfer():
    result={};schedules={}
    for target in ('water','fog'):
        for arm in ('geometry','intensity','untrained'):
            runs=[load(HEADS/f'{target}_{arm}_{s}.json') for s in SEEDS]
            for r in runs:
                assert schedules.setdefault(target+str(r['seed']),r['schedule'])==r['schedule']
                assert r['weights']==sha(HEADS/f"{target}_{arm}_{r['seed']}.pt")
            def pool(r,metric,clear):
                rows=[x for x in r['scores'] if x['clear']==clear]
                return np.mean([np.mean([x[metric] for x in rows if x['group']==g],0) for g in sorted({x['group'] for x in rows})],0)
            val={m:np.stack([pool(r,m,False) for r in runs]) for m in ('input','prediction')}
            result[target+'_'+arm]=dict(input=val['input'].mean(0).tolist(),mean=val['prediction'].mean(0).tolist(),
                                         seeds=val['prediction'].tolist(),clear=np.stack([pool(r,'prediction',True) for r in runs]).mean(0).tolist(),
                                         records=runs)
    dump(DEST/'transfer.json',result)
    for key,x in result.items():print(key,x['input'],x['mean'],x['clear'])


def timing():
    data=load(REPLAY/'timing.json')
    summary={}
    for k in ('B0','B2'):
        for scope in ('model','raw'):
            t=np.array([r['ms'] for r in data['timing'] if r['key']==k and r['scope']==scope])
            assert t.shape==(9,60) and np.isfinite(t).all()
            summary[k+'_'+scope]=[float(np.median(t,1).mean()),float(np.percentile(t,95))]
    data['summary']=summary
    dump(DEST/'timing.json',data);print(summary)


def equal():
    folder=ROOT/'cache/oblique_object_control'
    result={};hashes={};schedules={};arrays={}
    for arm in ('RGB_L','qu_L'):
        for k in (1,4):
            key=f'K{k}_{arm}';runs=[]
            for s in SEEDS:
                tag=key+f'_{s}';f=folder/(tag+'.npz')
                with np.load(f) as z:
                    assert sha(f.with_suffix('.pt'))==str(z['weights'])
                    assert schedules.setdefault(s,str(z['schedule']))==str(z['schedule'])
                    hashes[tag]=str(z['weights'])
                    by_axis=z['test'].astype(float).reshape(12,-1,3,3,10).mean((1,3))
                    runs.append(by_axis[:,0]*.5+by_axis[:,1:].mean(1)*.5)
            arrays[key]=np.stack(runs);result[key]=row(arrays[key]);print(key,result[key])
        delta=arrays[f'K1_{arm}']-arrays[f'K4_{arm}']
        result[arm+'_delta']={METRICS[i]:contrast(delta[:,:,i]) for i in (0,1)}
    dump(DEST/'equal_objects.json',dict(summary=result,schedule=schedules,weights=hashes))


def public_audit():
    data=load(DEST/'public_full.json');log=load(ROOT/'cache/oblique_sf_full/timing.json')
    split=load(ROOT/'polar_representation/evidence/sfpuel_training_split_v1.json')
    assert all(run['ids']==split['development'] for run in data['runs'])
    assert log['replayed']==18 and log['images']==2007 and log['max_delta']<.003
    assert log['source_sha']==sha(ROOT/'polar_representation/scripts/time_sfpuel_pair.py')
    assert data['fit']==17970 and data['groups']==368
    for arm in log['summary']:
        values=np.array([r['ms'] for r in log['blocks'] if r['arm']==arm])
        assert values.shape==(9,60)
        np.testing.assert_allclose([np.median(values,1).mean(),np.percentile(values,95)],
                                   [log['summary'][arm]['mean_median'],log['summary'][arm]['p95']])
    ids=np.array([name[:5] for name in split['development']]);group=np.unique(ids)
    vals={k:np.array([r['scores'][k] for r in data['runs']]) for k in data['summary']}
    draws=np.random.default_rng(1902).integers(0,len(group),(10000,len(group)))
    log['paired']={}
    for k,x in vals.items():
        delta=np.array([(x-vals['polar'])[:,ids==g].mean() for g in group])
        log['paired'][k]=dict(mean=float(delta.mean()),interval=np.percentile(delta[draws].mean(1),[2.5,97.5]).tolist(),
                              wins=int((delta>0).sum()))
    print(log['summary'],log['paired'])
    dump(DEST/'public_timing.json',log)
    dump(DEST/'cross_domain_probe.json',dict(note='No adaptation; public PNG versus native synthetic RAW, no common camera calibration; not a ranking.',
                                            scores=load(ROOT/'cache/oblique_public/scores.json')))


def archive():
    paths=list(DATA.glob('*.npz'))
    sigs={};truth={}
    for path in paths:
        if path.stem.endswith('_gt'):
            truth[path.stem[:-3]]=sha(path)
        elif not path.stem.endswith('.tmp'):
            sigs[path.name]=sha(path)
            assert sigs[path.name]==path.with_suffix('.sha256').read_text().strip()
    stamp=load(DATA/'complete.json')
    assert len(sigs)==stamp['count']==723 and len(truth)==57 and stamp['plan_sha256']==sha(DATA/'plan.json')
    dump(DEST/'optical_inputs.json',dict(complete=stamp,plan=PLAN,hashes=sigs,truth=truth))


if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser();cli.add_argument('parts',nargs='+',choices=['fixed','lights','budget16','transfer','timing','equal','public_audit','archive'])
    DEST.mkdir(exist_ok=True)
    for part in cli.parse_args().parts:
        if part=='budget16':lights(True)
        else:globals()[part]()
