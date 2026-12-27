"""Receive all input rays 100 mm downstream in air to check initial Stokes."""
import argparse
from pathlib import Path
import numpy as np
import targeted as t
from pc_session import arguments

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    arguments(p)
    p.add_argument('--version')
    p.add_argument('--rpc')
    p.add_argument('--folder',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--ids',type=int,nargs='+',default=[1,5,55])
    p.set_defaults(levels=7,command='run',no_layers=False,fast_poll=True,air_only=True)
    args=p.parse_args()
    cases=[]
    frames={}
    for i in args.ids:
        f=args.folder/f'LED{i:03}.ray'
        rays=np.fromfile(f,'<f4')[7:].reshape(-1,13).astype(float)
        k=t.unit(rays[:,3:6].mean(0))
        x=t.unit(np.cross(k,[0.,1.,0.]))
        y=np.cross(-k,x)
        frames[i]=np.r_[rays[0,:3]+k*100,x,y,-k].tolist()
        cases.append((i,f,len(rays)))
    def place(det,i):
        det.axis_system=frames[i]
        det.integration_direction=frames[i][-3:]
        det.commit()
    t.solve(args,cases,place)
