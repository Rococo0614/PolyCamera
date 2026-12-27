"""Only evaluation has access to the known mesh. No scored point is fed back into the reconstruction."""
from poses10 import *
import numpy as np
import hashlib,json,csv
from scipy.spatial import cKDTree
from reference import reach as rr
from capture import C,X,Y,Z,O,op,tr
A=np.stack([X,Y,Z])
OUT=ROOT/'scores'
OUT.mkdir(exist_ok=True)
def save(file,rows):
    with (OUT/file).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def errors(s):
    d=np.load(ROOT/'points'/s/'optical.npz')
    v=np.load(source(s)/'part.npz')
    b=tr.Body.__new__(tr.Body)
    b.v,b.t,b.n=[v[key] for key in ('v','t','n')]
    b.mesh=tr.meshes.Scene(b.v,b.t)
    orig=np.load(source('bunny2')/'part.npz')['v']
    movement=np.max(np.linalg.norm((b.v-O)@A.T@basis(s)-(orig-O)@A.T,axis=1))
    assert movement<1.e-8
    a=d['a']
    p=op.sight(np.vstack([a[:,1:3],d['uv']]))
    ix,loc,n=b.cast(C,p)
    target=np.full(len(p),np.nan)
    target[ix]=np.linalg.norm(loc-C,axis=1)
    diff=np.r_[a[:,9],d['depth']/(p[len(a):]@(-Z))]-target
    ae=diff[:len(a)]
    pe=diff[len(a):]
    # First-surface ray distances, not nearest CAD vertex distances.
    return ae,pe,d['ok'],movement
def report(method,az,e):
    x=abs(e)
    return dict(azimuth=az,method=method,points=len(x),no_hit=np.isnan(x).sum(),
        median_mm=np.nanmedian(x),p95_mm=np.nanpercentile(x,95),within01=(x<=.1).sum(),
        within1=(x<=1).sum(),over10=(x>10).sum(),fraction1=np.mean(x<=1))
def evaluate():
    manifest=json.loads((ROOT/'clouds'/'manifest.json').read_text())
    data=np.load(ROOT/'clouds'/'merged.npz')
    details=[];aa=[];pp=[];oks=[];res=[]
    for s,(az,el) in PLAN.items():
        with (ROOT/'points'/s/'optical.npz').open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==manifest[s]
        ae,pe,ok,m=errors(s)
        aa.append(ae);pp.append(pe);oks.append(ok);res.append(m)
        for method,e in [('before',ae),('retained',ae[ok]),('patches',pe)]:details.append(report(method,az,e))
    ae,pe,ok=map(np.concatenate,(aa,pp,oks))
    assert np.array_equal(ok,data['keep'])
    for method,e in [('before',ae),('retained',ae[ok]),('patches',pe)]:
        r=report(method,'total',e);details.append(r);print(r,flush=True)
    save('first_hit.csv',details)
    print('Pose closure max mm',max(res),flush=True)
    mesh,world,norm=rr.sample('bunny2',20261227,120000)
    ref=(world-O)@A.T
    n=norm@A.T
    side=abs(n[:,1])<=np.sqrt(.5)
    view=data['view'];pv=data['pview']
    reach=[];ds=[];da=[];dc=[];du=[]
    for i,s in enumerate(PLAN):
        reach.append(rr.rays(mesh,world,norm,*PLAN[s]))
        for dest,x in [(da,data['xyz'][(view==i)&ok]),(ds,data['patch'][pv==i]),
                       (dc,data['xyz'][(view==i)&ok&(abs(ae)<=1)]),(du,data['patch'][(pv==i)&(abs(pe)<=1)])]:
            dest.append(cKDTree(x).query(ref,k=1,distance_upper_bound=2.00001,workers=3)[0])
    reach=np.array(reach)
    da,ds,dc,du=map(np.array,(da,ds,dc,du))
    layouts={'single':[0],'four':[0,3,6,9],'six':[0,2,4,6,8,10],'twelve':list(range(12))}
    result=[]
    for name,ids in layouts.items():
        r=reach[ids]
        for label,zone in [('side',side),('all',np.ones(len(n),bool)),('up_down',~side)]:
            rate=lambda a:float(a[zone].mean())
            row=dict(layout=name,region=label,samples=zone.sum(),visible=rate((r>=1).any(0)),mirror=rate((r==2).any(0)))
            for key,d in [('anchors',da),('valid_anchors',dc),('surface',ds),('valid_surface',du)]:
                hits=d[ids]<=1
                row[key+'_1mm']=rate(hits.any(0))
                row[key+'_2mm']=rate((d[ids]<=2).any(0))
                row[key+'_multi']=rate(hits.sum(0)>=2)
            result.append(row)
            if label=='side':print(name,'side',*[f"{row[k]:.3%}" for k in ['visible','mirror','valid_anchors_1mm','valid_surface_1mm','valid_surface_multi']],flush=True)
    save('coverage.csv',result)
    np.savez_compressed(OUT/'audit.npz',ae=ae,pe=pe,ref=ref,n=n,side=side,reach=reach,
        cover=(du<=1).sum(0),anchor_cover=(dc<=1).sum(0),pose_residual=res)
    np.savetxt(OUT/'anchor_error.csv',np.c_[view*30,ok,ae],delimiter=',',header='azimuth,kept,signed_range_error_mm',comments='',fmt=['%i','%i','%.9g'])
    # Check physical agreement across angles, without re-locating points or registering to CAD.
    rows=[]
    for i in range(12):
        j=(i+1)%12
        p=data['patch'][pv==i];q=data['patch'][pv==j]
        nn=cKDTree(q).query(p,k=1)[0]
        rows.append(dict(az_from=30*i,az_to=30*j,points=len(nn),near1=(nn<=1).mean(),
            near2=(nn<=2).mean(),median_mm=np.median(nn)))
    save('neighbors.csv',rows)
    print('Neighbors mean within 1mm',np.mean([r['near1'] for r in rows]))
if __name__=='__main__':evaluate()
