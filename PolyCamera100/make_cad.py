"""Optional GUI fallback, regenerate with CadQuery 2.7. All distances mm."""
from pathlib import Path
import numpy as np
import cadquery as cq
from layout import O,R
def make(filename,lights):
    scene=cq.Assembly(name='PolyCamera')
    scene.add(cq.Workplane('XY').sphere(R).translate(tuple(O)),name='Sphere80')
    for lamp in lights:
        idx=int(lamp[0]);c=lamp[1:]
        # One standalone trimmed circular face. Its normal points from LED to the sphere.
        d=(O-c)/np.linalg.norm(O-c)
        disk=cq.Face.makeFromWires(cq.Wire.makeCircle(.5,cq.Vector(*c),cq.Vector(*d)))
        assert np.allclose(disk.normalAt().toTuple(),d)
        scene.add(disk,name=f'LED{idx:03d}')
    scene.export(str(filename))
    faces=cq.importers.importStep(str(filename)).faces().vals()
    assert len(faces)==len(lights)+1
    ds=[f for f in faces if f.geomType()=='PLANE']
    assert len(ds)==len(lights)
    for c in lights[:,1:]:
        f=min(ds,key=lambda f:np.linalg.norm(np.array(f.Center().toTuple())-c))
        assert np.linalg.norm(np.array(f.Center().toTuple())-c)<1e-6
        assert np.isclose(f.Area(),np.pi*.25)
        assert np.allclose(f.normalAt().toTuple(),(O-c)/np.linalg.norm(O-c))
if __name__=='__main__':
    root=Path(__file__).resolve().parent
    pos=np.loadtxt(root/'arc100.csv',delimiter=',',skiprows=1)
    make(root/'GUI_055.step',pos[[54]])
    make(root/'GUI_100.step',pos)
    print('STEP files reimported. All disk poses and areas passed.')
