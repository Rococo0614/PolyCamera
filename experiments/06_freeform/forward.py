"""Independent geometric-optics simulation. CAD is confined to forward and score code."""
from pathlib import Path
import sys,time
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'04_intensity'))
import importlib.util
spec=importlib.util.spec_from_file_location('trace04',ROOT.parent/'04_intensity/trace.py')
tr=importlib.util.module_from_spec(spec)
spec.loader.exec_module(tr)
from common import C,X,Y,Z,N,PAT,op,norm,unit,np,cKDTree,dot,stretch,F
from geometry import O
from meshes import validate
from design import native
D=ROOT/'run'
SCALES=(1.,.94)
K=10
lo=np.array([632,432])
W=1184
tree=cKDTree(PAT.reshape(-1,2))
def wave(k,n):
    s=np.cross(k,n)
    bad=norm(s)<1.e-10
    if bad.any():
        tmp=k[bad]
        s[bad]=np.cross(tmp,np.eye(3)[np.argmin(abs(tmp),axis=1)])
    return unit(s)
def boundary(k,q,s,coef):
    return tr.boundary(k,q,s,coef)
def stokes(field):
    a,b=field.transpose(2,0,1)
    h=dot(a,a.conj()).real
    v=dot(b,b.conj()).real
    return np.c_[.5*(h+v),.5*(h-v),dot(a,b.conj()).real]
def sky(k):
    # Distant, smooth unpolarized angular RGB field. Backdrop behind the target is black.
    x,y,z=k@X,k@Y,k@Z
    lum=np.clip((z+.86)/.55,0,1)
    return lum[:,None]*np.c_[.8+.2*x,.8+.2*y,.8-.18*x+.08*y]
def paths(body,k,stats):
    j,p,n=body.cast(C,k)
    k=k[j]
    c=-dot(k,n)
    ok=(c>0)
    j,p,n,k,c=(v[ok] for v in (j,p,n,k,c))
    s=wave(k,n)
    a,b=tr.axes(k)
    axes=np.stack([a,b],axis=-1)
    rs,rp,ct=tr.fres(c,N)
    r=k+2*stretch(c)*n
    field=boundary(k,r,s,(rs,rp))@axes
    yield j,p,n
    yield 0,j,p,r,stokes(field)
    h=tr.trans(k,n,c,ct,N)
    T=boundary(k,h,s,(np.sqrt(1-rs**2),np.sqrt(1-rp**2)))@axes
    k=h
    # Order 1 = TT, order 2 = TRT, etc. Each reflected remainder continues inside.
    for order in range(1,K+2):
        prev=len(j)
        ii,p,n=body.cast(p+.002*k,k)
        c=dot(k[ii],n)
        valid=c>1.e-7
        ii,p,n,c=ii[valid],p[valid],n[valid],np.minimum(c[valid],1.)
        stats['failed_intersections']+=prev-len(ii)
        if not len(ii):return
        j,k,T=j[ii],k[ii],T[ii]
        cs=1.-N**2*(1.-c*c)
        ct=np.sqrt(cs+0j)
        rs=(N*c-ct)/(N*c+ct)
        rp=(c-N*ct)/(c+N*ct)
        s=wave(k,n)
        e=np.flatnonzero(cs>0)
        stats['tir']+=len(c)-len(e)
        if len(e):
            out=tr.trans(k[e],-n[e],c[e],ct[e].real,1/N)
            G=boundary(k[e],out,s[e],(np.sqrt(np.maximum(0,1-abs(rs[e])**2)),
                                      np.sqrt(np.maximum(0,1-abs(rp[e])**2))))@T[e]
            yield order,j[e],p[e],out,stokes(G)
        r=k-2*stretch(c)*n
        T=boundary(k,r,s,(rs,rp))@T
        power=stokes(T)[:,0]
        if order==K+1:
            stats['truncated_weight']+=power.sum()
        use=power>1.e-7
        if not use.any():return
        j,p,k,T=j[use],p[use],r[use],T[use]
def render():
    D.mkdir(exist_ok=True)
    t=time.time()
    body=tr.Body("free")
    validate(body.v,body.t,body.n)
    v,u=np.indices((W,W)).reshape(2,-1)
    uv=np.stack([u,v],axis=1)+lo
    depth=np.full(len(u),np.nan)
    rgbst=np.zeros((len(u),3,3),'f4')
    observations={s:[] for s in SCALES}
    white={s:np.zeros(len(u)) for s in SCALES}
    stats=dict(tir=0,failed_intersections=0,truncated_weight=0.,reblocked=0)
    for begin in range(0,len(u),35000):
        xy=uv[begin:begin+35000]
        g=paths(body,op.sight(xy),stats)
        j,p,n=next(g)
        depth[j+begin]=norm(p-C)
        if not len(j):continue
        for order,ix,p,k,st in g:
            clear=body.mesh.distance(p+.001*k,k)>1000
            stats['reblocked']+=int((~clear).sum())
            ix,p,k,st=(m[clear] for m in (ix,p,k,st))
            rows=begin+ix
            rgbst[rows]+=sky(k)[:,:,None]*st[:,None,:]
            active=(k@Z>0)&(norm(xy[ix]-op.A0)*250/F<=32)
            h=rows[active];v1=p[active]-C;r=k[active];en=st[active]
            for scale in SCALES:
                # Under scaling about C the internal path directions and all Fresnel weights
                # are identical, but the FIXED physical screen now has different intersections.
                dist=(-250-scale*(v1@Z))/(r@Z)
                rel=scale*v1+stretch(dist)*r
                a=np.c_[rel@X,rel@Y]
                sel=(dist>0)&(abs(a[:,0])<=120)&(abs(a[:,1])<=80)&(norm(a)>=32)
                white[scale][h[sel]]+=en[sel,0]
                dis,idx=tree.query(a,distance_upper_bound=.5)
                m=(dis<=.5)&sel
                if m.any():
                    observations[scale].append(np.c_[uv[h[m]],idx[m],np.full(m.sum(),order),en[m]])
        if begin%175000==0:print('rows',begin,'seconds',round(time.time()-t,1),flush=True)
    valid=np.isfinite(depth)
    assert (norm(rgbst[:,:,1:])<=rgbst[:,:,0]+1.e-5).all()
    np.savez_compressed(D/'passive.npz',rgbst=rgbst.reshape(W,W,3,3),lo=lo)
    for name,scale in zip(['A','B'],SCALES):
        obs=np.concatenate(observations[scale])
        key,inv=np.unique(np.c_[obs[:,:2],obs[:,2]//30].astype(int),axis=0,return_inverse=True)
        values=np.zeros((len(key),3))
        np.add.at(values,inv,obs[:,4:])
        assert (norm(values[:,1:])<=values[:,0]+1e-9).all()
        np.savez_compressed(D/f'camera_{name}.npz',xyf=key,st=values,wide=white[scale].reshape(W,W),lo=lo)
        np.savez_compressed(D/f'ref_{name}.npz',depth=scale*depth.reshape(W,W),obs=obs,lo=lo)
        print(name,'pixels',len(values),'first hits',int(valid.sum()),'paths',np.bincount(obs[:,3].astype(int)),flush=True)
    import json
    stats['first_hits']=int(valid.sum())
    stats['mean_residual']=float(stats['truncated_weight']/valid.sum())
    (D/'ray_stats.json').write_text(json.dumps(stats,indent=2))
    print(stats,round(time.time()-t,2),flush=True)
if __name__=='__main__':render()
