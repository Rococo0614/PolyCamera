"""Score the saved native experiment. Run from PolyCamera100 with base Python.
All candidate decisions and UV/DoLP pairings precede reading any references.
"""
from pathlib import Path
import argparse
import json
import numpy as np
from scipy.spatial import ConvexHull
from scipy.optimize import least_squares
from layout import C,O,R,F
from optics import invert
from recover import read
from native import check, polar, write_csv


def keyed(rows):
    result = {int(row['id']):row for row in rows}
    check(len(rows)==len(result),'duplicate IDs')
    return result


def observations(base, sub):
    frames=keyed(read(base/sub/'frames.csv'))
    candidates=keyed([r for r in read(base/sub/'candidates.csv') if r['rank']=='1'])
    return frames,{i:r for i,r in candidates.items() if frames[i]['status']=='unique'}


def measurements(base, group, spots, detectors, by_direction=False):
    out=base/group
    out.mkdir(exist_ok=True)
    rows=[]
    for i,d in sorted(detectors.items()):
        if by_direction:
            u,v=d['u_ray_px'],d['v_ray_px']
        elif i in spots:
            u,v=float(spots[i]['u_px']),float(spots[i]['v_px'])
            if 'u_ray_px' in d:
                delta=np.hypot(u-d['u_ray_px'],v-d['v_ray_px'])
                if delta>2:
                    print('Path mismatch',group,i,delta)
                    continue
        else:
            continue
        check(d['errors']==0 and d['region_count']>0 and 0<d['rho']<=1,d)
        rows.append(dict(id=i,u_px=u,v_px=v,rho=d['rho']))
    write_csv(out/'measurements.csv',rows)
    ls=keyed(read(base/'arc100.csv'))
    ids=[r['id'] for r in rows]
    L=np.array([[float(ls[i][k+'_mm']) for k in 'xyz'] for i in ids])
    uv=np.array([[r['u_px'],r['v_px']] for r in rows])
    rho=np.array([r['rho'] for r in rows])
    d,points=invert(L,uv,rho)
    high,_=invert(L,uv,rho,high=True)
    ok=(d>0)&np.isfinite(d)
    with (out/'points.ply').open('w',encoding='ascii') as file:
        file.write('ply\nformat ascii 1.0\ncomment world, mm\nelement vertex %d\n'%ok.sum()+
                   'property double x\nproperty double y\nproperty double z\nend_header\n')
        np.savetxt(file,points[ok],fmt='%.9f')
    return out,rows,ids,L,uv,rho,d,points,high,ok


def score(result,ref):
    out,rows,ids,L,uv,rho,d,P,high,ok=result
    def truth(k):
        return np.array([float(ref[i][k]) for i in ids])
    d0=truth('true_d')
    uv0=np.column_stack([truth('u_px'),truth('v_px')])
    rho0=truth('rho')
    dr=d-d0
    radial=np.linalg.norm(P-O,axis=1)-R
    euclidean=np.linalg.norm(P-np.stack([truth('true_'+v) for v in 'xyz'],axis=1),axis=1)
    epix=np.linalg.norm(uv-uv0,axis=1)
    # Counterfactual scores ONLY. Never used in the measurements, masks or PLY.
    du=invert(L,uv,rho0)[0]-d0
    dp=invert(L,uv0,rho)[0]-d0
    for j,row in enumerate(rows):
        row.update(valid=int(ok[j]),d_mm=d[j],x_mm=P[j,0],y_mm=P[j,1],z_mm=P[j,2],
                   high_branch_mm=high[j],range_bias_mm=dr[j],abs_range_error_mm=abs(dr[j]),
                   abs_radial_error_mm=abs(radial[j]),point_error_mm=euclidean[j],uv_error_px=epix[j],
                   dolp_bias=rho[j]-rho0[j],abs_uv_only_mm=abs(du[j]),abs_rho_only_mm=abs(dp[j]))
    write_csv(out/'points.csv',rows)
    def summary(values):
        return np.percentile(abs(values[ok]),[50,95,100]).tolist()
    valid=P[ok]
    # Unconstrained post-hoc fit. Neither center nor radius is initialized from
    # the model. These parameters never modify the saved points.
    coef=np.linalg.lstsq(np.column_stack([2*valid,np.ones(len(valid))]),
                         (valid**2).sum(1),rcond=None)[0]
    start=np.r_[coef[:3],np.sqrt(coef[:3]@coef[:3]+coef[3])]
    fit=least_squares(lambda t:np.linalg.norm(valid-t[:3],axis=1)-t[3],start)
    check(fit.success,fit.message)
    stats=dict(n=int(ok.sum()),at_01=int((ok&(abs(dr)<=.1)).sum()),at_1=int((ok&(abs(dr)<=1)).sum()),
               positive_high=int((high>0).sum()),range_mm=summary(dr),radial_mm=summary(radial),
               point_mm=summary(euclidean),free_fit_xyzr_mm=fit.x.tolist(),
               free_fit_residual_mm=np.percentile(abs(fit.fun),[50,95,100]).tolist(),
               uv_px=summary(epix),rho=summary(rho-rho0),uv_only_mm=summary(du),rho_only_mm=summary(dp),
               bounds=[valid.min(0).tolist(),valid.max(0).tolist()],
               hull_pct=100*ConvexHull(uv[ok]).volume/(np.pi*(R*F)**2/(np.linalg.norm(C-O)**2-R**2)))
    print(out.name,stats['n'],stats['at_01'],stats['at_1'],stats['range_mm'],stats['radial_mm'])
    return stats


