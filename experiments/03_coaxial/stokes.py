"""Direct Speos calculation of camera-side Stokes maps, all disks together."""
from design import *
from render import settings
import targeted as t
import time
original=t.setup
def setup(proj,*args,**kw):
    src,det,sim=original(proj,*args,**kw)
    # Opaque annulus at C. Pass the narrow bundles intersecting the pinhole.
    rim=proj.root_part.create_body(name="Pinhole").commit()
    face=rim.create_face(name="BlackStop")
    n=128
    a=(np.arange(n)*2*np.pi/n)[:,None]
    b=np.cos(a)*X+np.sin(a)*Y
    xyz=C+np.vstack([.5*b,500*b])
    tri=np.array([v for i in range(n) for j in [(i+1)%n] for v in [(i,i+n,j+n),(i,j+n,j)]])
    face.vertices=xyz.ravel().tolist()
    face.facets=tri.ravel().tolist()
    face.normals=np.tile(Z,(2*n,1)).ravel().tolist()
    face.commit()
    black=proj.create_optical_property(name="Black")
    black.set_volume_opaque()
    black.set_surface_mirror().reflectance=0.
    black.geometries=[rim]
    black.commit()
    det.axis_system=np.r_[C+F*Z,-X,Y,-Z].tolist()
    det.integration_direction=(-Z).tolist()
    d=det.dimensions
    d.x_start=d.y_start=-592.
    d.x_end=d.y_end=592.
    d.x_sampling=d.y_sampling=1184
    det.commit()
    return src,det,sim
def run(folder,k,tag,ids):
    args=settings()
    args.out=folder/tag
    t.setup=setup
    def cases():
        for i in ids:
            p=folder/f'input{k}'/f'LED{i:03}.ray'
            start=time.monotonic()
            while not p.with_suffix('.json').exists():
                if time.monotonic()-start>150:raise TimeoutError(p)
                time.sleep(1)
            nr=(p.stat().st_size-28)//52
            assert nr==2*json.loads(p.with_suffix('.json').read_text())['directions']
            yield i,p,nr
            if (args.out/f'LED{i:03}'/'Entrance.ray').stat().st_size<=28:
                raise RuntimeError('No polarized rays captured')
    t.solve(args,cases())
if __name__=='__main__':
    run(Path(sys.argv[1]).resolve(),int(sys.argv[2]),sys.argv[3],list(map(int,sys.argv[4:])) or range(1,11))
