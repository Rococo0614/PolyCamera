"""Stage 2. Freeze all constants before scoring the six confirmation scenes.
Physical interpolation is computed directly from measured points and normals.
"""
from rules08 import *
from second_pass import MORE
def witnesses(g):
    # A different lamp, a different exposure and independent image location are required.
    i,j=cKDTree(g.p).query_pairs(140,output_type='ndarray').T
    d=g.a[i,10:13]-g.a[j,10:13]
    n,m=g.a[i,13:16],g.a[j,13:16]
    keep=(np.linalg.norm(g.p[i]-g.p[j],axis=1)>4)&(g.frame[i]!=g.frame[j])
    keep&=(np.abs(np.sum(d*(n+m)*.5,axis=1))<=.6)&(np.sum(n*m,axis=1)>=np.cos(np.deg2rad(25)))
    support=np.zeros((len(g.a),10),bool)
    i,j=i[keep],j[keep]
    support[i,g.frame[j]]=True
    support[j,g.frame[i]]=True
    return support.sum(1)
def project(g,accepted):
    # Avoid extrapolating a candidate with a near-grazing denominator.
    ids=np.flatnonzero(accepted)
    if len(ids)<3:return None,np.zeros((W,W),bool)
    d,j=cKDTree(g.p[ids]).query(uv.reshape(-1,2),k=min(len(ids),10))
    ix=ids[j]
    rel=(g.p-op.A0)/F
    v0=np.c_[rel[:,0],-rel[:,1],-np.ones(len(g.p))]
    h=np.sum(g.n*v0,axis=1)*g.z
    z=h[ix]/np.minimum(-.15,np.sum(g.n[ix]*V.reshape(-1,1,3),axis=-1))
    estimate=middle(z,1/(64+d**2))
    close=(abs(z-estimate[:,None])<=1.)&(d<=80)
    quorum=distinct(close,g.lamp[ix])>=3
    return estimate.reshape(W,W),quorum.reshape(W,W)
def secondary(g,good,constant,prior,physical):
    fail=good.mean()<.75
    agreement=witnesses(g)
    accept=good|(fail&(agreement>=3))
    tang,conf=project(g,accept)
    simple,_=project(g,constant)
    if tang is None:tang=g.tangent
    if simple is None:simple=g.tangent
    # Full reference kept intact. For weak consensus, keep RGB residual fusion.
    # If RGB disagrees with >25% of all anchors, bypass its dense prediction.
    combination=np.where(conf|fail,tang,prior)
    # Optical branch reported on its own and not attributed to the RGB test.
    full=physical if g.flat else combination
    return dict(anchor_tangent=tang,constant_tangent=simple,blend=combination,blend_flux=full,
                accepted=accept,recovered=(~good)&accept,confident=conf,failed_prior=fail,
                supporters=agreement)
def run(group):
    for s in {'development':TRAINLESS,'holdout':HOLD,'confirmation':MORE}[group]:
        g=Geometry(*raw_points(s))
        out=BASE/'stage2'/s;out.mkdir(exist_ok=True,parents=True)
        for m in LIGHTS:
            path=BASE/'predictions'/s
            a=np.genfromtxt(path/(m+'.csv'),delimiter=',',names=True)
            assert np.allclose(np.c_[a['u'],a['v']],g.p)
            with np.load(path/(m+'.npz')) as d:
                ans=secondary(g,a['rgb10'].astype(bool),a['median10'].astype(bool),d['pre10'],d['hybrid'])
            np.savez_compressed(out/(m+'.npz'),**ans)
        print(s,'complete',flush=True)
if __name__=='__main__':
    for g in sys.argv[1:]:run(g)
