"""All positions in mm. Azimuth from X toward Y and inclination from +Z."""
import numpy as np
from pathlib import Path
def direction(az,pol):
    a,b=np.deg2rad([az,pol])
    return np.array([np.cos(a)*np.sin(b),np.sin(a)*np.sin(b),np.cos(b)])
O=np.array([0.,0.,40.])
ZC = direction(45,45)
C=O+350*ZC
X=direction(135,90)
Y=np.cross(ZC,X)
W,H=2448,2048
F=350*W/180
R=40.
N=1.49
def panel(pol):
    k=direction(225,pol)
    e=direction(315,90)
    f=np.cross(k,e)
    return np.array([O+290*k+u*e+v*f for v in np.linspace(-60,60,10) for u in np.linspace(-60,60,10)])
def arcs():
    # Around the camera direction. Keep sources above the optical table.
    return np.array([O+290*(np.cos(b)*ZC+np.sin(b)*(np.cos(a)*Y+np.sin(a)*X))
                     for b in np.deg2rad([46,52,58,64,70]) for a in np.deg2rad(np.linspace(-90,90,20))])
def save(name,L):
    np.savetxt(name,np.c_[np.arange(1,len(L)+1),L],fmt=['%d']+['%.10f']*3,delimiter=',',comments='',header='id,x_mm,y_mm,z_mm')
if __name__=='__main__':
    for name,L in [('lights',panel(30)),('panel14',panel(14)),('panel45',panel(45)),('arc100',arcs())]:
        save(Path(__file__).with_name(name+'.csv'),L)
