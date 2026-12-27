"""One decoder for all scenes. No mesh, ground truth, or shape name input."""
from common import *
from decode import gate
from scipy.ndimage import map_coordinates
def low_angle(rho):
    lo=np.zeros_like(rho);hi=lo+np.arctan(N)
    for _ in range(36):
        t=(lo+hi)/2
        use=op.degree(t)<rho
        lo,hi=np.where(use,t,lo),np.where(use,hi,t)
    return .5*(lo+hi)
def clusters(uvf,st,k):
    # One 8-connected mask per frame in the raw pixel grid.
    for f in range(10):
        i=np.flatnonzero((uvf[:,2]==f)&k)
        if not len(i):continue
        xy=uvf[i,:2]
        p=cKDTree(xy).query_pairs(1.45,output_type='ndarray')
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        nlab,labels=connected_components(coo_matrix((np.ones(len(p)),p.T),shape=(len(i),len(i))),directed=False)
        for j in range(nlab):
            sel=i[labels==j]
            I,Q,U=st[sel].sum(0)
            if I<=0:continue
            u,v=np.average(uvf[sel,:2],axis=0,weights=st[sel,0])
            yield [f,u,v,I,Q/I,U/I,len(sel)]
def candidates(obs,threshold=2):
    result=[]
    for f in range(10):
        sub=obs[obs[:,0]==f]
        if not len(sub):continue
        uv=sub[:,1:3];q,t=sub[:,4:6].T
        lamp=L[f];rho=np.hypot(q,t)
        gap=gate(uv,q,t,lamp)
        i,j=np.where((gap<=threshold)&(rho[:,None]>=.003)&(rho[:,None]<1))
        d,p=op.invert(lamp[j],uv[i],rho[i])
        v=op.sight(uv[i])
        n=unit(unit(lamp[j]-p)-v)
        # A source on the outward face emits into -Z. The observed point
        # must be beyond its plane, independently of the object's dimensions.
        ok=((p-C)@(-Z)>250)&np.isfinite(d)
        result.extend(np.c_[sub[i,:],f*30+j,gap[i,j],d,p,n,(gap[i]<=threshold).sum(1)][ok])
    return np.asarray(result).reshape(-1,17)
def support(a,wide,lo,seeds_only=False):
    # Across exposures, test local integrability without a curvature-sign prior.
    # Tangent error uses the average endpoint normal so that the first-order
    # change in the normal across a small curved patch cancels.
    if not len(a):return np.zeros(0,int)
    xy=a[:,1:3]
    i,j=cKDTree(xy).query_pairs(140,output_type='ndarray').T
    z=norm(xy[i]-xy[j])
    ok=(z>4)&(a[i,7]!=a[j,7])
    i,j=i[ok],j[ok]
    if wide is not None:
        lamb=np.linspace(0,1,21)
        sample=(xy[i,None,:]*(1-lamb[:,None])+xy[j,None,:]*lamb[:,None])-lo
        profile=map_coordinates(wide,[sample[:,:,1],sample[:,:,0]],order=1)
        ok=(profile.min(1)>.003)&(np.max(abs(np.diff(profile,axis=1)),1)<.020)
        i,j=i[ok],j[ok]
    p=a[:,10:13];n=a[:,13:16]
    delta=p[i]-p[j]
    err=abs(dot(delta,.5*(n[i]+n[j])))
    ok=(err<1.)&(dot(n[i],n[j])>np.cos(np.deg2rad(30)))
    if seeds_only:
        hits=np.r_[i[ok&(a[j,16]==1)],j[ok&(a[i,16]==1)]]
        return np.bincount(hits,minlength=len(a))
    return np.bincount(np.r_[i[ok],j[ok]],minlength=len(a))
def resolve(a,wide,lo):
    # Resolve several possible lamp IDs of the same peak only when just one
    # passes a spatial support check against unambiguous, nearby estimates.
    supported=support(a,wide,lo,seeds_only=True)>=2
    b=a[supported]
    _,inv,cnt=np.unique(b[:,:3],axis=0,return_inverse=True,return_counts=True)
    return b[cnt[inv]==1]
def evaluate_frame(data,noise=0,seed=12,st_tol=.035):
    uvf,st,wide,lo=(data[k] for k in ['xyf','st','wide','lo'])
    st=st.copy()
    if noise:
        rng=np.random.default_rng(seed)
        st+=np.multiply(st[:,0,None],rng.normal(size=st.shape))*[noise,noise/10,noise/10]
    I,Q,U=st.T
    rho=np.hypot(Q,U)/np.maximum(I,1e-12)
    rs,rp=op.fresnel(low_angle(rho))
    # Front radiance of an illuminated, resolved patch in a dark scene.
    # Calibrated panel radiance = 1 in this simulation.
    clean=(np.abs(I/(.5*(rs+rp))-1)<=st_tol)&(rho<1)
    for mode,mask in [('raw',np.ones(len(Q),bool)),('intensity',clean)]:
        obs=np.asarray(list(clusters(uvf,st,mask))).reshape(-1,7)
        a=candidates(obs)
        alone=a[:,16]==1
        b=a[alone]
        yield mode,b,len(obs)
        counts=support(b,None,lo)
        yield mode+'_local',b[counts>=2],len(obs)
        counts=support(b,wide,lo)
        yield mode+'_edge',b[counts>=2],len(obs)
        yield mode+'_resolve',resolve(a,None,lo),len(obs)
        yield mode+'_fused',resolve(a,wide,lo),len(obs)
def record(folder):
    for method,rows,_ in evaluate_frame(np.load(folder/'camera.npz')):
        np.savetxt(folder/(method+'.csv'),rows,fmt='%.10g',delimiter=',',
            header='frame0,u,v,S0,q,t,pixels,lamp0,residual_deg,range_mm,X,Y,Z,nX,nY,nZ,angle_candidates',comments='')
if __name__=='__main__':
    for name in SHAPES:record(D/name)
