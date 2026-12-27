"""Post-scoring factorial comparison. Same second-stage interpolator for every selector.
All selectors consume measurements only. Geometry for jump2 is used exclusively for scoring.
"""
from score08 import stats
from extension_rules import *
from report_tables import rows,sub,avg,save,score
from second_pass import setup
def experiment(group,scenes):
    out=[];by_layer=[]
    for s in scenes:
        g=Geometry(*raw_points(s));support=witnesses(g)
        memo={}
        for m in LIGHTS:
            path=BASE/'predictions'/s
            a=np.genfromtxt(path/(m+'.csv'),delimiter=',',names=True)
            assert np.allclose(np.c_[a['u'],a['v']],g.p)
            choices={'all':np.ones(len(a),bool),'witness':support>=3}
            for method,field in [('median','median10'),('rgb','rgb10')]:
                passed=a[field].astype(bool)
                choices[method]=passed
                choices[method+'_verify']=passed|((passed.mean()<.75)&(support>=3))
            for method,ok in choices.items():
                k=ok.tobytes()
                if k not in memo:
                    t,c=project(g,ok)
                    memo[k]=(t if t is not None else g.tangent,c)
                estimate,conf=memo[k]
                if method=='rgb_verify':
                    with np.load(BASE/'stage2'/s/(m+'.npz')) as data:
                        assert np.array_equal(estimate,data['anchor_tangent'])
                        assert np.array_equal(ok,data['accepted'])
                        assert np.array_equal(conf,data['confident'])
                if method=='median':
                    with np.load(BASE/'stage2'/s/(m+'.npz')) as data:
                        assert np.array_equal(estimate,data['constant_tangent'])
                if method=='all':assert np.array_equal(estimate,g.tangent)
                if method=='median_verify' and m in LIGHTS[:2]:
                    np.savez_compressed(BASE/'stage2'/s/(m+'_control.npz'),estimate=estimate,accepted=ok)
                # Start of independent evaluation
                t=np.load(score/group/(s+'.npz'))['z']
                q=np.loadtxt(score/group/(s+'_anchors.csv'),delimiter=',',skiprows=1)
                assert np.allclose(q[:,:2],g.p)
                err=abs(q[:,-1])
                key=dict(shape=s,mode=m,method=method,source='speos' if m in LIGHTS[:2] else 'ideal')
                for zone,which in dict(all=np.isfinite(t),far=np.isfinite(t)&(g.dist>=20)).items():
                    out.append(dict(**key,zone=zone,initial=len(g.p),accepted=ok.sum(),kept_good=(ok&(err<=1)).sum(),
                        kept_bad=(ok&(err>10)).sum(),initial_bad=(err>10).sum(),initial_good=(err<=1).sum(),
                        fallback=int(ok.sum()<3),**stats((estimate-t)[which])))
                if s=='jump2':
                    import new_scenes as ns
                    if s not in ns.poses:setup()
                    _,scale,angles,pos=ns.poses[s]
                    loc=ns.O+pos@ns.axes
                    axis=ns.Rotation.from_euler('xyz',angles,degrees=True).as_matrix()[:,2]@ns.axes
                    ray=op.sight(q[:,:2])
                    elev=(C+ray*(q[:,2]/(ray@(-Z)))[:,None]-loc)@axis
                    fh=(V@ns.axes)@axis;h0=(C-loc)@axis
                    for j in range(3):
                        height=j*scale[2]*8
                        plane=abs(elev-height)<.01
                        valid=abs(fh*t+h0-height)<.01
                        by_layer.append(dict(**key,height=height,raw=plane.sum(),raw_good=(plane&(err<=1)).sum(),
                             kept=(plane&ok).sum(),kept_good=(plane&ok&(err<=1)).sum(),
                             support=conf[valid].mean(),median_height=np.median((fh*estimate+h0)[valid]),
                             **stats((estimate-t)[valid])))
    save(score/group/'matched.csv',out)
    if by_layer:save(score/group/'matched_layers.csv',by_layer)
    tiny=[]
    for src in ['speos','ideal']:
        for zone in ['all','far']:
            for method in choices:
                a=sub(out,method=method,source=src,zone=zone)
                base=sub(out,method='median_verify',source=src,zone=zone)
                assert all((r['shape'],r['mode'],r['n'])==(b['shape'],b['mode'],b['n']) for r,b in zip(a,base,strict=True))
                tiny.append(dict(source=src,zone=zone,method=method,cases=len(a),
                    **{k:sum(r[k] for r in a) for k in ('initial','initial_good','initial_bad','accepted','kept_good','kept_bad','fallback')},
                    **{k:avg(a,k) for k in ('med','p95','mae','within1','over10')},
                    better=sum(r['p95']<b['p95']-1.e-6 for r,b in zip(a,base)),
                    worse=sum(r['p95']>b['p95']+1.e-6 for r,b in zip(a,base))))
    save(score/group/'matched_means.csv',tiny)
    for r in sub(tiny,zone='all',source='speos'):
        print(group,r['method'],r['kept_good'],r['kept_bad'],r['fallback'],'%.2f %.2f %.1f'%(r['med'],r['p95'],100*r['within1']),r['better'],r['worse'],flush=True)
if __name__=='__main__':
    for group,scenes in dict(confirmation=MORE,holdout=HOLD,development=TRAINLESS).items():experiment(group,scenes)
