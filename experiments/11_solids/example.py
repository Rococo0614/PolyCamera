"""Trace one legitimate ambiguous XMP highlight all the way to a reconstructed patch."""
from batch import *
import numpy as np,csv
from extension_rules import C,X,Y,Z,uv,V,F,op,middle,distinct
from scipy.spatial import cKDTree
import measure
from estimate import L,low_angle
from design import native
from scipy import ndimage
from decode11 import rawdir,target,loadrows
def sample():
    s=v='bunny2';r=rawdir(s,v)
    h=np.load(target(s,v));a=h['a'];i=88;b=a[i]
    assert h['ok'][i] and b[7]==59
    hyp=loadrows(r/'hypotheses.csv',17)
    take=(hyp[:,:3]==b[:3]).all(1)
    options=hyp[take]
    assert len(options)==2
    f=int(b[0]);q,u=b[4:6]
    rho=np.hypot(q,u);ao=.5*np.rad2deg(np.arctan2(u,q))
    theta=low_angle(np.array([rho]))[0]
    ray=op.sight(b[1:3]);k=ray@(-Z)
    xp=folder(s,v)/'camera'/f'LED{f+1:03}'/'Entrance.xmp'
    mmap=native.Xmp(xp)
    st=np.stack(list(mmap.planes(False))).astype(float)
    num=json.loads((folder(s,v)/'input1'/f'LED{f+1:03}.json').read_text())['unique_samples']
    ratio=st[0]*num*1.e-6
    labels,_=ndimage.label((ratio>.007)&(ratio<.155),structure=np.ones((3,3)))
    px,py=np.rint(b[1:3]-[632,432]).astype(int)
    tag=labels[py,px];assert tag>0
    y,x=np.where(labels==tag)
    I,Q,U,S=st[:,y,x]
    total=I.sum()
    assert np.allclose([np.average(x+632,weights=I),np.average(y+432,weights=I),total,Q.sum()/total,U.sum()/total],b[1:6])
    np.savetxt(ROOT/'spot.csv',np.c_[x+632,y+432,I,Q,U,S],delimiter=',',header='u,v,I,Q,U,V',comments='')
    print('frame pixel iqu rho aolp theta k',f+1,b[1:3],total,Q.sum(),U.sum(),rho,ao,np.rad2deg(theta),k)
    print('pixels',len(I),'hits',b[6],'normal camera',b[13:16]@np.stack([X,Y,Z]).T)
    ex=[]
    for o,ns in zip(options,h['seeds'][take]):
        lamp=int(o[7]);l=L[f,lamp%30]
        ac=(l-C)@ray;bc=np.linalg.norm(np.cross(l-C,ray))
        assert abs(ac+bc/np.tan(2*theta)-o[9])<1.e-6
        ex.append(dict(lamp=lamp+1,alpha_diff_deg=o[8],a=ac,b=bc,range_mm=o[9],z_mm=o[9]*k,seeds=ns))
    print(ex)
    print('other frames median',h['median'][i],'voting',h['support'][i])
    lamp=L[f,int(b[7])%30]
    def distance(du=0,dv=0,dr=0):
        return float(op.invert(lamp,b[1:3]+[du,dv],np.asarray(rho+dr))[0])
    effects=[(label,distance(*d)-b[9]) for label,d in [('u+0.1px',(.1,0,0)),('v+0.1px',(0,.1,0)),
            ('rho+.001',(0,0,.001)),('rho-.001',(0,0,-.001))]]
    print('local effects (mm)',effects)
    ix=np.flatnonzero(h['ok'])
    dist,j=cKDTree(a[ix,1:3]).query(uv.reshape(-1,2),k=10)
    near=ix[j];p=a[:,1:3];z=(a[:,10:13]-C)@(-Z);n=a[:,13:16]@np.stack([X,Y,Z]).T
    rel=(p-op.A0)/F
    top=np.sum(np.c_[rel[:,0],-rel[:,1],-np.ones(len(z))]*n,1)*z
    pred=top[near]/np.minimum(-.15,np.sum(n[near]*V.reshape(-1,1,3),axis=-1))
    depth=middle(pred,1/(64+dist**2));close=(abs(pred-depth[:,None])<=1)&(dist<=80)
    voters=distinct(close,a[near,7].astype(int))
    conf=voters>=3
    assert np.array_equal(conf,h['conf'].ravel())
    assert np.allclose(depth[conf],h['depth'])
    camefrom=(near==i)&(abs(pred-depth[:,None])<1.e-8)
    co=conf&camefrom.any(1)
    which=np.flatnonzero(co)
    chosen=which[np.argmin(np.linalg.norm(uv.reshape(-1,2)[which]-b[1:3],axis=1))]
    print('wins',co.sum(),'votes',np.sum(conf&((near==i)&close).any(1)), 'example',uv.reshape(-1,2)[chosen],depth[chosen],voters[chosen])
    np.savetxt(ROOT/'example_patch.csv',np.c_[a[near[chosen],7]+1,dist[chosen],pred[chosen],close[chosen],camefrom[chosen]],delimiter=',',header='lamp,pixel_distance,tangent_Z,voted,weighted_median',comments='')
    # Only now access the independent comparison, never used above.
    gt=np.load(RIG/'scores'/'audit.npz')
    truth=b[9]-gt['ae'][i]
    info=dict(frame=f+1,px=b[1:3].tolist(),I=total,Q=Q.sum(),U=U.sum(),rho=rho,ao=ao,theta=np.rad2deg(theta),
          median=h['median'][i],options=ex,effects=effects,gt_range=truth,gt_depth=k*truth,
          wins=int(co.sum()),pixel=uv.reshape(-1,2)[chosen].tolist(),depth=depth[chosen],voters=int(voters[chosen]))
    (ROOT/'example.json').write_text(json.dumps(info,indent=2,default=lambda n:n.item()))
if __name__=='__main__':sample()
