"""Display/export only. Estimated points are independent of the reference geometry."""
from report_tables import *
from second_pass import MORE
from surfaces import uv,x,y,op,F
import cv2,base64,json
from scipy.ndimage import label,gaussian_filter
import matplotlib as mpl
mpl.use('Agg')
from matplotlib.colors import LinearSegmentedColormap
cmap=LinearSegmentedColormap.from_list('relative',['#152743','#1d5d86','#108e93','#94ca8a','#ffeb96'])
GROUPS=dict(development=TRAINLESS,holdout=HOLD,confirmation=MORE)
def rgb(s,m):return cv2.imread(str(from_rgb(s,m)[0]/s/(m+'.png')))[:,:,::-1]
def sil(s,m):
    d=from_rgb(s,m)[0]
    gray=lambda p:cv2.imread(str(p),0).astype(float)
    a=gray(d/s/(m+'.png'))
    b=gray(d/(m+'_empty.png'))
    seed=abs(gaussian_filter(a-b,1.5))>2.8
    closed=cv2.morphologyEx(seed.astype('uint8'),cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(11,11)))
    labs,n=label(closed)
    filled=labs==np.argmax(np.bincount(labs.ravel())[1:])+1
    holes,k=label(~filled)
    # Keep large through openings. Remove tiny isolated gaps from differencing noise.
    ids=np.where(np.bincount(holes.ravel())<1200)[0]
    filled|=np.isin(holes,ids[ids>0])
    return filled[1::2,1::2]
def pack(z,mask):
    a=np.where(mask,z,0.)[1::3,1::3]
    assert np.min(a)>=0 and np.max(a)<655.35 and a.shape==(99,99),np.max(a)
    return to64(np.round(a*100).astype('<u2').tobytes())
def to64(b):return base64.b64encode(b).decode('ascii')
def jpg(a):
    if a.dtype!=np.uint8:a=(255*a[:,:,:3]).astype('uint8')
    thumb=cv2.resize(a,(224,224),interpolation=cv2.INTER_AREA)
    return to64(cv2.imencode('.jpg',thumb[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,93])[1].tobytes())
def ply(path,pts):
    assert np.isfinite(pts).all() and len(pts)>0
    with path.open('wb') as f:
        f.write(('ply\nformat binary_little_endian 1.0\ncomment mm. x right y down z away from camera\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\nend_header\n'%len(pts)).encode('ascii'))
        np.asarray(pts,'<f4').tofile(f)
    with path.open('rb') as f:
        while f.readline()!=b'end_header\n':pass
        assert np.allclose(np.fromfile(f,'<f4').reshape(-1,3),pts)
def metric(row):return '%.2f / %.2f mm'%(float(row['med']),float(row['p95']))
def output(selected):
    D=dict(names={},sets={})
    separate=[]
    R=np.stack([x,y,np.ones_like(x)],-1)
    for group in selected:
        table=rows(group,'second_depth')
        stat={(r['shape'],r['mode'],r['method'],r['zone']):r for r in table}
        control={(r['shape'],r['mode'],r['zone']):r for r in rows(group,'matched') if r['method']=='median_verify'}
        for s in GROUPS[group]:
            D['names'][s]=names[s]
            d=BASE/'clouds'/s;d.mkdir(exist_ok=True,parents=True)
            truth=np.load(score/group/(s+'.npz'))['z'];valid=np.isfinite(truth)
            e=np.loadtxt(score/group/(s+'_anchors.csv'),delimiter=',',skiprows=1)[:,-1]
            ply(d/'reference.ply',R[valid]*truth[valid,None])
            rec=dict(true=pack(truth,valid),min=int(np.floor(np.nanmin(truth)))-2,max=int(np.ceil(np.nanmax(truth)))+2)
            for m in ['plain','grid']:
                pp=BASE/'predictions'/s
                a=np.genfromtxt(pp/(m+'.csv'),delimiter=',',names=True)
                g=dict(np.load(pp/(m+'.npz')));h=dict(np.load(BASE/'stage2'/s/(m+'.npz')))
                p=np.c_[a['u'],a['v']]
                pts=np.c_[(p-op.A0)/F,np.ones(len(p))]*a['z'][:,None]
                ply(d/'raw.ply',pts)
                rec['pts']=np.round(pts*[1,-1,1],4).tolist()
                rec['lamps']=len(np.unique(a['lamp']))
                accept=h['accepted'];rescue=h['recovered']
                ply(d/(m+'_accepted.ply'),pts[accept])
                marks=accept.astype('uint8')+rescue.astype('uint8')
                mask=sil(s,m)
                sel=mask&h['confident']
                if np.any(sel):ply(d/(m+'_supported.ply'),R[sel]*h['anchor_tangent'][sel,None])
                separate.append(dict(shape=s,mode=m,estimated_mask=int(mask.sum()),true_mask=int(valid.sum()),
                        iou=float((mask&valid).sum()/(mask|valid).sum()),estimated_outside=int((mask&~valid).sum())))
                inp=rgb(s,m)
                da=np.load(from_rgb(s,m)[1]/s/(m+'_da.npy'))
                l,u=np.percentile(da,[1,99]);da=cmap(np.clip((da-l)/(u-l+1.e-12),0,1))
                banner='RGB 冲突率超过 25%，启用跨帧复核。' if h['failed_prior'] else '通过整图一致性检查。'
                v=dict(photo=jpg(inp),da=jpg(da),marks=marks.tolist(),status=banner,
                    caption='保留 %d / %d 个候选，跨帧复核救回 %d 个。超过 10 mm 的斜距误测从 %d 个降至 %d 个。原本在 1 mm 内的点保留 %d / %d 个。'%(
                    accept.sum(),len(accept),rescue.sum(),(abs(e)>10).sum(),((abs(e)>10)&accept).sum(),((abs(e)<=1)&accept).sum(),(abs(e)<=1).sum()))
                g['median_verify']=np.load(BASE/'stage2'/s/(m+'_control.npz'))['estimate']
                v['support']=to64(h['confident'][1::3,1::3].astype('uint8').tobytes())
                v['fraction']='%.1f%%'%(100*stat[s,m,'blend','supported']['coverage'])
                for k in ['tangent','global_rgb','local','post10','guard10','pre10','median_verify','anchor_tangent','blend','blend_flux']:
                    val=(g if k in g else h)[k]
                    if k in ['local','guard10','anchor_tangent','blend','blend_flux']:
                        ply(d/(m+'_'+k+'.ply'),R[mask]*val[mask,None])
                    if k=='median_verify':
                        for region in ['far','all']:stat[s,m,k,region]=control[s,m,region]
                        err=abs(val-truth)[valid&h['confident']]
                        med,tail=np.percentile(err,[50,95]) if len(err) else [np.nan,np.nan]
                        stat[s,m,k,'supported']=dict(med=med,p95=tail)
                    v[k]=dict(z=pack(val,mask),**{key:metric(stat[s,m,k,key]) if stat[s,m,'blend',key]['n'] else '无像素' for key in ['all','far','supported']})
                rec[m]=v
            D['sets'][s]=rec
            print(s,'PLY verified',flush=True)
    save(score/'display_mask.csv',separate)
    text=(BASE/'viewer.template.html').read_text(encoding='utf-8')
    (BASE/'viewer.html').write_text(text.replace('__DATA__',json.dumps(D,ensure_ascii=False,separators=(',',':'))),encoding='utf-8')
if __name__=='__main__':output(sys.argv[1:] or list(GROUPS))
