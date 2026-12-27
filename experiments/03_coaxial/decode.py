"""Decode only measured image peaks + camera Stokes + the current illuminated set.
No ray files, target locations, sphere centre, sphere radius or reference depths.
"""
import csv, re
import networkx as nx
from design import native,write,unit,op,np,X,Y,Z,C,Path,sys,json
def extract(folder,f,tag='camera'):
    _,peaks=native.detect(folder/f'LED{f:03}')
    base=folder/tag/f'LED{f:03}'
    m=native.Xmp(base/'Entrance.xmp')
    assert (m.h,m.w)==(1184,1184)
    maps=np.stack(list(m.planes(False))).astype(float)
    counts=np.frombuffer(m.section('SensorGeometryMap.pixelNumberMap'),'<i4',offset=32).reshape(m.h,m.w)
    assert counts.sum()==int(re.search(r'Number of integrated rays:\s*(\d+)',m.comments)[1])
    report=native.report(base,True)
    assert maps[0].min()>=0 and maps[0].max()>0
    assert np.all(np.linalg.norm(maps[1:],axis=0)<=maps[0]*(1+2e-6))
    assert abs(maps[0].sum()*1e-6-report['flux_html_W'])<report['flux_html_W']*1e-5
    log=dict(frame=f,**report,n_rays=counts.sum(),xmp_W=maps[0].sum()*1e-6)
    out=[]
    for j,a in enumerate(peaks,1):
        # XMP axes (-X,Y,-Z) behind the pinhole. Raw row zero is v=432.
        x,y=a['u_px']-632,a['v_px']-432
        i,b=round(x),round(y)
        rows,cols=np.s_[b-5:b+6,i-5:i+6]
        mask=(np.arange(b-5,b+6)[:,None]-y)**2+(np.arange(i-5,i+6)-x)**2<=4.5**2
        I,Q,U,V=st=maps[:,rows,cols][:,mask].sum(1)
        nr=counts[rows,cols][mask].sum()
        entry=dict(frame=f,peak_id=j,**a,hits=nr,I=I,Q=Q,U=U,V=V,
                   q=Q/I if I else np.nan,t=U/I if I else np.nan,
                   rho=np.hypot(Q,U)/I if I else np.nan,alpha_deg=np.degrees(np.arctan2(U,Q))*.5 if I else np.nan)
        out.append(entry)
    return out,log
def gate(uv,q,t,L):
    v=op.sight(uv)
    # Polarimetric angle in the camera's X,Y basis, transported to each ray.
    # Shortest rotation -Z -> v, applied to cos(alpha) X + sin(alpha) Y.
    alpha=.5*np.arctan2(t,q)
    e=np.cos(alpha)[...,None]*X+np.sin(alpha)[...,None]*Y
    s=v-Z
    e=e-2*np.sum(e*s,axis=-1)[...,None]*s/np.sum(s*s,axis=-1)[...,None]
    b=np.linalg.norm(np.cross(v[:,None,:],L-C),axis=-1)
    return np.degrees(np.arcsin(np.clip(abs(e@(L-C).T)/np.maximum(1e-10,b),0,1)))
def match(rows,L,hit_min=32,threshold=2.):
    uv=np.array([[r['u_px'],r['v_px']] for r in rows])
    q,t=np.array([[r['q'],r['t']] for r in rows]).T
    rho=np.hypot(q,t)
    gap=gate(uv,q,t,L)
    count=(gap<=threshold).sum(1)
    idx=np.argmin(gap,axis=1)
    order=np.sort(gap,axis=1)
    d,p=op.invert(L[idx],uv,rho)
    dh,_=op.invert(L[idx],uv,rho,high=True)
    ini=[]
    for a,r in enumerate(rows):
        status=('weak' if r['hits']<hit_min or not .01<=rho[a]<=1 else 'angle_none' if count[a]==0
                else 'angle_ambiguous' if count[a]>1 else 'depth' if not d[a]>0 else 'candidate')
        r.update(status=status,gap_deg=order[a,0],second_deg=order[a,1],n_possible=count[a])
        if status!='candidate':continue
        r.update(slot=int(idx[a]+1),d=d[a],d_high=dh[a],x=p[a,0],y=p[a,1],z=p[a,2])
        ini.append(a)
    ii=np.asarray(ini,int)
    ids=idx[ii]
    rays=op.sight(uv[ii])
    normals=unit(unit(L[ids]-p[ii])-rays)
    # For convex surfaces the supporting planes must contain every other
    # point in the inner half-space. Eliminate the two unknown ray lengths.
    A=-normals@rays.T
    B=np.diag(A)
    ok=(A>0)&(A.T>0)&(A*A.T>=B[:,None]*B[None,:]-1e-12)&(ids[:,None]!=ids)
    graph=nx.from_numpy_array(ok)
    best=-1
    total=0
    always=set()
    for g in nx.find_cliques(graph):
        if len(g)>best:
            always=set(g);best=len(g);total=1
        elif len(g)==best:
            always.intersection_update(g);total+=1
    for j,a in enumerate(ii):
        rows[a].update(single=int((ids==ids[j]).sum()==1),convex=int(j in always))
    return dict(candidates=len(ii),lamps=len(set(ids)),single=sum(r.get('single',0) for r in rows),
                max_set=best,max_set_count=total,convex=len(always))
def decode(folder,tag='camera'):
    tab=list(csv.DictReader((folder/'positions.csv').open()))
    out=folder/('decoded' if tag=='camera' else 'decoded_'+tag)
    out.mkdir(exist_ok=True)
    entries=[];logs=[]
    for f in sorted(set(int(r['frame']) for r in tab)):
        L=np.array([[float(r[c]) for c in 'XYZ'] for r in tab if int(r['frame'])==f])
        points,log=extract(folder,f,tag)
        extra=match(points,L)
        logs.append(dict(**log,**extra))
        entries.extend(points)
        print(f,extra)
    write(out/'observations.csv',entries)
    write(out/'diagnostics.csv',logs)
    for mode in ['single','convex']:
        selected=[dict(frame=r['frame'],slot=r['slot'],peak_id=r['peak_id'],u_px=r['u_px'],v_px=r['v_px'],
            rho=r['rho'],alpha_deg=r['alpha_deg'],d=r['d'],x=r['x'],y=r['y'],z=r['z']) for r in entries if r.get(mode,0)]
        write(out/f'{mode}.csv',selected)
        with (out/f'{mode}.ply').open('w',encoding='ascii') as stream:
            stream.write('ply\nformat ascii 1.0\nelement vertex '+str(len(selected))+'\nproperty double x\nproperty double y\nproperty double z\nend_header\n')
            for r in selected:stream.write('{x:.10f} {y:.10f} {z:.10f}\n'.format(**r))
if __name__=='__main__':
    decode(Path(sys.argv[1]),*sys.argv[2:])
