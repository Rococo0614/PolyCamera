"""No CAD, no depth prior. Reprocess every view, even the starting view, from native Stokes maps."""
from poses10 import *
import csv,time,json
import numpy as np
from extension_rules import Geometry,witnesses,project,C,X,Y,Z,uv,V
import measure
measure.base=ROOT
A=np.stack([X,Y,Z])
def decode(s):
    out=ROOT/'points'/s
    dest=out/'optical.npz'
    if dest.exists():return
    log=measure.record(source(s))
    with (out/'jobs.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow('scene,frame,status,emitted,received,blobs,errors,flux_W'.split(','));w.writerows(log)
    # Same de-duplication as rules08.raw_points. The start view's native
    # files live in 08 but its decoded CSV is stored here.
    a=np.loadtxt(out/'selected.csv',delimiter=',',skiprows=1,ndmin=2)
    z=(a[:,10:13]-C)@(-Z);p=a[:,1:3]
    dup=(a[:,7,None]==a[None,:,7])&(np.linalg.norm(p[:,None]-p[None,:],axis=-1)<110)
    a=a[~(dup&(z[:,None]>z[None,:]+1)).any(1)]
    num={k.stem:json.loads(k.read_text())['unique_samples'] for k in (source(s)/'input1').glob('LED*.json')}
    samples=np.array([num['LED%03d'%(j+1)] for j in a[:,0]])
    assert len(a)>=10
    g=Geometry(a,samples)
    # Reuse the existing median_verify selector. Only the median is consumed.
    med=np.full(len(a),np.nan)
    for j in np.unique(g.frame):
        other=g.frame!=j
        if other.sum()>=5 and len(np.unique(g.lamp[other]))>=3:med[~other]=np.median(g.z[other])
    keep=abs(g.z-med)<=10
    agree=witnesses(g)
    ok=keep|((keep.mean()<.75)&(agree>=3))
    tz,conf=project(g,ok)
    if tz is None:tz=np.full(conf.shape,np.nan)
    # Origin is the calibrated center of rotation, not the center of mass.
    R=basis(s)
    xyz=((a[:,10:13]-C)@A.T+[0.,0.,350.])@R
    n=g.n@R
    patches=([0.,0.,350.]+tz[conf,None]*V[conf])@R
    assert np.allclose(xyz,([0.,0.,350.]+g.z[:,None]*np.c_[(g.p-[1223.5,1023.5])/[4760,-4760],-np.ones(len(g.p))])@R,atol=1.e-6)
    if s=='bunny2':
        with np.load(PREV/'stage2'/s/'grid_control.npz') as ref:
            assert np.array_equal(ok,ref['accepted']) and np.array_equal(tz,ref['estimate'])
        print('Zero view reproduces the original non-network control exactly.',flush=True)
    np.savez_compressed(dest,a=a,ok=ok,xyz=xyz,n=n,conf=conf,patch=patches,depth=tz[conf],
        uv=uv[conf],median=med,support=agree)
    print('READY',s,len(a),ok.sum(),len(patches),flush=True)
if __name__=='__main__':
    for s in PLAN:
        if '--ready' in sys.argv and not ready(s):continue
        start=time.monotonic()
        while not ready(s):
            if time.monotonic()-start>200:raise TimeoutError(s)
            time.sleep(2)
        decode(s)
