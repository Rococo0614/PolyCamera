"""Project-local offline viewer. Only the display copy is quantized."""
from collect11 import *
import base64
OUT=ROOT/'assets'
OUT.mkdir(exist_ok=True)
def b64(x,dtype):
    if np.size(x) and np.dtype(dtype).kind in 'iu':
        r=np.iinfo(dtype);assert x.min()>=r.min and x.max()<=r.max
    return base64.b64encode(np.asarray(x,dtype).tobytes()).decode()
def value(z):
    y=float(z)
    return round(y,6) if np.isfinite(y) else None
def pack(s):
    d=ROOT/'results'/s
    raw=np.load(d/'raw.npz');ref=np.load(d/'evaluation.npz');err=np.load(d/'slant.npz');w=np.load(d/'winners.npz')
    x=raw['xyz'];y=raw['patch'];i=raw['view'];j=raw['pview'];t=raw['tri']
    g=ref['p'];q=ref['n'];m=ref['gtmask']
    lo,hi=g.min(0),g.max(0)
    pos=(hi+lo)/2
    radius=norm(g-pos).max()
    # For each active vertex store up to two original triangles: (i, i+dy, i+/-1).
    links=np.zeros((len(y),2),int)
    a,b,c=t.T
    assert (abs(c-a)==1).all()
    links[a,(c<a).astype(int)]=b-a
    assert np.count_nonzero(links)==len(t)
    anchors=load(d/'anchors.csv')
    info=['view','azimuth','elevation','frame','lamp','angle_only_lamp','angle_candidates','u','v','dolp','aolp_deg','range_mm','axial_mm','range_error_mm','angle_only_error_mm']
    obs=[[value(r[k]) for k in info]+[int(w['uses'][h])] for h,r in enumerate(anchors)]
    views=load(d/'views.csv')
    sf={(int(r['views']),r['metric']):r for r in load(d/'surface.csv')}
    groups=[]
    for k in (12,13,14):
        ae=err['accepted'][i<k];pe=err['supported_grid'][j<k]
        score=lambda name,metric:value(sf[k,name][metric])
        groups.append(dict(a=len(ae),p=len(pe),t=int((j[a]<k).sum()),usable=sum(int(r['triangles'])>0 for r in views[:k]),rate=value(frac((abs(ae)<=1).sum(),len(ae))),med=value(stats(ae[np.isfinite(ae)])['med']),p95=value(stats(ae[np.isfinite(ae)])['p95']),
            miss=int(np.isnan(pe).sum()),mean=score('both','mean'),both=score('both','p95'),cover=score('coverage','within1'),precision=score('precision','within1'),up=score('up','within1')))
    data=dict(key=s,title=CN[s],center=pos.round(4).tolist(),radius=round(radius,3),groups=groups,obs=obs,
        anchors=b64(np.round(x*100),'<i2'),mesh=b64(np.round(y*100),'<i2'),edges=b64(links,'<i2'),
        winners=b64(w['index'],'<u2'),errors=b64(err['supported_grid'],'<f4'),radii=b64(np.round(w['dist']*10),'<u2'),
        gt=b64(np.round(g*100),'<i2'),normal=b64(np.round(q*126),'i1'),
        coverage=b64(np.where(m[None,:],np.digitize(ref['gaps'],[1,3],right=True),3),'u1'))
    out=OUT/(s+'.js')
    out.write_text('openCase('+json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))+');',encoding='utf8')
    print(s,len(x),len(y),out.stat().st_size,flush=True)
def build():
    cases=[s for s in ORDER if ready(s)]
    for s in cases:
        if '--force' in sys.argv or not (OUT/(s+'.js')).exists():pack(s)
    info=json.dumps([[s,CN[s]] for s in cases],ensure_ascii=False)
    (ROOT/'viewer.html').write_text((ROOT/'viewer.template.html').read_text(encoding='utf8').replace('__DATA__',info),encoding='utf8')
if __name__=='__main__':build()
