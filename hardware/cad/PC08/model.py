"""PC08 R1. Regenerate from PolyCamera/hardware/cad/PC08. Dimensions in mm.
Requires cadquery-ocp-novtk 8.0.1.2.0 and ezdxf 1.4.5. No CAD GUI needed.
"""
import sys,csv,math,json,itertools,os
from pathlib import Path
from math import cos,sin,pi,radians,hypot
HERE=Path(__file__).resolve().parent
os.chdir(HERE)
DEFAULT=HERE.parents[2]/'cache'/'review_ch2'
sys.path.extend([str(DEFAULT/'cadlibs'),str(DEFAULT/'renderlibs')])
from OCP.gp import gp_Pnt as P, gp_Dir as D, gp_Vec as V, gp_Ax2, gp_Ax1, gp_Circ, gp_Trsf
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge as Edge,BRepBuilderAPI_MakeWire as Wire,BRepBuilderAPI_MakeFace as Face,BRepBuilderAPI_Transform as Trans
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeBox
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut,BRepAlgoAPI_Common
from OCP.BRep import BRep_Builder
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopoDS import TopoDS,TopoDS_Compound
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.STEPControl import STEPControl_Reader,STEPControl_Writer,STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
import ezdxf
def dirout(n):
    p=HERE/n;p.mkdir(exist_ok=True);return p
parts=dirout('parts');draw=dirout('DXF');views=dirout('views')
angles=[0,45,90]
H=102
def rot(a):return (cos(radians(a)),sin(radians(a)))
def yz(a,s,t):
    c,g=rot(a)
    return -s*c+t*g,H+s*g+t*c
def move(b,x=0,y=0,z=0,a=0):
    r=gp_Trsf();r.SetRotation(gp_Ax1(P(0,0,0),D(1,0,0)),radians(a));r.SetTranslationPart(V(x,y,z))
    return Trans(b,r,False).Shape()
def orient(b,typ):
    if typ=='xy':return b
    r=gp_Trsf()
    if typ=='yz':r.SetValues(0,0,1,0,1,0,0,0,0,1,0,0)
    if typ=='xz':r.SetValues(1,0,0,0,0,0,-1,0,0,1,0,0)
    return Trans(b,r,False).Shape()
def cyl(x,y,z,r,h,d=(0,0,1)):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(P(x,y,z),D(*d)),r,h).Shape()
def block(x,y,z,u,v,w):return BRepPrimAPI_MakeBox(P(x,y,z),u,v,w).Shape()
def combine(ss):
    b=BRep_Builder();result=TopoDS_Compound();b.MakeCompound(result)
    for i in ss:b.Add(result,i)
    return result
def boxof(s):
    b=Bnd_Box();BRepBndLib.AddOptimal_s(s,b,False,False);return list(b.CornerMin().Coord()+b.CornerMax().Coord())
def vol(b):
    x=GProp_GProps();BRepGProp.VolumeProperties_s(b,x);return x.Mass()
def count(b):
    e=TopExp_Explorer(b,TopAbs_SOLID);i=0
    while e.More():i+=1;e.Next()
    return i
def read(p):
    rd=STEPControl_Reader();assert rd.ReadFile(str(p))==IFSelect_RetDone;rd.TransferRoots();return rd.OneShape()
def write(p,b):
    w=STEPControl_Writer();w.Transfer(b,STEPControl_AsIs);assert w.Write(str(p))==IFSelect_RetDone
def savecsv(n,head,rows):
    with open(n,'w',encoding='utf-8-sig',newline='') as f:
        wr=csv.writer(f);wr.writerow(head.split('|'));wr.writerows(rows)
