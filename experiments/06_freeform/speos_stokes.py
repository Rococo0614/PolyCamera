"""Native Stokes and received rays on 192px camera region. Reuse experimental pinhole."""
from pathlib import Path
import sys
import numpy as np
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'03_coaxial'))
import stokes as s
def build(project,levels):
    m=np.load(folder/'part.npz')
    b=project.create_root_part().commit().create_body(name='Freeform').commit()
    face=b.create_face(name='Outer')
    face.vertices=m['v'].ravel().tolist()
    face.facets=m['t'].ravel().tolist()
    face.normals=m['n'].ravel().tolist()
    face.commit()
    mat=project.create_optical_property(name='PMMA149')
    mat.set_surface_opticalpolished()
    vop=mat.set_volume_optic()
    vop.index=1.49;vop.absorption=0.;vop.constringence=None
    mat.geometries=[b];mat.commit()
    return b
base=s.setup
def setup(*a,**kw):
    src,det,sim=base(*a,**kw)
    d=det.dimensions
    d.x_start=d.y_start=-96.
    d.x_end=d.y_end=96.
    d.x_sampling=d.y_sampling=192
    det.commit()
    return src,det,sim
if __name__=='__main__':
    s.setup=setup
    s.t.build_sphere=build
    for name in 'AB':
        folder=here/sys.argv[1]/name
        s.run(folder,int(sys.argv[3]) if len(sys.argv)>3 else 10,sys.argv[2],list(range(1,11)))
