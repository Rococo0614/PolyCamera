"""Coordinates x right, y up in camera axes, all distances mm."""
import sys, json
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent
PC=HERE.parents[1]/'PolyCamera100'
sys.path[:0]=[str(PC),str(PC/'inverse'),str(PC/'speos')]
import native, optics as op
from layout import X,Y,ZC as Z,C,F,N
write=native.write_csv
def unit(a):
    return a/np.linalg.norm(a,axis=-1,keepdims=True)
def panel(kind='fan',h=100,n=20):
    """Frames, spots, xy. Alignments are generated without knowledge of shape."""
    if kind=='grid':
        # 10 x n, move each column's 5 upper/lower sites clear of the hole.
        x,y=np.meshgrid(np.linspace(-118,118,n),np.linspace(-78,78,10))
        inner=np.maximum(78/9,np.sqrt(np.maximum(0.,35**2-x**2)))
        y=np.sign(y)*(inner+(78-inner)*(abs(y)-78/9)/(78-78/9))
        row,col=np.indices(x.shape)
        return [np.c_[x[m],y[m]] for f in range(10)
                if (m:=((row-3*col)%10==f)&(np.hypot(x,y)>33)).any()]
    f,j=np.indices((10,n))
    a=2*np.pi*(j+.1*f)/n
    if kind!='opposite':
        a+=(j>=n//2)*np.pi/n
    c,s=np.cos(a),np.sin(a)
    rmax=np.minimum(118/np.maximum(abs(c),1e-10),78/np.maximum(abs(s),1e-10))
    if kind in ('ring','opposite'):rmax=78.
    rad=35+(rmax-35)*(f/9)
    return np.stack([rad*c,rad*s],axis=-1)
def world(xy,h):
    return C-(350-h)*Z+xy[...,0,None]*X+xy[...,1,None]*Y
def layout(folder,kind,h,n):
    tab=[]
    frames=panel(kind,h,n)
    for f,xy in enumerate(frames,1):
        for j,((x,y),l) in enumerate(zip(xy,world(xy,h)),1):
            tab.append(dict(frame=f,slot=j,id=len(tab)+1,x_mm=x,y_mm=y,r_mm=np.hypot(x,y),
                            phi_deg=np.degrees(np.arctan2(y,x))%360,X=l[0],Y=l[1],Z=l[2]))
    write(folder/'positions.csv',tab)
    return frames
