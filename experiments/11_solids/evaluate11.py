"""Lock the unmodified 14-view reconstructions, then evaluate geometry and association separately."""
from batch import *
import numpy as np,csv,hashlib
from decode11 import loadrows,rawdir,target,A
from capture import tr,C,Z,O,op
from metric11 import distance,sample,area,stats,norm,underside
def ply(file,points,view,tri=None):
    header=['ply','format binary_little_endian 1.0','comment mm; view index in views.csv',f'element vertex {len(points)}',
        'property float x','property float y','property float z','property uchar view']
    a=np.empty(len(points),dtype=[('p','<f4',3),('view','u1')])
    a['p']=points;a['view']=view
    if tri is not None:
        assert tri.min()>=0 and tri.max()<len(points) and (np.ptp(view[tri],axis=1)==0).all()
        header.extend([f'element face {len(tri)}','property list uchar int vertex_indices'])
        k=np.empty(len(tri),dtype=[('n','u1'),('t','<i4',3)])
        k['n']=3;k['t']=tri
    with file.open('wb') as f:
        f.write(('\n'.join(header+['end_header',''])).encode());a.tofile(f)
        if tri is not None:k.tofile(f)
def save(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
def first(s,v,p):
    b=tr.Body.__new__(tr.Body)
    with np.load(folder(s,v)/'part.npz') as m:
        b.v,b.t,b.n=[m[k] for k in ('v','t','n')]
    base=np.load(initial(s)/'part.npz')
    assert np.max(abs((b.v-O)@A.T@basis(v)-(base['v']-O)@A.T))<1.e-8
    depth=np.full(len(p),np.nan)
    if len(p):
        b.mesh=tr.meshes.Scene(b.v,b.t)
        hits,loc,n=b.cast(C,op.sight(p))
        depth[hits]=norm(loc-C)
    return depth
def merge(s,d):
    chunks=[];offset=0;jobs=[];manifest={}
    for i,v in enumerate(PLAN):
        f=target(s,v)
        with f.open('rb') as fp:manifest[name(s,v)]=hashlib.file_digest(fp,'sha256').hexdigest()
        a=np.load(f);ok=a['ok']
        chunks.append((a['xyz'][ok],np.full(ok.sum(),i),a['patch'],np.full(len(a['patch']),i),a['tri']+offset))
        offset+=len(a['patch'])
        with (f.parent/'jobs.csv').open() as fp:
            for r in csv.DictReader(fp):jobs.append(dict(shape=s,view=i,**r))
    assert len(jobs)==140
    save(d/'jobs.csv',jobs)
    x,iv,y,jv,t=[np.concatenate(r) for r in zip(*chunks)]
    assert np.isfinite(x).all() and np.isfinite(y).all()
    if len(x):ply(d/'anchors.ply',x,iv)
    if len(y):ply(d/'surface.ply',y,jv,t if len(t) else None)
    np.savez_compressed(d/'raw.npz',xyz=x,view=iv,patch=y,pview=jv,tri=t)
    for f in d.glob('*.ply'):
        with f.open('rb') as fp:manifest[f.name]=hashlib.file_digest(fp,'sha256').hexdigest()
    (d/'locked.json').write_text(json.dumps(manifest,indent=2))
    return x,iv,y,jv,t,jobs
def ablate(s,d,jobs):
    allrows=[];error={};views=[];pe=[];ae=[];anchorlog=[];compare=[];stages=[];caseinfo=[]
    for i,(v,(az,el)) in enumerate(PLAN.items()):
        a=np.load(target(s,v));k=a['ok'];b=a['a']
        h=loadrows(rawdir(s,v)/'hypotheses.csv',17)
        selected=loadrows(rawdir(s,v)/'selected.csv',17)
        # Same location, same DoLP, only lamp choice varies.
        loc={}
        for z in h:
            key=tuple(z[:3])
            if key not in loc or z[8]<loc[key][8]:loc[key]=z
        top=np.array(list(loc.values())).reshape(-1,17)
        best=np.array([loc[tuple(z[:3])] for z in b]).reshape(-1,17)
        pos=np.vstack([top[:,1:3],selected[:,1:3],b[:,1:3],a['uv']])
        ref=first(s,v,pos);t0,t1,t2,t3=np.split(ref,np.cumsum([len(top),len(selected),len(b)]))
        err=b[:,9]-t2;prior=best[:,9]-t2
        patch=a['depth']/(-op.sight(a['uv'])@Z)-t3
        pe.append(patch);ae.append(err[k])
        samples=dict(angle_only=top[:,9]-t0,resolved=selected[:,9]-t1,dedup=err,
            median=err[a['prelim']],accepted=err[k],same_spots_angle=prior[k],supported_grid=patch)
        for key,e in samples.items():
            error.setdefault(key,[]).append(e)
            stages.append(dict(shape=s,view=i,stage=key,total=len(e),misses=np.isnan(e).sum(),**stats(e[np.isfinite(e)])))
        for j in np.flatnonzero(k):
            anchorlog.append([i,az,el,int(b[j,0])+1,*b[j,1:3],int(b[j,7])+1,int(best[j,7])+1,
                int(b[j,16]),np.hypot(*b[j,4:6]),.5*np.rad2deg(np.arctan2(b[j,5],b[j,4])),
                b[j,9],(b[j,10:13]-C)@(-Z),*a['xyz'][j],float(err[j]),float(prior[j]),int(a['support'][j]),int(a['prelim'][j])])
        dif=k&(best[:,7]!=b[:,7]);valid=dif&np.isfinite(t2)
        compare.extend(np.c_[prior[valid],err[valid]])
        js=jobs[i*10:i*10+10]
        counts=a['counts']
        reason=('patch' if len(a['tri']) else 'grid_no_triangles' if len(patch) else 'no_quorum' if k.any() else
            'no_accepted' if len(b) else 'no_unique_support' if len(h) else 'no_candidate' if counts[0] else
            'no_blob' if any(int(r['received']) for r in js) else 'zero_received' if any(r['status']=='solved' for r in js) else 'no_launch')
        views.append(dict(shape=s,view=i,azimuth=az,elevation=el,native=sum(r['status']=='solved' for r in js),
            nonzero=sum(int(r['received'])>0 for r in js),**dict(zip(('blobs','hypotheses','resolved','dedup','accepted','vertices','triangles'),counts)),
            switched=dif.sum(),kept1=(abs(err[k])<=1).sum(),bad10=(abs(err[k])>10).sum(),status=reason))
    with (d/'anchors.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow('view,azimuth,elevation,frame,u,v,lamp,angle_only_lamp,angle_candidates,dolp,aolp_deg,range_mm,axial_mm,x,y,z,range_error_mm,angle_only_error_mm,other_frame_votes,passed_first'.split(','));w.writerows(anchorlog)
    for key,arrays in error.items():
        e=np.concatenate(arrays)
        stages.append(dict(shape=s,view='all',stage=key,total=len(e),misses=np.isnan(e).sum(),**stats(e[np.isfinite(e)])))
    save(d/'stages.csv',stages);save(d/'views.csv',views)
    np.savez_compressed(d/'slant.npz',**{k:np.concatenate(v) for k,v in error.items()},changes=np.array(compare).reshape(-1,2))
    return np.concatenate(ae),np.concatenate(pe),views
def score(s):
    d=ROOT/'results'/s;d.mkdir(exist_ok=True,parents=True)
    if (d/'complete.json').exists():return
    print('ASSEMBLE',s,time.ctime(),flush=True)
    x,iv,y,jv,t,jobs=merge(s,d)
    ae,pe,views=ablate(s,d,jobs)
    print('SCORE',s,len(x),len(y),len(t),time.ctime(),flush=True)
    with np.load(initial(s)/'part.npz') as m:
        v=(m['v']-O)@A.T;n=m['n']@A.T;f=m['t']
    gt=v[f];base=underside(v,f,n)
    # The bunny uses exactly the previously sampled GT. Other cases use the same area protocol.
    p,fi,w=sample(gt,200000,20261228)
    normal=np.einsum('ijk,ij->ik',n[f[fi]],w);normal/=norm(normal)[:,None]
    ok=~base[fi];up=normal[:,1]>np.sqrt(.5)
    assert ok.any()
    gap=np.full(len(p),np.inf)
    allout=[];weights=[];valid=[];rows=[];gaps=[]
    for stage in (12,13,14):
        k=jv[t[:,0]]
        tri=y[t[(k<12) if stage==12 else (k==stage-1)]]
        if len(tri):
            alt,_=distance(tri,p)
            gap=np.minimum(gap,alt)
            q,_,_=sample(tri,200000 if stage==12 else 50000,20261229+stage-12)
            dgt,faces=distance(gt,q)
            # Shared base edges belong to the excluded region, as in the 10-viewer audit.
            edge=base[faces].copy()
            if base.any():
                low=gt[base]
                ix=np.flatnonzero((q[:,1]-low[:,:,1].max()<=dgt+1.e-7)&~edge)
                edge[ix]=distance(low,q[ix])[0]<=dgt[ix]+1.e-8
            allout.append(dgt);valid.append(~edge);weights.append(np.full(len(q),area(tri).sum()/len(q)))
        gaps.append(gap)
        out=np.concatenate(allout) if allout else np.empty(0)
        sel=np.concatenate(valid) if valid else np.empty(0,bool)
        wt=np.concatenate(weights) if weights else np.empty(0)
        ww=wt[sel];ee=out[sel];r=gap[ok]
        both=stats(np.r_[ee,r],np.r_[ww/ww.sum(),np.full(len(r),1/len(r))]) if len(ww) else stats(ee)
        for metric,moments in [('coverage',stats(r)),('precision',stats(ee,ww)),('both',both),
            ('whole_coverage',stats(gap)),('whole_precision',stats(out,wt)),('up',stats(gap[up&ok]))]:
            rows.append(dict(shape=s,views=stage,metric=metric,**moments))
    save(d/'surface.csv',rows)
    vd,ref=distance(gt,y)
    np.savez_compressed(d/'evaluation.npz',p=p,n=normal,gaps=gaps,gtmask=ok,vertex=vd,vertexmask=~base[ref])
    assert len(ae)==len(x) and len(pe)==len(y)
    info=dict(shape=s,native=sum(r['native'] for r in views),nonzero=sum(r['nonzero'] for r in views),anchors=len(x),
        patches=len(y),faces=len(t),usable=sum(r['triangles']>0 for r in views),excluded=area(gt)[base].sum()/area(gt).sum(),
        angle_changes=sum(int(r['switched']) for r in views),within1=int((abs(ae)<=1).sum()),bad10=int((abs(ae)>10).sum()))
    print('COMPLETED',s,info,[(r['metric'],round(float(r['mean']),3),round(float(r['p95']),3)) for r in rows[-6:-3]],flush=True)
    (d/'complete.json').write_text(json.dumps(info,indent=2,default=lambda x:x.item()))
if __name__=='__main__':
    while True:
        todo=[s for s in OBJECTS if not (ROOT/'results'/s/'complete.json').exists()]
        if not todo:break
        worked=False
        for s in todo:
            if all(target(s,v).is_file() for v in PLAN):
                score(s);worked=True
        if '--ready' in sys.argv:break
        if not worked:time.sleep(8)
