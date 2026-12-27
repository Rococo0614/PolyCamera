"""Exploratory branch for discontinuous parallel facets only. Does not read geometry or labels.
All constants fixed before scoring the four extra edge tests.
"""
from extension_rules import *
from edge_scenes import POSES,EDGE
from scipy.ndimage import gaussian_filter1d
def layers(g):
    if not g.flat:return None
    idx=np.where(g.clean)[0]
    if len(idx)<4:return None
    normal=normalize(np.median(g.a[idx,13:16],axis=0))
    h=(g.a[:,10:13]-C)@normal
    order=idx[np.argsort(h[idx])]
    levels=[ii for ii in np.split(order,np.where(np.diff(h[order])>1.)[0]+1)
            if len(ii)>=4 and len(np.unique(g.frame[ii]))>=2]
    if not levels:return None
    z=np.array([np.median(h[ii]) for ii in levels])
    return levels,z,normal@np.stack([X,Y,Z]).T
def votes(im):
    # Oriented edge counts. Cap each pixel so a dark background square cannot
    # outweigh a long faint seam by contrast alone. Penalize periodic votes.
    gray=cv2.GaussianBlur(im.astype('float32'),(7,7),1.15)
    dx=cv2.Sobel(gray,cv2.CV_32F,1,0)/8
    dy=cv2.Sobel(gray,cv2.CV_32F,0,1)/8
    mag=np.hypot(dx,dy)
    y,x=np.where(mag>1.)
    e=np.c_[dx[y,x],dy[y,x]]/mag[y,x,None]
    w=np.clip(mag[y,x]/3.,0.,1.)
    out=[]
    for deg in np.arange(0.,180.,.5):
        axis=np.array([np.cos(np.deg2rad(deg)),np.sin(np.deg2rad(deg))])
        keep=abs(e[:,0]*axis[0]+e[:,1]*axis[1])>.97
        rho=np.round(x[keep]*axis[0]+y[keep]*axis[1]).astype(int)+900
        v=gaussian_filter1d(np.bincount(rho,weights=w[keep],minlength=1801),1.25)
        v/=1.+np.sum(v)/4500.
        out.append((axis,v))
    return out
def render(g,facets,im=None):
    groups,z,n=facets
    xy=(g.p-[632.5,432.5])/2
    offsets=(uv-[632.5,432.5])/2
    centers=np.array([np.median(xy[ii],0) for ii in groups])
    depth=z[:,None,None]/np.minimum(-.15,V@n)
    edge_support=[];segment=np.zeros((W,W),int)
    table=votes(im) if im is not None and len(groups)>1 else []
    for j in range(1,len(groups)):
        delta=centers[j]-centers[j-1];d=normalize(delta)
        before=xy[np.concatenate(groups[:j])];after=xy[np.concatenate(groups[j:])]
        best=0.;a=d;b=d@((centers[j]+centers[j-1])*.5)
        for axis,v in table:
            dot=axis@d
            if abs(dot)<.45:continue
            direction=axis*np.sign(dot)
            l=np.max(before@direction)-1.
            r=np.min(after@direction)+1.
            if r<=l:continue
            lo=int(np.ceil(l))+900;hi=int(np.floor(r))+901
            if lo>=hi:continue
            weights=v if dot>0 else v[::-1]
            k=lo+int(np.argmax(weights[lo:hi]))
            strength=weights[k]*(.6+.4*abs(dot))
            if strength>best and strength>14:
                best=strength;a=direction;b=k-900.
        segment+=(offsets@a>=b)
        edge_support.append([*a,b,best])
    return np.take_along_axis(depth,segment[None],axis=0)[0],np.asarray(edge_support)
def process(s):
    g=Geometry(*raw_points(s))
    facets=layers(g)
    d=EDGE/'pred'/s;d.mkdir(exist_ok=True,parents=True)
    for m in ['plain','grid']:
        res,gate,_,_=g.run(image_depth(s,m))
        stage=secondary(g,gate['rgb10'],gate['median10'],res['pre10'],res['hybrid'])
        fused=stage['anchor_tangent']
        status=dict(ngroups=0,accepted=stage['accepted'],offsets=np.array([]),lines=np.empty((0,4)))
        plain=edge=fused
        if facets is not None:
            ii,z,n=facets
            im=cv2.imread(str(from_rgb(s,m)[0]/s/(m+'.png')),0)
            plain,_=render(g,facets)
            edge,lines=render(g,facets,im)
            status=dict(ngroups=len(ii),accepted=np.isin(np.arange(len(g.p)),np.concatenate(ii)),offsets=z,lines=lines)
        np.savez_compressed(d/(m+'.npz'),baseline=fused,flux=stage['blend_flux'],bisector=plain,edge=edge,
              uv=g.p,ranges=g.a[:,9],**status)
if __name__=='__main__':
    for s in (sys.argv[1:] or list(POSES)):process(s)
