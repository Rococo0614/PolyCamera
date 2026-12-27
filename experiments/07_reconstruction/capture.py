"""Forward model only. Same fixed pinhole, isotropic n=1.49 for all bands."""
from pathlib import Path
import sys,json
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent/'06_freeform'))
from forward import tr, np, op, F, X,Y,Z,C,O,N,tree,norm,unit,paths,lo,W,stretch, PAT
import cv2
names=['plate','sphere','cylinder','step','free','fish']
lights=['studio','tiles','shift']
def fish():
    from skimage.measure import marching_cubes
    from scipy.ndimage import map_coordinates
    step=.48
    mi=np.array([-43.,-32.,-21.])
    x,y,z=np.ogrid[-43:44:step,-32:33:step,-21:22:step]
    def blob(x0,y0,z0,a,b,c,t=0):
        h=np.deg2rad(t)
        return (np.sqrt((((x-x0)*np.cos(h)+(y-y0)*np.sin(h))/a)**2+
            ((-(x-x0)*np.sin(h)+(y-y0)*np.cos(h))/b)**2+((z-z0)/c)**2)-1)*min(a,b,c)
    d=blob(-6,0,0,30,17,12)
    for spec,k in [((22,0,0,10,6,5),3),((30,7,0,15,6,3,57),2.2),
            ((30,-7,0,15,6,3,-57),2.2),((1,16,0,14,6,3,34),2.8),
            ((0,-15,0,12,5,3,-29),2.4),((-1,-5,11,12,5,2.6,-35),2.),
            ((-1,-5,-11,12,5,2.6,-35),2.),((-22,5,9,3.,3.,2.),.8),
            ((-22,5,-9,3.,3.,2.),.8)]:
        e=blob(*spec)
        d=np.minimum(d,e)-.25/k*np.maximum(0,k-abs(d-e))**2
    v,t,_,_=marching_cubes(d,0,allow_degenerate=False)
    n=unit(np.stack([map_coordinates(g,v.T,order=1) for g in np.gradient(d)],1))
    R=np.stack([X,Y,Z])
    return O+(mi+v.astype(float)*step)@R,t,n@R
def sample(name):
    body=tr.Body.__new__(tr.Body)
    v,t,n=fish() if name=='fish' else tr.solid(name)
    a,b,c=v[t].transpose(1,0,2)
    bad=np.sum(np.cross(b-a,c-a)*n[t].mean(1),1)<0
    t[bad]=t[bad,::-1]
    body.v,body.t,body.n=v,t,n
    body.mesh=tr.meshes.Scene(v,t)
    return body
def light(p,k,mode):
    # Soft boxes, an unpolarised wall 140 mm behind object, weak rim light.
    x,y,z=k@X,k@Y,k@Z
    wall=(p-C)+k*((-490-(p-C)@Z)/np.minimum(-.0001,z))[:,None]
    u,v=wall@X,wall@Y
    def panel(x0,y0,a,b):
        return np.exp(-np.minimum(70,((x-x0)/a)**8+((y-y0)/b)**8))
    env=(.065+.035*y)[:,None]*[.78,.91,1.]+(2.4*panel(-.52,.42,.14,.53))[:,None]*[.8,.94,1.]
    env+=(1.8*panel(.72,.08,.075,.63))[:,None]*[1.,.84,.65]
    env+=(1.65*panel(0,.84,.64,.055))[:,None]*[1.,1.,1.]
    w=np.clip(.37+.0013*v,.22,.57)[:,None]*[.84,.93,1.]
    if mode!='studio':
        i=(mode=='shift')
        check=np.tanh(6*np.sin(np.pi*(u+3+7*i)/14))*np.tanh(6*np.sin(np.pi*(v+4+5*i)/14))
        w=w*(1.+check[:,None]*[.48,.34,.17])
    return np.where((z<-.52)[:,None],w,env)
def to8(rgb):
    c=np.clip(rgb,0,1)
    return np.round(255*np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)).astype(np.uint8)
def image(path,im):
    cv2.imwrite(str(path),to8(im)[:,:,::-1])
def camera(st,d,key):
    I,Q,U=st.transpose(3,0,1,2)
    ang=np.stack([I+Q,I+U,I-Q,I-U])*.5
    rgb=ang.sum(0)/2
    assert np.allclose(rgb,I,atol=3e-6) and ang.min()>-1.e-5
    np.savez_compressed(d/(key+'_raw.npz'),analyzers=ang)
    image(d/(key+'.png'),rgb)
def passive(name):
    d=BASE/'passive'/name
    d.mkdir(exist_ok=True,parents=True)
    body=sample(name)
    w=W//2
    uv=np.indices((w,w))[::-1].reshape(2,-1).T*2+lo+.5
    depth=np.full(len(uv),np.nan)
    rgbst={m:np.zeros((len(uv),3,3),'f4') for m in lights}
    stats=dict(tir=0,failed_intersections=0,truncated_weight=0.,reblocked=0)
    for b in range(0,len(uv),40000):
        k=op.sight(uv[b:b+40000])
        g=paths(body,k,stats)
        j,p,n=next(g)
        depth[j+b]=(p-C)@(-Z)
        empty=np.ones(len(k),bool);empty[j]=False
        for m in lights:rgbst[m][np.flatnonzero(empty)+b,:,0]=light(C,k[empty],m)
        for order,ix,p,r,st in g:
            clear=body.mesh.distance(p+.001*r,r)>1000
            stats['reblocked']+=int((~clear).sum())
            for m in lights:
                rgbst[m][b+ix[clear]]+=light(p[clear],r[clear],m)[:,:,None]*st[clear,None,:]
    for m in lights:
        camera(rgbst[m].reshape(w,w,3,3),d,m)
        image(d.parent/(m+'_empty.png'),light(C,op.sight(uv),m).reshape(w,w,3))
    ref=BASE/'score_only';ref.mkdir(exist_ok=True)
    np.savez_compressed(ref/(name+'.npz'),z=depth.reshape(w,w),uv=uv)
    (ref/(name+'.json')).write_text(json.dumps(stats,indent=2))
    print(name,len(body.v),np.nanmin(depth),np.nanmax(depth),stats,flush=True)
if __name__=='__main__':
    for s in sys.argv[1:] or names:passive(s)
