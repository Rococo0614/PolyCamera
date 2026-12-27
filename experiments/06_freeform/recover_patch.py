"""Blind decoder. No target shape, depth, scale, reference labels or Speos outputs."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'04_intensity'))
from estimate import op,low_angle,clusters,resolve,gate
from common import np,unit,norm,dot,stretch,L,X,Y,Z,C,F,cKDTree,ndi
D=ROOT/'run'
cols='frame0,u,v,I,q,t,pixels,lamp0,residual_deg,range_mm,X,Y,Z,nX,nY,nZ,angle_candidates'
def find(uvf,st,merge=False,raw=False):
    if merge:
        keys,idx=np.unique(uvf[:,:2],axis=0,return_inverse=True)
        uvf=np.c_[keys,keys[:,0]*0]
        acc=np.zeros((len(uvf),3))
        np.add.at(acc,idx,st)
        st=acc
    rho=norm(st[:,1:])/np.maximum(st[:,0],1.e-12)
    rs,rp=op.fresnel(low_angle(rho))
    mask=(abs(st[:,0]/(.5*(rs+rp))-1)<=.035)&(rho<1)
    if raw:mask[:]=True
    obs=np.asarray(list(clusters(uvf,st,mask))).reshape(-1,7)
    result=[]
    for f in np.unique(uvf[:,2]):
        t=obs[obs[:,0]==f]
        if not len(t):continue
        uv=t[:,1:3];q,u=t[:,4:6].T
        lamps=L.reshape(-1,3) if merge else L[f]
        gap=gate(uv,q,u,lamps)
        rho=np.hypot(q,u)
        i,j=np.where((gap<=2)&(rho[:,None]>=.003)&(rho[:,None]<1))
        d,P=op.invert(lamps[j],uv[i],rho[i])
        n=unit(unit(lamps[j]-P)-op.sight(uv[i]))
        ok=((P-C)@(-Z)>250)&np.isfinite(d)
        result.append(np.c_[t[i],f*30+j,gap[i,j],d,P,n,(gap[i]<=2).sum(1)][ok])
    a=np.vstack(result)
    # Same neighbour test as experiment 04. Need two uniquely matched seeds nearby.
    if not np.any(a[:,16]==1):return a[:0]
    return resolve(a,None,None)
def active(name):
    a=np.load(D/f'camera_{name}.npz')
    return a['xyf'],a['st']
def mask_and_features():
    p=np.load(D/'passive.npz')
    S=p['rgbst'].astype(float)
    rgb=S[:,:,:,0]
    m=ndi.binary_fill_holes(ndi.binary_closing(rgb.max(2)>1.e-5,iterations=3))
    # A visual similarity term only. Q and U do not encode surface identity.
    feat=np.concatenate((np.sqrt(rgb),S[:,:,1,1:]/(.025+S[:,:,1,:1])),2)
    return p['lo'],m,feat
def interpolate(rows,query,feat,lo):
    """Predict ranges on each query ray using nearby measured tangent planes."""
    tree=cKDTree(rows[:,1:3])
    ey=rows[:,1:3].round().astype(int)-lo
    colors=feat[ey[:,1],ey[:,0]]
    result=[]
    for i in range(0,len(query),8192):
        q=query[i:i+8192]
        dist,ids=tree.query(q,k=min(12,len(rows)))
        ray=op.sight(q)
        normal=rows[ids,13:16]
        center=rows[ids,10:13]-C
        den=dot(normal,ray[:,None,:])
        # Each plane predicts the intersection with the query ray.
        cand=dot(normal,center)/np.minimum(den,-.05)
        radius=np.maximum(15,dist[:,4:5])
        w=np.exp(-.5*(dist/radius)**2)/(4+dist**2)
        ref=np.sum(w*cand,1)/np.sum(w,1)
        # Downweight endpoints that disagree with their neighbours.
        w=w/(1+((cand-ref[:,None])/2.)**2)
        xy=q.round().astype(int)-lo
        d=norm(feat[xy[:,1],xy[:,0]][:,None,:]-colors[ids])
        wg=w/(1+(d/.4)**2)
        result.append(np.c_[dist[:,0],np.sum(w*cand,1)/np.sum(w,1),
                           np.sum(wg*cand,1)/np.sum(wg,1)])
    return np.vstack(result)
def save_xyz(name,pt):
    with (D/name).open('w') as h:
        h.write(f'ply\nformat ascii 1.0\nelement vertex {len(pt)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n')
        np.savetxt(h,pt,fmt='%.6f')
def main():
    lo,m,feat=mask_and_features()
    v,u=np.where(m)
    query=np.stack([u,v],1)+lo
    for name in ('A','B'):
        uvf,st=active(name)
        for label,opts in [('all_on',{'merge':True}),('no_flux',{'raw':True}),('coded',{})]:
            a=find(uvf,st,**opts)
            np.savetxt(D/f'{name}_{label}.csv',a,delimiter=',',header=cols,comments='',fmt='%.12g')
            print(name,label,len(a),flush=True)
        save_xyz(name+'_anchors.ply',a[:,10:13])
        im=np.full(m.shape+(3,),np.nan,'f4')
        pred=interpolate(a,query,feat,lo)
        im[v,u]=pred
        center=interpolate(a,op.A0[None,:],feat,lo)[0]
        print('centre nearest, predicted, guided:',center,flush=True)
        np.savez_compressed(D/f'{name}_depth.npz',valid=m,lo=lo,nearest=im[:,:,0],plain=im[:,:,1],guided=im[:,:,2],center=center)
        take=(np.abs(query-op.A0).max(1)<80)
        save_xyz(name+'_central_estimate.ply',C+op.sight(query[take])*pred[take,1:2])
if __name__=='__main__':main()
