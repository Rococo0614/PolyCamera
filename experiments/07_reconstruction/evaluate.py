"""The only pipeline stage allowed to use the simulated surface for comparison."""
from surfaces import *
from capture import sample
from scipy.stats import spearmanr,rankdata
import csv
out=base/'scores';out.mkdir(exist_ok=True)
methods=['anchors','tangent','da_scale','cg_scale','da_plus','cg_plus']
def save(name,rows):
    if not rows:return
    with (out/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def ref(body,xy):
    k=op.sight(xy.reshape(-1,2))
    j,p,a=body.cast(C,k)
    z=np.full(len(k),np.nan)
    n=np.full((len(k),3),np.nan)
    z[j]=(p-C)@(-Z);n[j]=a@np.stack([X,Y,Z]).T
    return z.reshape(xy.shape[:-1]),n.reshape((*xy.shape[:-1],3))
def stats(e):
    e=abs(e[np.isfinite(e)])
    if not len(e):return dict(n=0,med=np.nan,p95=np.nan,mae=np.nan,rmse=np.nan,p01=np.nan,p1=np.nan)
    return dict(n=len(e),med=np.median(e),p95=np.percentile(e,95),mae=e.mean(),rmse=np.sqrt(np.mean(e*e)),p01=np.mean(e<=.1),p1=np.mean(e<=1.))
def corr(y,x):
    if np.ptp(x)<1.e-6:return np.nan
    return spearmanr(y,x).statistic
def angle(n,r):
    return np.rad2deg(np.arccos(np.clip(np.sum(n*r,-1),-1,1)))
def auc(y,valid):
    # P[score(foreground) > score(background)] with 1/2 on ties.
    a=rankdata(y).reshape(y.shape)
    k=valid.sum()
    return (a[valid].sum()-k*(k+1)/2)/k/(valid.size-k)
def measure(keys):
    pure=[];dense=[];anchor=[];changes=[];step=[]
    for s in names:
        body=sample(s)
        z,nt=ref(body,uv)
        valid=np.isfinite(z)
        np.savez_compressed(out/(s+'.npz'),z=z,n=nt)
        # Compare each selected spot at its exact, measured subpixel location.
        p,zp,n,keep=points(s)
        zp0,n0=ref(body,p)
        rays=op.sight(p)
        for flag,sel in [('all',np.ones(len(p),bool)),('kept',keep)]:
            a=zp[sel]-zp0[sel]
            e=a/(rays[sel]@(-Z))
            anchor.append(dict(shape=s,set=flag,selected=int(sel.sum()),misses=np.isnan(a).sum(),
                **stats(e),axial_med=np.nanmedian(abs(a)),axial_p95=np.nanpercentile(abs(a),95)))
        np.savetxt(out/(s+'_errors.csv'),np.c_[p,zp,zp0,keep,(zp-zp0)/(rays@(-Z))],delimiter=',',
            header='u,v,estimated_z,reference_z,kept,signed_slant_error',comments='')
        Zr=np.load(base/'score_only'/(s+'.npz'))['z']
        nr=np.full((*Zr.shape,3),np.nan)
        pix=np.stack(np.indices(Zr.shape)[::-1],axis=-1)*2+[632.5,432.5]
        nr[:]=ref(body,pix)[1]
        vr=np.isfinite(Zr)
        typical=np.median(angle(nr[vr],[0,0,1]))
        if s=='step':
            levels=np.rint((350-Zr[vr])/8)
            Zr[vr]=np.where(abs(350-Zr[vr]-levels*8)<1.e-5,350-8*levels,Zr[vr])
        if s=='plate':Zr[vr]=np.round(Zr[vr],5)
        raw={}
        for key in keys:
            _,folder=locations(key)
            da=np.load(folder/s/(key+'_da.npy')).astype(float)
            cn=normalize(cv2.resize(np.load(folder/s/(key+'_cg.npy')),Zr.shape[::-1]).astype(float))
            raw[key]=da,cn
            deg=angle(cn[vr],nr[vr])
            g=np.load(base/'surfaces'/s/(key+'.npz'))
            mask=g['mask']
            inv=-Zr[vr]
            pure.append(dict(shape=s,light=key,da_auc=auc(da,vr),da_rho=corr(da[vr],inv),
                normal_med=np.median(deg),normal_p95=np.percentile(deg,95),normal_lt20=(deg<=20).mean(),
                front_constant_med=typical,rel_from_n_rho=corr(g['rel'][valid],z[valid]) if s!='plate' else np.nan,
                view_mask_iou=(valid&mask).sum()/(valid|mask).sum(),n=vr.sum()))
            if s=='step':
                a=[]
                for height in [350,342,334]:
                    sel=vr&(abs(Zr-height)<.01)
                    a.append(np.median(da[sel]))
                step.append(dict(light=key,da_far=a[0],da_mid=a[1],da_near=a[2],order_ok=a[0]<a[1]<a[2]))
            for k in methods:
                for zone,region in [('all',valid),('far',valid&(g['dist']>=20))]:
                    dense.append(dict(shape=s,light=key,method=k,zone=zone,**stats((g[k]-z)[region])))
        for one,two in [('plain','grid'),('studio','tiles'),('tiles','shift')]:
            if one not in raw or two not in raw:continue
            a,b=raw[one];c,d=raw[two]
            changes.append(dict(shape=s,lighting=one+'-'+two,da_consistency=corr(a[vr],c[vr]),
                                normal_delta_deg=np.median(angle(b[vr],d[vr]))))
        print(s,'scored',flush=True)
    for k,rows in dict(rgb=pure,depth=dense,anchors=anchor,stability=changes,step=step).items():save(k,rows)
if __name__=='__main__':measure(sys.argv[1:] or cases)
