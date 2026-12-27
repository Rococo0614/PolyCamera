"""Separate evaluation and geometric sanity checks."""
from plan import *
def analysis():
    def read(fn):
        with (OUT/fn).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
    cached=read('all_pairs.csv')
    out=[]
    for r in read('priority_choice.csv'):
        pair=[k for k in cached if all(k[key]==r[key] for key in ['shape','mode','a','b'])]
        assert len(pair)==1
        out.append(dict(**pair[0],strategy=r['strategy']))
    save(OUT/'priority_scores.csv',out)
    for st in ['distance_only','rgb_priority']:
        print(st,*[round(np.mean([float(r[k]) for r in out if r['strategy']==st]),5) for k in ['med','p95','within1','supported']])
    print('pair changes',sum([x[k] for k in ['a','b']]!=[y[k] for k in ['a','b']] for x,y in zip(out[::2],out[1::2])))
    tests=[]
    for s in MORE:
        t=np.load(SRC/'scores'/'confirmation'/(s+'.npz'))
        z,n=t['z'],t['n']
        truth=to_screen(z,n)
        valid=feasible(truth)
        # Check optical reversibility on every geometrically eligible reference ray.
        light=np.dstack([truth,np.full_like(z,-250.)])
        halfway=normalize(normalize(light-z[...,None]*V)-normalize(V))
        assert np.nanmax(np.linalg.norm((halfway-n)[valid],axis=-1))<1.e-5
        for m in IMAGES:
            pred=np.load(OUT/(s+'_'+m+'.npz'))
            for kind in ['rgb','combined']:
                a,b=pred[kind+'_z'],pred[kind+'_n']
                alpha=np.rad2deg(np.arccos(np.clip((b*n).sum(-1),-1,1)))
                ideal=np.linalg.norm(to_screen(a,n)-truth,axis=-1)
                if kind=='rgb':
                    # Check assumed gradient orientation and visibility on a front-parallel plane.
                    flat=np.full_like(z,350.)
                    y,x=np.gradient(V*flat[...,None],axis=(0,1))
                    assert np.max(np.abs(normalize(np.cross(y,x))-[0,0,1]))<1.e-6
                tests.append(dict(shape=s,mode=m,strategy=kind,target_count=int(valid.sum()),
                    median_z_error=np.median(abs(z-a)[valid]),median_normal_deg=np.median(alpha[valid]),
                    median_ideal_normal_offset=np.nanmedian(ideal[valid])))
    save(OUT/'diagnosis.csv',tests)
    for kind in ['rgb','combined']:
        print(kind,*[np.mean([r[key] for r in tests if r['strategy']==kind]) for key in ('median_z_error','median_normal_deg')])
    for s in MORE:
        p=next(r for r in read('aim.csv') if r['shape']==s)
        print(s,round(float(p['fraction'])*100,1),*(round(float(r['p95']),2) for r in out if r['shape']==s))
if __name__=='__main__':analysis()
