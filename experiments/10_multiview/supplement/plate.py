"""Independent visibility check. Only the opaque V7 sample plate; no optical data is modified."""
from baseline import *
from extra import NEW,LEVEL
from capture import tr,C,op,F
cad=B.parents[1]/'hardware'/'cad'
def load():
    v=[];t=[]
    for line in (cad/'polycamera_v7_turntable_load_plate.obj').read_text().splitlines():
        if line.startswith('v '):v.append(list(map(float,line.split()[1:])))
        if line.startswith('f '):t.append([int(i)-1 for i in line.split()[1:]])
    v=np.array(v);t=np.array(t)
    assert np.allclose(v.min(0),[-80,-80,-52]) and np.allclose(v.max(0),[80,80,-40])
    assert np.isclose(np.min(np.hypot(v[:,0],v[:,1])),25.4)
    return tr.meshes.Scene(v,t)
def run():
    plate=load()
    # Rig coordinates X-right, Y-up, Z-forward to the initial camera. CAD has Z up.
    R=np.array([[1.,0,0],[0,0,1],[0,-1,0]])
    obj=tr.meshes.Scene((model['v']-O)@A.T@R,model['t'])
    u=np.indices((1184,1184))[::-1].reshape(2,-1).T+[632,432]
    u=u[np.linalg.norm(u-op.A0,axis=1)*250/F<=32]
    def trace(c,dirs):
        a=plate.distance(c,dirs);b=obj.distance(c,dirs)
        hit=b<1.e5;blocked=a<b
        return hit,blocked
    rows=[]
    for s in [*LEVEL,*NEW]:
        basis=poses.basis(s)@R
        c=350*basis[2]
        total=occ=0
        for j in range(0,len(u),50000):
            hit,blocked=trace(c,op.sight(u[j:j+50000])@A.T@basis)
            total+=int(hit.sum());occ+=int((hit&blocked).sum())
        d=np.load((HERE if s in NEW else B)/'points'/s/'optical.npz')
        p=d['a'][d['ok'],1:3]
        ia,ba=trace(c,op.sight(p)@A.T@basis)
        ip,bp=trace(c,op.sight(d['uv'])@A.T@basis)
        hit0,b0=trace(c,-basis[2:3])
        rays=lost=0
        for f in sorted((src(s)/'input1').glob('*.ray')):
            import json
            count=json.loads(f.with_suffix('.json').read_text())['unique_samples']
            a=np.fromfile(f,dtype='<f4',offset=28,count=count*26).reshape(-1,2,13)[:,0,:6]
            pos=(a[:,:3]-O)@A.T@basis
            k=a[:,3:6]@A.T@basis
            hit,blocked=trace(pos,k)
            rays+=int(hit.sum());lost+=int((hit&blocked).sum())
        r=dict(pose=s,center_hit=int(hit0[0]),center_blocked=int(b0[0]),object_pixels=total,blocked_pixels=occ,
            blocked_fraction=occ/total,accepted=len(p),blocked_anchors=int((ia&ba).sum()),patch_rays_hit=ip.sum(),
            patch_rays_blocked=(ip&bp).sum(),emitter_rays_hit=rays,emitter_rays_blocked=lost)
        print(r,flush=True);rows.append(r)
    save('plate.csv',rows)
if __name__=='__main__':run()
