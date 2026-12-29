"""Locked diagnostic replays. The production geometry and its decoding outputs are read-only.
A: skip the seed test and choose the minimum angular residual on all eligible blobs.
B: replace only the lamp choice at the final kept spots before reprojection.
C: keep final associations, but extend each accepted anchor with its own constant axial depth.
D: replay the original measured tangent branch for a numerical cross-check.
"""
from collect11 import *
from decode11 import witnesses,project,faces,V
from types import SimpleNamespace
def select_view(s,v,mode):
    final=np.load(target(s,v))
    use=final['a'][final['ok']]
    if mode in ['angle_all','angle_kept']:
        h=loadrows(rawdir(s,v)/'hypotheses.csv',17)
        best={}
        for opt in h:
            key=tuple(opt[:3])
            if key not in best or best[key][8]>opt[8]:best[key]=opt
        if mode=='angle_kept':
            a=np.array([best[tuple(r[:3])] for r in use]).reshape(-1,17)
            assert np.array_equal(a[:,:7],use[:,:7])
        else:a=np.array(list(best.values())).reshape(-1,17)
    else:a=use
    def geom(a):
        g=SimpleNamespace(a=a,p=a[:,1:3],frame=a[:,0].astype(int),lamp=a[:,7].astype(int),n=a[:,13:16]@A.T,z=(a[:,10:13]-C)@(-Z))
        return g
    if mode=='angle_all':
        g=geom(a)
        same=(g.lamp[:,None]==g.lamp)&(norm2(g.p[:,None,:]-g.p[None,:,:])<110)
        g=geom(a[~(same&(g.z[:,None]>g.z[None,:]+1)).any(1)])
        med=np.full(len(g.a),np.nan)
        for j in np.unique(g.frame):
            other=g.frame!=j
            if other.sum()>=5 and len(np.unique(g.lamp[other]))>=3:med[~other]=np.median(g.z[other])
        k=abs(g.z-med)<=10
        if len(k) and k.mean()<.75:k|=witnesses(g)>=3
        a=g.a[k]
    g=geom(a)
    if mode=='constant':g.n[:]=[0.,0.,1.]
    if mode=='angle_kept' and np.array_equal(a,use):mode='original'
    if mode=='original':
        return a,final['patch'],final['tri']
    tz,conf=project(g,np.ones(len(a),bool))
    if tz is None:tz=np.full(conf.shape,np.nan)
    return a,([0.,0.,350.]+tz[conf,None]*V[conf])@basis(v),faces(conf,tz[conf])
def norm2(x):
    return np.linalg.norm(x,axis=-1)
def replay(s,mode):
    poses=[select_view(s,v,mode) for v in PLAN]
    # Scoring starts here. No predicted point, facet or decision can use the reference.
    r=ROOT/'results'/s
    if mode=='angle_all':ae=np.concatenate([a[:,9]-first(s,v,a[:,1:3]) for v,(a,p,t) in zip(PLAN,poses)])
    else:ae=np.load(r/'slant.npz')['same_spots_angle' if mode=='angle_kept' else 'accepted']
    with np.load(initial(s)/'part.npz') as m:
        v=(m['v']-O)@A.T;n=m['n']@A.T;f=m['t']
    gt=v[f];base=underside(v,f,n)
    ref=np.load(r/'evaluation.npz');p=ref['p'];ok=ref['gtmask']
    gap=np.full(len(p),np.inf);out=[];weights=[]
    for stage,subset in zip((12,13,14),(poses[:12],poses[12:13],poses[13:])):
        tri=np.concatenate([q[t] for a,q,t in subset])
        if not len(tri):continue
        gap=np.minimum(gap,distance(tri,p)[0])
        q,_,_=sample(tri,200000 if stage==12 else 50000,20261229+stage-12)
        dgt,ix=distance(gt,q)
        exclude=base[ix].copy()
        if base.any():
            low=gt[base]
            h=np.flatnonzero((q[:,1]-low[:,:,1].max()<=dgt+1.e-7)&~exclude)
            exclude[h]=distance(low,q[h])[0]<=dgt[h]+1.e-8
        out.append(dgt[~exclude]);weights.append(np.full((~exclude).sum(),area(tri).sum()/len(q)))
    e=np.concatenate(out) if out else np.empty(0)
    w=np.concatenate(weights) if weights else np.empty(0)
    both=stats(np.r_[e,gap[ok]],np.r_[w/w.sum(),np.full(ok.sum(),1/ok.sum())]) if len(w) else stats(e)
    row=dict(shape=s,mode=mode,accepted=len(ae),anchor_ok1=(abs(ae)<=1).sum(),anchor_miss=np.isnan(ae).sum(),
        anchor_bad10=(abs(ae)>10).sum(),anchor_p95=stats(ae[np.isfinite(ae)])['p95'],
        supported=sum(len(q) for a,q,t in poses),faces=sum(len(t) for a,q,t in poses),
        coverage=stats(gap[ok])['within1'],precision=stats(e,w)['within1'],mean=both['mean'],p95=both['p95'])
    if mode=='original':
        assert np.allclose(gap,ref['gaps'][-1],atol=1.e-8,rtol=0.)
        origin={r['metric']:r for r in load(r/'surface.csv') if r['views']=='14'}
        for h in ['mean','p95','coverage','precision']:
            metric=h if h in ['coverage','precision'] else 'both'
            assert np.isclose(float(origin[metric]['within1' if h==metric else h]),row[h],atol=1.e-8,rtol=0.,equal_nan=True)
    if mode=='angle_kept':assert row['supported']==int(load(r/'propagation.csv')[-1]['angle_pixels'])
    return row
def run(s):
    dst=ROOT/'results'/s/'controls.csv'
    if dst.exists():return
    lines=[]
    for mode in ('original','angle_kept','constant','angle_all'):
        q=replay(s,mode)
        lines.append(q);print(s,mode,*[round(float(q[k]),4) for k in ('accepted','coverage','precision','mean','p95')],time.ctime(),flush=True)
    temp=dst.with_suffix('.tmp')
    save(temp,lines);temp.replace(dst)
if __name__=='__main__':
    i,k=map(int,sys.argv[1:3])
    while True:
        todo=[s for s in OBJECTS[i::k] if not (ROOT/'results'/s/'controls.csv').exists()]
        if not todo:break
        worked=False
        for s in todo:
            if ready(s):run(s);worked=True
        if not worked:time.sleep(10)
