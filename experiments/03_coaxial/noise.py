"""Perturb only the observed centroids and normalized Q/U. Re-decode before scoring."""
from score import *
import time
def simulate(folder,repeat=100):
    peaks=read(folder/'decoded'/'observations.csv')
    lamps=read(folder/'positions.csv')
    n=len(lamps)//10
    rng=np.random.default_rng(40261)
    result=[];groups=[]
    for f in range(1,11):
        L=np.array([[float(a[c]) for c in 'XYZ'] for a in lamps if int(a['frame'])==f])
        X0=np.array([[float(r[c]) for c in ['u_px','v_px','q','t','hits']] for r in peaks if int(r['frame'])==f])
        groups.append((X0,L))
    for sigma in [.001,.003,.005]:
        noise=[]
        for it in range(repeat):
            solutions=[]
            for f,(a,L) in enumerate(groups,1):
                data=a+rng.normal(size=a.shape)*[.1,.1,sigma,sigma,0]
                rows=[dict(u_px=u,v_px=v,q=q,t=t,hits=hits) for u,v,q,t,hits in data]
                match(rows,L)
                for r in rows:
                    if r.get('convex'):
                        solutions.append((f,r['slot'],r['u_px'],r['v_px'],r['d']))
            # Only now compare against an independent point-source reference.
            i,j,u,v,d=np.asarray(solutions).T
            ids=((i-1)*n+j-1).astype(int)
            if it==0:
                P,UV,*_=truth(np.vstack([g[1] for g in groups]))
            err=abs(d-norm(P[ids]-C))
            correct=norm(np.c_[u,v]-UV[ids])<=2.
            noise.append(np.stack([correct,err],axis=1))
            result.append(dict(n=n,run=it,noise=sigma,kept=len(i),correct=correct.sum(),false=(~correct).sum(),
                within_01=(correct&(err<=.1)).sum(),within_1=(correct&(err<=1)).sum()))
        x=np.vstack(noise)
        ok=x[:,0]>0
        err=x[:,1]
        row=dict(n=n,repeat=repeat,sigma=sigma,kept_per_run=len(x)/repeat,false_per_run=sum(~ok)/repeat,
              p50_mm=np.median(err),p95_mm=np.percentile(err,95),p95_correct_mm=np.percentile(err[ok],95),
              within_01=(ok&(err<=.1)).sum()/repeat/(10*n),within_1=(ok&(err<=1)).sum()/repeat/(10*n))
        print(row,flush=True)
        yield row
    write(HERE/'comparison'/f'noise{n}.csv',result)
if __name__=='__main__':
    for p in sys.argv[1:]:
        data=list(simulate(Path(p)))
        write(HERE/'comparison'/f"stress{data[0]['n']}.csv",data)
