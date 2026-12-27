"""Forward only. Eight new tests without changing receiver, source or material."""
from inventory import *
import capture as cap
import numpy as np
from scipy.spatial.transform import Rotation
from scipy.ndimage import map_coordinates
from skimage.measure import marching_cubes
from capture import X,Y,Z,O,tr,unit
axes=np.stack([X,Y,Z])
# Original solid, scale factors on its local axes, rotation in degrees, centre offset in mm.
poses={
 'turnfish':('fish',(.91,.91,.91),(7,-13,18),(2,-2,-6)),
 'tiltstep':('step',(.86,.90,.90),(4,7,-11),(-2,-1,-5)),
 'tiltplate':('plate',(.85,.85,1.25),(7,-9,12),(1,0,5)),
 'turnedfree':('free',(.91,.91,.91),(15,-24,9),(4,-1,6)),
 'egg':('sphere',(.75,.88,.53),(-10,19,-18),(-6,2,7)),
 'bunny':('bunny',(1.,1.,1.),(0,16,-5),(1,-1,0)),
 'ring':('ring',(1.,1.,1.),(-18,-16,14),(0,1,-7)),
 'ripple':('ripple',(1.,1.,1.),(-2,4,5),(2,0,-1))
}
original=cap.sample
def bunny():
    # Continuous solid defined by smooth unions of ellipsoids, no painted marks.
    step=.47
    low=np.array([-30.,-41.,-23.])
    x,y,z=np.ogrid[-30:31:step,-41:41:step,-23:24:step]
    def ell(x0,y0,z0,a,b,c,theta):
        t=np.deg2rad(theta);s,h=np.sin(t),np.cos(t)
        return (np.sqrt((((x-x0)*h+(y-y0)*s)/a)**2+((-(x-x0)*s+(y-y0)*h)/b)**2+((z-z0)/c)**2)-1.)*min(a,b,c)
    d=ell(0,-14,-2,17.5,19,14,0)
    for spec,k in [((0,6,2,16,14,13,0),3),((-9,24,0,5,15,4,13),2),((9,24,0,5,14,4,-17),2),
            ((-11,-30,5,9,6,11,2),2),((11,-30,5,9,6,11,-2),2),((-15,-12,6,5,11,5,-26),1.6),
            ((15,-12,6,5,11,5,26),1.6),((0,2,14,6,4.2,4,0),1.1),((0,4,17,2,1.7,1.4,0),.6),
            ((-20,-22,-7,6.4,6.4,6.4,0),1.4)]:
        e=ell(*spec)
        d=np.minimum(d,e)-.25/k*np.maximum(0,k-abs(d-e))**2
    v,t,_,_=marching_cubes(d,0,allow_degenerate=False)
    n=unit(np.stack([map_coordinates(g,v.T,order=1) for g in np.gradient(d)],1))
    return low+v.astype(float)*step,t,n
