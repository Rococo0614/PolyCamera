"""Windows. Native, oblique, registered K=1 optical data. No mesh pose or lamp sweep as extra views."""
from __future__ import annotations

import argparse
import json
import math
import platform
from pathlib import Path
import time

import numpy as np
import export_lucid_native as native
import preview_dofp_topview as scene_def

ROOT=native.ROOT
OUT=ROOT/'cache/dofp_oblique'
CFG=json.loads((ROOT/'polar_representation/configs/oblique_lucid.json').read_text())
CAM=CFG['camera']
LAMP=CFG['lamp']
W,H=CFG['native_wh']
OW,OH=CFG['score_wh']
CENTER=np.array(CAM['centre'],dtype='f')
S=math.sqrt(.5)
AXES=np.array([[-S,S,0],[-.5,-.5,S],[.5,.5,S]],'f')  # camera right, up, toward camera
ORIGIN=CENTER+CAM['radius_mm']*AXES[2]


def scene(mi,o,position,beta,width):
    az,tilt=LAMP['positions'][position]
    obj=scene_def.scene(mi,o['obj'],az,tilt,beta,W,H,turn=o['yaw'],spectral_rgb=True,geometry=o)
    p=mi.traverse(obj)
    p['camera.to_world']=mi.Transform4f(mi.ScalarTransform4f.look_at(origin=ORIGIN,target=CENTER,up=[0,0,1]))
    p['camera.x_fov']=2*math.degrees(math.atan(width/(2*CAM['radius_mm'])))
    p.update()
    return obj


def surface(mi,obj,width):
    y,x=np.mgrid[:OH,:OW].astype('f')
    uv=mi.Point2f(((x+.5)/OW).ravel(),((y+.5)/OH).ravel())
    r,_=obj.sensors()[0].sample_ray(0,.5,uv,[.5,.5])
    si=obj.ray_intersect(r)
    pos,n=[np.asarray(v).T.reshape(OH,OW,3).copy() for v in (si.p,si.n)]
    assert np.isfinite(pos).all()
    mask=(pos[...,2]>.002)&(pos[...,2]<95)
    assert mask.any() and pos[...,2].max()<95, 'Emitter in field of view'
    local=(pos-ORIGIN)@AXES.T
    depth=-local[:,:,2]
    xy=local[:,:,:2]/depth[...,None]
    pix=np.stack((x+.5-OW/2,OH/2-y-.5),-1)
    np.testing.assert_allclose(xy*OW*CAM['radius_mm']/width,pix,atol=.012)
    np.testing.assert_allclose(np.linalg.norm(n[mask],axis=1),1,atol=.001)
    yy,xx=np.where(mask)
    margin=min(xx.min()/OW,yy.min()/OH,1-(xx.max()+1)/OW,1-(yy.max()+1)/OH)
    return dict(mask=mask,normal=n@AXES.T,height=np.where(mask,pos[:,:,2],0),depth=depth,
                point=pos,margin=float(margin))


def write_npz(path,**data):
    tmp=path.with_suffix('.tmp.npz')
    np.savez(tmp,**data)
    tmp.replace(path)


def export(mi,obj,tag,seed,path,base):
    field=native.trace(mi,obj,seed)
    data={'reference':native.integrate_pixels(field,OW,OH)}
    if base:
        for w,h in CFG['scales'][:-1]:
            data[f'raw{w}']=native.mosaics(native.integrate_pixels(field,w,h))
    for j,gain in enumerate(LAMP['gain']):
        raw=native.mosaics(field*gain)
        data[f'g{j}']=raw[:2].copy()
        if j==1:data['null']=raw[2].copy()
    write_npz(path,**data)


def main(args):
    import mitsuba as mi
    mi.set_variant('cuda_ad_spectral_polarized')
    assert platform.system()=='Windows'
    assert [W,H]==native.CAM['resolution_px'] and native.CAM['polarizer_tile_deg']==[[90,45],[135,0]]
    assert CFG['spp']==native.CFG['spp'] and CFG['psf_sigma']==native.CFG['psf_sigma_native_px']
    assert (CAM['theta'],CAM['phi'],LAMP['size_mm'],LAMP['radius_mm'])==(45,45,120,290)
    index=json.loads(native.SPLIT.read_text())
    original=json.loads((ROOT/'demo/pre_unit/dofp_geometry/training.json').read_text())
    assert native.sha(native.SPLIT)==original['input_sha256']
    records=[{k:o[k] for k in ('id','split','obj','scale','offset_mm','yaw')} for o in index['instance']]
    OUT.mkdir(exist_ok=True)
    spec=dict(config=CFG,records=records,camera_origin=ORIGIN.tolist(),axes=AXES.tolist(),engine=mi.__version__,variant=mi.variant(),
              input_sha256=native.sha(native.SPLIT),scripts={p.name:native.sha(p) for p in (Path(__file__),Path(native.__file__),Path(scene_def.__file__))})
    plan=OUT/'plan.json'
    if plan.exists():assert json.loads(plan.read_text())==spec
    else:plan.write_text(json.dumps(spec,indent=2)+'\n')
    before=[];after=[]
    for o in records:
        dest=OUT/(o['id']+'_gt.npz')
        if not dest.exists():
            prev=surface(mi,scene(mi,o,0,None,CAM['reference_width_mm']),CAM['reference_width_mm'])
            gt=surface(mi,scene(mi,o,0,None,CAM['width_mm']),CAM['width_mm'])
            write_npz(dest,**gt,old_margin=prev['margin'])
        with np.load(dest) as z:
            before.append(float(z['old_margin']));after.append(float(z['margin']))
    print('FOV old and expanded min / n >=5%',min(before),sum(m>=.05 for m in before),min(after),sum(m>=.05 for m in after),flush=True)
    assert min(after)>.045
    if args.check:return
    jobs=[]
    order=sorted(enumerate(records),key=lambda v:v[1]['split']!='demo')
    for a in (0,1,2,3,4):
        for p in range(4):
            for i,o in order:
                if a>=3 and o['split']!='demo':continue
                jobs.append((i,o,p,a,0))
    for a in range(5):
        for i,o in order:
            if o['split']=='demo':jobs.append((i,o,0,a,1))
    for k,(i,o,p,a,rep) in enumerate(jobs[:args.limit]):
        beta=(LAMP['axes']+[0,90])[a]
        tag=f"{o['id']}_{p}_{a}"+('_repeat' if rep else '')
        path=OUT/(tag+'.npz')
        sig=path.with_suffix('.sha256')
        if sig.exists() and path.exists():continue
        t=time.monotonic()
        obj=scene(mi,o,p,beta,CAM['width_mm'])
        with np.load(OUT/(o['id']+'_gt.npz')) as gt:
            check=surface(mi,obj,CAM['width_mm'])
            np.testing.assert_array_equal(check['mask'],gt['mask'])
            np.testing.assert_allclose(check['height'],gt['height'],atol=.003)
        seed=CFG['render_seed']+i*5000+p*1000+a*100+rep*80
        export(mi,obj,tag,seed,path,p==a==0)
        sig.write_text(native.sha(path))
        print(k+1,len(jobs),tag,seed,round(time.monotonic()-t,2),flush=True)
    if args.limit is None:
        (OUT/'complete.json').write_text(json.dumps(dict(count=len(jobs),plan_sha256=native.sha(plan))))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check',action='store_true')
    cli.add_argument('--limit',type=int)
    main(cli.parse_args())
