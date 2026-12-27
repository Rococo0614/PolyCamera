"""Closed test meshes and v7 nominal assembly. Barycentric smooth normals."""
from geometry import *
from embreex.rtcore_scene import EmbreeScene
from embreex.mesh_construction import TriangleMesh
SHAPES=['plate','sphere','cylinder','pit','free']

class Scene:
    def __init__(self,v,t):
        self.v=v;self.t=t
        self.rt=EmbreeScene()
        self.mesh=TriangleMesh(self.rt,np.ascontiguousarray(v,'f4'),np.ascontiguousarray(t,'i4'))
    def cast(self,p,d):
        return self.rt.run(np.ascontiguousarray(np.broadcast_to(p,d.shape),'f4'),np.ascontiguousarray(d,'f4'),output=1)
    def distance(self,p,d):
        return self.cast(p+EPS*d,d)['tfar'].astype(float)+EPS

def lathe(profile,N):
    # Profile rows are radius,z,n_radial,n_z from top to bottom.
    a=np.arange(N)*2*np.pi/N
    x,y=np.cos(a),np.sin(a)
    v=[[0,0,profile[0][1]]];n=[[0,0,1]]
    for r,z,h,g in profile[1:-1]:
        v.extend(np.stack((r*x,r*y,x*0+z),-1))
        n.extend(np.stack((x*h,y*h,x*0+g),-1))
    end=len(v)
    v.append([0,0,profile[-1][1]]);n.append([0,0,-1])
    i=np.arange(N)+1;j=np.roll(i,-1)
    t=[np.stack((i*0,i,j),-1),np.stack((i*0+end,end-N+j-1,end-N+i-1),-1)]
    if end>1+N:
        a=np.arange(1,end-N)
        b=np.where(a%N==0,a-N+1,a+1)
        t.extend([np.stack((a,a+N,b),-1),np.stack((b,a+N,b+N),-1)])
    return np.array(v),np.vstack(t).astype('i4'),np.array(n)

def radial(q,kind):
    # Analytic normal of x(u)=r(u)u is parallel to u-grad_S(r)/r.
    if kind=='pit':
        depth,w=cfg['dimple_depth_scale']
        a=(R/w)**2
        z=dot(q,Z)
        r=R-depth*np.exp(-a*(1-z))
        grad=(a*(r-R))[:,None]*Z
    elif kind=='free':
        r0,amp,k=cfg['free_R_amp_wavenumber']
        u=dot(q,X)*k+.4;v=dot(q,Y)*k-.3
        r=r0+amp*np.cos(u)*np.cos(v)
        grad=-amp*k*((np.sin(u)*np.cos(v))[:,None]*X+(np.cos(u)*np.sin(v))[:,None]*Y)
    else:
        return O+R*q,q
    return O+r[:,None]*q,unit(q-(grad-dot(q,grad)[:,None]*q)/r[:,None])