holelog=[];manifest=[]
def insidecircle(u,v,r):return Wire(Edge(gp_Circ(gp_Ax2(P(u,v,0),D(0,0,1)),r)).Edge()).Wire()
def plate(key,outline,t,holes,qty=1,material='6061-T6',detail=None,save=True):
    # Manufacturing drawing coordinates are in the plane of the stock.
    doc=ezdxf.new('R2010',setup=True);doc.units=4;m=doc.modelspace()
    for la,clr in [('CUT',7),('TAP_DRILL',3),('CBORE',5),('REAM',6),('LED',1)]:
        doc.layers.add(la,color=clr)
    if len(outline)==1:
        R=outline[0];out=insidecircle(0,0,R);m.add_circle((0,0),R,dxfattribs={'layer':'CUT'});desc=f'D{2*R}x{t}'
    else:
        u,v,w,h=outline;pts=[(u,v),(u+w,v),(u+w,v+h),(u,v+h)]
        W=Wire()
        for a,b in zip(pts,pts[1:]+pts[:1]):W.Add(Edge(P(*a,0),P(*b,0)).Edge())
        out=W.Wire();m.add_lwpolyline(pts,close=True,dxfattribs={'layer':'CUT'});desc=f'{w}x{h}x{t}'
    f=Face(out,True)
    for j,(u,v,d,kind) in enumerate(holes):
        f.Add(TopoDS.Wire(insidecircle(u,v,d/2).Reversed()))
        la='LED' if kind=='LED' else 'REAM' if kind.startswith('PIN') else 'TAP_DRILL' if kind.startswith('M') else 'CUT'
        m.add_circle((u,v),d/2,dxfattribs={'layer':la})
        if save:holelog.append([key,j+1,round(u,6),round(v,6),d,kind])
    b=BRepPrimAPI_MakePrism(f.Face(),V(0,0,t)).Shape()
    if detail:b=detail(b,m)
    if save:
        assert BRepCheck_Analyzer(b).IsValid() and count(b)==1,key
        doc.saveas(draw/(key+'.dxf'))
        write(parts/(key+'.step'),b)
        manifest.append([key,qty,desc,material,len(holes),round(vol(b)/1e3,2)])
    return b
def cbor(b,m,u,v,d,z,depth):
    m.add_circle((u,v),d/2,dxfattribs={'layer':'CBORE'})
    return BRepAlgoAPI_Cut(b,cyl(u,v,z,d/2,depth)).Shape()
