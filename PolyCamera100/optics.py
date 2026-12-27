"""Scalar-angle, vector-verified, polarized ray tracer for a lossless homogeneous sphere.
All distances mm. Point lights, infinitesimal entrance pupil facing the object.
p = number of internal chords. No stochastic sampling in the path solver.
"""
import numpy as np
from layout import O, C, R, N, F, X, Y, W, H, ZC
from numpy import sin, cos, arcsin, pi, tan
from numpy.linalg import norm
A0=np.array([(W-1)/2,(H-1)/2])
B=np.arctan(N)
def unit(v):
    return v/norm(v,axis=-1,keepdims=True)
def fresnel(i,n=N):
    q=np.sqrt(n*n-sin(i)**2)
    return ((cos(i)-q)/(cos(i)+q))**2,((n*n*cos(i)-q)/(n*n*cos(i)+q))**2
def degree(i,n=N):
    s,p=fresnel(i,n)
    return (s-p)/(s+p)
def project(v):
    return A0+F*np.stack((v@X,-(v@Y)),axis=-1)/np.expand_dims(v@-ZC,-1)
def sight(uv):
    xy=np.asarray(uv)-A0
    return unit(-F*ZC+xy[...,0,None]*X-xy[...,1,None]*Y)
def snell(d,n,eta):
    # n points back towards incident medium
    c=-np.dot(n,d)
    assert c>0
    return eta*d+(eta*c-np.sqrt(1-eta**2*(1-c*c)))*n
def check_path(L,v,p):
    """Trace back from the camera. Check reflected and refracted rays in 3D."""
    t=-(C-O)@v
    P=C+v*(t-np.sqrt(t**2-norm(C-O)**2+R**2))
    P0=P.copy()
    u=unit(P-O)
    if p==0:
        v=v-2*(v@u)*u
    else:
        v=snell(v,u,1/N)
        for k in range(p):
            P=P-2*((P-O)@v)*v
            u=unit(P-O)
            if k<p-1:
                v=v-2*(v@u)*u
            else:
                v=snell(v,-u,N)
    err=norm(v-unit(L-P))
    assert err<2e-7,(p,err)
    return P0,err
def paths(L,pmax=8):
    from scipy.optimize import brentq
    lc=norm(C-O); ll=norm(L-O)
    a=R/lc; b=R/ll
    beta=np.arccos(ZC@unit(L-O))
    e=unit(L-O-((L-O)@ZC)*ZC)
    ds=lambda i,x:x*cos(i)/np.sqrt(1-(x*sin(i))**2)
    def gap(i):
        return 2*i-arcsin(a*sin(i))-arcsin(b*sin(i))+p*(pi-2*arcsin(sin(i)/N))
    def slope(i):
        return 2-ds(i,a)-ds(i,b)-2*p*ds(i,1/N)
    # Axial caustics excluded. For this geometry each order has <=1 stationary point.
    for p in range(pmax+1):
        bounds=[0.,pi/2]
        if slope(0)<0:
            bounds.insert(1,brentq(slope,0,pi/2))
        for left,right in zip(bounds[:-1],bounds[1:]):
            g0,g1=sorted((gap(left),gap(right)))
            for sign in [1,-1]:
                k0=int(np.ceil((g0-sign*beta)/(2*pi)))
                k1=int(np.floor((g1-sign*beta)/(2*pi)))
                for k in range(k0,k1+1):
                    i=brentq(lambda t:gap(t)-(k*2*pi+sign*beta),left,right,xtol=1e-14)
                    dc=arcsin(a*sin(i))
                    v=-ZC*cos(dc)+sign*e*sin(dc)
                    P,err=check_path(L,v,p)
                    s,h=fresnel(i)
                    if p:
                        s,h=(1-s)**2*s**(p-1),(1-h)**2*h**(p-1)
                    # Flux per unit isotropic radiant intensity per mm^2 of entrance pupil
                    # dOmega_L / dA_C from solid angles, pupil normal facing sphere centre.
                    geom=(b*sin(i))*ds(i,b)/(lc**2*sin(beta)*abs(slope(i)))
                    # Polarization basis on each ray obtained by rigid minimal rotation of camera basis.
                    # Plane containing chief ray and optical axis is preserved by this rotation.
                    phi=np.arctan2(-e@X,e@Y)
                    rho=(s-h)/(s+h)
                    uv=project(v)
                    yield dict(p=p,angle_deg=np.degrees(i),u=uv[0],v=uv[1],
                        x=P[0],y=P[1],z=P[2],d=norm(P-C),S0=geom*(s+h)/2,
                        q=rho*cos(2*phi),t=rho*sin(2*phi),rho=abs(rho),check=err)
def invert(L,uv,rho,high=False,n=N):
    """Independent depth inversion. No centre or radius used to solve for a 3D point."""
    ray=sight(uv)
    a=np.sum((L-C)*ray,axis=-1)
    b=norm(np.cross(L-C,ray),axis=-1)
    # Bisection instead of clipping bad data at Brewster.
    Bn=np.arctan(n)
    lo,hi=(Bn,pi/2) if high else (0.,Bn)
    for _ in range(47):
        mid=(lo+hi)*.5
        less=(degree(mid,n)<rho) ^ high
        lo,hi=np.where(less,mid,lo),np.where(less,hi,mid)
    d=np.where((rho>0)&(rho<=1),a+b/tan(lo+hi),np.nan)
    return d,C+ray*d[...,None]
