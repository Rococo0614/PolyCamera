"""Euclidean point-to-triangle distance. Exact candidate bounds, including distant outliers."""
import numpy as np
from scipy.spatial import cKDTree
def dot(a,b):return np.einsum('ij,ij->i',a,b)
def norm(a):return np.sqrt(dot(a,a))
def area(t):
    return .5*norm(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]))
def dist2(p,t):
    a,b,c=t.transpose(1,0,2)
    u,v,r=b-a,c-a,p-a
    n=np.cross(u,v)
    n2=dot(n,n)
    # Barycentric coordinates times the squared area of the parallelogram.
    w1=dot(np.cross(r,v),n);w2=dot(np.cross(u,r),n)
    inside=(w1>=0)&(w2>=0)&(w1+w2<=n2)&(n2>0)
    def edge(r,u):
        f=np.clip(dot(r,u)/np.maximum(1.e-100,dot(u,u)),0.,1.)
        h=r-u*f[:,None]
        return dot(h,h)
    boundary=np.minimum(np.minimum(edge(r,u),edge(r,v)),edge(p-b,c-b))
    return np.where(inside,dot(r,n)**2/np.maximum(n2,1.e-100),boundary)
class Nearest:
    def __init__(self,t):
        self.t=t
        centers=t.mean(1)
        r=np.sqrt(((t-centers[:,None,:])**2).sum(2).max(1))
        self.parts=[]
        for sel in (r<=.28,(r>.28)&(r<=.40),r>.40):
            j=np.flatnonzero(sel)
            if j.size:self.parts.append((cKDTree(centers[j]),j,r[j].max()))
        self.index=cKDTree(centers)
        self.centers=centers;self.r=r
    def __call__(self,points,upper=None):
        # Distance to union with an existing surface if upper is provided.
        hi=np.full(len(points),np.inf) if upper is None else upper.copy()
        for start in range(0,len(points),5000):
            rows=slice(start,start+5000)
            p=points[rows];best=hi[rows]
            nearest=self.index.query(p)[1]
            np.minimum(best,np.sqrt(dist2(p,self.t[nearest])),out=best)
            # Any triangle closer than best must have its centroid within best + bounding radius.
            for tree,idx,rad in self.parts:
                ids=tree.query_ball_point(p,best+rad+1.e-9,return_sorted=False)
                lengths=np.fromiter(map(len,ids),dtype=np.int64,count=len(p))
                if lengths.sum()==0:continue
                i=np.repeat(np.arange(len(p)),lengths)
                j=idx[np.concatenate(ids).astype(int)]
                delta=self.centers[j]-p[i]
                ok=dot(delta,delta)<=(best[i]+self.r[j]+1.e-9)**2
                i,j=i[ok],j[ok]
                for b in range(0,len(i),60000):
                    k=i[b:b+60000];f=j[b:b+60000]
                    np.minimum.at(best,k,np.sqrt(dist2(p[k],self.t[f])))
        return hi
def sample(t,k,seed):
    rng=np.random.default_rng(seed)
    a=area(t)
    cdf=np.cumsum(a)
    j=np.searchsorted(cdf,(np.arange(k)+rng.random(k))/k*cdf[-1])
    bary=rng.dirichlet([1,1,1],size=k)
    return np.einsum('ijk,ij->ik',t[j],bary),j,bary
if __name__=='__main__':
    t=np.array([[[0.,0.,0.],[1.,0.,0.],[0.,1.,0.]]])
    p=np.array([[.2,.2,-2],[1.,1.,1.],[-2.,-3.,0],[.1,.1,0],[.5,-1,0]])
    assert np.allclose(Nearest(t)(p)**2,[4.,1.5,13.,0.,1.])
    rng=np.random.default_rng(681)
    t=rng.random((700,3,3))
    p=rng.normal(size=(90,3))
    d=np.sqrt(np.array([dist2(np.repeat(pt[None],len(t),axis=0),t).min() for pt in p]))
    assert np.allclose(d,Nearest(t)(p))
    assert np.allclose(d,Nearest(t[:137])(p,Nearest(t[137:])(p)))
    print('Triangle and union checks passed')
