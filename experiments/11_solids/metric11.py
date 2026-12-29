"""Mesh evaluation only. Reuse the 10 area definitions and score the full GT as a control."""
from batch import *
import subprocess,struct
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
sys.path.insert(0,str(RIG/'supplement'))
from nearest import norm,area,sample,Nearest
def distance(t,p):
    if not len(t):return np.full(len(p),np.inf),np.full(len(p),-1)
    if not len(p):return np.empty(0),np.empty(0,int)
    payload=struct.pack('<ii',len(t),len(p))+np.asarray(t,dtype='<f8').tobytes()+np.asarray(p,dtype='<f8').tobytes()
    a=subprocess.run([str(ROOT/'SurfaceDistance.exe')],input=payload,capture_output=True,check=True)
    r=np.frombuffer(a.stdout,dtype=[('d','<f8'),('i','<i4')])
    assert len(r)==len(p) and (r['i']>=0).all() and np.isfinite(r['d']).all()
    return r['d'],r['i']
def underside(v,t,n):
    m=n[t].mean(1)
    down=m[:,1]<-np.sqrt(.5)*norm(m)
    if not np.any(down):return down
    # Weld only physically coincident vertices for component labelling (sharp CAD normals).
    _,p,ix=np.unique(np.round(v,7),axis=0,return_index=True,return_inverse=True)
    j=ix[t[down]]
    graph=coo_matrix((np.ones(j.size),(j.ravel(),np.roll(j,1,axis=1).ravel())),shape=(len(p),)*2)
    _,labels=connected_components(graph,directed=False)
    seeds=np.flatnonzero(v[:,1]<=v[:,1].min()+1.e-7)
    return down&np.isin(labels[ix[t[:,0]]],labels[ix[seeds]])
def stats(e,w=None):
    e=np.abs(e)
    if len(e)==0:return dict(n=0,mean=np.nan,med=np.nan,p95=np.nan,p99=np.nan,within1=np.nan,over10=np.nan,maximum=np.nan)
    if not np.isfinite(e).all():
        assert np.isinf(e).all()
        return dict(n=len(e),mean=np.nan,med=np.nan,p95=np.nan,p99=np.nan,within1=0.,over10=np.nan,maximum=np.nan)
    if w is None:
        mean=e.mean();med,p95,p99=np.percentile(e,[50,95,99]);g=(e<=1.).mean();b=(e>10).mean()
    else:
        w=w/w.sum()
        j=np.argsort(e);m=np.searchsorted(np.cumsum(w[j]),[.5,.95,.99])
        med,p95,p99=e[j[m]]
        mean=e@w;g=w[e<=1].sum();b=w[e>10].sum()
    return dict(n=len(e),mean=mean,med=med,p95=p95,p99=p99,within1=g,over10=b,maximum=e.max())
def test():
    rng=np.random.default_rng(772)
    t=rng.normal(size=(100,3,3));p=rng.normal(size=(140,3))
    d,idx=distance(t,p)
    assert np.allclose(d,Nearest(t)(p),atol=1e-8)
    print('BVH vs SciPy brute radius test',abs(d-Nearest(t)(p)).max())
    from capture import X,Y,Z,O
    orig=np.load(initial('bunny2')/'part.npz')
    m=(orig['v']-O)@np.stack([X,Y,Z]).T
    t=m[orig['t']]
    d0=np.load(RIG/'supplement'/'comparison.npz')
    j=rng.choice(len(d0['q']),size=2000,replace=False)
    assert np.max(abs(distance(t,d0['q'][j])[0]-d0['out'][j]))<1.e-8
    print('Verified 2000 archived bunny distances')
if __name__=='__main__':test()
