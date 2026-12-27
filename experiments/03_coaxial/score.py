"""Separate scoring and simulation controls. Decoder outputs must already exist."""
from design import *
from layout import R,O
from decode import gate,match
import csv
import targeted as t
from collections import Counter
from scipy.spatial import cKDTree
def norm(a):return np.linalg.norm(a,axis=-1)
def read(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def truth(L):
    p=O+R*unit(Z+unit(L-O))
    for _ in range(60):p=O+R*unit(unit(C-p)+unit(L-p))
    v=unit(p-C)
    n=unit(p-O)
    assert np.max(norm(v-2*(v*n).sum(1)[:,None]*n-unit(L-p)))<1e-9
    uv=op.project(v)
    rho=op.degree(np.arccos(np.clip((-v*n).sum(1),-1,1)))
    phi=np.arctan2(uv[:,0]-1223.5,uv[:,1]-1023.5)
    return p,uv,rho*np.cos(2*phi),rho*np.sin(2*phi)
def score(folder,mode):
    out=folder/'decoded'
    pos=read(folder/'positions.csv')
    coords=np.array([[float(r[c]) for c in 'XYZ'] for r in pos])
    P,uv,Q,T=truth(coords)
    selected={(a['frame'],a['slot']):a for a in read(out/(mode+'.csv'))}
    peaks=read(out/'observations.csv')
    scores=[]
    for j,a in enumerate(pos):
        hit=selected.get((a['frame'],a['slot']))
        frame=[r for r in peaks if r['frame']==a['frame']]
        b=[r for r in frame if r['slot']==a['slot']]
        nearest=min(np.hypot(float(r['u_px'])-uv[j,0],float(r['v_px'])-uv[j,1]) for r in frame)
        r=dict(frame=a['frame'],slot=a['slot'],id=j+1,n_candidates=len(b),
            nearest_radiance_px=nearest,front_detected=int(nearest<=2),recovered=int(bool(hit)),
            reason='' if hit else ('ambiguous' if len(b)>1 else 'rejected' if b else 'missing'))
        if hit:
            xyz=np.array([float(hit[c]) for c in 'xyz'])
            obs=np.array([float(hit[k+'_px']) for k in 'uv'])
            e=norm(obs-uv[j])
            r.update(**{k:v for k,v in hit.items() if k not in r},err_px=e,front_match=int(e<=2),
                err_rho=float(hit['rho'])-np.hypot(Q[j],T[j]),abs_slant_mm=abs(float(hit['d'])-norm(P[j]-C)),
                abs_radial_mm=abs(norm(xyz-O)-R),error_3d_mm=norm(xyz-P[j]),
                radius_px=norm(obs-op.A0),polar_deg=np.degrees(np.arccos(unit(xyz-O)@Z)))
        scores.append(r)
    write(out/(mode+'_scored.csv'),scores)
    valid=[a for a in scores if a['recovered']]
    ply=np.loadtxt(out/(mode+'.ply'),skiprows=7,ndmin=2)
    assert len(ply)==len(valid)
    assert np.max(abs(ply-np.array([[float(r[c]) for c in 'xyz'] for r in selected.values()])))<1e-8
    result=dict(run=folder.name,method=mode,lamps=len(pos),raw_peaks=len(peaks),
        front_detected=sum(a['front_detected'] for a in scores),multiple=sum(a['n_candidates']>1 for a in scores),
        kept=len(valid),correct=sum(a['front_match'] for a in valid),
        within_01=sum(a['front_match'] and a['abs_slant_mm']<=.1 for a in valid),
        within_1=sum(a['front_match'] and a['abs_slant_mm']<=1 for a in valid))
    for k in ['abs_slant_mm','abs_radial_mm','error_3d_mm','err_px','err_rho','radius_px','polar_deg']:
        for label,q in zip(['min','p50','p95','max'],[0,50,95,100]):
            result[k+'_'+label]=np.percentile([abs(a[k]) for a in valid],q)
    print(folder.name,mode,{k:round(float(v),5) for k,v in result.items() if k not in ('run','method') and ('_' not in k or k.endswith(('_p95','_p50')) or k.startswith('within'))})
    print(Counter(r['status'] for r in peaks),[r['id'] for r in scores if not r['recovered']][:12])
    return result
def continuous():
    # Meridional inversion over the full pinhole silhouette. No convex hull.
    v,u=np.mgrid[-550:550,-550:550]+.5
    r=np.hypot(u,v)
    view=np.arctan2(r,F)
    ok=350*np.sin(view)<=R
    view=view[ok]
    inc=np.arcsin(350*np.sin(view)/R)
    a=2*inc-view
    rows=[]
    for h,hole in [(290,32),(200,32),(120,32),(100,32),(80,32),(200,20),(100,29)]:
        assert (350-h)*R/np.sqrt(350**2-R**2)<=hole
        b=(h*np.sin(a)-R*np.sin(inc))/np.cos(a)
        for w,s in [(240,160),(320,160),(240,240)]:
            hit=(np.cos(a)>0)&(b>=hole)&(abs(b*(u[ok]/r[ok]))<=w/2)&(abs(b*(v[ok]/r[ok]))<=s/2)
            rows.append(dict(z_mm=h,hole_radius=hole,width=w,height=s,visible=len(hit),reachable=hit.sum(),
                fraction=hit.mean(),rmin_px=r[ok][hit].min(),rmax_px=r[ok][hit].max()))
    write(HERE/'comparison'/'continuous.csv',rows)
def compare():
    out=HERE/'comparison'
    out.mkdir(exist_ok=True)
    continuous()
    rows=[]
    for h,n in [(100,20),(100,30),(200,20),(80,20)]:
        for k in ('grid','opposite','ring','fan'):
            frames=layout(out,k,h,n)
            (out/'positions.csv').replace(out/f'{k}_{h}_{n}.csv')
            gaps=[];image=[];radii=[];sens=[];pred=[];light_gap=[]
            for xy in frames:
                L=world(xy,h)
                p,uv,q,t=truth(L)
                gap=gate(uv,q,t,L)
                assert np.diag(gap).max()<1e-8
                np.fill_diagonal(gap,100)
                gaps.extend(gap.min(1))
                light_gap.extend(cKDTree(xy).query(xy,k=2)[0][:,1])
                pred.extend(cKDTree(uv).query(uv,k=2)[0][:,1])
                image.extend(uv)
                radii.extend(norm(uv-op.A0))
                sens.extend(abs(op.invert(L,uv,np.hypot(q,t)+.001)[0]-norm(p-C)))
            uv=np.array(image)
            rows.append(dict(z=h,n=n,scheme=k,total=len(uv),min_mm=min(light_gap),
                rmin_px=min(radii),rmax_px=max(radii),min_image_spacing_px=min(pred),min_gap_deg=min(gaps),
                unique_2deg=sum(np.array(gaps)>2),min_across_frames_px=cKDTree(uv).query(uv,k=2)[0][:,1].min(),
                dolp_bias_001_P95_mm=np.percentile(sens,95)))
    write(out/'layouts.csv',rows)
if __name__=='__main__':
    compare()
    data=[score(Path(f),mode) for f in sys.argv[1:] for mode in ['single','convex']]
    write(HERE/'comparison'/'scores.csv',data)
