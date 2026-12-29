"""Aggregate only completed cases. Distance units mm. No tuning or decisions from these scores."""
from evaluate11 import *
from collections import Counter
ORDER='plate tiltplate step tiltstep jump2 cylinder sphere egg ring ring2 free turnedfree ripple ripple2 fish turnfish bunny bunny2 heart gourd'.split()
CN=dict(zip(ORDER,'平板 倾斜平板 三级台阶 倾斜台阶 高台阶 圆柱 球 偏轴椭球 圆环 斜置窄环 自由曲面 转姿自由面 波纹板 转姿波纹板 小鱼 转姿小鱼 小兔 转姿小兔 心形体 葫芦'.split()))
assert set(ORDER)==set(OBJECTS)
def load(path):
    with path.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def ready(s):
    d=ROOT/'results'/s
    return all((d/k).exists() for k in ('complete.json','winners.npz','propagation.npz'))
def frac(a,b):
    return float(a)/b if b else float('nan')
def row(s):
    d=ROOT/'results'/s
    meta=json.loads((d/'complete.json').read_text())
    vals={(int(r['views']),r['metric']):r for r in load(d/'surface.csv')}
    rt=load(d/'attribution.csv')[0]
    st={r['stage']:r for r in load(d/'stages.csv') if r['view']=='all'}
    rec=dict(case=s,object_cn=CN[s],views_with_faces=meta['usable'],shots=meta['native'],signal=meta['nonzero'],
        accepted=meta['anchors'],compared=int(st['accepted']['n']),anchor_ok1=frac(meta['within1'],meta['anchors']),
        anchor_median=float(st['accepted']['med']),anchor_p95=float(st['accepted']['p95']),same_angle_p95=float(st['same_spots_angle']['p95']),
        changed=meta['angle_changes'],bad10=meta['bad10'],vertices=meta['patches'],faces=meta['faces'],
        misses=int(st['supported_grid']['misses']),grid_ok1=frac(int(rt['good_to_good'])+int(rt['bad_to_good']),meta['patches']),
        grid_hit_p95=float(st['supported_grid']['p95']),excluded_gt=meta['excluded'])
    for k in [12,13,14]:
        for name,key,measure in [('coverage','coverage','within1'),('precision','precision','within1'),('mean','both','mean'),('p95','both','p95'),('gt_p95','coverage','p95'),('output_p95','precision','p95'),('top','up','within1'),('full_gt','whole_coverage','within1')]:
            rec[name+str(k)]=float(vals[k,key][measure])
    return rec
