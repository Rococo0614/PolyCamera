"""Native stand-alone Inverse validation. A job result is never an input to our decoder."""
import sys,json
from pathlib import Path
import numpy as np
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'03_coaxial'))
import render as r
from design import C,N,world,panel,write,native
def solve(dest):
    dest.mkdir(exist_ok=False,parents=True)
    a=r.settings()
    a.passes=384
    xy=world(panel('fan',100,30),100)
    mesh=np.load(here.parent/'04_intensity/scene_inputs/free.npz')
    (dest/'settings.json').write_text(json.dumps(dict(version=a.version,camera=C.tolist(),scales=[1,.94],
        target='free.npz; scale about camera',n=N,passes_requested=a.passes,lights=xy.tolist(),
        diameter_mm=1.,radiant_W=1,wavelength_nm=550,cropOrigin=[632,432],unit='mm',sensor='radiance only'),indent=2))
    log=[]
    with r.new_project(a) as (server,proj):
        root=proj.create_root_part().commit()
        body=root.create_body(name='Freeform').commit()
        face=body.create_face(name='Outer')
        for name,scale in [('A',1.),('B',.94)]:
            face.vertices=(C+scale*(mesh['v']-C)).ravel().tolist()
            face.facets=mesh['t'].ravel().tolist()
            face.normals=mesh['n'].ravel().tolist()
            face.commit()
            if name=='A':
                mat=proj.create_optical_property(name='PMMA149')
                mat.set_surface_opticalpolished()
                vol=mat.set_volume_optic()
                vol.index=N
                vol.absorption=0.
                vol.constringence=None
                mat.geometries=[body]
                mat.commit()
                r.im.disk=r.sheet
                emitter,sim=r.im.features(proj,xy[0],a)
                proj.commit()
            for i,pos in enumerate(xy,1):
                r.im.position_disk(emitter,pos,a.diameter)
                emitter.commit()
                sub=dest/name/f'LED{i:03}'
                sub.mkdir(parents=True,exist_ok=False)
                r.im.save_maps(server,sim,sub,True)
                m=native.report(sub,False)
                print(name,i,m,flush=True)
                log.append(dict(shape=name,frame=i,**m))
                write(dest/'jobs.csv',log)
if __name__=='__main__':solve(here/sys.argv[1])
