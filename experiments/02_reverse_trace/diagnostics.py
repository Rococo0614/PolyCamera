"""Post-score after raw Speos measurements and mechanical diagnostics."""
from screens import *
sys.path.insert(0,str(PREV))
import optics,native

def read(path):
    if not path.exists():return []
    with path.open('r',encoding='utf-8-sig') as fp:return list(csv.DictReader(fp))
def analyse_native(out):
    folder=out/'native'
    frames=read(folder/'frames.csv')
    if not frames:return [],[],[]
    settings=json.loads((folder/'settings.json').read_text(encoding='utf8'))
    assert np.allclose(settings['camera'],C) and np.allclose(settings['axes'][3:],np.r_[X,Y,Z])
    assert settings['weights']==[0,1,0] and abs(settings['pitch_mm']*F-D/2)<1e-9
    candidates=read(folder/'candidates.csv')
    polar=read(folder/'polar.csv')
    paths={};rows=[];refs=[]
    for key,L in settings['lamps_mm'].items():
        L=np.array(L)
        if int(key)<=100:np.testing.assert_allclose(L,lamps()[int(key)-1])
        else:
            b,p,r={101:(20,180,290),102:(80,0,290),103:(80,0,200),104:(40,90,200),105:(60,-60,200),106:(40,-90,200)}[int(key)]
            np.testing.assert_allclose(L,O+r*axis(b,p))
        paths[key]=list(optics.paths(L,8))
        refs.extend(dict(id=key,**x) for x in paths[key])
    for frame in frames:
        key=frame['id']
        info,cc=native.detect(folder/frame['group']/f'LED{int(key):03}')
        archived=[r for r in candidates if r['id']==key and r['group']==frame['group']]
        assert len(archived)==len(cc)==int(frame['candidates'])
        for c,q in zip(archived,cc):
            for k in ('u_px','v_px','signal'):assert abs(float(c[k])-q[k])<1e-8
            ranked=sorted((np.hypot(q['u_px']-p['u'],q['v_px']-p['v']),j) for j,p in enumerate(paths[key]))
            diff,j=ranked[0]
            near=paths[key][j];front=next(p for p in paths[key] if p['p']==0)
            rows.append(dict(**c,front_u=front['u'],front_v=front['v'],
                         front_delta=np.hypot(q['u_px']-front['u'],q['v_px']-front['v']),
                         nearest_chords=near['p'],nearest_u=near['u'],nearest_v=near['v'],nearest_delta=diff,
                         matched_1px=int(diff<=1),second_delta=ranked[1][0]))
    recovered=[]
    for r in polar:
        role=r['role'];key=r['id']
        q=native.polar(folder/role/f'LED{int(key):03}',role)
        for k in ('rho','S0_W','S1_W','S2_W','S3_W'):assert abs(q[k]-float(r[k]))<1e-12
        src=np.fromfile(folder/'inputs'/f'LED{int(key):03}.ray','<f4')[7:].reshape(-1,2,13)
        np.testing.assert_array_equal(src[:,0,:12],src[:,1,:12])
        assert np.all(src[:,:,6]==550) and (src[:,:,12]==[0,1]).all()
        if role=='reverse':
            spots=[q for q in candidates if q['id']==key and q['group'].startswith('new')]
            if len(spots)!=1:continue
            u,v=[float(spots[0][k]) for k in ['u_px','v_px']]
            rho=float(r['rho'])
            L=np.array(settings['lamps_mm'][key])
            lo,hi=[float(optics.invert(L,np.array([u,v]),rho,h)[0]) for h in [False,True]]
            valid=[d for d in (lo,hi) if d>0]
            meas=dict(id=key,u_px=u,v_px=v,rho=rho,low_mm=lo,high_mm=hi,positive_solutions=len(valid))
            if len(valid)==1:meas['unique_mm']=valid[0]
            recovered.append(meas)
    if recovered:
        savecsv(folder/'independent_solutions.csv',recovered)
        for g in recovered:
            d=next(p['d'] for p in paths[g['id']] if p['p']==0)
            g['front_truth_mm']=d
            if 'unique_mm' in g:g['signed_error_mm']=g['unique_mm']-d
        savecsv(folder/'solution_scores.csv',recovered)
    savecsv(folder/'analytic_paths.csv',refs)
    savecsv(folder/'path_scores.csv',rows)
    return frames,rows,polar

def check_mechanics(out):
    layouts=read(out/'layouts.csv')
    poses={k:[Screen(*[int(r[v]) for v in ('beta','phi','radius')]) for r in layouts if r['layout']==k]
            for k in ['retro_move','retro_fixed']}
    rows=[]
    for name,seq in poses.items():
        for i,(a,b) in enumerate(zip(seq,seq[1:]),1):
            n=max(abs(b.b-a.b),abs(b.p-a.p),1)*2
            for frac in np.linspace(0,1,n+1):
                s=Screen(a.b+(b.b-a.b)*frac,a.p+(b.p-a.p)*frac,a.r)
                rows.append(dict(layout=name,segment=i,fraction=frac,collision=int(s.collide(cad()[1])),
                             rejected='|'.join(access(s)),bottom=s.bottom(),**s.record()))
    savecsv(out/'sweep_both.csv',rows)
    interference=[]
    for name,seq in poses.items():
        for i,a in enumerate(seq):
            for b in seq[i+1:]:
                interference.append(dict(layout=name,a=a.key,b=b.key,overlap_with_clearance=int(a.overlap(b))))
    savecsv(out/'pair_check.csv',interference)
    data=[]
    for name in SHAPES:
        with np.load(out/'full'/name/'truth.npz') as z:
            bad=z['facet_invalid'] if 'facet_invalid' in z else np.zeros(len(z['u']),bool)
            blocked=z['self_block']
            data.append(dict(shape=name,visible=len(bad),face_invalid=bad.sum(),confirmed_rehit=(blocked&~bad).sum(),
                         blocked_pct=100*blocked.mean(),rehit_pct=100*np.mean(blocked&~bad)))
    savecsv(out/'self_check.csv',data)
    return rows,interference,data
