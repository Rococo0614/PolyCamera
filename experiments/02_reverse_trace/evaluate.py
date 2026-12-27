"""Geometric coverage and local sensitivity. No reconstruction or branch choice."""
from screens import *
NEAR=cfg['normal_deg']
BR=np.rad2deg(np.arctan(cfg['index']))
REASONS=['hit','absent','self','view','fixture','other_panel','hole']
def fresnel(t):
    n=cfg['index'];c=np.cos(t)
    g=np.sqrt(n*n-np.sin(t)**2)
    rs=((c-g)/(c+g))**2
    rp=((n*n*c-g)/(n*n*c+g))**2
    return (rs+rp)*.5,(rs-rp)/(rs+rp)
def sensitivity(f):
    # Local error at the true solution and feasibility of both solutions,
    # not a method of selecting the true solution.
    deg=f['theta']
    th=np.deg2rad(np.clip(deg,0,90))
    refl,rho=fresnel(th)
    slope=(fresnel(th+1e-6)[1]-fresnel(th-1e-6)[1])/2e-6
    low=np.linspace(0,np.deg2rad(BR),100001);high=np.linspace(np.pi/2,np.deg2rad(BR),100001)
    lo=np.interp(rho,fresnel(low)[1],low);hi=np.interp(rho,fresnel(high)[1],high)
    sn=np.maximum(1e-12,np.sin(2*th));c=np.cos(2*th)
    e=(f['l']+c[:,None]*f['d'])/sn[:,None]
    pix=cfg['sigma_px']*np.hypot(dot(e,X),dot(e,Y))*dot(f['d'],-Z)/F
    f.update(reflectance=refl,dolp=rho,d_rho_rad=slope,
             low_deg=np.rad2deg(lo),high_deg=np.rad2deg(hi),
             near_normal=deg<=NEAR,near_brewster=abs(deg-BR)<=cfg['brewster_band_deg'],
             high_branch=deg>BR,
             _sin=sn,_cos=c,_pix=pix,_gain=2/np.maximum(sn*abs(slope),1e-14),
             _cotlo=1/np.tan(2*np.clip(lo,1e-12,np.pi/2-1e-12)),
             _cothi=1/np.tan(2*np.clip(hi,1e-12,np.pi/2-1e-12)))
def local(f,t,ids):
    dist=t[ids];sn=f['_sin'][ids];cs=f['_cos'][ids]
    a=f['slant'][ids]-dist*cs;b=dist*sn
    du=np.abs(b-a*cs/sn)*f['_pix'][ids]
    dp=dist*f['_gain'][ids]*cfg['sigma_dolp']
    std=np.hypot(du,dp)
    dlo=a+b*f['_cotlo'][ids]
    dhi=a+b*f['_cothi'][ids]
    both=(dlo>0)&(dhi>0)&(dlo-dhi>1e-7)
    ill=f['near_normal'][ids]|f['near_brewster'][ids]|(std>cfg['range_limit'])
    return std,both,ill,du,dp,dlo,dhi

def save_truth(out,f,reg):
    ids=~f['self_block']
    std,amb,ill,du,dp,lo,hi=local(f,f['tQ'],ids)
    extra={}
    for k,v in zip(['sigma_shell_mm','branch_ambiguous','ill_conditioned','sigma_uv_mm','sigma_dolp_mm','solution_low_mm','solution_high_mm'],
                   [std,amb,ill,du,dp,lo,hi]):
        col=np.zeros(len(ids),bool) if v.dtype==bool else np.full(len(ids),np.nan,'f4')
        col[ids]=v;extra[k]=col
    vals={k:(v.astype('f4') if v.dtype.kind=='f' else v) for k,v in f.items()
          if isinstance(v,np.ndarray) and not k.startswith('_')}
    vals.update({'region_'+k:v for k,v in reg.items()})
    np.savez(out/'truth.npz',**vals,**extra,shape=dims(f['scale']))
    # Count per bin is not density. Exact solid angle with beta as polar angle.
    edges_b=np.arange(0,181,3);edges_p=np.arange(-180,181,5)
    count=np.histogram2d(f['beta'][ids],f['phi'][ids],bins=[edges_b,edges_p])[0]
    omega=-np.diff(np.cos(np.deg2rad(edges_b)))[:,None]*np.diff(np.deg2rad(edges_p))[None,:]
    assert count.sum()==ids.sum() and abs(omega.sum()-4*np.pi)<1e-10
    np.savez(out/'directions.npz',count=count,density_per_sr=count/omega,omega_sr=omega,
             beta_edges_deg=edges_b,phi_edges_deg=edges_p)
