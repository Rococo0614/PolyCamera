"""Windows: render registered light groups and first-hit surface references for WSL."""
from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage

import dofp_rgb_control as optics
import preview_dofp_topview as pt
from polrep.color_dofp import tiled_layout

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT/'polar_representation/configs/controlled_dofp_pilot.json'
CFG = json.loads(CONFIG.read_text(encoding='utf8'))
DEST = ROOT/'cache/dofp_geometry'
W,H = CFG['sensor_wh']
OW,OH = CFG['output_wh']


def instances():
    rng=np.random.default_rng(CFG['split_seed'])
    for split,n in CFG['split_per_family'].items():
        for obj in pt.SUBJECTS:
            for i in range(n):
                if split=='demo':
                    scale,offset,yaw=[1.0]*3,[0.,0.],0.
                else:
                    r=rng.uniform(0.69,1.065)
                    scale={'step':[r,rng.uniform(.78,1.1),rng.uniform(.67,1.32)],
                           'sphere':[r,r,r], 'cup':[r,r,rng.uniform(.68,1.09)]}[obj]
                    offset=rng.uniform(-5,5,2).tolist()
                    yaw=float(rng.uniform(0,360)) if obj=='step' else 0.
                yield dict(id=f'{split}_{obj}_{i:02}',obj=obj,split=split,scale=scale,offset_mm=offset,yaw=yaw)


def first_hit(mi,scene):
    # Independent camera-centre rays, in mm. Transparent materials use the
    # nearest external interface, not the background seen in transmission.
    y,x=np.mgrid[:OH,:OW].astype('f')
    uv=mi.Point2f(((x+.5)/OW).ravel(),((y+.5)/OH).ravel())
    ray,_=scene.sensors()[0].sample_ray(0,.5,uv,[.5,.5])
    si=scene.ray_intersect(ray)
    def image(v): return np.asarray(v).T.reshape(OH,OW,3).copy()
    pos,n=image(si.p),image(si.n)
    valid=(pos[...,2]>.002)&(pos[...,2]<95)
    fx=350*OW/139.28
    xy=np.stack([x+.5-OW/2,OH/2-y-.5],axis=-1)
    reprojection=(pos[...,:2]*fx)/(390-pos[...,2:])
    np.testing.assert_allclose(reprojection,xy,atol=0.002)
    np.testing.assert_allclose(np.linalg.norm(n[valid],axis=-1),1,atol=0.001)
    if valid[0].any() or valid[-1].any() or valid[:,0].any() or valid[:,-1].any():
        raise ValueError('Target touches the image border')
    return np.where(valid,pos[...,2],0).astype('f'), n.astype('f'), valid


def render(mi,instance,index):
    obj=instance['obj']
    iy,ix=np.indices((H,W))
    bayer=np.tile([[0,1],[1,2]],(H//2,W//2))
    colors,angles=tiled_layout((H,W))
    table=[]
    raw=[]
    labels=None
    for p,(pos,(az,tilt)) in enumerate(CFG['light_positions'].items()):
        for light,angle in CFG['source_axes'].items():
            scene=pt.scene(mi,obj,az,tilt,angle,W,H,turn=instance['yaw'],spectral_rgb=True,geometry=instance)
            if labels is None:
                labels=first_hit(mi,scene)
            if instance['split']=='demo':
                # Reuse the actual RGB-control radiance fields for the demo.
                original=np.load(optics.CACHE/f'{obj}_{pos}_{light}.npy',allow_pickle=False).mean(0)
                field=np.stack([cv2.resize(original[:,:,ch],(W,H),interpolation=cv2.INTER_AREA)
                                for ch in range(3)],axis=2)
            else:
                field=optics.integrate(mi,scene,CFG['spp'],100000+1000*index+100*p)
            field=ndimage.gaussian_filter(field,(.85,.85,0,0),mode='reflect')
            rgb=field[iy,ix,0,bayer]
            analyzer=pt.angle_rgb_from_stokes(field)[iy,ix,angles,colors]
            for gain in CFG['power']:
                raw.append(np.rint(np.clip(gain*np.stack([rgb,analyzer])/pt.SCALE,0,1)*4095).astype('uint16'))
                table.append([az,tilt,angle,gain])
    path=DEST/(instance['id']+'.npz')
    h,n,mask=labels
    np.savez_compressed(path,raw=np.stack(raw),height=h,normal=n,mask=mask)
    return dict(**instance,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),pixels=int(mask.sum())),table


def main():
    import mitsuba as mi
    mi.set_variant('cuda_ad_spectral_polarized')
    if platform.system()!='Windows':
        raise RuntimeError('Run optical synthesis on the Windows host')
    DEST.mkdir(exist_ok=True)
    records=[]
    for i,instance in enumerate(instances()):
        rec,lights=render(mi,instance,i)
        records.append(rec)
        if i%6==5 or instance['split']=='demo':
            print(i+1,instance['id'],rec['pixels'],flush=True)
    manifest=dict(config=CFG,host=platform.system(),mitsuba=mi.__version__,variant=mi.variant(),
                  instance=records,lights=lights,raw_axes=['light','bayer_or_cpfa','y','x'],
                  label='height above table (mm); nearest surface, X right Y up Z toward sensor',
                  focal_px=350*OW/139.28,camera_z_mm=390,seed='100000+1000*instance+100*position, 8 spp per block')
    (DEST/'index.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
    print('Exported',len(records),'instances ×',len(lights),'conditions; both sensor mosaics')


if __name__=='__main__':
    main()
