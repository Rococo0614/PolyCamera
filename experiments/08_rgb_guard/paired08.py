"""Summaries with repeated backgrounds paired, using scenes as units.
Never bootstrap repeated images or individual pixels as independent objects.
"""
from report_tables import *
from second_pass import MORE
def run(group,cases):
    rows1=rows(group,'second_depth');rows2=rows(group,'matched')
    neg=rows(group,'rotated_prior')
    points=rows(group,'decisions')
    samples=[];range_stats=[]
    for name in cases:
        mo=sub(rows1+rows2,source='speos',zone='all',shape=name)
        coverage=sub(rows1,source='speos',zone='supported',method='anchor_tangent',shape=name)
        sample=dict(shape=name,supported_area=avg(coverage,'coverage'))
        for tag in ['local','median_verify','rotated180','anchor_tangent','blend']:
            a=sub(mo,method=tag) if tag!='rotated180' else sub(neg,shape=name)
            assert len(a)==2
            for metric in ['med','p95','within1']:
                sample[tag+'_'+metric]=avg(a,metric)
        sample['paired_p95_gain']=sample['median_verify_p95']-sample['anchor_tangent_p95']
        samples.append(sample)
    save(score/group/'paired.csv',samples)
    for m in ['plain','grid','both']:
        obs=points if m=='both' else sub(points,mode=m)
        v=np.array([abs(q['signed_range_error_scoring_only']) for q in obs])
        for k in ('original','rgb10','kept'):
            ok=np.ones(len(obs),bool) if k=='original' else np.array([bool(q[k]) for q in obs])
            u=v[ok]
            range_stats.append(dict(mode=m,method=k,decisions=len(v),valid=ok.sum(),n01=(u<=.1).sum(),n1=(u<=1).sum(),
                over10=(u>10).sum(),misses=int(sum(~np.isfinite(u))),med=np.nanmedian(u),p95=np.nanpercentile(u,95),worst=np.nanmax(u)))
    save(score/group/'sparse.csv',range_stats)
    delta=np.array([r['paired_p95_gain'] for r in samples])
    # Sensitivity to removing one whole object. No population confidence claim.
    loo=(sum(delta)-delta)/(len(cases)-1)
    print(group,'gain mm',delta.round(3),'leave one out',round(loo.min(),3),round(loo.max(),3))
if __name__=='__main__':
    for g,cases in dict(development=TRAINLESS,holdout=HOLD,confirmation=MORE).items():run(g,cases)
