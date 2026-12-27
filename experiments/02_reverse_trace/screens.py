"""Finite plane, collision, housing and joint multi-object layout selection."""
from meshes import *
from dataclasses import dataclass
from scipy.ndimage import label
from functools import lru_cache
A,B=np.array(cfg['screen'])/2
G=cfg['clearance']
DEP=cfg['screen_depth']
@dataclass(frozen=True)
class Screen:
    b:float
    p:float
    r:float=290
    def __post_init__(self):
        a=axis(self.b,self.p)
        x=np.cos(np.deg2rad(self.p))*X-np.sin(np.deg2rad(self.p))*Y
        v=np.stack([x,np.cross(a,x),a])
        assert np.allclose(v@v.T,np.eye(3))
        for k,val in dict(axes=v,c=O+self.r*a,mid=O+(self.r+DEP/2)*a,half=np.array([A,B,DEP/2]),
                          key=f'b{self.b}_p{self.p}_r{self.r}').items():
            object.__setattr__(self,k,val)
    def record(self):
        info=dict(key=self.key,beta=self.b,phi=self.p,radius=self.r,width=2*A,height=2*B)
        for k,v in [('center',self.c),('normal',-self.axes[2]),('horizontal',self.axes[0]),('vertical',self.axes[1])]:
            info.update({k+'_'+i:round(q,7) for i,q in zip('xyz',v)})
        return info
    def bottom(self):
        return self.mid[2]-self.half@abs(self.axes[:,2])
    def overlap(self,other):
        axes=np.vstack([self.axes,other.axes,np.cross(self.axes[:,None,:],other.axes[None,:,:]).reshape(-1,3)])
        axes=unit(axes[length(axes)>1e-9])
        span=abs(axes@self.axes.T)@self.half + abs(axes@other.axes.T)@other.half
        return bool(np.all(abs(axes@(self.mid-other.mid))<=span+G))
    def intersect(self,p,d,front=False):
        x,y,z=self.axes
        cos=dot(d,z)
        dist=dot(self.c-p,z)
        with np.errstate(divide='ignore',invalid='ignore'):
            t=dist/np.where(abs(cos)>1e-10,cos,np.nan)
            ok=(t>EPS)&(cos>0 if front else True)
            ok&=abs(dot(p-self.c,x)+t*dot(d,x))<=A
            ok&=abs(dot(p-self.c,y)+t*dot(d,y))<=B
        return np.where(ok,t,np.inf)
    def housing_t(self,p,d):
        # Intersection with the opaque backing to either side, first point.
        entry=np.full(len(d),-np.inf);exit=np.full(len(d),np.inf)
        for a,h in zip(self.axes,self.half):
            k=dot(d,a);b=dot(self.mid-p,a)
            inv=1/np.where(abs(k)<1e-15,1e-15,k)
            u,v=(b-h)*inv,(b+h)*inv
            entry=np.maximum(entry,np.minimum(u,v))
            exit=np.minimum(exit,np.maximum(u,v))
        return np.where((exit>=entry)&(entry>EPS),entry,np.inf)
    def collide(self,tri):
        # Exact triangle vs locally expanded OBB by separating axes.
        h=self.half+G
        t=(tri-self.mid)@self.axes.T
        t=t[np.all((t.min(1)<=h)&(t.max(1)>=-h),1)]
        if not len(t):return False
        sides=np.roll(t,1,axis=1)-t
        tests=[np.cross(sides[:,0],sides[:,1])]
        tests.extend(np.cross(sides[:,i],e) for i in range(3) for e in np.eye(3))
        ok=np.ones(len(t),bool)
        for test in tests:
            vals=np.einsum('ijk,ik->ij',t,test)
            hi=abs(test)@h
            ok&=(vals.min(1)<=hi)&(vals.max(1)>=-hi)
        return bool(ok.any())