def build(kind,N):
    if kind in ('plate','cylinder'):
        r,h,b=cfg['flat_R_H_fillet' if kind=='plate' else 'cylinder_R_H_fillet']
        profile=[(0,h,0,1)]
        for z,angles in [(h-b,np.linspace(np.pi/2,0,N//8+1)),(b,np.linspace(0,-np.pi/2,N//8+1))]:
            for a in angles:
                profile.append((r-b+b*np.cos(a),z+b*np.sin(a),np.cos(a),np.sin(a)))
        profile.append((0,0,0,-1))
        return lathe(profile,N)
    a=np.linspace(0,np.pi,N//2+1)
    verts,faces,_=lathe([(np.sin(x),np.cos(x),np.sin(x),np.cos(x)) for x in a],N)
    pts,normals=radial(verts,kind)
    return pts,faces,normals

def validate(v,t,n):
    edges=t[:,[0,1,1,2,2,0]].reshape(-1,2).astype('i8')
    key=edges[:,0]*len(v)+edges[:,1]
    rev=edges[:,1]*len(v)+edges[:,0]
    assert len(np.unique(key))==len(key) and np.array_equal(np.sort(key),np.sort(rev))
    a,b,c=v[t].transpose(1,0,2)
    assert np.all(dot(np.cross(b-a,c-a),n[t].sum(1))>0)
    assert np.max(abs(length(n)-1))<1e-9

def mesh_scene(name,scale,N,folder=None):
    verts,tri,norms=build(name,N)
    validate(verts,tri,norms)
    if folder:np.savez(folder/f'{name}_{N}.npz',P=verts,tri=tri,n=norms)
    scene=Scene(verts,tri)
    h,w=dims(scale)
    uv=project(verts,scale)
    x0,y0=np.floor(uv.min(0)-1).astype(int).clip(0)
    x1,y1=np.minimum(np.ceil(uv.max(0)+2).astype(int),[w,h])
    v,u=np.mgrid[y0:y1,x0:x1].reshape(2,-1).astype('i4')
    d=directions(u,v,scale)
    ray=scene.cast(C,d)
    valid=ray['primID']>=0
    d,u,v=d[valid],u[valid],v[valid]
    hit=tri[ray['primID'][valid]]
    # Refine the selected triangle in double precision (long thin cap triangles).
    va,vb,vc=(verts[hit[:,i]] for i in range(3))
    ab,ac=vb-va,vc-va
    face=np.cross(ab,ac)
    z=dot(va-C,face)/dot(d,face)
    p=C+z[:,None]*d
    a=dot(np.cross(p-va,ac),face)/dot(face,face)
    b=dot(np.cross(ab,p-va),face)/dot(face,face)
    bary=np.stack([1-a-b,a,b],axis=1)
    n=unit(np.einsum('ij,ijk->ik',bary,norms[hit]))
    f=surface(p,n,d)
    vis=(dot(n,d)<0)
    back=scene.distance(p,f['l'])
    # A smoothed ray pointing inside its own face is not a usable launch.
    invalid=(dot(f['l'],face)<=0)|~vis
    f.update(u=u,v=v,scale=scale,name=name,self_block=(back<f['tQ']-EPS)|invalid,
             rehit_mm=back,facet_invalid=invalid)
    return f

def regions(f):
    kind=f['name']
    steep=f['theta']>=cfg['steep_deg']
    d={'steep':steep}
    if kind=='pit':
        d['depression']=dot(unit(f['P']-O),Z)>np.cos(np.deg2rad(cfg['pit_deg']))
    if kind=='free':
        # Curvature signs from directional derivatives of the analytic normal.
        q=unit(f['P']-O);x=unit(np.cross(q,np.eye(3)[np.argmin(abs(q),axis=1)]));y=np.cross(q,x)
        grad=[]
        for a in (x,y):
            p1,n1=radial(unit(q+1e-4*a),kind)
            p2,n2=radial(unit(q-1e-4*a),kind)
            grad.append((p1-p2,n1-n2))
        (p1,n1),(p2,n2)=grad
        a,b,c=dot(p1,n1),dot(p1,n2),dot(p2,n2)
        saddle=a*c-b*b<0
        d.update(saddle=saddle,concave=(~saddle)&(a<0),convex=(~saddle)&(a>=0))
    return d

def assembly():
    # Mode A OBJ meshes already share W, whose origin coincides with specimen center.
    v=[];t=[];labels=[];files=[]
    for path in sorted((ROOT/'hardware/cad').glob('polycamera_v7_*.obj')):
        base=len(v)
        files.append(path.name)
        for line in path.read_text().splitlines():
            if line.startswith('g '):tag=line[2:]
            if line.startswith('v '):v.append([float(x) for x in line.split()[1:4]])
            if line.startswith('f '):
                a=[int(s.split('/')[0])+base-1 for s in line.split()[1:]]
                for i in range(1,len(a)-1):
                    t.append([a[0],a[i],a[i+1]]);labels.append(tag)
    v=O+np.array(v);t=np.array(t)
    return v,t,np.array(labels),files
