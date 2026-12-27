"""All-path camera-guided bundles. Both sizes, every screen position, no path labels sent to decoder."""
from forward import *
import json
def prepare(out,k=10,repeat=16):
    body=tr.Body("free")
    # Same sampling everywhere across a 192 by 192 subimage, including a 16 px margin.
    stats=dict(tir=0,failed_intersections=0,truncated_weight=0.)
    data={(s,i):[] for s in SCALES for i in range(10)}
    out.mkdir(exist_ok=False,parents=True)
    w=192*k
    v,u=np.indices((w,w)).reshape(2,-1)
    uv=(np.c_[u,v]+.5)/k-96+op.A0
    tic=time.time()
    for first in range(0,len(uv),48000):
        g=paths(body,op.sight(uv[first:first+48000]),stats)
        next(g)
        for order,ix,p,r,st in g:
            keep=r@Z>0
            rel=p[keep]-C
            r=r[keep]
            for scale in SCALES:
                dist=(-250-scale*(rel@Z))/(r@Z)
                q=scale*rel+stretch(dist)*r
                a=np.c_[q@X,q@Y]
                dis,idx=tree.query(a,distance_upper_bound=.5)
                m=(dis<.5)&(dist>0)
                if not m.any():continue
                # Reject external occlusion; no Fresnel amplitudes carried into the input.
                sel=np.flatnonzero(m)
                sel=sel[body.mesh.distance(p[keep][sel]+.001*r[sel],r[sel])>1000]
                for i in np.unique(idx[sel]//30):
                    one=sel[idx[sel]//30==i]
                    data[scale,i].append(np.c_[C+q[one],-r[one]])
        if first%480000==0:print(first,round(time.time()-tic,2),flush=True)
    for name,scale in zip("AB",SCALES):
        folder=out/name/f'input{k}'
        folder.mkdir(parents=True)
        np.savez(folder.parent/'part.npz',v=C+scale*(body.v-C),t=body.t,n=body.n)
        for i in range(10):
            a=np.vstack(data[scale,i])
            rows=np.empty((len(a),2,13),dtype='<f4')
            rows[:,:,:6]=a[:,None,:]
            rows[:,:,6:8]=[550.,1.]
            rows[:,:,8:11]=unit(np.cross(a[:,3:],X))[:,None,:]
            rows[:,:,11]=1.
            rows[:,:,12]=[0.,1.]
            target=folder/f'LED{i+1:03}.ray'
            with target.open('xb') as f:
                np.array([1., *([2.2]*5),679.6],dtype='<f4').tofile(f)
                for j in range(repeat):rows.tofile(f)
            info=dict(frame=i+1,directions=len(a)*repeat,unique_samples=len(a),repeat=repeat,samples_per_axis=k)
            target.with_suffix('.json').write_text(json.dumps(info,indent=2))
            print(name,info,flush=True)
if __name__=='__main__':prepare(ROOT/sys.argv[1],*map(int,sys.argv[2:]))
