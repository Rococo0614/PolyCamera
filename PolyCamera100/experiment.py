"""Run the independent pre-study. No Speos connection or outputs are used here."""
import csv
from fit_patch import phase_fit
from pathlib import Path
from scipy.spatial import ConvexHull, distance
from scipy.special import ndtr
from optics import *
BASE=Path(__file__).resolve().parent
OUT=BASE/'reference'
REPS=1000
SEED=20261225
CASES=['panel45','lights','panel14','arc100']
def savecsv(path,rows):
    with path.open('w',newline='',encoding='utf-8') as fh:
        w=csv.DictWriter(fh,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
def ply(path,xyz):
    with path.open('w',encoding='ascii') as fh:
        fh.write('ply\nformat ascii 1.0\ncomment mm, independent raytrace, not a Speos output\nelement vertex %d\nproperty double x\nproperty double y\nproperty double z\nend_header\n'%len(xyz))
        np.savetxt(fh,xyz,fmt='%.9f')
def scores(d,P,d0):
    de=np.abs(d-d0)
    re=np.abs(norm(P-O,axis=-1)-R)
    med,p95=np.nanpercentile(de,[50,95])
    return dict(valid_pct=np.isfinite(de).mean()*100,med_mm=med,p95_mm=p95,
                radial_p95_mm=np.nanpercentile(re,95),under01_pct=(de<=.1).mean()*100,
                under1_pct=(de<=1.).mean()*100)
def case(name):
    rng=np.random.default_rng(SEED)
    out=OUT/name
    out.mkdir(parents=True,exist_ok=True)
    L=np.loadtxt(BASE/(name+'.csv'),delimiter=',',skiprows=1)[:,1:]
    assert len(L)==100 and len(np.unique(L,axis=0))==100
    rays=[[dict(id=i+1,**r) for r in paths(l)] for i,l in enumerate(L)]
    for row in rays:
        for r in row:
            r['relative_flux']=r['S0']/row[0]['S0']
            r['gap_px']=np.hypot(r['u']-row[0]['u'],r['v']-row[0]['v'])
    savecsv(out/'paths.csv',sum(rays,[]))
    g=[r[0] for r in rays]
    assert all(r['p']==0 for r in g)
    uv=np.array([[r['u'],r['v']] for r in g])
    truth=np.array([[r['x'],r['y'],r['z']] for r in g])
    d0=norm(truth-C,axis=1)
    rho=np.array([r['rho'] for r in g])
    inc=np.array([r['angle_deg'] for r in g])
    # Normalized ideal four analyzers at a common position, before any detector effects.
    q=np.array([r['q'] for r in g])
    t=np.array([r['t'] for r in g])
    I=.5*(1+np.column_stack([q,t,-q,-t]))
    measured=np.hypot(I[:,0]-I[:,2],I[:,1]-I[:,3])/(I.sum(1)/2)
    d,P=invert(L,uv,measured)
    high,Ph=invert(L,uv,measured,True)
    assert np.max(np.minimum(abs(d-d0),abs(high-d0)))<1e-7
    if name!='panel45': assert np.max(norm(P-truth,axis=1))<1e-7
    i=np.radians(inc)
    dr=(degree(i+1e-6)-degree(i-1e-6))/2e-6
    b=norm(np.cross(L-C,sight(uv)),axis=-1)
    gain=2*b/(np.sin(2*i)**2*np.abs(dr))
    # Geometric diagnostic only. No ground-truth radius/centre supplied to invert().
    stats=dict(layout=name,angle_min=inc.min(),angle_max=inc.max(),rho_min=rho.min(),rho_max=rho.max(),
       above_B=int(np.sum(inc>np.degrees(B))),in_frame=int(np.sum(np.all((uv>=0)&(uv<[W,H]),axis=1))),
       normal_hull_pct=100*ConvexHull((truth-O)@np.stack([X,Y]).T).volume/(np.pi*R**2),
       image_hull_pct=100*ConvexHull(uv).volume/(np.pi*(F*R/np.sqrt(350**2-R**2))**2),
       uv_spacing_min=distance.pdist(uv).min(),max_3D_error_mm=norm(P-truth,axis=1).max(),
       max_angle_check=max(r['check'] for row in rays for r in row),
       max_other_rel=max(r['relative_flux'] for row in rays for r in row[1:]),
       other_brighter_count=sum(any(r['relative_flux']>1 for r in row[1:]) for row in rays),
       n_TT=sum(r['p']==1 for row in rays for r in row),
       n_TRT=sum(r['p']==2 for row in rays for r in row),
       n_TRRT=sum(r['p']==3 for row in rays for r in row),
       gap_min_px=min(r['gap_px'] for row in rays for r in row[1:]),
       sens_med_mm=np.median(gain*.001),sens_p95_mm=np.percentile(gain*.001,95))
    rows=[]
    for index,r in enumerate(g):
        get=lambda a:a[index]
        rows.append(dict(id=index+1,u_px=r['u'],v_px=r['v'],angle_deg=r['angle_deg'],
          rho=get(measured),I0=I[index,0],I45=I[index,1],I90=I[index,2],I135=I[index,3],
          true_x=r['x'],true_y=r['y'],true_z=r['z'],true_d=r['d'],
          est_x=P[index,0],est_y=P[index,1],est_z=P[index,2],est_d=get(d),alt_d=get(high),
          err_d=get(d-d0),gain_mm_per_dolp=get(gain),rho_budget_01mm=.1/get(gain),
          other_max=max(z['relative_flux'] for z in rays[index][1:]),
          nearest_other_px=min(z['gap_px'] for z in rays[index][1:])))
    savecsv(out/'front.csv',rows)
    ply(out/'ideal_low_branch.ply',P)
    # Cross-layout comparisons use common standard-normal draws.
    drho=rng.standard_normal((REPS,100))
    duv=rng.standard_normal((REPS,100,2))
    sims=[]
    for noise,loc,n1 in [(0,0,N),(0,.1,N),(.0001,.1,N),(.001,0,N),(.001,.1,N),(.005,.1,N),(0,0,1.491)]:
        d1,P1=invert(L,uv+loc*duv,measured+noise*drho,n=n1)
        sims.append(dict(layout=name,sigma_rho=noise,sigma_px=loc,n_inv=n1,**scores(d1,P1,d0)))
        if noise==.001 and loc==.1:
            ply(out/'sample_001.ply',P1[0][np.isfinite(d1[0])])
    return stats,sims,rays,L,d0

def camera(rays,L,d0):
    """Synthetic single monochrome DoFP exposure per light. Estimate top spot in sparse images.
    Oracle crops centred at the strongest integrated path. No blind detection is claimed.
    No dark/background radiance or sensor gain mismatch. This is an illustrative stress test.
    """
    out=OUT/'arc100'
    rng=np.random.default_rng(SEED)
    diag=[]
    for sig in (.85,2.):
        side=int(np.ceil(5*sig))
        yy,xx=np.mgrid[-side:side+1,-side:side+1]
        # each row is a separate LED exposure; radiometric scale fixed within one run.
        patches=[]; origins=[]; xy=[]; masks=[]
        for row in rays:
            seed=max(row,key=lambda r:r['S0'])
            assert seed['p']==0 and max(r['relative_flux'] for r in row[1:])<.01
            origin=np.rint([seed['u'],seed['v']]).astype(int)
            origins.append(origin)
            x,y=xx+origin[0],yy+origin[1]
            mask=(x%2)+2*(y%2) # 0 45 / 135 90
            masks.append(mask)
            xy.append(np.stack([x,y],-1))
            patch=np.zeros_like(x,dtype=float)
            for r in row:
                def integral(x,u):
                    return ndtr((x+.5-u)/sig)-ndtr((x-.5-u)/sig)
                an=np.choose(mask,[r['q'],r['t'],-r['t'],-r['q']])
                patch+=.5*(1+an)*r['S0']*integral(x,r['u'])*integral(y,r['v'])
            patches.append(patch)
        patches=np.array(patches); masks=np.array(masks); xy=np.array(xy)
        # Assumptions for finite-count experiment, not IMX250MYR specifications.
        scale=8000/patches.max()
        mu=scale*patches
        np.savez_compressed(out/f'roi_{sig:.2f}.npz',mean_e=mu,top_left_uv=np.array(origins)-side,
                            polar_deg=np.choose(masks,[0,45,135,90]),sigma_px=sig)
        for mode in ['noiseless','single','average16']:
            n={'noiseless':1,'single':1,'average16':16}[mode]
            reps=1 if mode=='noiseless' else 100
            if mode=='noiseless': raw=mu[None]
            else:
                raw=(rng.poisson(mu*n,(reps,*mu.shape))+rng.normal(0,2*np.sqrt(n),(reps,*mu.shape)))/n
            sums=np.stack([np.sum(raw*(masks==m),axis=(-2,-1)) for m in (0,1,3,2)],axis=-1)
            rho=2*np.hypot(sums[...,0]-sums[...,2],sums[...,1]-sums[...,3])/sums.sum(-1)
            uv=np.sum(raw[...,None]*xy,axis=(-2,-3))/raw.sum((-1,-2))[...,None]
            d,P=invert(L,uv,rho)
            true_rho=np.array([r[0]['rho'] for r in rays])
            diag.append(dict(algorithm="sum",sigma_psf_px=sig,mode=mode,roi_side=side*2+1,peak_e=mu.max(),
                median_total_e=np.median(mu.sum((-1,-2))),p95_abs_rho_err=np.percentile(abs(rho-true_rho),95),
                **scores(d,P,d0)))
            if mode=='single':
                ply(out/f'dofp_{sig:.2f}.ply',P[0][np.isfinite(d[0])])
            uv_fit,r_fit=phase_fit(raw,xy,sig)
            d,P=invert(L,uv_fit,r_fit)
            diag.append(dict(algorithm="psf_fit",sigma_psf_px=sig,mode=mode,roi_side=side*2+1,peak_e=mu.max(),
                median_total_e=np.median(mu.sum((-1,-2))),p95_abs_rho_err=np.percentile(abs(r_fit-true_rho),95),
                **scores(d,P,d0)))
            if mode=='single':
                ply(out/f'fit_{sig:.2f}.ply',P[0][np.isfinite(d[0])])
    savecsv(out/'detector.csv',diag)
    return diag
def main():
    summary=[]; noise=[]
    for name in CASES:
        stats,sims,rays,L,d0=case(name)
        summary.append(stats)
        print(name,stats,flush=True)
        noise.extend(sims)
        if name=='arc100': print(camera(rays,L,d0),flush=True)
    savecsv(OUT/'summary.csv',summary)
    savecsv(OUT/'noise.csv',noise)
if __name__=='__main__': main()
