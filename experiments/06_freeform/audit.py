"""Evaluate saved reconstructions. No file produced by audit is a decoder input."""
from forward import ROOT,D,tr,N,op,C,SCALES,norm,lo,native,np,cKDTree,F,sky,paths
from recover_patch import find,active
from scipy import ndimage as ndi
import csv,json,warnings
def save(name,rows):
    with (D/name).open("w",encoding="utf-8-sig",newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader();w.writerows(rows)
def read(name,kind='coded'):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',category=UserWarning)
        return np.loadtxt(D/f'{name}_{kind}.csv',delimiter=',',skiprows=1,ndmin=2)
def central(uv):return abs(uv-op.A0).max(-1)<80
def errors(e):
    if not len(e):return {}
    return dict(median_mm=np.median(e),p95_mm=np.percentile(e,95),mae_mm=e.mean(),within_01=int(np.sum(e<=.1)),within_1=int(np.sum(e<=1)),pct_1=100*np.mean(e<=1))
def check(name,scale,body):
    ref=np.load(D/f'ref_{name}.npz')
    f=ref['obs']
    f=f[f[:,3]==0]
    tree=cKDTree(f[:,:3]*[1,1,1e4])
    def scores(a):
        if not len(a):return np.array([]),np.array([],bool)
        j,p,n=body.cast(C,op.sight(a[:,1:3]))
        e=np.full(len(a),np.inf)
        e[j]=scale*norm(p-C)
        hit=tree.query(a[:,[1,2,7]]*[1,1,1e4])[0]<=2
        return e,hit
    stats=[];audit=[];noisy=[]
    for kind in ['all_on','no_flux','coded']:
        a=read(name,kind)
        t,hit=scores(a)
        if len(a):
            e=abs(t-a[:,9])
            for j,row in enumerate(a):
                if kind=='coded':
                    audit.append(dict(frame=int(row[0])+1,lamp=int(row[7])+1,u=row[1],v=row[2],central=int(central(row[1:3])),
                     range_mm=row[9],ref_mm=t[j],error_mm=e[j],source_near_front=int(hit[j]),valid_1mm=int(hit[j] and e[j]<=1)))
        for tag in ['all','patch']:
            r=dict(case=name,method=kind,zone=tag,outputs=0,front_matches=0,good01=0,good1=0)
            if len(a):
                sel=central(a[:,1:3]) if tag=='patch' else np.ones(len(a),bool)
                r.update(outputs=sel.sum(),front_matches=(sel&hit).sum(),good01=np.sum(sel&hit&(e<=.1)),
                         good1=np.sum(sel&hit&(e<=1)),**errors(e[sel]))
            stats.append(r)
    save(name+'_point_audit.csv',audit)
    uvf,st=active(name)
    for istd,qstd,bias in [(.01,.001,0),(.01,.003,0),(.01,.001,.05)]:
        for seed in range(8):
            rng=np.random.default_rng(seed+343)
            s=st.copy()
            s[:,0]*=1+bias+istd*rng.normal(size=len(st))
            s[:,1:]=s[:,:1]*(st[:,1:]/st[:,:1]+rng.normal(size=(len(s),2))*qstd)
            a=find(uvf,s)
            t,hit=scores(a);e=abs(t-a[:,9])
            noisy.append(dict(case=name,I_std=istd,q_u_std=qstd,panel_bias=bias,seed=seed,outputs=len(a),good1=np.sum(hit&(e<=1)),**errors(e)))
    return stats,noisy
def dense(name,scale,body):
    p=np.load(D/f'{name}_depth.npz')
    depth=np.load(D/f'ref_{name}.npz')['depth']
    v,u=np.indices(depth.shape)
    xy=np.stack([u,v],2)+lo
    valid=p['valid']&np.isfinite(depth)
    true=norm(body.cast(C,op.sight(op.A0[None]))[1]-C)[0]*scale
    out=[]
    for tag,zone in [('full',valid),('patch',valid&central(xy)),('gap',valid&(p['nearest']>30)),('patch_gap',valid&central(xy)&(p['nearest']>30))]:
        for j,method in enumerate(('plain','guided')):
            e=abs(p[method][zone]-depth[zone])
            out.append(dict(case=name,method=method,zone=tag,pixels=len(e),
                center_est_mm=p['center'][1+j],center_ref_mm=true,closest_px=p['center'][0],
                near_20_pct=100*np.mean(p['nearest'][zone]<=20),**errors(e)))
    return out
def native_check():
    rows=[]
    for name in 'AB':
        out=read(name)
        other=read('B' if name=='A' else 'A')
        bpair=np.load(D/f'camera_{name}.npz')['xyf']
        for i in range(10):
            path=ROOT/'native'/name/f'LED{i+1:03}'
            info=native.report(path,False)
            xmp=native.Xmp(path/'Radiance.xmp')
            im=list(xmp.planes(True))[1][::-1].astype(float)
            assert im.min()>=0 and im.max()>0 and im.shape==(1184,1184)
            xy=np.argwhere(im>0)[:,::-1]+lo
            native_tree=cKDTree(xy)
            q=out[out[:,0]==i,1:3]
            wrong=out[out[:,0]==(i+5)%10,1:3]
            swap=other[other[:,0]==i,1:3]
            hits=lambda pts:int(np.sum(native_tree.query(pts)[0]<=2))
            v=bpair[bpair[:,2]==i,:2]
            en=im[im>0]
            frac=lambda pts:float(en[cKDTree(pts).query(xy)[0]<=2].sum()/en.sum())
            rows.append(dict(case=name,frame=i+1,nonzero=len(xy),outputs=len(q),native_near=hits(q),
               shuffled=len(wrong),shuffled_near=hits(wrong),other=len(swap),other_near=hits(swap),
               patch_n=central(q).sum(),patch_near=hits(q[central(q)]),signal_fraction_anchors=frac(q),
               signal_fraction_all_model_paths=frac(v),**info))
    save('native_check.csv',rows)
def verify_scale():
    # Independent camera casting for the second solid, checking the image invariance on a subgrid.
    body=tr.Body('free')
    body.v=C+.94*(body.v-C)
    body.mesh=tr.meshes.Scene(body.v,body.t)
    y,x=np.mgrid[7:1184:10,7:1184:10].reshape(2,-1)
    uv=np.c_[x,y]+lo
    stats=dict(failed_intersections=0,tir=0,truncated_weight=0.)
    g=paths(body,op.sight(uv),stats)
    j,p,n=next(g)
    rgbst=np.zeros((len(x),3,3))
    for _,ix,pt,k,st in g:
        ok=body.mesh.distance(pt+.001*k,k)>1000
        rgbst[ix[ok]]+=sky(k[ok])[:,:,None]*st[ok,None,:]
    other=np.load(D/'passive.npz')['rgbst'][y,x]
    gap=abs(other-rgbst).max((1,2))
    depth=np.load(D/'ref_B.npz')['depth'][y,x]
    stats.update(grid=len(gap),max_component_difference_median=float(np.median(gap)),p99=float(np.percentile(gap,99)),
                 fraction_over_1e_4=float(np.mean(gap>1.e-4)),range_p99=float(np.nanpercentile(abs(norm(p-C)-depth[j]),99)))
    (D/'independent_scale_check.json').write_text(json.dumps(stats,indent=2))
if __name__=='__main__':
    body=tr.Body("free")
    stats=[];noisy=[];surface=[]
    for name,s in zip('AB',SCALES):
        a,b=check(name,s,body)
        stats+=a;noisy+=b;surface+=dense(name,s,body)
    save('anchor_scores.csv',stats);save('noise.csv',noisy);save('surface_scores.csv',surface)
    verify_scale()
    if (ROOT/'native/B/LED010/Radiance.xmp').exists():native_check()