def shell_masks(f):
    b,p=f['beta'],f['phi']
    band=(b>=46)&(b<=70)
    avail=np.ones(len(b),bool)
    above=f['Q'][:,2]>=cfg['floor']
    specs={'band':band&(abs(p)<=90),'belt360':band,'hemisphere':b<=90,'above':f['Q'][:,2]>=0,
           'band_mount':band&(abs(p)<=90)&above,'belt360_mount':band&above,'hemi_mount':(b<=90)&above,
           'shell':avail,'shell_v7':avail}
    for name,m in specs.items():
        why=np.where(m,0,1).astype('u1')
        if name=='shell_v7' or name.endswith('_mount'):
            why[(f['fixture_t']<f['tQ'])&m]=4
            why[f['fixture_view']]=3
        why[f['self_block']]=2
        yield name,why,f['tQ']
    # A physical shell is opaque. Also test the C -> P crossing of the port.
    dc=dot(f['d'],C-O)
    t=-dc-np.sqrt(dc*dc-D*D+S*S)
    port=length(np.cross(C-O+t[:,None]*f['d'],Z))
    radial=length(np.cross(f['Q']-O,Z))
    for hole in cfg['holes']:
        why=np.zeros(len(b),'u1')
        why[(b<=90)&(radial<hole/2)]=6
        why[f['self_block']]=2
        yield 'hole_source_'+str(hole),why,f['tQ']
        opaque=why.copy()
        opaque[(port>=hole/2)&~f['self_block']]=3
        yield 'hole_opaque_'+str(hole),opaque,f['tQ']

def disk_map(f,fixture=False):
    L=lamps()
    h,j,r=disk_hits(f,L,.5)
    a=unit(L[j]-O)
    t=dot(L[j]-f['P'][h],a)/dot(f['l'][h],a)
    dist=np.full(len(f['u']),np.inf)
    dist[h]=t
    why=np.ones(len(dist),'u1');why[h]=0
    if fixture:
        why[h[t>=f['fixture_t'][h]]]=4
        why[f['fixture_view']]=3
    why[f['self_block']]=2
    return why,dist

def layouts(plans):
    usual=[Screen(60,p) for p in [0,-90,90]]
    groups={'baseline_one':usual[:1],'baseline_move':usual,'baseline_fixed':usual}
    for k,v in plans.items():
        if not k.endswith(('move1','move3')):groups[k]=v
    return groups

def info_rows(groups):
    rows=[]
    for name,seq in groups.items():
        for i,s in enumerate(seq):
            rows.append(dict(layout=name,step=i+1,panels=len(seq) if 'fixed' in name else 1,
                        **s.record(),bottom_mm=s.bottom(),v7_collision=int(s.collide(cad()[1])),
                        below_deck=int(s.bottom()<cfg['floor']+G),
                        other_panel_collision=int('fixed' in name and any(s.overlap(b) for b in seq if b!=s))))
    return rows
