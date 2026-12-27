"""All cases equally weighted for surfaces. Also report decision counts."""
from inventory import *
import csv,numpy as np
score=BASE/'scores'
def rows(folder,table):
    with (score/folder/(table+'.csv')).open(encoding='utf-8-sig') as f:
        return [dict((k,v if k in ('group','shape','mode','method','zone','region','source') else float(v)) for k,v in r.items()) for r in csv.DictReader(f)]
def save(path,items):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(items[0].keys()));w.writeheader();w.writerows(items)
def avg(rows,key):return float(np.nanmean([r[key] for r in rows]))
def sub(rows,**kw):return [a for a in rows if all(a[k]==v for k,v in kw.items())]
def build(group):
    depth=rows(group,'depth');pts=rows(group,'points')
    methods=list(dict.fromkeys(a['method'] for a in depth))
    tests=list(dict.fromkeys(a['method'] for a in pts))
    totals=[];groups=[]
    for src in ['speos','ideal']:
        for zone in ['all','far','near']:
            base=sub(depth,zone=zone,source=src,method='local')
            for k in methods:
                a=sub(depth,zone=zone,source=src,method=k)
                assert all((x['shape'],x['mode'],x['n'])==(y['shape'],y['mode'],y['n']) for x,y in zip(a,base,strict=True))
                totals.append(dict(source=src,region=zone,method=k,cases=len(a),
                     **{key:avg(a,key) for key in ['med','p95','p99','mae','within1','over10']},
                     max_scene_p95=max(r['p95'] for r in a),better_p95=sum(r['p95']<b['p95']-1.e-6 for r,b in zip(a,base)),
                     worse_p95=sum(r['p95']>b['p95']+1.e-6 for r,b in zip(a,base)),
                     pixels=int(sum(r['n'] for r in a)),bad10=int(sum(r['bad10'] for r in a))))
        for k in tests:
            a=sub(pts,source=src,method=k)
            acc={q:int(sum(r[q] for r in a)) for q in ['initial','accepted','initial_good','initial_bad','good1','bad10','misses']}
            groups.append(dict(source=src,method=k,cases=len(a),**acc,
                good_retention=acc['good1']/acc['initial_good'],
                gross_reject=1-acc['bad10']/acc['initial_bad'],
                accepted_precision=acc['good1']/acc['accepted'],mean_scene_p95=avg(a,'p95')))
    save(score/group/'mean_depth.csv',totals);save(score/group/'point_counts.csv',groups)
def console(group,fields=('local','global_rgb','post10','median_guard','guard10','hybrid')):
    a=rows(group,'mean_depth')
    for zone in ['all','far']:
        print(zone,'method med, p95, 1%, >10%, wins, losses, worst')
        for r in sub(a,source='speos',region=zone):
            print(r['method'],' '.join('%.2f'%v for v in (r['med'],r['p95'],100*r['within1'],100*r['over10'],r['better_p95'],r['worse_p95'],r['max_scene_p95'])))
    print('filter: accepted good bad retained rejected')
    for r in sub(rows(group,'point_counts'),source='speos'):
        print(r['method'],int(r['accepted']),int(r['good1']),int(r['bad10']),round(r['good_retention'],3),round(r['gross_reject'],3))
    print('far p95 by case',fields)
    cases=sub(rows(group,'depth'),source='speos',zone='far')
    for r in sub(cases,method='local'):
        print(r['shape'],r['mode'],' '.join('%.2f'%sub(cases,shape=r['shape'],mode=r['mode'],method=k)[0]['p95'] for k in fields))
if __name__=='__main__':
    for grp in sys.argv[1:]:
        build(grp);console(grp)