def ring():
    a,b=np.indices((384,128))
    u=a.ravel()*2*np.pi/384;v=b.ravel()*2*np.pi/128
    ringR,tube=25.,10.
    n=np.c_[np.cos(u)*np.cos(v),np.sin(u)*np.cos(v),np.sin(v)]
    x=ringR*np.c_[np.cos(u),np.sin(u),np.zeros(len(u))]+tube*n
    i=np.arange(len(u));j=(i+128)%len(i);k=(i//128)*128+(i+1)%128
    t=np.vstack([np.c_[i,j,k],np.c_[k,j,(k+128)%len(i)]])
    return x,t,n
def ripple():
    # Continuous height field, back plane and four faceted walls with sharp seams.
    w,h=193,161
    y,x=np.mgrid[-31:31:complex(h),-36:36:complex(w)]
    z=6+4.8*np.sin(x*.16+.24)*np.cos(y*.126)+1.8*np.sin(.14*y+.075*x)
    dy,dx=np.gradient(z,62/(h-1),72/(w-1),edge_order=2)
    top=np.c_[x.ravel(),y.ravel(),z.ravel()]
    low=top.copy();low[:,2]=-7.5
    normal=unit(np.c_[-dx.ravel(),-dy.ravel(),np.ones(w*h)])
    v=[top,low];n=[normal,np.tile([0,0,-1.],(w*h,1))]
    ids=np.arange(w*h).reshape(h,w)
    i=ids[:-1,:-1].ravel()
    t=np.vstack([np.c_[i,i+1,i+w],np.c_[i+1,i+1+w,i+w]])
    faces=[t,t+w*h]
    for edge,ax in [(ids[0],[0,-1,0]),(ids[-1],[0,1,0]),(ids[:,0],[-1,0,0]),(ids[:,-1],[1,0,0])]:
        ix=sum(map(len,v))+np.arange(len(edge)-1)
        j=ix+len(edge)
        faces.extend([np.c_[ix,ix+1,j],np.c_[ix+1,j,j+1]])
        v.extend([top[edge],low[edge]]);n.append(np.tile(ax,(len(edge)*2,1)))
    return np.vstack(v),np.vstack(faces),np.vstack(n)
def steps():
    v=[];t=[];n=[]
    def face(a,b,c,d,normal):
        k=len(v);v.extend([a,b,c,d]);n.extend([normal]*4)
        t.extend([[k,k+1,k+2],[k,k+2,k+3]])
    for i in range(3):
        x0=-39+i*26;x1=x0+26
        for z,sign in [(-8,-1),(8*i,1)]:
            face((x0,-34,z),(x0,34,z),(x1,34,z),(x1,-34,z),(0,0,sign))
        for j in range(i+1):
            z0=8*(j-1);z1=z0+8
            for y,sign in [(-34,-1),(34,1)]:
                face((x0,y,z0),(x1,y,z0),(x1,y,z1),(x0,y,z1),(0,sign,0))
            if j==i:face((x0,-34,z0),(x0,34,z0),(x0,34,z1),(x0,-34,z1),(-1,0,0))
            if i==2:face((x1,-34,z0),(x1,34,z0),(x1,34,z1),(x1,-34,z1),(1,0,0))
    return np.array(v),np.array(t),np.array(n)
def sample(name):
    key,scale,ang,pos=poses[name]
    if key=='step':v,t,n=steps()
    elif key in ('ring','bunny','ripple'):v,t,n=globals()[key]()
    else:
        src=original(key)
        v,t,n=(src.v-O)@axes.T,src.t.copy(),src.n@axes.T
    R=Rotation.from_euler('xyz',ang,degrees=True).as_matrix().T
    v=O+((v*scale)@R+pos)@axes
    n=unit(n/scale)@R@axes
    a,b,c=v[t].transpose(1,0,2)
    prod=np.sum(np.cross(b-a,c-a)*n[t].mean(1),1)
    assert np.isfinite(v).all() and np.isfinite(n).all() and np.all(abs(prod)>1.e-14)
    t[prod<0]=t[prod<0,::-1]
    # Mesh incidence after welding coincident hard-edge vertices.
    _,ii=np.unique(np.round(v,8),axis=0,return_inverse=True)
    k=ii[t]
    edge=np.stack([k,np.roll(k,-1,axis=1)],axis=-1).reshape(-1,2)
    assert (np.unique(np.sort(edge,axis=1),axis=0,return_counts=True)[1]==2).all(),name
    assert len(np.unique(edge,axis=0))==len(edge),name
    ob=tr.Body.__new__(tr.Body);ob.v,ob.t,ob.n=v,t,n
    ob.mesh=tr.meshes.Scene(v,t)
    return ob
if __name__=='__main__':
    import emit
    mode=sys.argv[1]
    emit.BASE=cap.BASE=BASE
    emit.sample=cap.sample=sample
    for s in sys.argv[2:] or HOLD:
        if mode=='inspect':
            ob=sample(s);print(s,len(ob.v),len(ob.t),flush=True)
        if mode=='emit' and not (BASE/'native'/s/'done.json').exists():emit.active(s)
        if mode=='passive' and not (BASE/'score_only'/(s+'.npz')).exists():cap.passive(s)
