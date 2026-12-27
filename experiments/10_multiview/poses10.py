"""The rig is fixed. Rotate the same object about the fixture origin."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
PREV=ROOT.parent/'08_rgb_guard'
sys.path[:0]=[str(PREV),str(ROOT.parent/'07_reconstruction')]
PLAN={('bunny2' if not a else f'v{a:03}_+00'): (a,0) for a in range(0,360,30)}
def source(s):
    return (PREV if s=='bunny2' else ROOT)/'native'/s

def basis(s):
    import numpy as np
    a,e=np.deg2rad(PLAN[s])
    x=np.array([np.cos(a),0,-np.sin(a)])
    z=np.array([np.sin(a),0,np.cos(a)])
    up=np.array([0.,1.,0.])
    return np.stack([x,np.cos(e)*up-np.sin(e)*z,np.cos(e)*z+np.sin(e)*up])
def ready(s):
    d=source(s)
    return (d/'done.json').exists() and all((d/'input1'/f'LED{i:03}.empty').exists() or
        all((d/'camera'/f'LED{i:03}'/file).is_file() for file in ('Entrance.xmp','Entrance.ray','FrontCheck.html'))
        for i in range(1,11))
