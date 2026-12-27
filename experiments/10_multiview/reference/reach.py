"""CAD-only feasibility check. Full surface area in the denominator, not projected image area.
A continuous screen outside the central hole gives an upper envelope for direct front highlights.
No Speos solve, detector, reconstruction or neural network is used here.
"""
from pathlib import Path
import sys,csv
import numpy as np
HERE=Path(__file__).resolve().parent
EX=HERE.parents[1]
sys.path.insert(0,str(EX/'07_reconstruction'))
from capture import X,Y,Z,C,O,F,tr
def norm(x):return np.linalg.norm(x,axis=-1)
def unit(x):return x/norm(x)[:,None]
def dot(x,y):return np.einsum('ij,ij->i',x,y)
def sample(s,seed,k):
    src='07_reconstruction' if s in ('sphere','fish') else '08_rgb_guard'
    part=np.load(EX/src/'native'/s/'part.npz')
    v,t,n=(part[key] for key in ['v','t','n'])
    a,b,c=v[t].transpose(1,0,2)
    w=norm(np.cross(b-a,c-a))
    rng=np.random.default_rng(seed)
    ids=t[rng.choice(len(t),size=k,p=w/w.sum())]
    bary=rng.dirichlet(np.ones(3),size=k)
    p=np.einsum('ijk,ij->ik',v[ids],bary)
    normals=unit(np.einsum('ijk,ij->ik',n[ids],bary))
    return tr.meshes.Scene(v,t),p,normals
def rays(mesh,p,n,az,el):
    a,e=np.deg2rad([az,el])
    x=np.cos(a)*X-np.sin(a)*Z
    base=np.cos(a)*Z+np.sin(a)*X
    z=np.cos(e)*base+np.sin(e)*Y
    y=np.cos(e)*Y-np.sin(e)*base
    cam=O+350*z
    if not az and not el:assert np.allclose(cam,C)
    q=cam-p
    d=q@z
    sx=np.abs(q@x);sy=np.abs(q@y)
    valid=(d>250)&(np.maximum(sx,sy)*F<592*d)&(250*np.hypot(sx,sy)<32*d)
    v=unit(q);co=dot(v,n)
    i=np.flatnonzero(valid&(co>0))
    i=i[mesh.distance(p[i],v[i])>norm(q[i])]
    r=2*co[i,None]*n[i]-v[i]
    h=r@z
    pos=h>1.e-8
    j=i[pos];r=r[pos]
    lam=(d[j]-250.)/h[pos]
    pt=lam[:,None]*r-q[j]
    u,w=pt@x,pt@y
    inside=(abs(u)<120)&(abs(w)<80)&(np.hypot(u,w)>32.)
    j=j[inside];r=r[inside];lam=lam[inside]
    if len(j):j=j[mesh.distance(p[j],r)>lam]
    counts=np.zeros(len(p),np.uint8);counts[i]=1;counts[j]=2
    return counts
def run(s,k,seed):
    mesh,p,n=sample(s,seed,k)
    equator=[(i,0) for i in range(0,360,30)]
    dense=[(i,0) for i in range(0,360,10)]
    oblique=equator+[(i,e) for i in range(0,360,30) for e in [-45,45]]
    wide=oblique+[(i,e) for i in range(0,360,30) for e in [-75,75]]
    tab={a:rays(mesh,p,n,*a) for a in dict.fromkeys(dense+wide)}
    rows=[]
    for name,angles in [('single',[(0,0)]),('12_level',equator),('36_level',dense),('36_three',oblique),('60_five',wide)]:
        a=np.stack([tab[ang] for ang in angles])
        visible=np.mean((a>0).any(0));hit=np.mean((a==2).any(0));twice=np.mean((a==2).sum(0)>=2)
        assert 0<=twice<=hit<=visible<=1
        rows.append(dict(shape=s,layout=name,nviews=len(a),samples=k,seed=seed,camera=visible,mirror=hit,mirror2=twice))
    if s=='sphere':assert abs(rows[0]['camera']-(1-40/350)/2)<.012
    print(s,[(r['layout'],*[round(100*r[j],1) for j in ['camera','mirror','mirror2']]) for r in rows],flush=True)
    return rows
if __name__=='__main__':
    cases=['bunny2','ring2','fish','sphere']
    result=[r for s in cases for r in run(s,50000,20261226)]
    with (HERE/'reach.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=result[0]);writer.writeheader();writer.writerows(result)
