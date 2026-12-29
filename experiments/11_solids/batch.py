"""The original 20 cases in 07/08. One fixed pose schedule. Never recompute or overwrite previous native results."""
from pathlib import Path
import sys,time,shutil,json
ROOT=Path(__file__).resolve().parent
EX=ROOT.parent
RIG=EX/'10_multiview'
sys.path[:0]=[str(RIG),str(EX/'07_reconstruction'),str(EX/'08_rgb_guard')]
from poses10 import PLAN,basis
PLAN.update({'v000_+45':(0,45),'v000_+90':(0,90)})
FIRST=['plate','sphere','cylinder','step','free','fish']
OBJECTS='bunny2 plate step cylinder fish sphere free ring2 egg heart gourd ripple2 jump2 bunny ring ripple turnfish tiltstep tiltplate turnedfree'.split()
assert len(OBJECTS)==20 and len(PLAN)==14
def initial(s):
    return EX/('07_reconstruction' if s in FIRST else '08_rgb_guard')/'native'/s
def name(s,v):
    return s+'_p%02d'%list(PLAN).index(v)
def folder(s,v):
    if v=='bunny2':return initial(s)
    if s=='bunny2':return (RIG/'supplement' if PLAN[v][1] else RIG)/'native'/v
    return ROOT/'native'/name(s,v)
def pairs():
    for s in OBJECTS:
        for v in PLAN:yield s,v
def fresh():
    return [(s,v) for s,v in pairs() if s!='bunny2' and v!='bunny2']
def complete(d):
    if not (d/'done.json').exists():return False
    return all((d/'input1'/f'LED{i:03}.empty').exists() or all((d/'camera'/f'LED{i:03}'/fn).is_file()
        for fn in ('Entrance.xmp','Entrance.ray','FrontCheck.html')) for i in range(1,11))
def space(limit=40):
    if shutil.disk_usage(ROOT).free<limit*1024**3:raise RuntimeError('Low disk space')
def emit_part(s,v):
    import emit as m
    import numpy as np
    A=np.stack([m.X,m.Y,m.Z])
    R=A.T@basis(v).T@A
    assert np.allclose(R.T@R,np.eye(3)) and np.isclose(np.linalg.det(R),1.)
    def make(_):
        b=m.tr.Body.__new__(m.tr.Body)
        with np.load(initial(s)/'part.npz') as p:
            b.v=m.O+(p['v']-m.O)@R
            b.t=p['t'];b.n=p['n']@R
        b.mesh=m.tr.meshes.Scene(b.v,b.t)
        return b
    m.BASE=ROOT;m.sample=make
    m.active(name(s,v))
def generate(idx,num):
    for s,v in fresh()[idx::num]:
        d=folder(s,v)
        if (d/'done.json').exists():continue
        space()
        print('EMIT',name(s,v),time.ctime(),flush=True)
        emit_part(s,v)
def solve(idx,num):
    import direct
    direct.base=ROOT
    for s,v in fresh()[idx::num]:
        d=folder(s,v)
        if complete(d):continue
        while not (d/'done.json').exists():time.sleep(2)
        space()
        if not any((d/'input1').glob('*.ray')):
            assert complete(d)
            print('EMPTY',d.name,flush=True);continue
        print('SOLVE',d.name,time.ctime(),flush=True)
        direct.start=time.monotonic()
        direct.run(d.name)
        assert complete(d),d
        print('FINISHED',d.name,time.ctime(),flush=True)
if __name__=='__main__':
    {'emit':generate,'solve':solve}[sys.argv[1]](*map(int,sys.argv[2:]))
