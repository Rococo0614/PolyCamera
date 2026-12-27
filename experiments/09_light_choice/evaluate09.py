"""Scoring only. Choosing a pair is complete before opening the 08 CAD reference."""
from plan import *
from concurrent.futures import ProcessPoolExecutor
def pointing(s):
    t=np.load(SRC/'scores'/'confirmation'/(s+'.npz'))
    z,n=t['z'],t['n']
    truth=to_screen(z,n)
    good=feasible(truth)
    out=[]
    for m in IMAGES:
        r=np.load(OUT/(s+'_'+m+'.npz'))
        for kind in ['rgb','geometry','combined','correct_n','correct_z']:
            a=r['rgb_z'] if kind=='correct_n' else z if kind=='correct_z' else r[kind+'_z']
            b=n if kind=='correct_n' else r['rgb_n'] if kind=='correct_z' else r[kind+'_n']
            pred=to_screen(a,b)
            valid=good&feasible(pred)
            err=np.linalg.norm(pred-truth,axis=-1)
            out.append(dict(shape=s,mode=m,strategy=kind,eligible=good.sum(),fraction=good.sum()/np.isfinite(z).sum(),
                            inbounds=valid.sum()/good.sum(),radius05=(valid&(err<=.5)).sum()/good.sum(),
                            radius5=(valid&(err<=5)).sum()/good.sum(),radius10=(valid&(err<=10)).sum()/good.sum()))
    return out
def run(s):
    results=[]
    seen={}
    for pair in OPTIONS:
        g=decode(s,PILOT+pair)
        for m in IMAGES:
            mask=gate(g,image_depth(s,m))
            key=(g.p.tobytes(),g.z.tobytes(),mask.tobytes())
            if key not in seen:
                z,conf=project(g,mask)
                if z is None:z=g.tangent
                t=np.load(SRC/'scores'/'confirmation'/(s+'.npz'))['z']
                err=abs(z-t)[np.isfinite(t)]
                seen[key]=dict(med=np.median(err),p95=np.percentile(err,95),within1=np.mean(err<=1),
                  supported=conf[np.isfinite(t)].mean(),accepted=int(mask.sum()),fallback=int(mask.sum()<3))
            results.append(dict(shape=s,mode=m,a=pair[0],b=pair[1],**seen[key]))
    return results
def report():
    def read(fn):
        with (OUT/fn).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
    options=read('all_pairs.csv');decisions=read('choice.csv');aim=read('aim.csv')
    out=[]
    for s in MORE:
        for m in IMAGES:
            rows=[r for r in options if (r['shape'],r['mode'])==(s,m)]
            assert len(rows)==15
            which={a['strategy']:(int(a['a']),int(a['b'])) for a in decisions if (a['shape'],a['mode'])==(s,m)}
            which.update(fixed=FIXED,random=None)
            for kind,pair in which.items():
                rr=[x for x in rows if pair is None or (int(x['a']),int(x['b']))==pair]
                assert len(rr)==(15 if pair is None else 1)
                out.append(dict(shape=s,mode=m,strategy=kind,**{k:np.mean([float(q[k]) for q in rr]) for k in ['med','p95','within1','supported','accepted','fallback']}))
    save(OUT/'results.csv',out)
    for table,metrics in [(aim,['fraction','inbounds','radius05','radius5','radius10']),(out,['med','p95','within1','supported','accepted','fallback'])]:
        means=[]
        for kind in dict.fromkeys(x['strategy'] for x in table):
            r=[x for x in table if x['strategy']==kind]
            means.append(dict(strategy=kind,**{k:np.mean([float(x[k]) for x in r]) for k in metrics}))
            print(kind,*(round(means[-1][k],5) for k in metrics))
        save(OUT/('aim_means.csv' if table is aim else 'means.csv'),means)
if __name__=='__main__':
    if len(sys.argv)>1:report()
    else:
        save(OUT/'aim.csv',[q for s in MORE for q in pointing(s)])
        with ProcessPoolExecutor(max_workers=4) as pool:
            vals=list(pool.map(run,MORE))
        save(OUT/'all_pairs.csv',[q for batch in vals for q in batch])
        report()
