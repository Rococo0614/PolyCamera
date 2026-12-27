from poses10 import *
import emit as m
import numpy as np
A=np.stack([m.X,m.Y,m.Z])
def make(s):
    b=m.tr.Body.__new__(m.tr.Body)
    p=np.load(source('bunny2')/'part.npz')
    R=A.T@basis(s).T@A
    assert np.allclose(R.T@R,np.eye(3)) and np.isclose(np.linalg.det(R),1)
    b.v=m.O+(p['v']-m.O)@R
    b.t=p['t']
    b.n=p['n']@R
    b.mesh=m.tr.meshes.Scene(b.v,b.t)
    return b
if __name__=='__main__':
    m.BASE=ROOT
    m.sample=make
    for s in sys.argv[1:] or PLAN:
        if s!='bunny2' and not (source(s)/'done.json').exists():m.active(s)
