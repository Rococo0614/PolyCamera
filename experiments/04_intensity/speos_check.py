"""Original Speos Inverse smoke test on the first thirty-lamp exposure."""
import sys
from pathlib import Path
import numpy as np
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'03_coaxial'))
import render as r
from design import native,X,Y,Z,N,world,panel,json,write
def prepare(d):
    from trace import solid
    d.mkdir(exist_ok=True,parents=True)
    for s in ['plate','cylinder','step','free']:
        v,t,n=solid(s)
        a,b,c=v[t].transpose(1,0,2)
        bad=np.einsum('ni,ni->n',np.cross(b-a,c-a),n[t].mean(1))<0
        t[bad]=t[bad,::-1]
        np.savez_compressed(d/(s+'.npz'),v=v,t=t,n=n)
def run(d,out):
    out.mkdir(exist_ok=False,parents=True)
    args=r.settings()
    cfg=dict(index=N,visual='Inverse only, one frame per object; no Stokes layers',levels='meshes in scene_inputs',
        direction=(-Z).tolist(),frame1=world(panel('fan',100,30)[0],100).tolist(),passes=1024,
        diameter=1.,radiant_W=1,observer=r.im.C.tolist(),orientation=r.im.ORIENTATION,crop=[632,432],spectrum_nm=[549,550,551])
    (out/'settings.json').write_text(json.dumps(cfg,indent=2))
    with r.new_project(args) as (server,proj):
        root=proj.create_root_part().commit()
        body=root.create_body(name='Part').commit()
        face=body.create_face(name='Outer')
        report=[]
        for idx,s in enumerate(['plate','cylinder','step','free']):
            data=np.load(d/(s+'.npz'))
            face.vertices=data['v'].ravel().tolist()
            face.facets=data['t'].ravel().tolist()
            face.normals=data['n'].ravel().tolist()
            face.commit()
            if not idx:
                mat=proj.create_optical_property(name='PMMA149')
                mat.set_surface_opticalpolished()
                vol=mat.set_volume_optic()
                vol.index=N
                vol.absorption=0.
                vol.constringence=None
                mat.geometries=[body]
                mat.commit()
                r.im.disk=r.sheet
                light,sim=r.im.features(proj,np.array(cfg['frame1']),args)
                proj.commit()
            sub=out/s/'LED001'
            sub.mkdir(parents=True,exist_ok=False)
            r.im.save_maps(server,sim,sub,True)
            info,peaks=native.detect(sub)
            write(sub/'candidates.csv',peaks)
            report.append(dict(shape=s,**info))
            write(out/'frames.csv',report)
            print(s,info,flush=True)
if __name__=='__main__':
    if sys.argv[1]=='prepare':prepare(here/'scene_inputs')
    else:run(here/'scene_inputs',here/sys.argv[1])
