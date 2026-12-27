"""Post-processing run only after locked inference. Geometry never fed back into the networks."""
from pathlib import Path
import sys
import cv2,numpy as np
from scipy.spatial import cKDTree
from scipy.fft import dctn,idctn
from scipy.ndimage import map_coordinates,binary_fill_holes,gaussian_filter,label
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent/'03_coaxial'))
from design import C,X,Y,Z,F,op
names=['plate','sphere','cylinder','step','free','fish']
cases=['studio','tiles','shift','plain','grid']
W=296
v,u=np.indices((W,W))
uv=np.stack([u,v],-1)*4+[633.5,433.5]
x,y=((uv-op.A0)/F).transpose(2,0,1)
V=np.stack([x,-y,-np.ones_like(x)],-1)
def locations(m):
    src,raw=('rgb_speos','raw_speos') if m in ['plain','grid'] else ('passive','raw')
    return base/src,base/raw
def normalize(a):return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1.e-9)
def sample2(a,p):
    return map_coordinates(a,((p-[633.5,433.5])/4).T[::-1],order=1,mode='nearest')
def integrate(n):
    # Predeclared full-image relative surface using P=z*(x,-y,-1).
    m=-np.sum(V*n,-1)
    sx,sy=(np.clip(n[:,:,:2]/np.maximum(.2,m[:,:,None]),-4,4)*[4/F,-4/F]).transpose(2,0,1)
    gx=(sx[:,1:]+sx[:,:-1])/2
    gy=(sy[1:]+sy[:-1])/2
    b=np.zeros_like(x)
    b[:,1:]+=gx;b[:,:-1]-=gx;b[1:]+=gy;b[:-1]-=gy
    lam=4-2*np.cos(np.pi*u/W)-2*np.cos(np.pi*v/W)
    lam[0,0]=1.
    return np.exp(idctn(dctn(b,norm='ortho')/lam,norm='ortho'))
def silhouette(src,s,m):
    # Only for display and cloud trimming. Full square predictions and scores never use this.
    gray=lambda p:cv2.imread(str(p),0).astype(float)
    I=gray(src/s/(m+'.png'));bg=gray(src/(m+'_empty.png'))
    a=abs(gaussian_filter(I-bg,1.5))>2.8
    a=cv2.morphologyEx(a.astype('uint8'),cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(11,11)))
    lab,count=label(binary_fill_holes(a))
    if not count:return np.zeros_like(x,bool)
    return (lab==np.argmax(np.bincount(lab.ravel())[1:])+1)[1::2,1::2]
def predict(s,m):
    src,raw=locations(m)
    da=cv2.resize(np.load(raw/s/(m+'_da.npy')),(W,W),interpolation=cv2.INTER_AREA).astype(float)
    n=normalize(cv2.resize(np.load(raw/s/(m+'_cg.npy')),(W,W)).astype(float))
    return da,n,integrate(n),silhouette(src,s,m)
def points(s):
    rows=np.loadtxt(base/'points'/s/'selected.csv',delimiter=',',skiprows=1,ndmin=2)
    p=rows[:,1:3]
    z=(rows[:,10:13]-C)@(-Z)
    n=rows[:,13:16]@np.stack([X,Y,Z]).T
    # For nearby returns from one lamp, prefer the nearer supported interface.
    # Nonconvex surfaces can violate this assumption. Do not prune by shape or GT.
    dup=(rows[:,7,None]==rows[None,:,7])&(np.linalg.norm(p[:,None]-p[None,:],axis=-1)<110)
    keep=~(dup&(z[:,None]>z[None,:]+1)).any(axis=1)
    return p,z,n,keep
def scatter(s):
    p,z,n,keep=points(s)
    p,z,n=p[keep],z[keep],n[keep]
    d,j=cKDTree(p).query(uv.reshape(-1,2),k=min(10,len(p)))
    w=1/(64+d**2)
    def middle(a):
        # Spatial weighted median. Interpolate only residuals when adding an RGB prior.
        ii=np.argsort(a,axis=1)
        cum=np.cumsum(np.take_along_axis(w,ii,axis=1),axis=1)
        kk=ii[np.arange(len(ii)),np.argmax(cum>=cum[:,-1:]/2,axis=1)]
        return a[np.arange(len(ii)),kk].reshape(W,W)
    simple=middle(z[j])
    vec=(p-op.A0)/F
    v0=np.c_[vec[:,0],-vec[:,1],-np.ones(len(p))]
    a=np.sum(n*v0,axis=1)*z
    planar=middle(a[j]/np.minimum(-.15,np.sum(n[j]*V.reshape(-1,1,3),axis=-1)))
    def add(prior):
        return prior+middle((z-sample2(prior,p))[j])
    def transfer(da,rel):
        q=sample2(da,p)
        l,h=np.quantile(q,[.25,.75])
        k=max(0.,(np.median(1/z[q>=h])-np.median(1/z[q<=l]))/
              max(np.median(q[q>=h])-np.median(q[q<=l]),1.e-9))
        # Preserve monotonicity. Calibrate the inverse-depth origin and scale from anchors alone.
        intercept=np.median(1/z-k*q)
        anchored_da=1/np.maximum(intercept+k*da,1.e-6)
        anchored_n=rel*np.median(z/sample2(rel,p))
        return dict(da_scale=anchored_da,cg_scale=anchored_n,da_plus=add(anchored_da),
            cg_plus=add(anchored_n),anchors=simple,tangent=planar,dist=d[:,0].reshape(W,W),scale=k)
    return transfer
def run(keys):
    for s in names:
        calc=scatter(s)
        out=base/'surfaces'/s;out.mkdir(exist_ok=True,parents=True)
        p,z,n,keep=points(s)
        np.savetxt(out/'anchors.csv',np.c_[p,z,n,keep.astype(int)],delimiter=',',header='u,v,z_mm,n_right,n_up,n_toward_camera,used',comments='')
        for m in keys:
            da,n,rel,mask=predict(s,m)
            extra=calc(da,rel)
            np.savez_compressed(out/(m+'.npz'),da=da,n=n,rel=rel,mask=mask,**extra)
            print(s,m,keep.sum(),round(extra['scale'],6),int(mask.sum()),flush=True)
if __name__=='__main__':run(sys.argv[1:] or cases)
