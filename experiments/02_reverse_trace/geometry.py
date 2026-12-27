"""Forward design truth only. World vectors in mm unless unit normalized."""
import csv,json,sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
PREV=ROOT/'PolyCamera100'
sys.path.insert(0,str(HERE/'.deps'))
cfg=json.loads((HERE/'config.json').read_text(encoding='utf-8'))
O=np.array(cfg['center'],float)
X,Z=map(np.array,(cfg['X'],cfg['Z']))
Y=np.cross(Z,X)
D,R,S,F,W,H=[cfg[k] for k in ['camera_distance','radius','shell','f','width','height']]
C=O+D*Z
EPS=cfg['epsilon_mm']
def dot(a,b):return np.einsum('...i,...i->...',a,b)
def length(a):return np.sqrt(dot(a,a))
def unit(a):return a/length(a)[...,None]
def degcos(c):return np.rad2deg(np.arccos(np.clip(c,-1.,1.)))
def savecsv(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        wr=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        wr.writeheader()
        wr.writerows(rows)
def dump(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=lambda x:x.tolist()),encoding='utf8')
def dims(scale):return H//scale,W//scale
def directions(u,v,scale=1):
    h,w=dims(scale)
    return unit((u-(w-1)/2)[...,None]*X- (v-(h-1)/2)[...,None]*Y - F/scale*Z)
def project(p,scale=1):
    h,w=dims(scale)
    d=p-C
    return np.stack([dot(d,X),-dot(d,Y)],-1)*((F/scale)/dot(d,-Z))[...,None]+[(w-1)/2,(h-1)/2]
def axis(beta,phi):
    b,p=np.deg2rad(beta),np.deg2rad(phi)
    return np.cos(b)[...,None]*Z+np.sin(b)[...,None]*(np.cos(p)[...,None]*Y+np.sin(p)[...,None]*X)
def surface(p,n,d):
    ci=-dot(d,n)
    l=d+2*ci[:,None]*n
    k=dot(p-O,l)
    t=-k+np.sqrt(k*k+S*S-dot(p-O,p-O))
    q=p+t[:,None]*l
    a=(q-O)/S
    return dict(P=p,n=n,d=d,l=l,Q=q,tQ=t,slant=length(p-C),axial=dot(p-C,-Z),
        beta=degcos(dot(a,Z)),phi=np.rad2deg(np.arctan2(dot(a,X),dot(a,Y))),theta=degcos(ci))
def sphere(u,v,scale):
    d=directions(u,v,scale)
    b=-D*dot(d,Z)
    disc=b*b-D*D+R*R
    ok=disc>=0
    p=C+(b[ok]-np.sqrt(disc[ok]))[:,None]*d[ok]
    return ok,surface(p,unit(p-O),d[ok])
def sphere_scene(scale):
    h,w=dims(scale)
    # Exact pinhole silhouette to skip background only.
    r=F/scale*R/np.sqrt(D**2-R**2)
    v,u=np.nonzero((np.arange(w)-(w-1)/2)**2+(np.arange(h)[:,None]-(h-1)/2)**2<=r*r)
    hit,f=sphere(u,v,scale)
    assert hit.all()
    f.update(u=u.astype('i4'),v=v.astype('i4'),scale=scale,name='sphere',self_block=np.zeros(len(u),bool))
    return f
def forward(lamps):
    # Independent front-reflection half-vector iteration, not used for disk culling.
    p=O+R*unit(unit(lamps-O)+Z)
    for _ in range(45):p=O+R*unit(unit(C-p)+unit(lamps-p))
    uv=project(p)
    k=unit(p-lamps)
    n=unit(p-O)
    assert np.max(length(k-2*dot(k,n)[:,None]*n-unit(C-p)))<1e-10
    return p,uv
def lamps():
    xyz=np.loadtxt(PREV/'arc100.csv',delimiter=',',skiprows=1)
    expect=O+S*axis(np.repeat(np.arange(46,71,6),20),np.tile(np.linspace(-90,90,20),5))
    assert np.array_equal(xyz[:,0],np.arange(1,101)) and np.max(abs(xyz[:,1:]-expect))<1e-8
    return xyz[:,1:]
def regress(out):
    result=[]
    for scale in [4,1]:
        a=sphere_scene(scale)
        b,p=a['beta'],a['phi']
        area=len(b)
        m=[area,int(((b>=46)&(b<=70)&(abs(p)<=90)).sum()),int((b<=90).sum()),int((a['Q'][:,2]>=0).sum())]
        back=unit(a['P']-a['Q'])
        refl=back-2*dot(back,a['n'])[:,None]*a['n']
        error=np.rad2deg(np.arctan2(length(np.cross(refl,-a['d'])),dot(refl,-a['d'])))
        proj=project(a['P'],scale)
        r=dict(scale=scale,height=H//scale,width=W//scale,visible=m[0],band=m[1],hemisphere=m[2],above=m[3],
            shell_max_mm=np.max(abs(length(a['Q']-O)-S)),reflection_max_deg=error.max(),
            angular_equality_max_deg=np.max(abs(degcos(dot(a['l'],a['n']))-a['theta'])),
            reprojection_max_px=length(proj-np.column_stack((a['u'],a['v']))).max())
        print('regression',r,flush=True)
        expected=[58876,6202] if scale==4 else [941996,99236,559392,605250]
        assert all(abs(x-y)/area<.001 for x,y in zip(m,expected))
        assert r['reflection_max_deg']<1e-7 and r['shell_max_mm']<1e-7 and r['reprojection_max_px']<1e-7
        result.append(r)
        del a
    savecsv(out/'regression.csv',result)
    L=lamps()
    P,uv=forward(L)
    ok,f=sphere(*uv.T,1)
    assert ok.all() and np.max(length(f['Q']-L))<1e-6 and np.max(abs(uv[54]-[1424.184,805.499]))<.001
    rows=[dict(id=i+1,u_px=q[0],v_px=q[1],x_mm=pt[0],y_mm=pt[1],z_mm=pt[2],
               theta=f['theta'][i],Q_error_mm=length(f['Q'][i]-L[i])) for i,(pt,q) in enumerate(zip(P,uv))]
    savecsv(out/'ideal_points.csv',rows)
    print('Round-trip LED055',rows[54],flush=True)
    return result
