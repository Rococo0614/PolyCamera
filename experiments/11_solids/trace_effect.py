"""Post-hoc intervention. Keep identical highlight locations. Do not change any delivered point or adjust thresholds."""
from evaluate11 import *
from extension_rules import project,uv
from estimate import L
from types import SimpleNamespace
def perturb(a):
    z=(a[:,10:13]-C)@(-Z)
    g=SimpleNamespace(a=a,p=a[:,1:3],lamp=a[:,7].astype(int),z=z,n=a[:,13:16]@A.T)
    depth,sup=project(g,np.ones(len(a),bool))
    return (np.zeros(sup.shape) if depth is None else depth),sup
def sensitivity(a):
    if not len(a):return np.empty((0,4))
    lights=L.reshape(-1,3)[a[:,7].astype(int)]
    original=a[:,9]
    rho=np.hypot(a[:,4],a[:,5])
    def delta(du,dv,dr):
        r=rho+dr
        d=op.invert(lights,a[:,1:3]+[du,dv],r)[0]-original
        d[(r<=0)|(r>=1)]=np.nan
        return abs(d)
    return np.c_[delta(.1,0,0),delta(0,.1,0),delta(0,0,.001),delta(0,0,-.001)]
def run(s):
    path=ROOT/'results'/s
    if (path/'propagation.npz').exists():return
    rowlist=[];allv=[];local=[]
    saved=np.load(path/'slant.npz')['supported_grid']
    off=0
    for i,v in enumerate(PLAN):
        end=np.load(target(s,v));a=end['a'][end['ok']]
        local.append(sensitivity(a))
        h=loadrows(rawdir(s,v)/'hypotheses.csv',17)
        top={}
        for opt in h:
            k=tuple(opt[:3])
            if k not in top or top[k][8]>opt[8]:top[k]=opt
        angle=np.array([top[tuple(x[:3])] for x in a]).reshape(-1,17)
        assert np.array_equal(angle[:,:7],a[:,:7])
        m=end['conf'];z=np.zeros(m.shape);z[m]=end['depth']
        if np.array_equal(angle,a):za,ma=z,m
        else:za,ma=perturb(angle)
        union=ma|m
        ref=np.full(m.shape,np.nan)
        if union.any():ref[union]=first(s,v,uv[union])
        raycos=-op.sight(uv[union])@Z
        ea=za[union]/raycos-ref[union];eb=z[union]/raycos-ref[union]
        assert np.allclose(saved[off:off+m.sum()],eb[m[union]],equal_nan=True,atol=1.e-6)
        off+=m.sum()
        vals=np.c_[ma[union],m[union],np.where(ma[union],ea,np.nan),np.where(m[union],eb,np.nan),np.isfinite(ref[union])]
        allv.append(vals)
        rowlist.append(dict(view=i,kept=len(a),changed=(angle[:,7]!=a[:,7]).sum(),**metrics(vals)))
    assert off==len(saved)
    comb=np.concatenate(allv)
    rowlist.append(dict(view='all',kept=sum(x['kept'] for x in rowlist),changed=sum(x['changed'] for x in rowlist),**metrics(comb)))
    save(path/'propagation.csv',rowlist)
    tmp=path/'writing.npz'
    np.savez_compressed(tmp,grid=comb,sensitivity=np.vstack(local))
    tmp.replace(path/'propagation.npz')
    print('EFFECT',s,rowlist[-1],flush=True)
def metrics(arr):
    ma,mb,ea,eb,hit=arr.T
    a,b=ma.astype(bool),mb.astype(bool)
    valid=a&b&hit.astype(bool)
    x,y=abs(ea[valid]),abs(eb[valid])
    return dict(angle_pixels=a.sum(),selected_pixels=b.sum(),common=valid.sum(),shared_miss=(a&b&~hit.astype(bool)).sum(),
        angle_ok1=(abs(ea)<=1).sum(),selected_ok1=(abs(eb)<=1).sum(),improved01=(x>y+.1).sum(),worse01=(x+.1<y).sum(),
        angle_bad10=(x>10).sum(),selected_bad10=(y>10).sum(),
        angle_p95=np.percentile(x,95) if len(x) else np.nan,selected_p95=np.percentile(y,95) if len(y) else np.nan)
if __name__=='__main__':
    while True:
        todo=[s for s in OBJECTS if not (ROOT/'results'/s/'propagation.npz').exists()]
        if not todo:break
        worked=False
        for s in todo:
            if (ROOT/'results'/s/'complete.json').exists():
                run(s);worked=True
        if '--ready' in sys.argv:break
        if not worked:time.sleep(12)
