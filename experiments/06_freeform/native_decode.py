"""Measure centroid and Stokes only on native images, blind to launch, mesh and reference."""
from recover_patch import *
dirname=sys.argv[1] if __name__=='__main__' and len(sys.argv)>1 else 'direct'
if dirname!='direct':
    D=D/dirname
    D.mkdir(exist_ok=True)
from design import native
from estimate import candidates
import re,csv
def write(path,rows):
    with path.open("w",encoding="utf-8-sig",newline='') as h:
        w=csv.DictWriter(h,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def measure(name):
    blobs=[];logs=[]
    for i in range(10):
        frame=f'LED{i+1:03}'
        folder=ROOT/dirname/name/'camera'/frame
        m=native.Xmp(folder/'Entrance.xmp')
        assert (m.h,m.w)==(192,192)
        st=np.stack(list(m.planes(False))).astype(float)
        count=np.frombuffer(m.section('SensorGeometryMap.pixelNumberMap'),'<i4',offset=32).reshape(m.h,m.w)
        assert count.sum()==int(re.search(r'Number of integrated rays:\s*(\d+)',m.comments)[1])
        report=native.report(folder,True)
        assert st[0].min()>=0 and st[0].max()>0
        assert np.all(norm(st[1:].transpose(1,2,0))<=st[0]*(1+2e-6))
        assert abs(st[0].sum()*1e-6-report['flux_html_W'])<report['flux_html_W']*1.e-5
        ray=np.fromfile(folder/'Entrance.ray','<f4')[7:].reshape(-1,13).astype(float)
        r=ray[:,3:6];p=ray[:,:3]-C
        off=norm(p-r*((p@Z)/(r@Z))[:,None])
        assert np.isfinite(ray).all() and (r@Z>.95).all() and off.max()<.502
        inv=list(native.Xmp(ROOT/'native'/name/frame/'Radiance.xmp').planes(True))[1][::-1]
        y,x=np.where(inv>0)
        tree=cKDTree(np.c_[x+632,y+432])
        labels,n=ndi.label(count>0,structure=np.ones((3,3)))
        y,x=np.where(count>0)
        lab=labels[y,x]
        weighted=lambda w:np.bincount(lab,weights=w,minlength=n+1)[1:]
        I,Q,U,V=[weighted(b[y,x]) for b in st]
        hits=weighted(count[y,x])
        u=weighted((x+1128)*st[0,y,x])/I;v=weighted((y+928)*st[0,y,x])/I
        distance=tree.query(np.c_[u,v])[0]
        blobs.extend(np.c_[u*0+i,u,v,I,Q/I,U/I,hits,distance,V/I])
        logs.append(dict(case=name,frame=i+1,**report,rays=len(ray),aperture_max_mm=off.max(),integrated=count.sum(),clusters=n))
    b=np.array(blobs)
    np.savetxt(D/f'{name}_speos_observed.csv',b,delimiter=',',header='frame0,u,v,I,q,t,hits,inverse_dist_px,V_over_I',comments='')
    return b,logs
def neighbourhood(a,rad):
    # Restrict the adjacency list to unique seeds to avoid a quadratic-sized matrix.
    if not len(a):return a
    p=a[:,10:13];n=a[:,13:16]
    seed=np.flatnonzero(a[:,16]==1)
    good=np.zeros(len(a),bool)
    tree=cKDTree(a[seed,1:3])
    for i,neigh in enumerate(tree.query_ball_point(a[:,1:3],rad)):
        j=seed[neigh]
        ok=(norm(a[i,1:3]-a[j,1:3])>4)&(a[i,7]!=a[j,7])
        ok&=(n[j]@n[i]>np.cos(np.deg2rad(30)))&(abs(dot(p[i]-p[j],.5*(n[i]+n[j])))<1)
        good[i]=ok.sum()>=2
    b=a[good]
    _,inv,cnt=np.unique(b[:,:3],axis=0,return_inverse=True,return_counts=True)
    return b[cnt[inv]==1]
def run():
    logs=[]
    for name in 'AB':
        b,add=measure(name)
        logs.extend(add)
        for tag,hits,limit,rad in [('direct',32,np.inf,140),('cross',32,2,140),('cross16',16,2,140),
                                   ('cross64',64,2,140),('local',32,2,50)]:
            selected=(b[:,6]>=hits)&(b[:,7]<=limit)
            a=candidates(b[selected,:7])
            kept=neighbourhood(a,rad)
            out=kept[abs(kept[:,1:3]-op.A0).max(1)<80]
            np.savetxt(D/f'{name}_native_{tag}.csv',out,delimiter=',',header=cols.replace('pixels','hits'),comments='')
            print(name,tag,selected.sum(),len(a),len(out),np.round(np.percentile(out[:,9],[5,50,95]),3) if len(out) else '-')
    write(D/'stokes_check.csv',logs)
if __name__=='__main__':run()
