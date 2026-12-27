"""Run inside the original 261 venv. Only native detector data is reduced."""
import argparse,sys,json,shutil,csv
from pathlib import Path
from types import SimpleNamespace
import numpy as np
HERE=Path(__file__).resolve().parent
BASE=HERE.parents[1]/'PolyCamera100'
sys.path[:0]=[str(BASE),str(BASE/'speos'),str(BASE/'inverse')]
import targeted as t, image_scan as im, native
from pc_session import new_project
from reciprocal import emit
from optics import degree,project

def run(out):
    out.mkdir(parents=True,exist_ok=False)
    old=BASE/'results/arc_20261225_232010'
    meta=json.loads((old/'settings.json').read_text())['inverse']
    lamps={i:np.loadtxt(BASE/'arc100.csv',delimiter=',',skiprows=1)[i-1,1:] for i in (55,6,56)}
    for i,b,p,r in [(101,20,180,290),(102,80,0,290),(103,80,0,200),
                    (104,40,90,200),(105,60,-60,200),(106,40,-90,200)]:
        b,p=np.deg2rad([b,p])
        lamps[i]=t.O+r*(t.Z*np.cos(b)+np.sin(b)*(np.cos(p)*t.Y+np.sin(p)*t.X))
    args=SimpleNamespace(version='261',launch=True,attach=False,port=None,rpc=None,timeout=10,
                         levels=8,crop=True,diameter=1.,passes=1024,no_layers=False,fast_poll=True,command='run')
    settings=dict(lamps_mm={i:pt.tolist() for i,pt in lamps.items()},camera=t.C.tolist(),axes=im.ORIENTATION,
                  diameter_mm=1,spectrum_nm=[549,550,551],weights=[0,1,0],pupil='pinhole',
                  sensor_3_bins_nm=[540,550,560],crop_offset=[632,432],pitch_mm=im.PITCH,
                  inverse='GPU 1024, mesh8, dispersion off',polar='550 nm, paired 32768 directions, 3x3 px, reciprocal, 32x32 bins, diameter 1 mm')
    (out/'settings.json').write_text(json.dumps(settings,indent=2))
    frames=[];allspots=[];unique={}
    def inspect(sub,tag,provenance):
        i=int(sub.name[3:])
        info,peaks=native.detect(sub)
        html=(sub/'OneDisk.html').read_text(encoding='utf8',errors='ignore')
        assert all(x in html for x in ('Optic (Index 1.49, Absorption 0)','Optical Polished','Source: LED','Opaque','1 W; 679.508 lm','Mirror Reflectance 0 %'))
        frames.append(dict(group=tag,source=provenance,**info))
        print(tag,info,peaks,flush=True)
        for j,spot in enumerate(peaks):
            row=dict(id=i,group=tag,rank=j+1,**spot)
            allspots.append(row)
            if len(peaks)==1 and tag.startswith('new'):unique[i]=row
        native.write_csv(out/'frames.csv',frames)
        native.write_csv(out/'candidates.csv',allspots)
        return len(peaks)
    for i,groups in [(55,['full55','scan','retry']),(6,['scan','retry']),(56,['scan','retry'])]:
        for g in groups:
            source=BASE/meta[g]['folder']/f'LED{i:03}'
            ss=json.loads((source.parent/'settings.json').read_text())
            assert np.allclose(ss['observer'],t.C) and np.allclose(ss['frame'],im.ORIENTATION)
            assert ss['spectrum']==[0,1,0] and ss['diameter_mm']==1 and ss['sampled_nm']==[549,550,551]
            assert (source.parent/'lamp_positions.csv').read_bytes()==(BASE/'arc100.csv').read_bytes()
            dst=out/g/source.name
            shutil.copytree(source,dst)
            shutil.copy2(source.parent/'settings.json',dst.parent/'settings.json')
            inspect(dst,g,source.relative_to(BASE).as_posix())
    def batch(ids,tag):
        with new_project(args) as (server,proj):
            t.build_sphere(proj,args.levels)
            face,sim=im.features(proj,lamps[ids[0]],args)
            proj.commit()
            for j,i in enumerate(ids):
                if j:
                    im.position_disk(face,lamps[i],args.diameter)
                    face.commit()
                sub=out/tag/f'LED{i:03}'
                sub.mkdir(parents=True)
                im.save_maps(server,sim,sub,True)
                inspect(sub,tag,'experiment02')
    batch([101,102,103,104,105,106],'new1024')
    empty=[f['id'] for f in frames if f['group']=='new1024' and f['status']=='empty']
    if empty:
        args.passes=2048
        batch(empty,'new2048')
    # Archive independent candidate lists before any comparison to CAD.
    for row in allspots:
        L=lamps[row['id']]
        p=t.front(L)
        uv=project((p-t.C)/np.linalg.norm(p-t.C))
        row.update(pred_u=uv[0],pred_v=uv[1],delta_px=np.linalg.norm(uv-[row['u_px'],row['v_px']]))
    native.write_csv(out/'spot_scores.csv',allspots)
    if not unique:return
    inputs=out/'inputs'
    inputs.mkdir()
    cases=[emit(inputs,i,row['u_px'],row['v_px']) for i,row in unique.items()]
    def place(det,i):
        n=t.unit(t.O-lamps[i])
        x=t.unit(np.cross(n,np.eye(3)[np.argmin(abs(n))]))
        det.axis_system=np.r_[lamps[i],x,np.cross(n,x),n].tolist()
        det.integration_direction=n.tolist()
        det.dimensions.x_start=det.dimensions.y_start=-.5
        det.dimensions.x_end=det.dimensions.y_end=.5
        det.commit()
    def air(det,i):
        rays=np.fromfile(inputs/f'LED{i:03}.ray','<f4')[7:].reshape(-1,13)
        k=t.unit(rays[:,3:6].astype(float).mean(0))
        x=t.unit(np.cross(k,t.Y))
        det.axis_system=np.r_[t.C+k*100,x,np.cross(-k,x),-k].tolist()
        det.integration_direction=(-k).tolist()
        det.commit()
    pol=[]
    for role,callback in [('air',air),('reverse',place)]:
        args.air_only=(role=='air')
        args.out=out/role
        t.solve(args,cases,callback)
        for i in unique:
            val=native.polar(args.out/f'LED{i:03}',role)
            if role=='air':
                assert val['rho']<1e-5 and abs(val['circular_ratio'])<.001
            else:
                p=t.front(lamps[i])
                theta=.5*np.arccos(t.unit(t.C-p)@t.unit(lamps[i]-p))
                val.update(rho_ref=degree(theta),delta_rho=val['rho']-degree(theta))
            pol.append(dict(role=role,**val))
            native.write_csv(out/'polar.csv',pol)
            print(pol[-1],flush=True)
if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
