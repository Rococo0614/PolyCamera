"""Post-hoc diagnosis only. Nothing here is fed into reconstruction."""
from fish_tail import *
from capture import sample,paths,norm,tree,stretch,unit
from common import L
import csv
from collections import Counter
def reconstruct_sources():
    body=sample('fish')
    diff=np.indices((5,5)).reshape(2,-1).T-2
    samples=np.unique((np.rint(p[:,None,:])+diff).reshape(-1,2),axis=0)
    g=paths(body,op.sight(samples),dict(failed_intersections=0,truncated_weight=0.,tir=0))
    next(g);catalog=[]
    for k,idx,pt,r,st in g:
        mask=r@Z>0
        idx,pt,r,st=[v[mask] for v in (idx,pt,r,st)]
        h=pt-C
        dist=(-250-(h@Z))/(r@Z)
        q=h+stretch(dist)*r
        dis,lmp=tree.query(np.c_[q@X,q@Y],distance_upper_bound=.5)
        tap=np.flatnonzero((dis<.5)&(dist>0))
        if not len(tap):continue
        tap=tap[body.mesh.distance(pt[tap]+.001*r[tap],r[tap])>dist[tap]]
        for t in tap:
            catalog.append((samples[idx[t]],k,lmp[t],C+q[t],st[t],-r[t]))
    return catalog
def summarize():
    catalog=reconstruct_sources()
    pix=np.array([o[0] for o in catalog])
    frame=np.array([o[2]//30 for o in catalog])
    count=np.bincount(ix[tail],minlength=len(p))
    nall=np.bincount(ix,minlength=len(p))
    outputs=[]
    from functools import lru_cache
    import json
    @lru_cache(maxsize=10)
    def launches(f):
        fp=base/'native/fish/input1'/f'LED{f+1:03}.ray'
        num=json.loads(fp.with_suffix('.json').read_text())['unique_samples']
        return np.fromfile(fp,dtype='<f4',offset=28,count=num*26).reshape(-1,2,13)[:,0,:6]
    for i in np.argsort(-count):
        lamp=int(a[i,7])
        distance=np.linalg.norm(pix-p[i],axis=1)
        possible=np.flatnonzero((frame==int(a[i,0]))&(distance<1.5))
        possible=possible[np.argsort(distance[possible])]
        desc=' '.join('%d/%d@%.2f'%(catalog[r][1],catalog[r][2]+1,distance[r]) for r in possible)
        rr=np.hypot(a[i,4],a[i,5])
        pt=C+op.sight(p[i])*ref[i,3]/(op.sight(p[i])@-Z)
        actual=unit(L.reshape(-1,3)[lamp]-pt)
        ideal=op.degree(.5*np.arccos((-op.sight(p[i]))@actual))
        b=dict(u=p[i,0],v=p[i,1],lamp=lamp+1,z=z[i],true_z=ref[i,3],error=e[i],correction=res[i],far_wins=nall[i],tail_wins=count[i],rho=rr,rho_if_first=ideal,gate=a[i,8],angles=a[i,16],nearby_orders_lamps_px=desc)
        b.update(single_at_pixel=False,matched_launch=False,simulated_dolp=np.nan,replay_lamp='',order='')
        if len(possible)==1 and distance[possible[0]]<1.e-5:
            xy,k,ll,src,st,dr=catalog[possible[0]]
            arr=launches(int(a[i,0]))
            match=(np.linalg.norm(arr[:,:3]-src,axis=1)<.00005)&(np.linalg.norm(arr[:,3:]-dr,axis=1)<1.e-6)
            b.update(single_at_pixel=True,matched_launch=bool(match.any()),simulated_dolp=np.hypot(*st[1:])/st[0],replay_lamp=ll+1,order=k)
        outputs.append(b)
        if count[i]:
            print(i,'tail',count[i],'lamp',lamp+1,'DoLP observed/front',np.round([rr,ideal],5),'order/lamp@distance',desc)
            for r in possible[:2]:
                xy,k,ll,src,st,dr=catalog[r]
                print('  replay',np.round(np.hypot(*st[1:])/st[0],5),'power',round(st[0],5))
    matched=[b for b in outputs if b['tail_wins'] and b['matched_launch'] and b['order']==2 and abs(b['simulated_dolp']-b['rho'])<.0001]
    print('Exact pixel + unique local replay + launch + DoLP',len(matched),sum(b['tail_wins'] for b in matched))
    with (base/'scores/fish_tail.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=outputs[0].keys());w.writeheader();w.writerows(outputs)
if __name__=='__main__':summarize()