@lru_cache(None)
def cad():
    v,t,labels,files=assembly()
    if len(files)<10:raise RuntimeError('Missing mode A CAD meshes')
    return Scene(v,t),v[t],files

def hardware(f):
    # Start just in front of the nominal front lens cap, not inside the body.
    rt=cad()[0]
    f['fixture_view']=rt.distance(C-.02*Z,f['d'])<f['slant']-.03
    f['fixture_t']=rt.distance(f['P'],f['l'])
    # An opaque circular load disk, directly under the object.
    z=f['l'][:,2]
    t=-f['P'][:,2]/np.where(z<0,z,-1e-12)
    inside=length(f['P'][:,:2]+t[:,None]*f['l'][:,:2])<=cfg['fallback_mount']['table_radius_mm']
    f['fixture_t']=np.minimum(f['fixture_t'],np.where(inside&(z<0)&(t>EPS),t,np.inf))

def access(s):
    why=[]
    if s.bottom()<cfg['floor']+G:why.append('below_deck')
    if s.housing_t(C,-Z[None])[0]<D:why.append('blocks_axis')
    if s.r<=R+G:why.append('sample')
    # Small camera clearance envelope, nominal front at C.
    if s.r < D+55 and np.linalg.norm(np.maximum(abs((C-s.mid)@s.axes.T)-s.half,0))<cfg['fallback_mount']['lens_radius_mm']+G:why.append('lens')
    return why

def masks(f,s):
    t=s.intersect(f['P'],f['l'],True)
    cam=s.housing_t(C,f['d'])<f['slant']
    return t,cam

def score_gain(arr):
    # Equal weight per shape; protect the worst exposed shape.
    return .6*min(arr)+.4*np.mean(arr)

def search(fs,out):
    poses=[Screen(b,p,r) for r in cfg['distance_candidates'] for b in cfg['trial_beta']
           for p in range(-180,180,cfg['phi_step'])]
    rec=[];pool={'bare':[],'v7':[],'retro':[]};cache={}
    for s in poses:
        bad=access(s)
        intersects=s.collide(cad()[1])
        info=dict(**s.record(),bottom=s.bottom(),reject='|'.join(bad),v7_collision=int(intersects))
        if not bad:
            if s.r==290:pool['bare'].append(s)
            if not intersects:pool['v7' if s.r==290 else 'retro'].append(s)
        for f in fs:
            t,cam=masks(f,s)
            ok=np.isfinite(t)&~cam&~f['self_block']
            real=ok&~f['fixture_view']&(t<f['fixture_t'])
            cache[s,f['name']]=(ok,real,cam)
            info[f['name']+'_pct']=100*ok.mean()
            info[f['name']+'_v7_pct']=100*real.mean()
        rec.append(info)
    savecsv(out/'candidates.csv',rec)
    plans={};log=[]
    for scenario,eligible in pool.items():
        print('eligible',scenario,len(eligible),flush=True)
        for fixed in [False,True]:
            seq=[];name=scenario+('_fixed' if fixed else '_move')
            prev=[np.zeros(len(f['u']),bool) for f in fs]
            views=[v.copy() for v in prev]
            for step in range(1,4):
                best=None
                for s in eligible:
                    if s in seq or (fixed and any(s.overlap(b) for b in seq)):continue
                    cov=[];blocked=[]
                    for f,x,y in zip(fs,prev,views):
                        ok,real,cam=cache[s,f['name']]
                        new=x|(ok if scenario=='bare' else real)
                        y=y|cam if fixed else y
                        cov.append(new&~y);blocked.append(y)
                    frac=[v.mean() for v in cov]
                    diff=[100*(x.mean()-y.mean()) for x,y in zip(cov,prev)]
                    key=(score_gain(frac),min(frac),np.mean(frac))
                    if best is None or key>best[0]:best=(key,s,cov,blocked,diff)
                if best is None or best[0][0]<=score_gain([v.mean() for v in prev])+1e-10:break
                key,s,prev,views,diff=best
                seq.append(s)
                log.append(dict(layout=name,step=step,pose=s.key,objective=key[0],
                                **{f['name']+'_gain_pp':v for f,v in zip(fs,diff)}))
                if step==1:plans[scenario+'_one']=seq[:]
                if not fixed:plans[scenario+'_move'+str(step)]=seq[:]
            if seq:plans[name]=seq
    savecsv(out/'greedy.csv',log)
    # Also compute sample-specific designs. These five different pieces of
    # hardware must not be pooled as a single rig.
    solo=[]
    for sc,eligible in pool.items():
        for f in fs:
            for fixed in [False,True]:
                seq=[];prev=np.zeros(len(f['u']),bool);views=prev.copy()
                for step in range(1,4):
                    best=None
                    for s in eligible:
                        if s in seq or (fixed and any(s.overlap(b) for b in seq)):continue
                        ok,real,cam=cache[s,f['name']]
                        view=views|cam if fixed else views
                        u=(prev|(ok if sc=='bare' else real))&~view
                        gain=int(u.sum())-int(prev.sum())
                        if gain>0 and (best is None or gain>best[0]):best=gain,s,u,view
                    if best is None:break
                    gain,s,prev,views=best
                    seq.append(s)
                    actual=screen_eval(f,seq,fixed,sc!='bare')[0]
                    solo.append(dict(scenario=sc,shape=f['name'],fixed=int(fixed),scale=f['scale'],step=step,
                                     estimated_gain_pp=100*gain/len(prev),checked_union_pct=100*np.mean(actual==0),**s.record()))
    savecsv(out/'per_shape_greedy.csv',solo)
    return plans

