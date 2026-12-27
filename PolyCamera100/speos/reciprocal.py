"""Blind reciprocity control. Only the forward scene knows the sphere.
Use a camera-centred 3x3 px bundle; measure at the original emitter plane.
The recovered uv is always the independent radiance centroid.
"""
import argparse
import csv
import sys
import time
from pathlib import Path
import numpy as np
import targeted as t
from pc_session import arguments


def records(path):
    with path.open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def emit(folder, led, u, v):
    # Stratified directions in the pixel plane, no depth, angle or target-point input.
    n = 32768
    j = np.arange(n)
    du = 3*((j+.5)/n-.5)
    dv = 3*((j*((np.sqrt(5)-1)/2))%1-.5)
    k = t.unit(-4760*t.Z + (u+du-1223.5)[:,None]*t.X - (v+dv-1023.5)[:,None]*t.Y)
    data = np.empty((n,2,13),dtype='<f4')
    data[:,:,:3] = t.C
    data[:,:,3:6] = k[:,None,:]
    data[:,:,6:8] = [550.,1.]
    data[:,:,8:11] = t.unit(np.cross(k,t.X))[:,None,:]
    data[:,:,11] = 1.
    data[:,:,12] = [0.,1.]
    path = folder / f'LED{led:03}.ray'
    with path.open('xb') as file:
        np.array([1., *([2.2]*5),679.6],dtype='<f4').tofile(file)
        data.tofile(file)
    return led,path,2*n


def run(args):
    lamps = {int(row['id']): np.array([float(row[k+'_mm']) for k in 'xyz'])
             for row in records(t.HERE.parent/'arc100.csv')}
    folder = args.out / 'inputs'
    folder.mkdir(parents=True,exist_ok=False)
    def observed():
        if args.frames:
            sys.path.insert(0,str(t.HERE.parent))
            from native import detect, write_csv
            for i in (args.ids or range(1,101)):
                sub=args.frames/f'LED{i:03}'
                deadline=time.monotonic()+300
                while not all((sub/name).is_file() for name in ('Radiance.xmp','OneDisk.html')):
                    if time.monotonic()>deadline:
                        raise TimeoutError(str(sub))
                    time.sleep(1)
                info,spots=detect(sub)
                write_csv(folder/f'LED{i:03}_frame.csv',[info])
                write_csv(folder/f'LED{i:03}_spots.csv',spots)
                if len(spots)==1:
                    yield dict(id=i,rank=1,**spots[0])
        else:
            ids = [int(r['id']) for r in records(args.scan/'frames.csv') if r['status']=='unique']
            for row in records(args.scan/'candidates.csv'):
                i=int(row['id'])
                if i in ids and (not args.ids or i in args.ids):
                    yield row

    def cases():
        with (args.out/'observations.csv').open('x',newline='') as f:
            for k,row in enumerate(observed()):
                if not k:
                    w=csv.DictWriter(f,fieldnames=list(row))
                    w.writeheader()
                w.writerow(row)
                f.flush()
                yield emit(folder,int(row['id']),float(row['u_px']),float(row['v_px']))

    def at_lamp(det, led):
        # Match the disk orientation in the forward model. The XMP is a
        # circumscribed square. Only bins inside the disk count in reduction.
        normal = t.unit(t.O-lamps[led])
        x = t.unit(np.cross(normal,np.eye(3)[np.argmin(abs(normal))]))
        y = np.cross(normal,x)
        det.axis_system = np.r_[lamps[led],x,y,normal].tolist()
        det.integration_direction = normal.tolist()
        dim = det.dimensions
        dim.x_start = dim.y_start = -.5
        dim.x_end = dim.y_end = .5
        det.commit()
    t.solve(args,cases(),at_lamp)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    arguments(p)
    p.add_argument('--version')
    p.add_argument('--rpc')
    p.add_argument('--levels', type=int, default=7)
    p.add_argument('--ids', nargs='+', type=int)
    s = p.add_mutually_exclusive_group(required=True)
    s.add_argument('--scan',type=Path)
    s.add_argument('--frames',type=Path)
    p.add_argument('--out',type=Path,required=True)
    p.set_defaults(command='run',no_layers=False,fast_poll=True)
    run(p.parse_args())
