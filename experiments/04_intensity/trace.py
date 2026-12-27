"""Independent limited-path optical renderer. No CAD goes into the decoder."""
from common import *
import meshes
from geometry import O,project
def solid(name):
    if name in ['sphere','free']:
        return meshes.build(name,512)
    if name=='cylinder':
        # Cylinder axis along camera Y. Lateral face normal is radial.
        n=512
        a=np.arange(n)*2*np.pi/n
        outward=np.cos(a[:,None])*X+np.sin(a[:,None])*Z
        vert=np.vstack([O+32*outward+h*Y for h in (-38,38)])
        i=np.arange(n);j=(i+1)%n
        tri=np.vstack([np.c_[i,i+n,j],np.c_[j,i+n,j+n]])
        normals=np.vstack([outward,outward])
        for h,sign in [(-38,-1),(38,1)]:
            first=len(vert)
            vert=np.vstack([vert,O+h*Y,O+h*Y+32*outward])
            normals=np.vstack([normals,np.tile(sign*Y,(n+1,1))])
            fan=np.c_[i*0+first,i+1+first,j+1+first]
            tri=np.vstack([tri,fan])
        return vert,tri,normals
    # Camera-facing solid extruded along Y. Duplicate edges keep sharp faces.
    edges=[-39,39] if name=='plate' else [-39,-13,13,39]
    z=[4] if name=='plate' else [0,8,16]
    verts=[];tris=[];normals=[]
    def quad(pts,n):
        k=len(verts)
        verts.extend(O+x*X+y*Y+w*Z for x,y,w in pts)
        tris.extend([(k,k+1,k+2),(k,k+2,k+3)])
        normals.extend([n]*4)
    bot=-4 if name=='plate' else -8
    for j,(a,b,g) in enumerate(zip(edges,edges[1:],z)):
        quad([(a,-34,g),(b,-34,g),(b,34,g),(a,34,g)],Z)
        for y in [-34,34]:
            quad([(a,y,bot),(b,y,bot),(b,y,g),(a,y,g)],Y*np.sign(y))
        low=bot if j==0 else z[j-1]
        quad([(a,-34,low),(a,34,low),(a,34,g),(a,-34,g)],-X)
    quad([(-39,-34,bot),(39,-34,bot),(39,34,bot),(-39,34,bot)],-Z)
    quad([(39,-34,bot),(39,34,bot),(39,34,z[-1]),(39,-34,z[-1])],X)
    return np.array(verts),np.array(tris),np.array(normals)
class Body:
    def __init__(self,name):
        self.v,self.t,self.n=solid(name)
        self.mesh=meshes.Scene(self.v,self.t)
    def cast(self,p,k):
        ray=self.mesh.cast(p,k)
        j=np.flatnonzero(ray['primID']>=0)
        hit=self.t[ray['primID'][j]]
        a,b,c=self.v[hit].transpose(1,0,2)
        ab=b-a;ac=c-a
        fn=np.cross(ab,ac)
        pp=np.broadcast_to(p,k.shape)[j]
        dist=dot(a-pp,fn)/dot(k[j],fn)
        q=pp+stretch(dist)*k[j]
        u=dot(np.cross(q-a,ac),fn)/dot(fn,fn)
        v=dot(np.cross(ab,q-a),fn)/dot(fn,fn)
        n=unit(np.einsum('ni,nij->nj',np.c_[1-u-v,u,v],self.n[hit]))
        return j,q,n
def axes(k):
    s=k-Z
    return [a-2*stretch(dot(s,a)/dot(s,s))*s for a in (X,Y)]
def fres(c,n):
    ci=np.clip(c,0,1)
    ct=np.sqrt(np.maximum(0,1-(1-ci*ci)/(n*n)))
    rs=(ci-n*ct)/(ci+n*ct+1.e-16)
    rp=(n*ci-ct)/(n*ci+ct+1.e-16)
    return rs,rp,ct
def area(path,p,k):
    z=dot(k,Z)
    d=(100-dot(p-O,Z))/np.maximum(z,1e-10)
    q=p+stretch(d)*k-O
    xy=np.c_[q@X,q@Y]
    ok=(z>0)&(d>0)&(abs(xy[:,0])<=120)&(abs(xy[:,1])<=80)&(norm(xy)>=32)
    ids=np.flatnonzero(ok)
    if len(ids):
        ids=ids[path.mesh.distance(p[ids],k[ids])>d[ids]]
    return ids,xy[ids]
def outer(a,b):return a[:,:,None]*b[:,None,:]
def boundary(k,q,s,coef):
    a,b=coef
    return outer(s*stretch(a),s)+outer(np.cross(q,s)*stretch(b),np.cross(k,s))
def trans(k,n,c,ct,m):
    return unit((k+stretch(c)*n)/m-stretch(ct)*n)
