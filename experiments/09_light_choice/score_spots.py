"""Geometric forward check for re-grouped spots. First specular reflection only.
A source is eligible when the ray lies in its 1 mm disc, facing the camera and unoccluded.
No use of same-lamp labels during reconstruction. These are potential hits only."""
from spots import *
from second_pass import setup
from scipy.ndimage import distance_transform_edt
def visibility(body):
    all_uv=np.indices((1184,1184))[::-1].reshape(2,-1).T+[632,432]
    active=np.linalg.norm(all_uv-op.A0,axis=1)*250/F<=32.
    lamp_tree=cKDTree(BANK.reshape(-1,2))
    lamp_id=np.full(len(all_uv),-1,int)
    valid=np.zeros(len(all_uv),bool)
    for start in range(0,len(all_uv),50000):
        inds=np.arange(start,min(start+50000,len(all_uv)))
        k=op.sight(all_uv[inds])
        j,p,n=body.cast(C,k)
        valid[inds[j]]=True
        cos=-np.sum(k[j]*n,axis=1)
        r=k[j]+2*cos[:,None]*n
        g=(cos>0)&active[inds[j]]&(r@Z>0)
        j,p,r=j[g],p[g],r[g]
        length=(-250-(p-C)@Z)/(r@Z)
        q=p-C+length[:,None]*r
        d,idx=lamp_tree.query(np.c_[q@X,q@Y])
        hit=(d<.5)&(length>0)
        j,p,r,length,idx=(v[hit] for v in (j,p,r,length,idx))
        if len(j):
            good=body.mesh.distance(p+.001*r,r)>length
            lamp_id[inds[j[good]]]=idx[good]+1
    return lamp_id.reshape(1184,1184),valid.reshape(1184,1184)
def main():
    assert np.min(cKDTree(BANK.reshape(-1,2)).query(BANK.reshape(-1,2),k=2)[0][:,1])>1.
    ns=setup()
    with (OUT/'spots.csv').open(encoding='utf-8-sig') as f:selections=list(csv.DictReader(f))
    results=[]
    for s in MORE:
        lamps,valid=visibility(ns.sample(s))
        np.savez_compressed(OUT/(s+'_check.npz'),lamp=lamps,valid=valid)
        pilot=np.isin((lamps-1)//30+1,PILOT)
        initial=distance_transform_edt(~pilot)<=40
        count=np.bincount(lamps[lamps>0],minlength=301)
        for m in IMAGES:
            prev=None
            for tag in ['fixed','rgb_slope','geometry','priority']:
                chosen=[int(r['lamp']) for r in selections if (s,m,tag)==(r['shape'],r['mode'],r['strategy'])]
                assert len(chosen)==len(set(chosen))==60
                if tag=='geometry':prev=chosen
                hit=np.isin(lamps,chosen)
                added=distance_transform_edt(~hit)<=40 if hit.any() else np.zeros_like(valid)
                results.append(dict(shape=s,mode=m,strategy=tag,changed=len(set(chosen)-set(prev)) if tag=='priority' else 0,
                   pilot_coverage=initial[valid].mean(),lamps_returning=int(np.sum(count[chosen]>0)),pixels=int(hit.sum()),
                   coverage=(initial|added)[valid].mean(),gain=(~initial&added)[valid].mean()))
        print(s,flush=True)
    save(OUT/'spot_score.csv',results)
    for tag in ['fixed','rgb_slope','geometry','priority']:
        rr=[r for r in results if r['strategy']==tag]
        print(tag,*[round(np.mean([r[k] for r in rr]),5) for k in ['pilot_coverage','lamps_returning','pixels','coverage','gain','changed']])
if __name__=='__main__':main()