def tally(cases):
    summary=[row(s) for s in cases]
    save(ROOT/'summary.csv',summary)
    tables={}
    for table in ['views','jobs','surface','stages','propagation','attribution']:
        tables[table]=[dict(shape=s,**{k:v for k,v in r.items() if k!='shape'}) for s in cases for r in load(ROOT/'results'/s/(table+'.csv'))]
        save(ROOT/(table+'.csv'),tables[table])
    jobs=tables['jobs'];views=tables['views'];att=tables['attribution']
    counts=dict(objects=len(cases),poses=len(views),exposures=len(jobs),state=dict(Counter(r['status'] for r in views)),
        native=sum(r['status']=='solved' for r in jobs),nonzero=sum(int(r['received'])>0 for r in jobs),
        new_xmp=sum(r['status']=='solved' and r['shape']!='bunny2' and r['view']!='0' for r in jobs),
        emitted=sum(int(r['emitted']) for r in jobs),ray_errors=sum(int(r['errors']) for r in jobs),
        received=sum(int(r['received']) for r in jobs),blobs=sum(int(r['blobs']) for r in jobs),faces=sum(int(r['triangles']) for r in views))
    combined={};sens=[];grid=[];bins=[]
    for s in cases:
        where=ROOT/'results'/s
        with np.load(where/'slant.npz') as data, np.load(where/'propagation.npz') as t,np.load(where/'winners.npz') as w:
            for k in data.files:combined.setdefault(k,[]).append(data[k])
            sens.append(t['sensitivity'])
            g=t['grid'];grid.append(g[np.isfinite(g[:,2:4]).all(1),2:4])
            a=data['accepted'][w['index']];b=data['supported_grid']
            z=w['dist'];p=w['scale']*a
            assert np.isfinite(a).all() or np.isnan(a).sum()==int(load(where/'attribution.csv')[0]['missing_anchor'])
            bins.append(np.c_[z,a,b,p,b-p])
    joined={k:np.concatenate(v) for k,v in combined.items()}
    stage=[]
    for k,ae in joined.items():
        if k=='changes':continue
        ae=abs(ae)
        stage.append(dict(stage=k,total=len(ae),misses=np.isnan(ae).sum(),ok1=(ae<=1).sum(),bad10=(ae>10).sum(),**stats(ae[np.isfinite(ae)])))
    save(ROOT/'pooled_stages.csv',stage)
    ca,cb=abs(joined['changes']).T
    ga,gb=abs(np.concatenate(grid)).T
    effect=dict(changed=sum(i['changed'] for i in summary),paired_changes=len(ca),better=(ca>cb+.1).sum(),worse=(ca+.1<cb).sum(),
              grid_shared_hits=len(ga),grid_better=(ga>gb+.1).sum(),grid_worse=(ga+.1<gb).sum(),grid_a1=(ga<=1).sum(),grid_b1=(gb<=1).sum(),
              grid_p95_a=stats(ga)['p95'],grid_p95_b=stats(gb)['p95'],grid_a10=(ga>10).sum(),grid_b10=(gb>10).sum())
    nr=np.concatenate(sens)
    sensitivity={k:stats(a[np.isfinite(a)]) for k,a in zip(['u+.1','v+.1','rho+.001','rho-.001'],nr.T)}
    attrib={k:sum(int(r[k]) for r in att) for k in ('kept','unused','anchors_good','good_unused','patches','missing_patch','missing_anchor','paired','good_to_good','good_to_bad','bad_to_good','bad_to_bad','within20px','near_bad','beyond20px','far_bad')}
    circles=[]
    for s,arr in list(zip(cases,bins))+[('pooled',np.concatenate(bins))]:
        for lo,hi in [(-1,20),(20,40),(40,60),(60,80),(80,np.inf),(-1,np.inf)]:
            who=(arr[:,0]>lo)&(arr[:,0]<=hi)
            q=arr[who];w=q[np.isfinite(q).all(1)]
            _,a,b,c,e=abs(w).T
            circles.append(dict(shape=s,lo_exclusive_px=lo,hi_inclusive_px=hi,all=len(q),paired=len(w),good_anchor=(a<=1).sum(),good_to_bad=((a<=1)&(b>1)).sum(),
                result_bad=(b>1).sum(),anchor_term_p95=stats(c)['p95'],remaining_p95=stats(e)['p95'],output_p95=stats(b)['p95']))
    save(ROOT/'footprint.csv',circles)
    macro=[]
    for k in (12,13,14):
        seq=lambda key:np.array([r[key+str(k)] for r in summary])
        macro.append(dict(views=k,n=len(cases),with_surface=np.isfinite(seq('mean')).sum(),coverage=seq('coverage').mean(),
            top=np.nanmean(seq('top')),precision=np.nanmean(seq('precision')),mean=np.nanmean(seq('mean')),
            mean_case_p95=np.nanmean(seq('p95')),median_case_p95=np.nanmedian(seq('p95')),whole_coverage=seq('full_gt').mean()))
    save(ROOT/'macro.csv',macro)
    a=dict(counts=counts,effect=effect,attribution=attrib,sensitivity=sensitivity,macro=macro,pooled=stage)
    (ROOT/'totals.json').write_text(json.dumps(a,indent=2,default=lambda x:x.item()))
    print(counts)
    print(effect)
    for i in summary:print(i['case'],i['views_with_faces'],i['accepted'],' '.join('%.3f'%i[k] for k in ['anchor_ok1','anchor_p95','grid_ok1','coverage12','coverage14','precision14','mean14','p9514']))
    return summary,a
if __name__=='__main__':
    cases=[s for s in ORDER if ready(s)]
    assert len(cases)==len(ORDER) or '--partial' in sys.argv
    tally(cases)