def rays(body,k):
    j,p,n=body.cast(C,k)
    k=k[j];c=-dot(k,n)
    A,B=axes(k)
    s=unit(np.cross(k,n))
    r=k+2*stretch(c)*n
    rs,rp,ct=fres(c,N)
    # Reverse Stokes by evaluating transmission for the two transverse camera axes.
    front,xy=area(body,p,r)
    valid=c[front]>0
    front,xy=front[valid],xy[valid]
    ids=j[front]
    I=(rs*rs+rp*rp)*.5
    pol=(rs*rs-rp*rp)*.5
    sa=dot(s,A);sb=dot(s,B)
    frontst=np.c_[I,pol*(sa*sa-sb*sb),pol*(2*sa*sb)]
    yield j,p,n,ids,xy,frontst[front]
    # Two transmissions and one internal reflection. Total internal reflection
    # at the middle surface is omitted, not approximated by a perfect mirror.
    k1=trans(k,n,c,ct,N)
    i,p1,n1=body.cast(p+.002*k1,k1)
    c1=dot(k1[i],n1)
    ok=(c1>np.sqrt(1-1/N**2))&(c[i]>0)
    i,p1,n1,c1=i[ok],p1[ok],n1[ok],c1[ok]
    k2=k1[i]-2*stretch(c1)*n1
    h,p2,n2=body.cast(p1+.002*k2,k2)
    c2=dot(k2[h],n2)
    ok=c2>np.sqrt(1-1/N**2)
    h,p2,n2,c2=h[ok],p2[ok],n2[ok],c2[ok]
    ts,tp,c3=fres(c2,1/N)
    k3=trans(k2[h],-n2,c2,c3,1/N)
    z,xy=area(body,p2,k3)
    l=h[z];m=i[l]
    first=boundary(k[m],k1[m],s[m],(np.sqrt(1-rs[m]**2),np.sqrt(1-rp[m]**2)))
    ss=unit(np.cross(k1[m],n1[l]))
    middle=boundary(k1[m],k2[l],ss,fres(c1[l],1/N)[:2])
    ss=unit(np.cross(k2[l],n2[z]))
    last=boundary(k2[l],k3[z],ss,(np.sqrt(1-ts[z]**2),np.sqrt(1-tp[z]**2)))
    result=last@middle@first@np.stack([A[m],B[m]],axis=-1)
    a,b=result.transpose(2,0,1)
    st=np.c_[.5*(dot(a,a)+dot(b,b)),.5*(dot(a,a)-dot(b,b)),dot(a,b)]
    yield j[m],xy,st
def render(name):
    body=Body(name)
    folder=D/name
    folder.mkdir(exist_ok=True)
    tree=cKDTree(PAT.reshape(-1,2))
    edge=project(body.v)
    lo=np.floor(edge.min(0)-2).astype(int)
    hi=np.ceil(edge.max(0)+2).astype(int)
    v,u=np.mgrid[lo[1]:hi[1],lo[0]:hi[0]]
    u=u.ravel();v=v.ravel()
    visible=avail=blocked=0
    wide=np.zeros(len(u),'f4')
    # Full panel S0. Independent label images are written only for scoring.
    depth=np.full(len(u),np.nan,'f4')
    truth=[];sample=[]
    for start in range(0,len(u),50000):
        sel=slice(start,start+50000)
        k=op.sight(np.c_[u[sel],v[sel]])
        (j,p,n,a,xy,st),(b,y,t)=rays(body,k)
        clear=norm(np.c_[u[sel],v[sel]]-op.A0)*250/F<=32
        blocked+=int((~clear[j]).sum())
        visible+=len(j);avail+=int(clear[a].sum())
        depth[j+start]=norm(p-C)
        for order,ids,q,energy in [(0,a,xy,st),(1,b,y,t)]:
            allow=clear[ids]
            ids,q,energy=ids[allow],q[allow],energy[allow]
            wide[start+ids]+=energy[:,0]
            dis,idx=tree.query(q,distance_upper_bound=.5)
            good=dis<=.5
            jj=ids[good]+start
            sample.append(np.c_[u[jj],v[jj],idx[good]//30,energy[good]])
            truth.append(np.c_[u[jj],v[jj],idx[good],np.full(len(jj),order)])
    sh=(hi-lo)[::-1]
    # Merge contributions BEFORE exporting camera data, and remove source identity.
    obs=np.vstack(sample)
    key,inv=np.unique(obs[:,:3].astype(int),axis=0,return_inverse=True)
    values=np.zeros((len(key),3))
    np.add.at(values,inv,obs[:,3:])
    assert (norm(values[:,1:])<=values[:,0]+1e-8).all()
    np.savez_compressed(folder/'camera.npz',xyf=key,st=values,wide=wide.reshape(sh),lo=lo)
    np.savez_compressed(folder/'reference.npz',truth=np.vstack(truth).astype(int),depth=depth.reshape(sh),lo=lo,available=avail,visible=visible,blocked=blocked)
    print(name,visible,avail,avail/visible,len(obs),flush=True)
if __name__=='__main__':
    for shape in sys.argv[1:] or SHAPES:render(shape)
