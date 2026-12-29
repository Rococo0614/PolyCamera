"""Trace every accepted tangent pixel to the actual weighted-median observation.
The decomposition is an audit of locked predictions, conditioned on the estimated normals,
selected neighbors and median. Never feed reference geometry back into decoding.
"""
from evaluate11 import *
from scipy.spatial import cKDTree
from extension_rules import V,F,uv,distinct
from estimate import op
def locate(s,v):
    d=np.load(target(s,v));keep=d['ok'];a=d['a'][keep]
    if not len(d['depth']):return np.empty(0,int),np.empty(0),np.empty(0)
    c=d['conf'];q=uv[c]
    dist,j=cKDTree(a[:,1:3]).query(q,k=min(len(a),10))
    n=a[:,13:16]@A.T
    rel=(a[:,1:3]-op.A0)/F
    vec=np.c_[rel[:,0],-rel[:,1],-np.ones(len(a))]
    top=np.sum(n*vec,1)*((a[:,10:13]-C)@(-Z))
    denom=np.minimum(-.15,np.sum(n[j]*V[c][:,None,:],-1))
    votes=top[j]/denom
    weight=1/(64+dist**2)
    order=np.argsort(votes,axis=1)
    cum=np.cumsum(np.take_along_axis(weight,order,axis=1),axis=1)
    r=np.arange(len(q))
    col=order[r,np.argmax(cum>=.5*cum[:,-1:],axis=1)]
    picked=votes[r,col]
    assert np.allclose(picked,d['depth'],atol=1.e-8,rtol=0)
    valid=(abs(picked[:,None]-votes)<=1.)&(dist<=80)
    assert (distinct(valid,a[j,7].astype(int))>=3).all()
    who=j[r,col]
    # Because n, pixel and winner are fixed, d_out = K * d_winner.
    K=(picked/(-op.sight(q)@Z))/a[who,9]
    return who,K,dist[r,col]
def describe(s,a,ep,anchor,sp,scale,dist):
    g=np.isfinite(anchor)&np.isfinite(ep)
    ae,pe=abs(anchor[g]),abs(ep[g])
    t1=scale[g]*anchor[g];t2=ep[g]-t1
    assert np.allclose(t1+t2,ep[g])
    return dict(shape=s,kept=len(a),unused=(sp==0).sum(),anchors_good=(abs(a)<=1).sum(),good_unused=((abs(a)<=1)&(sp==0)).sum(),
        biggest_footprint=sp.max(initial=0),patches=len(ep),missing_patch=np.isnan(ep).sum(),missing_anchor=np.isnan(anchor).sum(),
        paired=g.sum(),good_to_good=((ae<=1)&(pe<=1)).sum(),good_to_bad=((ae<=1)&(pe>1)).sum(),
        bad_to_good=((ae>1)&(pe<=1)).sum(),bad_to_bad=((ae>1)&(pe>1)).sum(),
        anchor_part_median=stats(t1)['med'],anchor_part_p95=stats(t1)['p95'],
        remainder_median=stats(t2)['med'],remainder_p95=stats(t2)['p95'],result_p95=stats(pe)['p95'],
        within20px=(dist[g]<=20).sum(),near_bad=((dist[g]<=20)&(pe>1)).sum(),
        beyond20px=(dist[g]>20).sum(),far_bad=((dist[g]>20)&(pe>1)).sum())
def run(s):
    d=ROOT/'results'/s
    if (d/'winners.npz').exists():return
    raw=np.load(d/'raw.npz')
    errs=np.load(d/'slant.npz');a=errs['accepted'];ep=errs['supported_grid']
    ids=[];factors=[];radii=[];offset=0
    for i,v in enumerate(PLAN):
        ix,k,dist=locate(s,v)
        ids.append(ix+offset);factors.append(k);radii.append(dist)
        offset+=(raw['view']==i).sum()
    key=np.concatenate(ids);scale=np.concatenate(factors);dist=np.concatenate(radii)
    assert np.array_equal(raw['view'][key],raw['pview'])
    sp=np.bincount(key,minlength=len(a))
    assert sp.sum()==len(ep)
    row=describe(s,a,ep,a[key],sp,scale,dist)
    save(d/'attribution.csv',[row])
    tmp=d/'attribution_tmp.npz'
    np.savez_compressed(tmp,index=key,scale=scale,dist=dist,uses=sp)
    tmp.replace(d/'winners.npz')
    print('WINNER',s,int(sp.sum()),int(row['unused']),int(row['good_to_bad']),flush=True)
if __name__=='__main__':
    while True:
        todo=[s for s in OBJECTS if not (ROOT/'results'/s/'winners.npz').exists()]
        if not todo:break
        worked=False
        for s in todo:
            if (ROOT/'results'/s/'complete.json').exists():run(s);worked=True
        if '--ready' in sys.argv:break
        if not worked:time.sleep(12)
