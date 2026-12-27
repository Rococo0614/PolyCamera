"""Exploratory follow-up after looking at initial replay. No score inputs."""
from plan import *
def prioritize(z,n,spots,coarse):
    xy=to_screen(z,n)
    d=cKDTree(spots).query(uv)[0]
    # Need some geometric support to propose a direction. Cells close to a
    # previous measurement or far outside the sampled region have lower priority.
    valid=feasible(xy)&(d<=160)
    weight=(1-np.exp(-.5*(d[valid]/80.)**2))
    if coarse is not None:
        # 1x to 3x preference for disagreement. Not a calibrated probability.
        weight*=1.+2.*np.clip(abs(coarse[valid]-z[valid])/5.,0.,1.)
    pat=panel('fan',100,30);rewards={}
    for k in set(sum(OPTIONS,())):
        dist=cKDTree(pat[k-1]).query(xy[valid])[0]
        rewards[k]=np.exp(-.5*(dist/10.)**2)
    scores=[weight@(1-(1-rewards[i])*(1-rewards[j])) for i,j in OPTIONS]
    return OPTIONS[int(np.argmax(scores))] if len(weight) else FIXED
def run():
    out=[]
    for s in MORE:
        g=decode(s,PILOT)
        for m in IMAGES:
            a=np.load(OUT/(s+'_'+m+'.npz'))
            q=image_depth(s,m);spots=g.p[gate(g,q)]
            for strategy,qz in [('distance_only',None),('rgb_priority',a['rgb_z'])]:
                pair=prioritize(a['combined_z'],a['combined_n'],spots,qz)
                out.append(dict(shape=s,mode=m,strategy=strategy,a=pair[0],b=pair[1]))
    save(OUT/'priority_choice.csv',out)
if __name__=='__main__':run()