def build(big=False,save=True):
    fixed={};head={}
    bolts=[(s,v) for s in [160,390] for v in [-18,18]]
    pins=[(222,0),(336,0)]
    mount=[(-25,-62.5),(25,-62.5),(75,-62.5),(-25,62.5),(25,62.5)]
    foot=[-425,-310,-185,-65,65,125]
    if save:savecsv('stations.csv','tilt_deg|feature|s|v|Y|Z|D',[[a,'clamp' if v else 'locate',s,v,*[round(i,6) for i in yz(a,s,v)],6.6 if v else 6] for a in angles for s,v in bolts+pins])
    def bdetail(b,m):
        for x in [-167,167]:
            for y in foot:b=cbor(b,m,x,y,11,-1,7.5)
        return b
    base=plate('A01',(-195,-465,390,660),15,[(x,y,5,'M6 THRU')for x,y in mount]+[(x,y,6.6,'THRU CB11x6.5 underside')for x in [-167,167]for y in foot]+[(0,0,62,'THRU')],detail=bdetail,save=save)
    fixed['A01']=move(base,z=-15)
    # All windows avoid the radial mounting lines. The two panels are identical.
    def sideedge(b,m):
        for y in foot:b=BRepAlgoAPI_Cut(b,cyl(y,-1,6,2.5,24,(0,1,0))).Shape()
        return b
    sideholes=[(*yz(a,s,v),6.6 if v else 6,'THRU' if v else 'PIN6 H7')for a in angles for s,v in bolts+pins]
    sideholes.extend([(-324,246,179,'THRU'),(-144,424,150,'THRU'),(-20,111,140,'THRU'),(123,505,6.6,'THRU'),(123,531,6.6,'THRU')])
    side=plate('A02',(-450,0,595,550),12,sideholes,2,detail=sideedge,save=save)
    for x,k in [(-173,'L'),(161,'R')]:fixed['A02'+k]=move(orient(side,'yz'),x=x)
    def crossdetail(b,m):
        for v in (-13,13):
            for x,sign in [(-162,1),(162,-1)]:
                b=BRepAlgoAPI_Cut(b,cyl(x,v,10,2.5,24,(sign,0,0))).Shape()
        return b
    fixed['A03']=move(orient(plate('A03',(-161,-24,322,48),20,[],detail=crossdetail,save=save),'xz'),y=133,z=518)
    fixed['Zaber']=move(read(HERE.parent/'vendor/Zaber/X-RST120AK-DE50.step'),a=90)
    def tablecb(b,m):
        for x,y in itertools.product([-25,25],repeat=2):b=cbor(b,m,x,y,11,5.5,7.5)
        return b
    fixed['A04']=move(plate('A04',(80,),12,[(x,y,6.6,'THRU CB11x6.5 top')for x,y in itertools.product([-25,25],repeat=2)],detail=tablecb,save=save),z=50)
    railholes=[(-s,v,5,'M6 THRU') for s,v in bolts]+[(-s,v,6,'PIN6 H7') for s,v in pins]+[(-s,-19.5,5.5,'THRU CB10x5.5 outside')for s in (321,408)]
    def edgecut(b,m,out):
        for v in [-20,20]:b=BRepAlgoAPI_Cut(b,cyl(-103,v,6,1.65,18,(-1,0,0))).Shape()
        for s in (321,408):b=cbor(b,m,-s,-19.5,10,6.5 if out else -1,6.5)
        return b
    for x,k in [(-160,'L'),(148,'R')]:
        b=plate('B01'+k,(-425,-30,321,60),12,railholes,detail=lambda b,m:edgecut(b,m,k=='R'),save=save)
        head['B01'+k]=move(orient(b,'yz'),x=x)
        # Removable shim strips, independent of the camera bridge bolts.
        for s0 in (160,390):
            f=plate('B06',(-13,-30,26,60),1,[(0,v,6.6,'THRU')for v in (-18,18)],4,'304',save=save and k=='L' and s0==160)
            head['B06'+k+str(s0)]=move(orient(f,'yz'),x=-161 if k=='L' else 160,y=-s0)
    def saddle(b,m):
        for s in (321,408):
            for x,sign in [(-149,1),(149,-1)]:b=BRepAlgoAPI_Cut(b,cyl(x,-s,6.5,2.1,21,(sign,0,0))).Shape()
        return b
    head['B02']=move(plate('B02',(-148,-418,296,108),13,[(x,-372,3.3,'M4 THRU')for x in (-22,22)],detail=saddle,save=save),z=-26)
    head['B03']=move(plate('B03',(-31,-8,62,16),8,[(x,0,4.5,'THRU') for x in (-22,22)],save=save),y=-372,z=13)
    for z in [-13,12]:head['pad'+str(z)]=block(-11,-380,z,22,16,1)
    head['camera']=block(-12,-386.35,-12,24,27.35,24)
    head['lens']=cyl(0,-359,0,12,36,(0,1,0))
    with open(HERE.parents[2]/'experiments/07_reconstruction/panel.csv') as i:lights=[list(map(float,row)) for row in list(csv.reader(i))[1:]]
    valid=[(x,y,1,'LED')for f,l,x,y,*r in lights if not big or hypot(x,y)>=62]
    if save:savecsv('panel'+('120' if big else '64')+'.csv','frame|lamp|x_mm|v_mm',[[int(f),int(l),round(x,6),round(y,6)]for f,l,x,y,*r in lights if not big or hypot(x,y)>=62])
    common=[(0,0,120 if big else 64,'THRU')]+[(x,v,4.5,'THRU')for x,v in itertools.product([-154,154],[-20,20])]
    for key,t,loc,hs,mat in [('B04',0.10,100,common+valid,'blackened 304 foil'),('B05',3.90,100.10,common,'light module envelope')]:
        name=key+('_120' if big else '_64')
        b=plate(name,(-159,-90,318,180),t,hs,material=mat,save=save)
        head[name]=move(orient(b,'xz'),y=-loc)
    return fixed,head
def assemble(f,h,a):
    return {**f,**{k:move(v,z=H,a=-a)for k,v in h.items()}}
def run():
    f,h=build(False)
    nj,nb=len(holelog),len(manifest)
    g,k=build(True)
    holelog[nj:]=[row for row in holelog[nj:] if row[0].endswith('_120')]
    manifest[nb:]=[row for row in manifest[nb:] if row[0].endswith('_120')]
    savecsv('holes.csv','part|feature|u_mm|v_mm|diameter_mm|operation',holelog)
    savecsv('BOM.csv','part|qty|blank_mm|material|face_holes|volume_cm3',manifest)
    for a in angles:
        z=assemble(f,h,a);write(HERE/f'PC08_{a:02d}.step',combine(z.values()))
    write(HERE/'PC08_head120.step',combine(k.values()))
    print('completed',flush=True)
if __name__=='__main__':run()
