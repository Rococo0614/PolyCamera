"""Recheck native artifacts, PLY round trips and cross-angle nearest points. No changes to recovered geometry."""
from poses10 import *
import csv,json,hashlib
import numpy as np
from scipy.spatial import cKDTree
def check_ply(file,expected,view,norm=None,faces=None):
    with (ROOT/'clouds'/file).open('rb') as f:
        head=[]
        while True:
            line=f.readline()
            if line==b'end_header\n':break
            assert line
            head.append(line.decode().rstrip())
        assert 'element vertex '+str(len(expected)) in head
        n=3 if norm is None else 6
        a=np.fromfile(f,dtype=[('p','<f4',n),('id','u1')],count=len(expected))
        assert np.array_equal(a['p'][:,:3],expected.astype('f4')) and np.array_equal(a['id'],view)
        if norm is not None:
            assert np.array_equal(a['p'][:,3:],norm.astype('f4'))
        if faces is not None:
            assert 'element face '+str(len(faces)) in head
            t=np.fromfile(f,dtype=[('size','u1'),('index','<i4',3)],count=len(faces))
            assert (t['size']==3).all() and np.array_equal(t['index'],faces)
        assert not f.read(1)
def run():
    jobs=list(csv.DictReader((ROOT/'jobs.csv').open()))
    assert len(jobs)==120 and len(set((r['scene'],r['frame']) for r in jobs))==120
    assert all(r['status']=='solved' and int(r['received']) and float(r['flux_W'])>0 for r in jobs)
    assert {p.parent.name for p in (ROOT/'native').glob('*/camera')}==set(PLAN)-{'bunny2'}
    hashes={}
    for s,(az,el) in PLAN.items():
        assert el==0 and ready(s)
        for i in range(1,11):
            p=source(s)/'camera'/f'LED{i:03}'
            assert (p/'Entrance.ray').stat().st_size>28 and (p/'FrontCheck.html').stat().st_size>0
            with (p/'Entrance.xmp').open('rb') as f:hashes[s+'/'+p.name]=hashlib.file_digest(f,'sha256').hexdigest()
    assert len(hashes)==120
    (ROOT/'scores'/'xmp_hashes.json').write_text(json.dumps(hashes,indent=2))
    data=np.load(ROOT/'clouds'/'merged.npz')
    x,n,o,i,q,j,t=(data[k] for k in ['xyz','n','keep','view','patch','pview','tri'])
    check_ply('before.ply',x,i,n)
    check_ply('anchors.ply',x[o],i[o],n[o])
    check_ply('surface.ply',q,j,faces=t)
    gt=np.load(ROOT/'scores'/'audit.npz')
    e=gt['ae'];h=gt['pe']
    assert sum(o&(abs(e)>10))==len(list(csv.DictReader((ROOT/'scores'/'outliers.csv').open())))
    near=np.full(len(i),np.inf)
    with (ROOT/'scores'/'other_views.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['azimuth','within1','within1_near1','over10','over10_near1','over10_above5'])
        for a in range(12):
            near[i==a]=cKDTree(q[j!=a]).query(x[i==a])[0]
            good=(i==a)&o&(abs(e)<=1)
            bad=(i==a)&o&(abs(e)>10)
            w.writerow([a*30,good.sum(),sum(near[good]<=1),bad.sum(),sum(near[bad]<=1),sum(near[bad]>5)])
    np.savetxt(ROOT/'scores'/'anchor_distance_to_other_views.csv',np.c_[i*30,near],delimiter=',',header='azimuth,nearest_other_view_patch_mm',comments='',fmt=['%i','%.9g'])
    vote=np.load(ROOT/'points'/'v150_+00'/'optical.npz')['support']
    group=(abs(e[i==5])>10)&o[i==5]&(vote>=3)
    stats=dict(views=len(PLAN),nonzero_xmp=len(hashes),emitted=sum(int(r['emitted']) for r in jobs),
        reported_ray_errors=sum(int(r['errors']) for r in jobs),max_pose_mm=float(max(gt['pose_residual'])),
        original=len(x),retained=int(o.sum()),patches=len(q),triangles=len(t),off_object=int(np.isnan(h).sum()),
        good_near_1=int(sum((near<=1)&o&(abs(e)<=1))),good=int(sum(o&(abs(e)<=1))),
        bad_far_5=int(sum((near>5)&o&(abs(e)>10))),bad=int(sum(o&(abs(e)>10))),
        cluster_150_count=int(group.sum()),cluster_150_min=float(near[i==5][group].min()),cluster_150_max=float(near[i==5][group].max()))
    print(json.dumps(stats,indent=2))
    (ROOT/'scores'/'checks.json').write_text(json.dumps(stats,indent=2))
if __name__=='__main__':run()
