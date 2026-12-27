from report_tables import *
from second_pass import MORE
from score08 import stats,differential,plateaus,sha,safe
import hashlib
def run(group):
    scenes=dict(confirmation=MORE,development=TRAINLESS,holdout=HOLD)[group]
    dest=score/group
    summaries=[];obs=[];stairs=[]
    prior=rows(group,'depth')
    for s in scenes:
        t=np.load(dest/(s+'.npz'))['z']
        er=np.loadtxt(dest/(s+'_anchors.csv'),delimiter=',',skiprows=1)[:,-1]
        for m in LIGHTS:
            pr=BASE/'predictions'/s;pred=dict(np.load(pr/(m+'.npz')))
            measured=np.genfromtxt(pr/(m+'.csv'),delimiter=',',names=True)
            extra=dict(np.load(BASE/'stage2'/s/(m+'.npz')))
            key=dict(shape=s,mode=m,source='speos' if m in LIGHTS[:2] else 'ideal')
            accept=extra['accepted'];recovery=extra['recovered']
            good=abs(er)<=1;bad=abs(er)>10
            assert np.all((measured['rgb10'].astype(bool)|recovery)==accept)
            obs.append(dict(**key,failed=int(extra['failed_prior']),n=len(er),accepted=int(accept.sum()),
                recovered=int(recovery.sum()),initial_bad=int(bad.sum()),initial_good=int(good.sum()),
                kept_good=int((good&accept).sum()),kept_bad=int((bad&accept).sum()),
                recovered_good=int((good&recovery).sum()),recovered_bad=int((bad&recovery).sum()),
                misses=int(np.sum(accept&~np.isfinite(er))),p95=np.nanpercentile(abs(er[accept]),95)))
            valid=np.isfinite(t);far=valid&(pred['dist']>=20);conf=extra['confident']
            for name in ['tangent','global_rgb','local','post10','median_guard','guard10','pre10','hybrid',
                         'constant_tangent','anchor_tangent','blend','blend_flux']:
                r=pred[name] if name in pred else extra[name]
                assert np.isfinite(r).all() and r.shape==t.shape
                err=r-t
                detail=differential(t,r)
                for zone,region in dict(all=valid,far=far,supported=valid&conf,unsupported=valid&~conf).items():
                    summaries.append(dict(**key,method=name,zone=zone,coverage=region.sum()/valid.sum(),**stats(err[region]),**detail))
                if s in ['step','tiltstep','jump2']:
                    if s!='jump2':
                        result=plateaus(s,t,r)
                    else:
                        from new_scenes import Rotation,axes,O
                        from surfaces import V,C
                        from second_pass import setup
                        import new_scenes
                        if 'jump2' not in new_scenes.poses:setup()
                        _,scale,angle,pos=new_scenes.poses[s]
                        axis=Rotation.from_euler('xyz',angle,degrees=True).as_matrix()[:,2]@axes
                        h=scale[2]*8;origin=O+np.array(pos)@axes
                        f=(V@axes)@axis;d=(C-origin)@axis
                        heights=[(d+f*r)[abs(d+f*t-j*h)<.01] for j in range(3)]
                        a,b,c=[np.median(q) for q in heights];levels=np.array([a,b,c])
                        result=dict(step_mm=h,first=a,second=b,third=c,jump1=b-a,jump2=c-b,
                            jump_mae=np.mean(abs(np.diff(levels)-h)),first_ok=safe(abs(heights[0])<=1),
                            second_ok=safe(abs(heights[1]-h)<=1),third_ok=safe(abs(heights[2]-2*h)<=1))
                    stairs.append(dict(**key,method=name,**result))
    save(dest/'second_depth.csv',summaries);save(dest/'second_points.csv',obs);save(dest/'second_steps.csv',stairs)
    chosen=[]
    for src in ['speos','ideal']:
        for region in ['all','far','supported','unsupported']:
            part=sub(summaries,source=src,zone=region)
            for name in dict.fromkeys(r['method'] for r in part):
                a=sub(part,method=name);b=sub(part,method='local')
                assert all((x['shape'],x['mode'],x['n'])==(y['shape'],y['mode'],y['n']) for x,y in zip(a,b))
                chosen.append(dict(source=src,zone=region,method=name,cases=len(a),
                    **{k:avg(a,k) for k in ['coverage','med','p95','p99','mae','within1','over10','pair_med','pair_p95']},
                    better=sum(x['p95']<y['p95']-1.e-6 for x,y in zip(a,b)),worse=sum(x['p95']>y['p95']+1.e-6 for x,y in zip(a,b))))
    save(dest/'second_means.csv',chosen)
    print(group,'all,far: med p95 within1(%)')
    for method in ['local','post10','pre10','constant_tangent','anchor_tangent','blend','blend_flux']:
        print(method,' | '.join('%.2f %.2f %.1f'%(r['med'],r['p95'],r['within1']*100) for r in sub(chosen,source='speos',method=method)[:2]))
    for r in sub(obs,source='speos'):
        if r['failed']:print('fallback',r['shape'],r['mode'],r['recovered'],r['recovered_good'],r['recovered_bad'])
if __name__=='__main__':
    for group in sys.argv[1:]:run(group)