def screen_eval(f,seq,fixed,fixture,coords=None,tag=''):
    # Lighting, observation blockage and backing occlusion are evaluated per state.
    self_block=f['self_block']
    cam0=f['fixture_view'] if fixture else np.zeros(len(self_block),bool)
    device=f['fixture_t'] if fixture else np.inf
    states=[masks(f,s) for s in seq]
    if fixed:
        cam_all=np.logical_or.reduce([c for _,c in states])
        frontmost=np.minimum.reduce([s.housing_t(f['P'],f['l']) for s in seq])
    seen=np.zeros_like(self_block)
    chosen=np.full(len(seen),np.inf)
    why=np.ones(len(seen),np.uint8)
    why[self_block]=2
    transitions=[]
    for j,(t,cam) in enumerate(states):
        blocked=cam0|(cam_all if fixed else cam)
        in_face=np.isfinite(t)
        hidden=(t>frontmost+EPS) if fixed else np.zeros_like(seen)
        fixture_hit=(t>=device)&in_face
        for mask,reason in [(hidden&in_face,5),(fixture_hit,4),(blocked,3)]:
            why[mask&~self_block]=reason
        valid=in_face&~self_block&~hidden&~fixture_hit&~blocked
        if coords is not None:
            key=tag+'_'+str(j+1)
            coords[key+'_index']=np.flatnonzero(valid).astype('i4')
            coords[key+'_xy_mm']=((f['P'][valid]+t[valid,None]*f['l'][valid]-seq[j].c)@seq[j].axes[:2].T).astype('f4')
        transitions.append(dict(step=j+1,pose=seq[j].key,new=int((valid&~seen).sum()),
             repeat=int((valid&seen).sum()),view_occluded=int(blocked.sum()),
             other_panel=int((hidden&in_face).sum()),union=int((valid|seen).sum())))
        chosen[valid&~seen]=t[valid&~seen]
        seen|=valid
    why[seen]=0
    return why,chosen,transitions

def largest(f,mask):
    y,x=f['v'],f['u']
    canvas=np.zeros((y.max()-y.min()+1,x.max()-x.min()+1),bool)
    canvas[y-y.min(),x-x.min()]=mask
    labels,n=label(canvas,np.ones((3,3)))
    return int(np.bincount(labels.ravel())[1:].max()) if n else 0
