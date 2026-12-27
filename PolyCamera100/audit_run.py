"""File integrity, mesh closure and numerical checks for the archived 2026-12-25 run."""
from pathlib import Path
import hashlib
import json
import numpy as np
from native import Xmp, check, write_csv, report
from recover import read
from speos.targeted import sphere_mesh, O, C, X, Y, Z


base=Path('results/arc_20261225_232010')
folders={'full55':'20261225_232252_468322','cpu128':'20261225_232401_186734',
         'gpu55':'20261225_232503_132683','scan':'20261225_232603_354043',
         'retry':'20261225_233439_485035'}
direct={'direct55_host':(7,8192,1),'direct100':(7,8192,100),'direct8':(8,8192,3),
        'paired_test':(7,16384,3),'paired100':(8,16384,100),'matched':(8,16384,3),
        'reverse55':(7,65536,1),'reverse':(7,65536,93),'reverse_retry':(8,65536,8),
        'air_pairs':(0,16384,3),'air_reverse':(0,65536,2)}
info=dict(solver='Speos 2026 R1 2026.1.0.37094',date='2026-12-25',units='mm',
          center=O.tolist(),radius=40,camera=C.tolist(),image_right_up_back=[a.tolist() for a in (X,Y,Z)],
          fx_px=4760,principal_px=[1223.5,1023.5],image_size=[2448,2048],refractive_index=1.49,
          absorption=0,dispersion=False,medium_index=1,wavelength_nm=550,max_impact=12,
          tolerance_mm=.0001,source_table='arc100.csv',sensor_bins=[32,32],forward_cone_rad=4e-5,
          forward_pupil_side_mm=2,reverse_span_px=3,reverse_detector_side_mm=1,
          reverse_circle_diameter_mm=1,mesh={},direct={},inverse={})
for level in [7,8]:
    v,t,_=sphere_mesh(level)
    edge=t[:,[0,1,1,2,2,0]].reshape(-1,2)
    reverse=edge[:,::-1]
    def keys(e):
        return e[:,0]*len(v)+e[:,1]
    check(len(np.unique(keys(edge)))==len(edge) and
          np.array_equal(np.sort(keys(edge)),np.sort(keys(reverse))),level)
    a,b,c=v[t].transpose(1,0,2)
    check(np.all(np.sum(np.cross(b-a,c-a)*(a-O),axis=1)>0),level)
    info['mesh'][level]=dict(vertices=len(v),faces=len(t),edges=len(edge)//2,
                             closed_oriented=True,euler=int(len(v)+len(t)-len(edge)//2))
files=[]
def add(p):
    data=p.read_bytes()
    check(len(data)>0,p)
    files.append(dict(path=p.as_posix(),bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))


def model(file):
    s=file.read_text(encoding='utf8',errors='replace')
    check('Optic (Index 1.49, Absorption 0)' in s and 'SOP: Optical Polished' in s,file)
    if file.name=='OneDisk.html':
        check(all(tag in s for tag in ['VOP: Opaque','Mirror Reflectance 0 %','Source: LED',
              '1 W; 679.508 lm']),file)


for group,folder in folders.items():
    sub=Path('inverse/results')/folder
    vals=json.loads((sub/'settings.json').read_text())
    check((sub/'lamp_positions.csv').read_bytes()==Path('arc100.csv').read_bytes(),sub)
    frames=read(base/group/'frames.csv')
    check(len(frames)==len(list(sub.glob('LED*/Radiance.xmp'))),group)
    info['inverse'][group]=dict(folder=sub.as_posix(),settings=vals,completed=len(frames),
                                 actual_engine=frames[0]['engine'])
    for row in frames:
        p=sub/f"LED{int(row['id']):03}"
        model(p/'OneDisk.html')
        add(p/'OneDisk.html')
        add(p/'Radiance.xmp')
    add(sub/'settings.json')
    add(sub/'lamp_positions.csv')
for group,(level,stop,count) in direct.items():
    sub=base/group
    maps=sorted(sub.glob('LED*/Entrance.xmp'))
    check(len(maps)==count,group)
    info['direct'][group]=dict(engine='CPU',level=level,ray_stop=stop,completed=count)
    for p in maps:
        html=p.with_name('FrontCheck.html')
        if level:
            model(html)
        add(html)
        add(p)
        if group!='direct55_host':
            add(p.with_suffix('.ray'))
        else:
            s=np.array([a.sum(dtype=float) for a in Xmp(p).planes(False)])*4e-6/1024
            obs=report(p.parent,True)
            check(abs(s[0]/obs['flux_html_W']-1)<1e-5,group)
            info['direct'][group].update(stokes_W=s.tolist(),rho=float(np.hypot(s[1],s[2])/s[0]),
                ray_export='missing in first RPC copy, subsequently reacquired in direct100')
for sub in [Path('speos/rays'),base/'paired_sources',base/'matched_sources',
            base/'reverse/inputs',base/'reverse55/inputs',base/'reverse_retry/inputs']:
    for p in sorted(sub.glob('LED*.ray')):
        add(p)
for p in [Path('arc100.csv'),Path('native.py'),Path('score_native.py'),Path('audit_run.py'),
          Path('figures_native.py'),Path('recover.py'),Path('optics.py'),Path('layout.py'),
          Path('inverse/image_scan.py'),Path('speos/targeted.py'),Path('speos/pc_session.py'),
          Path('speos/paired.py'),Path('speos/reciprocal.py'),Path('speos/check_beam.py'),
          Path('reference/arc100/front.csv')]:
    add(p)
check((base/'arc100.csv').read_bytes()==Path('arc100.csv').read_bytes(),'lamp table mismatch')
check(len(read(base/'per_lamp.csv'))==100,'missing lamp')
ply=[np.loadtxt(base/g/'points.ply',skiprows=8) for g in ['combined','recovered_csv']]
check(ply[0].shape==(97,3) and np.array_equal(*ply),'independent PLY check')
for g in ['blind','combined','paired','original','paired_rays','original_rays']:
    for f in ['measurements.csv','points.csv','points.ply']:
        add(base/g/f)
for p in sorted((base/'rpc').glob('*.log')):
    add(p)
for f in ['spots.png','errors.png','per_lamp.csv','summary.json']:
    add(base/f)
write_csv(base/'manifest.csv',files)
(base/'settings.json').write_text(json.dumps(info,indent=2),encoding='utf8')
print('Checked',len(files),'files,',sum(row['bytes'] for row in files),'bytes')
print('Mesh check',info['mesh'])
print('Original recovery and scoring PLY coordinates identical at 9 decimal places')
