"""Orthographic CAD views generated directly from OCCT solids. Requires VTK."""
from model import *
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_FACE,TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
import vtk
def poly(b):
    BRepMesh_IncrementalMesh(b,.18,False,.19,True).Perform()
    pts=vtk.vtkPoints();tri=vtk.vtkCellArray()
    e=TopExp_Explorer(b,TopAbs_FACE)
    while e.More():
        face=TopoDS.Face(e.Current());loc=TopLoc_Location()
        g=BRep_Tool.Triangulation_s(face,loc)
        if g:
            shift=pts.GetNumberOfPoints()-1
            for n in range(1,g.NbNodes()+1):
                q=g.Node(n).Transformed(loc.Transformation())
                pts.InsertNextPoint(*q.Coord())
            for n in range(1,g.NbTriangles()+1):
                inds=[g.Triangle(n).Value(i)+shift for i in [1,2,3]]
                if face.Orientation()==TopAbs_REVERSED:inds.reverse()
                tri.InsertNextCell(3,inds)
        e.Next()
    d=vtk.vtkPolyData();d.SetPoints(pts);d.SetPolys(tri)
    norm=vtk.vtkPolyDataNormals();norm.SetInputData(d);norm.SplittingOff();norm.ConsistencyOff();norm.ComputePointNormalsOn();norm.Update()
    return norm.GetOutput()
def mapping(b):
    m=vtk.vtkPolyDataMapper();m.SetInputData(poly(b));m.ScalarVisibilityOff();return m
colors={'A01':'#939fad','A02':'#A4B1C1','A03':'#77879B','A04':'#748D98','Zaber':'#303C53','B01':'#006A75','B02':'#0B6972','B03':'#CF8337','B04':'#34394C','B05':'#D79038','B06':'#7f94ac','camera':'#385881','lens':'#222737','pad':'#616666','sample':'#42a99c'}
def show(f,h,a,name,eye,ctr,half,width,height,mode='assembly',up=(0,0,1)):
    win=vtk.vtkRenderWindow();win.SetOffScreenRendering(1);win.SetSize(width,height);win.SetMultiSamples(4)
    ren=vtk.vtkRenderer();ren.SetBackground(1,1,1);win.AddRenderer(ren)
    for key,m in {**f,**h}.items():
        if key in f and mode=='head':continue
        if key in ['A02R'] and mode=='open':continue
        if key in ['A02R','A02L','A03'] and mode=='sim':continue
        ac=vtk.vtkActor();ac.SetMapper(m);pr=ac.GetProperty()
        color=next(v for k,v in colors.items() if key.startswith(k));pr.SetColor(*[int(color[i:i+2],16)/255 for i in [1,3,5]])
        pr.SetAmbient(.27);pr.SetDiffuse(.76);pr.SetSpecular(.17);pr.SetSpecularPower(25)
        if key=='sample':pr.SetOpacity(.67)
        if key in h:ac.RotateX(-a);ac.SetPosition(0,0,H)
        ren.AddActor(ac)
    cam=ren.GetActiveCamera();cam.SetPosition(*eye);cam.SetFocalPoint(*ctr);cam.SetViewUp(*up);cam.ParallelProjectionOn();cam.SetParallelScale(half)
    ren.ResetCameraClippingRange();win.Render();filt=vtk.vtkWindowToImageFilter();filt.SetInput(win);filt.ReadFrontBufferOff();filt.Update()
    w=vtk.vtkPNGWriter();w.SetFileName(str(views/(name+'.png')));w.SetInputConnection(filt.GetOutputPort());w.Write();win.Finalize()
if __name__=='__main__':
    fixed,head=build(False,False)
    sph=vtk.vtkSphereSource();sph.SetRadius(40);sph.SetCenter(0,0,H);sph.SetThetaResolution(80);sph.SetPhiResolution(80);sph.Update()
    f={k:mapping(b)for k,b in fixed.items()};h={k:mapping(b)for k,b in head.items()}
    f['sample']=vtk.vtkPolyDataMapper();f['sample'].SetInputConnection(sph.GetOutputPort())
    for a in angles:
        show(f,h,a,'open'+str(a),(1740,635,1000),(0,-132,236),409,1720,1580,'open')
        show(f,h,a,'side'+str(a),(2000,-48,370),(0,-132,256),342,1600,1510,'open')
    show(f,h,45,'frame',(760,920,890),(0,-131,248),430,1820,1800)
    show(f,h,0,'head',(611,620,450),(0,-213,102),185,1830,1270,'head')
    show(f,h,0,'bench',(1480,440,716),(0,-129,111),262,2090,1230,'sim')
    show(f,h,0,'headTop',(220,-664,1260),(0,-262,102),235,1680,1630,'head')
