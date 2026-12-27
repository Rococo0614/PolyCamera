"""Two additional exposures, choosing individual locations on the existing panel.
One emitter per angular slot per exposure. No access to subsequent images or CAD."""
from plan import *
BANK=panel('fan',100,30)
def pick(xy,weights,targets):
    rewards=np.zeros((10,30))
    for k in [3,4,5,7,8,9]:
        d,i=cKDTree(BANK[k-1]).query(xy)
        rewards[k-1]=np.bincount(i,weights=weights*np.exp(-.5*(d/10.)**2),minlength=30)
    chosen=[]
    for j in range(30):
        p=max(OPTIONS,key=lambda pair:rewards[pair[0]-1,j]+rewards[pair[1]-1,j])
        if rewards[p[0]-1,j]+rewards[p[1]-1,j]<=0:p=FIXED
        chosen.append(p)
    return np.array(chosen).T
def main():
    records=[]
    for s in MORE:
        g=decode(s,PILOT)
        for m in IMAGES:
            a=np.load(OUT/(s+'_'+m+'.npz'))
            spots=g.p[gate(g,image_depth(s,m))]
            dist=cKDTree(spots).query(uv)[0]
            z=a['combined_z']
            for tag in ['fixed','rgb_slope','geometry','priority']:
                plane=to_screen(a['rgb_z'],a['rgb_n']) if tag=='rgb_slope' else to_screen(z,a['combined_n'])
                valid=feasible(plane)&(dist<=160.)
                w=1.-np.exp(-.5*(dist[valid]/80.)**2)
                if tag=='priority':w*=1+2.*np.clip(abs(a['rgb_z'][valid]-z[valid])/5.,0.,1.)
                pair=pick(plane[valid],w,valid) if tag!='fixed' else np.tile(np.array(FIXED)[:,None],(1,30))
                for i,v in enumerate(pair):
                    pts=BANK[v-1,np.arange(30)]
                    assert np.min(cKDTree(pts).query(pts,k=2)[0][:,1])>1
                    for j,(x,y) in enumerate(pts):
                        records.append(dict(shape=s,mode=m,strategy=tag,exposure=5+i,slot=j+1,source_frame=v[j],
                            lamp=30*(v[j]-1)+j+1,x_mm=x,y_mm=y))
    save(OUT/'spots.csv',records)
if __name__=='__main__':main()
