"""No truth imports. Frozen image, calibrated detector measurements and ray directions only."""
from inventory import *
import numpy as np
import cv2,json
from scipy.spatial import cKDTree
from surfaces import uv,V,normalize,sample2,C,X,Y,Z,op,F,W
from design import panel,world
LIGHTPOS=world(panel('fan',100,30),100).reshape(-1,3)
def raw_points(s):
    path=root(s)/'points'/s/'selected.csv'
    a=np.loadtxt(path,delimiter=',',skiprows=1,ndmin=2)
    assert len(a)>0
    z=(a[:,10:13]-C)@(-Z);p=a[:,1:3]
    dup=(a[:,7,None]==a[None,:,7])&(np.linalg.norm(p[:,None]-p[None,:],axis=-1)<110)
    keep=~(dup&(z[:,None]>z[None,:]+1)).any(1)
    a=a[keep]
    assert len(a)>=10
    src=root(s)/'native'/s/'input1'
    num={k.stem:json.loads(k.read_text())['unique_samples'] for k in src.glob('LED*.json')}
    samples=np.array([num['LED%03d'%(j+1)] for j in a[:,0]])
    return a,samples
def image_depth(s,light):
    _,d=from_rgb(s,light)
    return cv2.resize(np.load(d/s/(light+'_da.npy')),(W,W),interpolation=cv2.INTER_AREA).astype(float)
def calibration(q,z):
    # Exactly the published 07 per-frame algebra. Constants are not learned.
    l,h=np.quantile(q,[.25,.75])
    k=max(0.,(np.median(1/z[q>=h])-np.median(1/z[q<=l]))/
              max(np.median(q[q>=h])-np.median(q[q<=l]),1.e-9))
    return k,float(np.median(1/z-k*q))
def axial(q,k,b):
    return 1/np.maximum(b+k*q,1.e-6)
def flat_signal(a,ns):
    # Image area of a 1-mm disk in a plane mirror, times the mean Fresnel reflectance.
    # S0 calibration uses number of emitted directions, not the per-ray path or object label.
    lamp=LIGHTPOS[a[:,7].astype(int)]
    vec=lamp-a[:,10:13]
    sl=normalize(vec)
    theta=np.arccos(np.clip(np.sum(a[:,13:16]*sl,1),0,1))
    R=sum(op.fresnel(theta))*.5
    area=np.pi*.25*(F/(np.linalg.norm(vec,axis=1)+a[:,9]))**2*abs(sl@Z)/(-op.sight(a[:,1:3])@Z)**3
    ratio=a[:,3]*ns*1.e-6/np.maximum(1.e-12,R*area)
    mean=normalize(np.median(a[:,13:16],0))
    delta=np.rad2deg(np.arccos(np.clip(a[:,13:16]@mean,-1.,1.)))
    flat=(np.percentile(delta,90)<=2) and (np.median(ratio)>=.4)
    clean=(ratio>=.55)&(ratio<=1.45)&(delta<=2)
    return flat,clean,delta,ratio
def middle(data,weight):
    order=np.argsort(data,axis=1)
    cum=np.cumsum(np.take_along_axis(weight,order,axis=1),axis=1)
    row=np.arange(len(data))
    k=order[row,np.argmax(cum>=cum[:,-1:]/2,axis=1)]
    return data[row,k]
def distinct(good,ids):
    key=np.sort(np.where(good,ids,-1),axis=1)
    return (key[:,0]>=0).astype(int)+np.sum((key[:,1:]>=0)&(np.diff(key,axis=1)>0),axis=1)
class Geometry:
    def __init__(self,a,samples):
        self.a=a
        self.p=a[:,1:3]
        self.lamp=a[:,7].astype(int)
        self.frame=a[:,0].astype(int)
        self.z=(a[:,10:13]-C)@(-Z)
        self.n=a[:,13:16]@np.stack([X,Y,Z]).T
        self.flat,self.clean,self.delta,self.ratio=flat_signal(a,samples)
        self.d,self.j=cKDTree(self.p).query(uv.reshape(-1,2),k=10)
        self.w=1/(64+self.d**2)
        self.dist=self.d[:,0].reshape(W,W)
        self.tangent=self.tangents(np.ones(len(a),bool))
        self.panel_z=self.tangents(self.clean) if self.flat and self.clean.sum()>=3 else None
    def tangents(self,ok):
        take=np.flatnonzero(ok)
        if ok.all():d,j=self.d,self.j
        else:
            d,j=cKDTree(self.p[take]).query(uv.reshape(-1,2),k=min(10,len(take)))
            j=take[j]
        vec=(self.p-op.A0)/F
        v0=np.c_[vec[:,0],-vec[:,1],-np.ones(len(self.p))]
        top=np.sum(self.n*v0,axis=1)*self.z
        values=top[j]/np.minimum(-.15,np.sum(self.n[j]*V.reshape(-1,1,3),axis=-1))
        return middle(values,1/(64+d**2)).reshape(W,W)
    def blocked(self,q):
        pred=np.full(len(self.p),np.nan);med=pred.copy()
        for f in np.unique(self.frame):
            test=self.frame==f
            other=~test
            if other.sum()<5 or len(np.unique(self.lamp[other]))<3:continue
            pred[test]=axial(q[test],*calibration(q[other],self.z[other]))
            med[test]=np.median(self.z[other])
        return pred,med
    def run(self,da):
        q=sample2(da,self.p)
        g= axial(da,*calibration(q,self.z))
        cv,constant=self.blocked(q)
        res=self.z-sample2(g,self.p)
        e=self.z-cv
        ok0=np.ones(len(self.z),bool)
        gates=dict(original=ok0,median10=abs(self.z-constant)<=10,
                   rgb5=abs(e)<=5,rgb10=abs(e)<=10,rgb15=abs(e)<=15)
        gates['hybrid']=self.clean if self.flat else gates['rgb10']
        r=res[self.j]
        unfiltered=middle(r,self.w).reshape(W,W)
        result=dict(tangent=self.tangent,global_rgb=g,local=g+unfiltered,
            post10=g+np.where(abs(unfiltered)<=10,unfiltered,0.))
        result['fade_only']=g+unfiltered/(1+(self.dist/80.)**2)
        masks={}
        for rule,tag in [('original','fade_post'),('median10','median_guard'),('rgb5','guard5'),
                         ('rgb10','guard10'),('rgb15','guard15')]:
            keep=gates[rule][self.j]
            value=middle(r,keep*self.w)
            voters=distinct(keep,self.lamp[self.j])
            use=(voters>=3)&(abs(value)<=10)
            near=np.min(np.where(keep,self.d,np.inf),axis=1)
            factor=1/(1+(near/80.)**2)
            val=np.where(use,value,0.)
            result[tag]=g+(val*factor).reshape(W,W)
            if rule=='rgb10':
                result['pre10']=g+val.reshape(W,W)
                masks.update(use=use.reshape(W,W),nearest=near.reshape(W,W),
                             supported=(use&(near<=80.)).reshape(W,W),voters=voters.reshape(W,W))
        # Additional optical branch is kept apart from the RGB-only comparison.
        result['hybrid']=(self.panel_z if self.panel_z is not None else g) if self.flat else result['guard10']
        return result,gates,dict(cross=cv,constant=constant,z_global=self.z-res,da_raw=q),masks
