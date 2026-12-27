"""Exploratory negative control. Rotate the stored relative inverse depth only.
Do not rerun, update, retrain or change any network.
"""
from score08 import stats
from report_tables import save,sub,avg,score
from extension_rules import *
def test(group,items):
    rows=[]
    for s in items:
        g=Geometry(*raw_points(s));support=witnesses(g)
        for m in LIGHTS[:2]:
            q=sample2(image_depth(s,m)[::-1,::-1],g.p)
            keep=abs(g.z-g.blocked(q)[0])<=10
            selected=keep|((keep.mean()<.75)&(support>=3))
            estimate,conf=project(g,selected)
            if estimate is None:estimate=g.tangent
            t=np.load(score/group/(s+'.npz'))['z']
            err=abs(np.loadtxt(score/group/(s+'_anchors.csv'),delimiter=',',skiprows=1)[:,-1])
            rows.append(dict(shape=s,mode=m,method='rotated180',initial=len(err),accepted=selected.sum(),
                     kept_good=(selected&(err<=1)).sum(),kept_bad=(selected&(err>10)).sum(),**stats(estimate-t)))
    save(score/group/'rotated_prior.csv',rows)
    print(group,[int(sum(r[k] for r in rows)) for k in ('initial','accepted','kept_good','kept_bad')],
                  [round(avg(rows,k),3) for k in ('med','p95','within1')],flush=True)
if __name__=='__main__':
    for k,v in dict(confirmation=MORE,holdout=HOLD,development=TRAINLESS).items():test(k,v)
