"""Forward rendering only. Sample camera etendue for each nonblack region
of an independent Speos radiance image. All specular orders allowed by
the impact budget are tested for intersection with the union of disks.
No emitter index, path order, direction or depth is exported to the decoder.
"""
from design import *
from scipy.spatial import cKDTree
from scipy.ndimage import maximum_filter
from layout import O,R
import time
def launch(folder,frame,xy,h,k):
    file=folder/f'LED{frame:03}'/'Radiance.xmp'
    start=time.monotonic()
    while not file.exists() or not file.stat().st_size:
        if time.monotonic()-start>380: raise TimeoutError(file)
        time.sleep(1)
    m=native.Xmp(file)
    mask=list(m.planes(True))[1][::-1]>0
    v,u=np.nonzero(maximum_filter(mask,size=5))
    tree=cKDTree(xy)
    path=folder/f'input{k}'/f'LED{frame:03}.ray'
    path.parent.mkdir(exist_ok=True)
    totals=np.zeros(12,int)
    # Uniform sampling in the tangent (image) plane. No analytical flux or
    # polarization is assigned to any reflection order. Speos models both.
    d=(np.arange(k)+.5)/k-.5
    du,dv=np.meshgrid(d,d)
    with path.open('xb') as f:
        np.array([1., *([2.2]*5),679.6],dtype='<f4').tofile(f)
        for first in range(0,len(u),350):
            sl=slice(first,first+350)
            x=(u[sl,None]+du.ravel()-(m.w-1)/2).ravel()
            y=(-(v[sl,None]+dv.ravel()-(m.h-1)/2)).ravel()
            r=np.hypot(x,y)
            view=np.arctan2(r,F)
            si=350*np.sin(view)/R
            good=si<1
            x,y,view,r,si=(a[good] for a in (x,y,view,r,si))
            ex=x/r;ey=y/r
            inc=np.arcsin(si)
            bend=np.pi-2*np.arcsin(si/N)
            # Angles measured from +Zc in the meridian of this sub-pixel.
            # Angular momentum in air implies signed line offset R*sin(i).
            for p in range(12):
                a=2*inc-view+p*bend
                c=np.cos(a);s=np.sin(a)
                b=(h*s-R*si)/c
                ids=np.flatnonzero((c>0)&(abs(b)<145)&(abs(b)>31))
                if not len(ids):continue
                rxy=np.c_[ex[ids]*b[ids],ey[ids]*b[ids]]
                dist,_=tree.query(rxy,distance_upper_bound=.5)
                ok=dist<.5
                j=ids[ok]
                if not len(j):continue
                totals[p]+=len(j)
                axis=ex[j,None]*X+ey[j,None]*Y
                direction=-s[j,None]*axis-c[j,None]*Z
                data=np.empty((len(j),2,13),dtype='<f4')
                data[:,:,:3]=world(rxy[ok],h)[:,None,:]
                data[:,:,3:6]=direction[:,None,:]
                data[:,:,6:8]=[550.,1.]
                data[:,:,8:11]=unit(np.cross(direction,X))[:,None,:]
                data[:,:,11]=1.
                data[:,:,12]=[0.,1.]
                data.tofile(f)
    assert path.stat().st_size==28+2*totals.sum()*52
    info=dict(frame=frame,roi_pixels=len(u),directions=int(totals.sum()),samples_per_axis=k,
              attempted_by_order=totals.tolist())
    print(info,flush=True)
    path.with_suffix('.json').write_text(json.dumps(info,indent=2))
if __name__=='__main__':
    folder=Path(sys.argv[1])
    cfg=json.loads((folder/'settings.json').read_text())
    for frame,xy in enumerate(panel(cfg['kind'],cfg['h'],cfg['n']),1):
        launch(folder,frame,xy,cfg['h'],int(sys.argv[2]))