def disk_hits(a,L,max_radius,tree=None,margin=0):
    # If a tangent disk at L is hit at E, |Q-E| <= |E-L|. Therefore
    # |Q-L| <= 2r. Use a conservative spherical index, then intersect each disk.
    if tree is None:tree=cKDTree(L)
    dist,idx=tree.query(a['Q'],distance_upper_bound=2*max_radius+margin)
    ids=np.flatnonzero(idx<len(L))
    if margin:return ids
    j=idx[ids]
    n=unit(L[j]-O)
    denom=dot(a['l'][ids],n)
    t=dot(L[j]-a['P'][ids],n)/np.maximum(denom,1e-12)
    e=a['P'][ids]+t[:,None]*a['l'][ids]
    offset=length(e-L[j])
    ok=(denom>0)&(t>0)&(offset<=max_radius)
    return ids[ok],j[ok],offset[ok]
def disk_sweep(out):
    L=lamps()
    tree=cKDTree(L)
    diam=cfg['diameters']
    max_r=max(diam)/2
    assert tree.query(L,k=2)[0][:,1].min()>4*max_r
    a=sphere_scene(1)
    # All pixels, not a window around forward predictions. Any possible hit
    # has beta < 71 deg, hence theta < 50 deg (sphere formula below).
    # In this cone d(beta)/d(delta) <= 2*D/(R*cos(50deg)) and
    # sin(beta)/sin(delta) <= 2*D/R. Delta is the view polar angle.
    # Include 1 deg guard on theta for the whole pixel.
    bound=S*2*D/(R*np.cos(np.deg2rad(51)))*np.sqrt(.5)/F
    th=np.deg2rad(50)
    assert np.rad2deg(2*th-np.arcsin(R/D*np.sin(th))-np.arcsin(R/S*np.sin(th)))>70+np.rad2deg(2*np.arcsin(max_r/S))
    keep=disk_hits(a,L,max_r,tree,bound)
    v,u=a['v'][keep],a['u'][keep]
    full_index=v*W+u
    print('Global shell broad phase',len(a['u']),'->',len(u),'pixels, margin mm',bound,flush=True)
    del a
    totals=[];rows=[];arrays=dict(index=full_index)
    for k in cfg['subsamples']:
        off=(np.arange(k)+.5)/k-.5
        ou,ov=np.meshgrid(off,off)
        counts=np.zeros((len(diam),100),int)
        unions=np.zeros((len(diam),len(u)),np.int32)
        touched=np.zeros_like(counts)
        for i in range(0,len(u),max(1,150000//(k*k))):
            st=slice(i,i+max(1,150000//(k*k)))
            hits,f=sphere((u[st,None]+ou.ravel()).ravel(),(v[st,None]+ov.ravel()).ravel(),1)
            assert hits.all()
            ia,j,dist=disk_hits(f,L,max_r,tree)
            for h,dia in enumerate(diam):
                sel=dist<=dia/2
                px=ia[sel]//(k*k)
                counts[h]+=np.bincount(j[sel],minlength=100)
                np.add.at(unions[h],px+i,1)
                touched[h]+=np.bincount(np.unique(px*100+j[sel])%100,minlength=100)
        for h,dia in enumerate(diam):
            missing=np.flatnonzero(counts[h]==0)+1
            assert unions[h].max()<=k*k and counts[h].sum()==unions[h].sum()
            rec=dict(diameter_mm=dia,k=k,hit_lamps=100-len(missing),zero_ids=' '.join(map(str,missing)),
                     union_px=np.count_nonzero(unions[h]),equivalent_px=counts[h].sum()/k**2)
            totals.append(rec);print(rec,flush=True)
            arrays[f'd{dia}_k{k}']=unions[h]
            rows.extend(dict(id=i+1,k=k,diameter_mm=dia,subray_hits=n,touched_px=touched[h,i],equivalent_px=n/k**2)
                        for i,n in enumerate(counts[h]))
    np.savez(out/'disk_masks.npz',**arrays)
    savecsv(out/'disk_summary.csv',totals);savecsv(out/'disk_per_lamp.csv',rows)
    main={r['k']:r for r in totals if r['diameter_mm']==1}
    assert main[1]['hit_lamps']==76 and main[2]['hit_lamps']==100 and abs(main[8]['equivalent_px']-83.8)<.25
    return totals
