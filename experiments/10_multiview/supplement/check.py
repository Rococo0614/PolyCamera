"""Validate PLY, fixed 12-view geometry, repeated samples and the original ray-qualified coverage test."""
from compare import *
import verify10,hashlib,json
def verify():
    results=np.load(HERE/'comparison.npz')
    merged=np.load(HERE/'combined.npz')
    verify10.check_ply(HERE/'surface15.ply',merged['patch'],merged['pview'],faces=merged['tri'])
    v=merged['pview'];tri=merged['tri']
    verify10.check_ply(HERE/'surface14.ply',merged['patch'][v<14],v[v<14],faces=tri[v[tri[:,0]]<14])
    verify10.check_ply(HERE/'anchors15.ply',merged['xyz'],merged['view'])
    jobs=list(csv.DictReader((HERE/'jobs.csv').open()))
    assert len(jobs)==30 and all(r['status']=='solved' and float(r['flux_W'])>0 and int(r['received'])>0 for r in jobs)
    hashes={}
    for s in NEW:
        for frame in range(1,11):
            folder=src(s)/'camera'/f'LED{frame:03}'
            assert (folder/'Entrance.ray').stat().st_size>28
            with (folder/'Entrance.xmp').open('rb') as f:hashes[s+'/'+folder.name]=hashlib.file_digest(f,'sha256').hexdigest()
    # The previous experiment uses a different, first-hit-qualified definition on 120,000 samples.
    d=np.load(B/'scores'/'audit.npz')
    p,n=d['ref'],d['n']
    masks=dict(whole=np.ones(len(n),bool),side=np.abs(n[:,1])<=np.sqrt(.5),
        up=n[:,1]>np.sqrt(.5),down=n[:,1]<-np.sqrt(.5))
    rows=[]
    pp=merged['patch'];pv=merged['pview']
    assert np.allclose(abs(d['pe']),results['pe'][:len(d['pe'])],equal_nan=True)
    for views in range(12,16):
        valid=(pv<views)&(results['pe']<=1)
        hit=cKDTree(pp[valid]).query(p,workers=3)[0]<=1
        if views==12:assert np.array_equal(hit,d['cover']>=1)
        for zone,mask in masks.items():
            rows.append(dict(views=views,zone=zone,ref_count=int(mask.sum()),fraction=float(hit[mask].mean())))
    save('first_hit_coverage.csv',rows)
    a,b=[list(csv.DictReader((HERE/f).open(encoding='utf-8-sig'))) for f in ('metrics.csv','metrics_repeat.csv')]
    assert len(a)==len(b)==28
    stats={'frames':len(jobs),'ray_errors':sum(int(x['errors']) for x in jobs),'emitted':sum(int(x['emitted']) for x in jobs),
        'max_repeat_diff_mm':{key:max(abs(float(x[key])-float(y[key])) for x,y in zip(a,b) if x['region'] in
            ['output_to_gt','gt_to_output_whole','bidirectional_equal_weight']) for key in ['mean','p95']},
        'shapes':[len(pp),len(merged['tri']),len(merged['xyz'])]}
    print(stats)
    (HERE/'checks.json').write_text(json.dumps(dict(**stats,hashes=hashes),indent=2))
if __name__=='__main__':verify()
