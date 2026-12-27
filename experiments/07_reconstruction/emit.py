"""Use reverse ray sampling as importance directions. No weights from analytical Fresnel."""
from capture import *
from common import L
def save_rays(folder,i,a,repeat):
    rows=np.empty((len(a),2,13),dtype='<f4')
    rows[:,:,:6]=a[:,None,:6]
    rows[:,:,6:8]=[550.,1.]
    rows[:,:,8:11]=unit(np.cross(a[:,3:6],X))[:,None,:]
    rows[:,:,11]=1.
    rows[:,:,12]=[0.,1.]
    target=folder/f'LED{i+1:03}.ray'
    with target.open('xb') as f:
        np.array([1., *([2.2]*5),679.6],dtype='<f4').tofile(f)
        for j in range(repeat):rows.tofile(f)
    info=dict(frame=i+1,directions=len(a)*repeat,unique_samples=len(a),repeat=repeat,samples_per_axis=1)
    target.with_suffix('.json').write_text(json.dumps(info,indent=2))
def active(name):
    d=BASE/'native'/name
    f=d/'input1'
    f.mkdir(exist_ok=False,parents=True)
    body=sample(name)
    np.savez_compressed(d/'part.npz',v=body.v,t=body.t,n=body.n)
    stats=dict(tir=0,failed_intersections=0,truncated_weight=0.)
    data=[[] for i in range(10)]
    uv=np.indices((W,W))[::-1].reshape(2,-1).T+lo
    uv=uv[norm(uv-op.A0)*250/F<=32]
    for b in range(0,len(uv),44000):
        k=op.sight(uv[b:b+44000]);g=paths(body,k,stats)
        next(g)
        for order,ix,p,r,st in g:
            keep=r@Z>0
            rel=p[keep]-C;r=r[keep]
            dist=(-250-(rel@Z))/(r@Z)
            q=rel+stretch(dist)*r
            a=np.c_[q@X,q@Y]
            cand=(dist>0)&(abs(a[:,0])<120)&(abs(a[:,1])<80)
            take=np.flatnonzero(cand)
            dis,idx=tree.query(a[take],distance_upper_bound=.5)
            m=dis<.5
            sel=take[m];idx=idx[m]
            if not len(sel):continue
            good=body.mesh.distance(p[keep][sel]+.001*r[sel],r[sel])>dist[sel]
            sel=sel[good];idx=idx[good]
            for i in np.unique(idx//30):
                z=sel[idx//30==i]
                data[i].append(np.c_[C+q[z],-r[z]])
    for i,rows in enumerate(data):
        if not rows:
            (f/f'LED{i+1:03}.empty').write_text('no geometrical samples')
            continue
        a=np.vstack(rows)
        repeat=max(24,min(384,800000//len(a)))
        save_rays(f,i,a,repeat)
        print(name,i+1,len(a),repeat,flush=True)
    (d/'done.json').write_text(json.dumps(stats,indent=2))
if __name__=='__main__':
    np.savetxt(BASE/'panel.csv',np.c_[np.repeat(np.arange(1,11),30),np.arange(1,301),PAT.reshape(-1,2),L.reshape(-1,3)],delimiter=',',header='frame,lamp,panelX,panelY,X,Y,Z',comments='')
    for s in sys.argv[1:] or names:active(s)
