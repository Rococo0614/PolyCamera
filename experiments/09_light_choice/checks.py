"""File and pairing checks for frozen model outputs, exposure budgets, active calibration and statistics."""
from spots import *
from score09 import KINDS
from collections import Counter
import hashlib,json
def read(p):
    with p.open(encoding='utf-8-sig') as stream:return list(csv.DictReader(stream))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    frozen=json.loads((SRC/'confirmation'/'raw_speos'/'da.json').read_text())
    assert len(frozen['inputs'])==12 and frozen['before']==frozen['after']
    for row in frozen['inputs']:
        assert sha(SRC/row['prediction'])==row['prediction_sha256']
        assert sha(SRC/row['png'])==row['rgb_sha256']
    masks=read(OUT/'spots.csv');scores=read(OUT/'native_scores.csv');jobs=read(OUT/'jobs.csv')
    assert (len(masks),len(scores),len(jobs))==(2880,48,72)
    assert np.allclose(np.loadtxt(OUT.parent/'07_reconstruction'/'panel.csv',delimiter=',',skiprows=1)[:,4:],LIGHTPOS)
    mask_changes=[];summary=[]
    for s in MORE:
        meta=json.loads((OUT/'native'/s/'done.json').read_text())
        for m in IMAGES:
            used={}
            for kind in KINDS:
                sub=[q for q in masks if (q['shape'],q['mode'],q['strategy'])==(s,m,kind)]
                ids=[int(q['lamp']) for q in sub]
                assert len(ids)==len(set(ids))==60
                assert all(((k-1)//30+1) not in PILOT for k in ids)
                if kind!='fixed':
                    for f in ['5','6']:
                        idx,=[r['job'] for r in jobs if (s,m,kind,f)==(r['shape'],r['mode'],r['strategy'],r['exposure'])]
                        assert meta['lights'][idx]==[int(v['lamp']) for v in sub if v['exposure']==f]
                used[kind]=set(ids)
                a=np.load(OUT/'recovered'/s/(m+'_'+kind+'.npz'))
                assert np.isfinite(a['z']).all()
                t=np.load(SRC/'scores'/'confirmation'/(s+'.npz'))['z']
                r,=[q for q in scores if (s,m,kind)==(q['shape'],q['mode'],q['strategy'])]
                assert np.isclose(float(r['p95']),np.nanpercentile(abs(t-a['z']),95))
                selected=set((a['obs'][:,7]+1).astype(int))
                assert all(q in ids or (q-1)//30+1 in PILOT for q in selected)
            mask_changes.append(len(used['priority']-used['geometry']))
        for kind in KINDS:
            sub=[q for q in scores if q['shape']==s and q['strategy']==kind]
            assert len(sub)==2
            summary.append(dict(shape=s,strategy=kind,**{k:np.mean([float(q[k]) for q in sub]) for k in ('med','p95','support','within1','new_good','new_bad')}))
    save(OUT/'objects.csv',summary)
    for s in MORE:
        print(s,[(round(r['p95'],2),round(r['within1']*100,1)) for r in summary if r['shape']==s])
    logs=read(OUT/'direct.csv')
    assert len(logs)==len(list((OUT/'native').glob('*/camera/*/Entrance.xmp')))==59
    for q in logs:
        d=OUT/'native'/q['shape']/'camera'/('LED%03d'%int(q['job']))
        for f in ['Entrance.xmp','FrontCheck.html','Entrance.ray']:assert (d/f).stat().st_size>0
    report=dict(weight=frozen['weight'],state=frozen['after'],plans=len(masks)//60,mask_changes=mask_changes,
        jobs=len(logs),positive=sum(int(r['received'])>0 for r in logs),errors=sum(int(r['errors']) for r in logs),
        emitted=sum(int(r['emitted']) for r in logs),sha256={fn:sha(OUT/fn) for fn in ['spots.csv','jobs.csv','native_scores.csv','native_means.csv','plan.py','spots.py','receive09.py','score09.py']})
    (OUT/'verified.json').write_text(json.dumps(report,indent=2));print(report['jobs'],report['positive'],report['errors'],report['emitted'],report['mask_changes'])
if __name__=='__main__':main()
