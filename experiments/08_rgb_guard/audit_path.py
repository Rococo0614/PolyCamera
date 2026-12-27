"""Forensics only. Replay candidate paths with independent geometry, never used to select or fuse."""
from inventory import *
from new_scenes import original,sample
from capture import op,paths,norm,tree,stretch,X,Y,Z,C
import numpy as np,json,csv
from scipy.spatial import cKDTree
from functools import lru_cache
def label_set(s):
    d=root(s)/'native'/s/'input1'
    folder=BASE/'predictions'/s
    a=np.genfromtxt(folder/'studio.csv',delimiter=',',names=True)
    p=np.c_[a['u'],a['v']]
    fr=a['frame'].astype(int)-1
    original_rows=np.genfromtxt(root(s)/'points'/s/'selected.csv',delimiter=',',names=True)
    obs={(int(e['frame0']),e['u'],e['v']):np.hypot(e['q'],e['u_norm']) for e in original_rows}
    @lru_cache(maxsize=10)
    def launches(i):
        f=d/f'LED{i+1:03}.ray'
        n=json.loads(f.with_suffix('.json').read_text())['unique_samples']
        arr=np.fromfile(f,dtype='<f4',offset=28,count=n*26).reshape(-1,2,13)[:,0,:6]
        return arr,cKDTree(arr[:,:3])
    body=original(s) if s in TRAINLESS else sample(s)
    diff=np.indices((5,5)).reshape(2,-1).T-2
    samples=np.unique((np.rint(p[:,None,:])+diff).reshape(-1,2),axis=0)
    g=paths(body,op.sight(samples),dict(failed_intersections=0,truncated_weight=0.,tir=0))
    next(g)
    cat=[[] for _ in range(10)]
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
        for t in tap:cat[lmp[t]//30].append((samples[idx[t]],k,lmp[t],C+q[t],st[t],-r[t]))
    lookup=[cKDTree(np.array([e[0] for e in row]).reshape(-1,2)) for row in cat]
    log=[]
    for i,f in enumerate(fr):
        xy=p[i]
        rho=obs[(f,*xy)]
        possible=lookup[f].query_ball_point(xy,1.5)
        info=dict(u=xy[0],v=xy[1],frame=f+1,lamp=int(a['lamp'][i]),DoLP=rho,nearby=len(possible),
            order=-1,replay_lamp=-1,abs_dolp_diff=np.nan,launch_match=False,classification='unknown')
        if len(possible)==1:
            pos,k,l,src,st,dr=cat[f][possible[0]]
            if norm(xy-pos)<1e-5:
                arr,tr=launches(f)
                ids=tr.query_ball_point(src,.00005)
                match=any(norm(arr[ii,3:]-dr)<1.e-6 for ii in ids)
                delta=abs(np.hypot(*st[1:])/st[0]-rho)
                info.update(order=k,replay_lamp=l+1,abs_dolp_diff=delta,launch_match=match)
                if match and delta<1.e-4:
                    info['classification']=('front' if k==0 else ('transmit' if k==1 else 'internal'))
        log.append(info)
    dest=BASE/'forensics';dest.mkdir(exist_ok=True)
    with (dest/(s+'.csv')).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=log[0].keys());w.writeheader();w.writerows(log)
    print(s,len(log),'finished',flush=True)
if __name__=='__main__':
    for s in sys.argv[1:] or TRAINLESS+HOLD:label_set(s)