def run(base, retry=False):
    frames,spots=observations(base,'scan')
    check(set(frames)==set(range(1,101)),'missing frame')
    raw={}
    for group in ['direct100','paired100','direct8','matched','paired_test','air_pairs','air_reverse',
                  'reverse55','reverse']+(['reverse_retry'] if retry else []):
        role='air' if group.startswith('air') else 'reverse' if group.startswith('reverse') else 'front'
        rows=[polar(f.parent,role) for f in sorted((base/group).glob('LED*/Entrance.xmp'))]
        raw[group]=keyed(rows)
        write_csv(base/group/'stokes.csv',rows)
        if role=='reverse':
            measured=keyed(read(base/group/'observations.csv'))
            check(raw[group].keys()==measured.keys(),group+' incomplete')
            _,src=observations(base,{'reverse55':'full55','reverse_retry':'retry'}.get(group,'scan'))
            for i,row in measured.items():
                check(all(abs(float(row[k])-float(src[i][k]))<1e-8 for k in ['u_px','v_px']),i)
    check(len(raw['direct100'])==len(raw['paired100'])==100,'incomplete Direct')
    check(raw['reverse'].keys()==spots.keys(),'incomplete reciprocal')
    runs={}
    for group,src in [('original','direct100'),('paired','paired100'),('blind','reverse')]:
        runs[group]=measurements(base,group,spots,raw[src])
        if src!='reverse':
            runs[group+'_rays']=measurements(base,group+'_rays',{},raw[src],True)
    final=dict(spots)
    if retry:
        extra_frames,extra=observations(base,'retry')
        for i,row in extra.items():
            if frames[i]['status']=='empty':
                final[i]=row
        add={i:r for i,r in raw['reverse_retry'].items() if frames[i]['status']=='empty'}
        check(final.keys()==(raw['reverse']|add).keys(),'retry incomplete')
        runs['combined']=measurements(base,'combined',final,raw['reverse']|add)
    # Every solution and both branch distances are now frozen.
    ref=keyed(read(Path('reference/arc100/front.csv')))
    summary={k:score(v,ref) for k,v in runs.items()}
    (base/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    details={k:keyed(v[1]) for k,v in runs.items()}
    merged=[]
    for i,frame in frames.items():
        row=dict(frame)
        row['retry_status']=extra_frames[i]['status'] if retry and i in extra_frames else ''
        row['source']='first' if i in spots else 'retry' if i in final else 'missing'
        ambiguous=frame['status']=='multiple' or row['retry_status']=='multiple'
        row['final_status']='ambiguous' if ambiguous else 'accepted' if i in final else 'empty'
        row['valid']=int(i in final)
        row['reason']=('multiple first exposure' if frame['status']=='multiple' else
                       'empty first, multiple retry' if ambiguous else
                       'empty first, unique retry' if row['source']=='retry' else
                       'no signal' if i not in final else '')
        check(not (ambiguous and i in final),i)
        for group in ('direct100','paired100','reverse','reverse_retry'):
            obs=raw.get(group,{}).get(i)
            if obs:
                for k in ('rho','region_count','flux_W'):
                    row[group+'_'+k]=obs[k]
                if 'u_ray_px' in obs and i in spots:
                    row[group+'_path_delta_px']=np.hypot(obs['u_ray_px']-float(spots[i]['u_px']),
                                                          obs['v_ray_px']-float(spots[i]['v_px']))
        for group in ('original','paired','blind'):
            if i in details[group]:
                row[group+'_abs_range_mm']=details[group][i]['abs_range_error_mm']
        row.update(details.get('combined',details['blind']).get(i,{}))
        merged.append(row)
    write_csv(base/'per_lamp.csv',merged)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('base',type=Path)
    parser.add_argument('--retry',action='store_true')
    a=parser.parse_args()
    run(a.base,a.retry)
