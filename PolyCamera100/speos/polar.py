"""Read polarized Speos Ray File Editor text at the detector, not emitted rays."""
import argparse
import csv
from pathlib import Path
import numpy as np
from targeted import X,Y,Z,C,unit,PUPIL_HALF,HERE,front,INDEX


def reduce_rays(d,b,r,w):
    k=unit(d)
    if np.any(k@Z<.95) or np.any((r<0)|(r>1)) or np.any(w<0) or w.sum()<=0:
        raise ValueError("Unexpected direction, ellipse ratio or weight")
    if np.max(np.abs((b*k).sum(1)))>.005 or np.max(abs(np.linalg.norm(b,axis=1)-1))>.005:
        raise ValueError("Invalid polarization axes")
    # Transport camera basis by the shortest rotation taking Z into k.
    u=np.cross(Z,k)
    def rotate(v):
        a=np.cross(u,v)
        return v+a+np.cross(u,a)/(1+(k@Z)[:,None])
    phi=np.arctan2((b*rotate(Y)).sum(1),(b*rotate(X)).sum(1))
    lin=(1-r*r)/(1+r*r)
    q=np.average(lin*np.cos(2*phi),weights=w)
    s=np.average(lin*np.sin(2*phi),weights=w)
    f=350*2448/180
    uv=np.array([1223.5,1023.5])+f*np.column_stack((-k@X,k@Y))/(k@Z)[:,None]
    centre=np.average(uv,axis=0,weights=w)
    return dict(rays=len(w),effective_rays=w.sum()**2/(w@w),
                u_px=centre[0],v_px=centre[1],S1_over_S0=q,S2_over_S0=s,
                DoLP=np.hypot(q,s),AoLP_deg=np.degrees(.5*np.arctan2(s,q))%180)


def main():
    from ansys.speos.core.input_files.ray_file import RayFile
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("txt",type=Path)
    p.add_argument("--frame",required=True,choices=["world","sensor"])
    p.add_argument("--id",type=int,required=True)
    p.add_argument("--lights",type=Path,default=HERE.parent/"arc100.csv")
    a=p.parse_args()
    m=read_detector(a.txt,a.frame)
    compare(a,m)

def read_detector(path,frame):
    from ansys.speos.core.input_files.ray_file import RayFile
    rays=RayFile.load_text(path).rays
    if not rays or any(r.polarization is None for r in rays):
        raise ValueError("Use polarized detector text with 14 fields per ray")
    data=np.array([[*s.position,*s.direction,*s.polarization,s.energy] for s in rays])
    pos,k,b,r,w=data[:,:3],data[:,3:6],data[:,6:9],data[:,9],data[:,11]
    if frame=="sensor":
        A=np.stack([X,-Y,-Z])
        pos,k,b=pos@A+C,k@A,b@A
    if (np.max(abs((pos-C)@Z))>.01 or
            np.max(abs((pos-C)@np.stack([X,Y]).T))>PUPIL_HALF+.01):
        raise ValueError("Ray origins outside detector. Check output file and --frame")
    return reduce_rays(k,b,r,w)

def compare(a,m):
    with a.lights.open(encoding="utf-8-sig") as f:
        row=next(t for t in csv.DictReader(f) if int(t["id"])==a.id)
    L=np.array([float(row[t+"_mm"]) for t in "xyz"])
    P=front(L)
    k0=unit(C-P)
    l0=unit(L-P)
    ci=np.sqrt((1+k0@l0)*.5)
    g=np.sqrt(INDEX**2-1+ci**2)
    rs=((ci-g)/(ci+g))**2
    rp=((ci*INDEX**2-g)/(ci*INDEX**2+g))**2
    m["ref_DoLP"]=(rs-rp)/(rs+rp)
    m["delta_DoLP"]=m["DoLP"]-m["ref_DoLP"]
    uv0=np.array([1223.5,1023.5])+4760*np.array([-k0@X,k0@Y])/(k0@Z)
    m["delta_px"]=np.linalg.norm(uv0-[m["u_px"],m["v_px"]])
    for key,value in m.items():
        print(f"{key:17s} {value:.9g}")


if __name__=="__main__":
    main()
