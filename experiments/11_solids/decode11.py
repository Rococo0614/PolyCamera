"""Frozen 07/08 rules identical to 10. A missing exposure or view contributes no evidence."""
from batch import *
from types import SimpleNamespace
import numpy as np,csv
from extension_rules import witnesses,project,C,X,Y,Z,uv,V
import measure
from estimate import support
from merge10 import faces
A=np.stack([X,Y,Z])
def target(s,v):return ROOT/'points'/name(s,v)/'optical.npz'
def rawdir(s,v):return ROOT/'jobs'/name(s,v)/'points'/folder(s,v).name
def loadrows(path,k):
    with path.open() as f:
        next(f)
        if f.readline()=='':return np.empty((0,k))
    a=np.loadtxt(path,delimiter=',',skiprows=1,ndmin=2)
    assert a.shape[1]==k
    return a
def decode(s,v):
    inp=folder(s,v);out=target(s,v);raw=rawdir(s,v)
    if out.exists():return
    out.parent.mkdir(exist_ok=True,parents=True)
    measure.base=ROOT/'jobs'/name(s,v)
    log=measure.record(inp)
    with (out.parent/'jobs.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow('scene,frame,status,emitted,received,blobs,errors,flux_W'.split(','));w.writerows(log)
    hyp=loadrows(raw/'hypotheses.csv',17)
    selected=loadrows(raw/'selected.csv',17)
    # The same near-duplicate suppression as 08.
    z=(selected[:,10:13]-C)@(-Z);p=selected[:,1:3]
    dup=(selected[:,7,None]==selected[None,:,7])&(np.linalg.norm(p[:,None]-p[None,:],axis=-1)<110)
    a=selected[~(dup&(z[:,None]>z[None,:]+1)).any(1)]
    g=SimpleNamespace(a=a,p=a[:,1:3],lamp=a[:,7].astype(int),frame=a[:,0].astype(int),
        z=(a[:,10:13]-C)@(-Z),n=a[:,13:16]@A.T)
    med=np.full(len(a),np.nan)
    for j in np.unique(g.frame):
        other=g.frame!=j
        if other.sum()>=5 and len(np.unique(g.lamp[other]))>=3:med[~other]=np.median(g.z[other])
    prelim=abs(g.z-med)<=10
    agree=witnesses(g) if len(a) else np.zeros(0,dtype=int)
    ok=prelim|((bool(len(a)) and prelim.mean()<.75)&(agree>=3))
    tz,conf=project(g,ok)
    if tz is None:tz=np.full(conf.shape,np.nan)
    R=basis(v)
    xyz=((a[:,10:13]-C)@A.T+[0.,0.,350.])@R
    n=g.n@R
    patches=([0.,0.,350.]+tz[conf,None]*V[conf])@R
    t=faces(conf,tz[conf])
    if s=='bunny2':
        old=RIG/('supplement' if PLAN[v][1] else '')/'points'/v/'optical.npz'
        with np.load(old) as prev:
            for k,m in dict(a=a,ok=ok,patch=patches,conf=conf,xyz=xyz,n=n).items():
                assert np.allclose(m,prev[k],rtol=0,atol=1e-9),k
    seeds=support(hyp,None,None,seeds_only=True)
    rec=dict(a=a,ok=ok,xyz=xyz,n=n,conf=conf,patch=patches,depth=tz[conf],uv=uv[conf],median=med,
             support=agree,tri=t,seeds=seeds,prelim=prelim,counts=[sum(r[5] for r in log),len(hyp),len(selected),
             len(a),ok.sum(),len(patches),len(t)])
    tmp=out.with_name('saving.npz')
    np.savez_compressed(tmp,**rec)
    tmp.replace(out)
    print('READY',name(s,v),*rec['counts'],flush=True)
if __name__=='__main__':
    while True:
        todo=[(s,v) for s,v in pairs() if not target(s,v).exists()]
        if not todo:break
        worked=False
        for s,v in todo:
            if not complete(folder(s,v)):continue
            decode(s,v);worked=True
        if '--ready' in sys.argv:break
        if not worked:time.sleep(6)
