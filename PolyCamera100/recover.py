"""Recover one point per lamp from measured uv + DoLP, or from detector text.
The analytical truth table is consulted ONLY after inversion to score predictions.
Never pass an LED launch file. Input CSV uses full 2448x2048 frame, u right, v down.
"""
import argparse,csv,sys
from pathlib import Path
import numpy as np
from optics import C,O,R,invert
ROOT=Path(__file__).resolve().parent
def read(path):
    with path.open('r',encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def get_texts(folder,frame):
    sys.path.insert(0,str(ROOT/'speos'))
    from polar import read_detector
    rows=[]
    for i in range(1,101):
        f=folder/('LED%03d.txt'%i)
        if f.is_file():
            m=read_detector(f,frame)
            rows.append(dict(id=i,u_px=m['u_px'],v_px=m['v_px'],rho=m['DoLP']))
    return rows
def recover(rows,lights,out):
    ids=np.array([int(r['id']) for r in rows])
    if not len(ids) or len(set(ids))!=len(ids) or min(ids)<1 or max(ids)>100:
        raise ValueError('Expected 1–100 unique lamp numbers between 1 and 100')
    L={int(r['id']):[float(r[k+'_mm']) for k in 'xyz'] for r in read(lights)}
    uv=np.array([[float(r['u_px']),float(r['v_px'])] for r in rows])
    rho=np.array([float(r['rho']) for r in rows])
    if np.any(~np.isfinite(uv)) or np.any((uv<-.5)|(uv>np.array([2447.5,2047.5]))):
        raise ValueError('Use full-frame pixel coordinates, not the entrance sensor or a crop.')
    d,P=invert(np.array([L[i] for i in ids]),uv,rho)
    ok=np.isfinite(d)&(d>0)
    # Score separately. All out-of-range and missing lamps count against total yield.
    truth={int(r['id']):r for r in read(ROOT/'reference'/lights.stem/'front.csv')}
    d0=np.array([float(truth[i]['true_d']) for i in ids])
    er=np.abs(d-d0)
    radial=np.abs(np.linalg.norm(P-O,axis=1)-R)
    out.mkdir(parents=True,exist_ok=False)
    with (out/'points.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f)
        w.writerow(['id','u_px','v_px','rho','valid','d_mm','x_mm','y_mm','z_mm','abs_range_error_mm','abs_radial_error_mm'])
        for j,i in enumerate(ids):
            w.writerow([i,*uv[j],rho[j],int(ok[j]),d[j],*P[j],er[j],radial[j]])
    with (out/'points.ply').open('w') as f:
        f.write('ply\nformat ascii 1.0\ncomment mm\nelement vertex %d\nproperty double x\nproperty double y\nproperty double z\nend_header\n'%ok.sum())
        np.savetxt(f,P[ok],fmt='%.9f')
    print('Measured',len(ids),' valid',ok.sum(),' missing',100-len(ids))
    if ok.any(): print('Absolute slant error in mm, median / P95',np.percentile(er[ok],[50,95]))
    print('Within 0.1 mm / 1 mm out of 100:',(ok&(er<=.1)).sum(),(ok&(er<=1.)).sum())
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_mutually_exclusive_group(required=True)
    s.add_argument('--csv',type=Path,help='CSV with id,u_px,v_px,rho')
    s.add_argument('--detectors',type=Path,help='Folder of LED001.txt ... LED100.txt')
    p.add_argument('--frame',choices=['world','sensor'])
    p.add_argument('--layout',default='arc100',choices=['arc100','lights','panel14','panel45'])
    p.add_argument('--out',required=True,type=Path)
    a=p.parse_args()
    if a.detectors and not a.frame: p.error('Set --frame for detector text input.')
    obs=read(a.csv) if a.csv else get_texts(a.detectors,a.frame)
    recover(obs,ROOT/(a.layout+'.csv'),a.out)