def axial(f,s,out,fixture=True):
    far=s;near=Screen(s.b,s.p,s.r-cfg['axial_offset'])
    masks2=[]
    for pose in [near,far]:
        why,t,_=screen_eval(f,[pose],False,fixture)
        masks2.append(why==0)
    first,second=masks2
    both=first&second
    # Camera ray and line through two independently encoded screen coordinates.
    # Either endpoint has the same line in this geometric experiment.
    a,b=near.intersect(f['P'],f['l'],True)[both],far.intersect(f['P'],f['l'],True)[both]
    span=(b-a)[:,None]*f['l'][both]
    angle=degcos(abs(dot(f['d'][both],unit(span))))
    np.savez(out/'axial.npz',near=first,far=second,both=both,angle_deg=angle,indices=np.flatnonzero(both),
             near_mm=f['P'][both]+a[:,None]*f['l'][both],far_mm=f['P'][both]+b[:,None]*f['l'][both])
    rec=dict(shape=f['name'],near=near.key,far=far.key,near_px=first.sum(),far_px=second.sum(),both_px=both.sum(),
             pct=both.mean()*100,angle_median=np.median(angle) if len(angle) else '',
             angle_p05=np.percentile(angle,5) if len(angle) else '',under10=np.count_nonzero(angle<10),
             near_collision=int(near.collide(cad()[1])),far_collision=int(far.collide(cad()[1])))
    return rec

def evaluate(f,groups,folder,summary,steps,regions_out,axials):
    name=f['name'];scale=f['scale']
    out=folder/name
    out.mkdir(exist_ok=True)
    sensitivity(f)
    reg=regions(f)
    save_truth(out,f,reg)
    maps={};stats={};n=len(f['u']);coordinates={}
    def record(key,why,t):
        good=why==0
        ids=np.flatnonzero(good)
        std,both,ill,*_=local(f,t,ids)
        safe=np.zeros(n,bool)
        safe[ids]=~(both|ill)
        largest_n=largest(f,~good)
        row=dict(shape=name,scale=scale,layout=key,visible=n,hit=good.sum(),coverage=100*good.mean(),
                 largest_blind_px=largest_n,largest_blind_pct=100*largest_n/n,
                 sensitive_px=(~ill).sum(),stable_unique_px=safe.sum(),stable_unique_pct=100*safe.mean(),
                 two_positive=both.sum(),high_branch=f['high_branch'][good].sum(),
                 near_normal=f['near_normal'][good].sum(),near_brewster=f['near_brewster'][good].sum(),
                 sigma_p50_mm=np.percentile(std,50) if len(ids) else '',
                 sigma_p95_mm=np.percentile(std,95) if len(ids) else '')
        row.update({k:int(np.sum(why==j)) for j,k in enumerate(REASONS) if j})
        assert n==sum(row[k] for k in REASONS)
        summary.append(row)
        for tag,mask in reg.items():
            if mask.any():
                regions_out.append(dict(shape=name,scale=scale,layout=key,region=tag,pixels=mask.sum(),
                        coverage=100*good[mask].mean(),stable_unique_pct=100*safe[mask].mean(),
                        self_pct=100*f['self_block'][mask].mean()))
        maps[key]=why
        stats[key+'_mask']=np.packbits(safe)
        stats[key+'_two']=np.packbits(both)
        stats[key+'_sigma']=std.astype('f4')
    for key,why,t in shell_masks(f):record(key,why,t)
    for flag in [False,True]:
        why,t=disk_map(f,flag)
        record('arc_v7' if flag else 'arc100',why,t)
    for k,seq in groups.items():
        use_v7=k.startswith(('retro','v7'))
        why,dist,events=screen_eval(f,seq,'fixed' in k,use_v7,coordinates if k in ('retro_move','retro_fixed') else None,k)
        record(k,why,dist)
        for event in events:
            steps.append(dict(shape=name,scale=scale,layout=k,new_pct=100*event['new']/n,
                          repeat_pct=100*event['repeat']/n,union_pct=100*event['union']/n,**event))
        if k in ('retro_move','retro_fixed'):
            # Check if the same poses would be valid if the other housings remain.
            twin=k+'_as_'+('fixed' if k.endswith('move') else 'move')
            m,dist,_=screen_eval(f,seq,'move' in k,use_v7)
            record(twin,m,dist)
    np.savez_compressed(out/'coverage.npz',**maps)
    np.savez_compressed(out/'polar.npz',**stats)
    np.savez_compressed(out/'screen_xy.npz',**coordinates)
    if 'retro_move' in groups:
        axials.append(dict(scale=scale,**axial(f,groups['retro_move'][0],out)))
    print('evaluated',scale,name,n,flush=True)
