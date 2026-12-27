"""CAD restricted to final evaluation, single new mask or complete study."""
from receive09 import *
from second_pass import setup
def score(s):
    import new_scenes
    body=new_scenes.sample(s)
    true=np.load(SRC/'scores'/'confirmation'/(s+'.npz'))['z']
    valid=np.isfinite(true)
    with (OUT/'results.csv').open(encoding='utf-8-sig') as f:bench=list(csv.DictReader(f))
    results=[]
    for m in IMAGES:
        for method in KINDS:
            data=np.load(OUT/'recovered'/s/(m+'_'+method+'.npz'))
            t=data['z']
            err=abs(t[valid]-true[valid])
            a=data['obs']
            ok=data['accepted']
            rare=np.isin(a[:,0]+1,FIXED)
            k=op.sight(a[:,1:3])
            j,p,n=body.cast(C,k)
            e=np.full(len(k),np.nan);e[j]=a[j,9]-np.linalg.norm(p-C,axis=1)
            hit=(abs(e)<=1)&ok
            severe=(abs(e)>10)&ok
            row=dict(shape=s,mode=m,strategy=method,med=np.median(err),p95=np.percentile(err,95),within1=np.mean(err<=1),
                support=np.mean(data['conf'][valid]),n=len(k),accepted=ok.sum(),kept_good=hit.sum(),kept_bad=severe.sum(),
                new_accepted=(rare&ok).sum(),new_good=(rare&hit).sum(),new_bad=(rare&severe).sum(),misses=np.sum(ok&~np.isfinite(e)))
            if method=='fixed':
                prior,=[q for q in bench if q['shape']==s and q['mode']==m and q['strategy']=='fixed']
                assert all(np.isclose(float(prior[f]),float(row[f])) for f in ['med','p95','within1','accepted'])
            np.savetxt(OUT/'recovered'/s/(m+'_'+method+'.csv'),np.c_[a[:,1:3],a[:,7]+1,rare,ok,a[:,9],e],
                 delimiter=',',header='u,v,light,additional,accepted,range_mm,signed_range_error_for_scoring',comments='')
            results.append(row)
    return results
def run():
    setup()
    choices=sys.argv[1:] or MORE
    res=[r for s in choices for r in score(s)]
    means=[]
    for kind in KINDS:
        rows=[r for r in res if r['strategy']==kind]
        vs=[r for r in res if r['strategy']=='fixed']
        item=dict(method=kind,**{k:np.mean([r[k] for r in rows]) for k in ['med','p95','within1','support']},
           **{k:sum(int(r[k]) for r in rows) for k in ['n','accepted','kept_good','kept_bad','new_accepted','new_good','new_bad','misses']},
           better=sum(r['p95']<t['p95']-1.e-6 for r,t in zip(rows,vs)),worse=sum(r['p95']>t['p95']+1.e-6 for r,t in zip(rows,vs)))
        print(kind,*(round(v,4) for v in list(item.values())[1:]))
        means.append(item)
    if not sys.argv[1:]:
        save(OUT/'native_scores.csv',res)
        save(OUT/'native_means.csv',means)
if __name__=='__main__':run()
