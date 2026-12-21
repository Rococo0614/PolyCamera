"""Matched ordinary/linear illumination × Bayer/CPFA top-view imaging controls.

Use the same geometric scene and noise-free 12-bit response as the earlier
preview. Trace spectral transport only once for each optical state; feed S0
directly to Bayer, and S0,S1,S2 through the four analyzers to the CPFA.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

import preview_dofp_topview as pt
from polrep.color_dofp import COLOR_LAYOUT, ANGLE_LAYOUT


CACHE = pt.ROOT / 'cache/dofp_rgb_control'
OUT = pt.ROOT / 'demo/pre_unit/dofp_rgb_control'
FIGURES = pt.ROOT / 'demo/pre_unit/images/opening_v3'
POSES = {'right':(0,45), 'upper':(90,45), 'steep':(0,30), 'grazing':(0,60)}
LIGHTS = {'U':None, 'P0':0, 'P45':45, 'P90':90, 'P135':135}
POWERS = (0.5,1.0,2.0)
Y = np.array([0.2126,0.7152,0.0722],dtype=np.float32)


def integrate(mi, model, samples, seed):
    # Independent half runs also provide a numerical repeatability diagnostic.
    total = None
    for offset in range(0, samples, 8):
        film = np.asarray(mi.render(model,seed=seed+offset//8,spp=8))
        if film.shape[-1]!=15 or not np.isfinite(film).all():
            raise ValueError('Expected finite linear RGB and four RGB Stokes AOVs')
        if not np.allclose(film[:,:,:3],film[:,:,3:6],rtol=1e-5,atol=1e-6):
            raise ValueError('RGB film and S0 disagree')
        if total is None:
            total = np.zeros((*film.shape[:2],3,3),dtype=np.float64)
        total += film[:,:,3:12].reshape(total.shape)
    return (total * (8/samples)).astype('f')


def trace(samples):
    import mitsuba as mi
    mi.set_variant('cuda_ad_spectral_polarized')
    if samples<16 or samples%16:
        raise ValueError('Use an integer multiple of 16 samples per pixel')
    CACHE.mkdir(exist_ok=True)
    test = {}
    for light, angle in LIGHTS.items():
        scene = pt.scene(mi,None,0,0,angle,64,64,control=True,spectral_rgb=True)
        s = integrate(mi,scene,128,417)[30:34,30:34].mean(axis=(0,1))
        test[light] = s.tolist()
        a = np.deg2rad(2*(angle or 0))
        expected = np.array([0,0] if angle is None else [np.cos(a),np.sin(a)])
        np.testing.assert_allclose((s[1:]/s[0]).T,np.tile(expected,(3,1)),atol=0.001)
        np.testing.assert_allclose(s[0],test['U'][0],rtol=0.001)
    seeds = [23401,80203]
    print('Equal transmitted white reference and analyzer axes verified',flush=True)
    for obj in pt.SUBJECTS:
        for pos,(az,tilt) in POSES.items():
            for light,angle in LIGHTS.items():
                model=pt.scene(mi,obj,az,tilt,angle,pt.W,pt.H,spectral_rgb=True)
                pair=np.stack([integrate(mi,model,samples//2,seed) for seed in seeds])
                np.save(CACHE/f'{obj}_{pos}_{light}.npy',pair,allow_pickle=False)
            print(obj,pos,'five sources traced',flush=True)
    meta = {'engine':mi.__version__,'variant':mi.variant(),'spp':samples,'half_seeds':seeds,
            'source_check':test,'poses_azimuth_tilt_deg':POSES,'lights_deg':LIGHTS,
            'powers':POWERS,'width':pt.W,'height':pt.H,'white':'D65',
            'scale':pt.SCALE,'bits':12,'camera_psf_sigma_px':0.85}
    (CACHE/'trace.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='utf8')


def kernels():
    # The ordinary and polarized sensors use the same native pixel grid.
    # They have different sampling densities per component. Use normalized
    # bilinear interpolation for Bayer and the repository's 9x9 CPFA tent.
    bayer = np.tile([[0,1],[1,2]],(pt.H//2,pt.W//2))
    cpfa = np.tile(3*ANGLE_LAYOUT+COLOR_LAYOUT,(pt.H//4,pt.W//4))
    for index, size, channels in ((bayer,2,3),(cpfa,5,12)):
        ramp = np.r_[1:size+1,size-1:0:-1].astype('f')
        masks = np.eye(channels,dtype='f')[index]
        norm = cv2.sepFilter2D(masks,-1,ramp,ramp,borderType=cv2.BORDER_REFLECT_101)
        if np.min(norm)<=0:
            raise ValueError('Incomplete color sampling')
        yield index,masks,ramp,norm


def mosaic(values, kernel):
    index,masks,ramp,norm=kernel
    plane=np.take_along_axis(values,index[...,None],axis=-1)[...,0]
    counts=np.rint(np.clip(plane/pt.SCALE,0,1)*4095).astype('f')
    image=cv2.sepFilter2D(counts[...,None]*masks,-1,ramp,ramp,borderType=cv2.BORDER_REFLECT_101)/norm
    return image,counts


def sensors(field,filters):
    s0,s1,s2=field.transpose(2,0,1,3)
    rgb,raw_rgb=mosaic(s0,filters[0])
    views=0.5*np.concatenate((s0+s1,s0+s2,s0-s1,s0-s2),axis=-1)
    cpfa,raw_cpfa=mosaic(views,filters[1])
    a=cpfa.reshape(pt.H,pt.W,4,3)@Y
    i0,i45,i90,i135=a.transpose(2,0,1)
    reconstructed=0.5*(i0+i45+i90+i135)
    common=(np.maximum(raw_cpfa,raw_rgb)<4095)&(np.minimum(raw_cpfa,raw_rgb)>0)
    good=ndimage.minimum_filter(common,size=9) & (reconstructed>=12)
    return {'rgb':rgb,'Y':rgb@Y,'s0':reconstructed,'s1':i0-i90,'s2':i45-i135,
            'good':good,'rgb_sat':raw_rgb==4095,'cpfa_sat':raw_cpfa==4095}


def stats(data,roi):
    y,s0,s1,s2=[float(np.mean(data[name][roi],dtype=np.float64)) for name in ('Y','s0','s1','s2')]
    return {'Y':y,'S0':s0,'S1':s1,'S2':s2,'q':s1/max(s0,1e-9),'u':s2/max(s0,1e-9),
            'pooled_dolp':float(np.hypot(s1,s2))/max(s0,1e-9),
            **{name:float(data[name][roi].mean()) for name in ('good','rgb_sat','cpfa_sat')}}


def evaluate():
    config=json.loads((CACHE/'trace.json').read_text(encoding='utf8'))
    if config['lights_deg']!=LIGHTS or config['poses_azimuth_tilt_deg']!={k:list(v) for k,v in POSES.items()}:
        raise ValueError('Unexpected illumination matrix')
    OUT.mkdir(exist_ok=True)
    filters=list(kernels())
    results={}
    images={}
    for obj in pt.SUBJECTS:
        x,y,r,_=pt.PATCH[obj]
        local=np.zeros((pt.H,pt.W),bool)
        local[y-r:y+r,x-r:x+r]=True
        region=pt.reference_roi(obj)
        records={}
        for pos in POSES:
            for light in LIGHTS:
                raw=np.load(CACHE/f'{obj}_{pos}_{light}.npy',allow_pickle=False)
                field=ndimage.gaussian_filter(raw.mean(axis=0),(0.85,0.85,0,0),mode='reflect')
                for gain in POWERS:
                    sample=sensors(gain*field,filters)
                    key=f'{pos}_{light}_{gain:g}'
                    records[key]={'region':stats(sample,region),'patch':stats(sample,local)}
                    if pos=='right' and light in ('U','P45','P135') and gain==1:
                        records[key]['repeat']=[stats(sensors(ndimage.gaussian_filter(f,(0.85,0.85,0,0),mode='reflect'),filters),local) for f in raw]
                    if (light=='U' and (gain==1 or pos=='right')) or (pos=='right' and gain==1):
                        images[obj,key]=sample
        results[obj]=records
        print(obj,'RGB: region / local Y and DoFP local q,u',flush=True)
        for key in ('right_U_0.5','right_U_1','right_U_2','upper_U_1','steep_U_1','grazing_U_1','right_P0_1','right_P45_1','right_P90_1','right_P135_1'):
            row=records[key]; p=row['patch']
            print(key,*(round(value,4) for value in (row['region']['Y'],p['Y'],p['q'],p['u'],p['rgb_sat'],p['cpfa_sat'])))
    config.update({'objects':pt.SPEC,'patch_xy_halfwidth':pt.PATCH,'measurements':results})
    (OUT/'measurements.json').write_text(json.dumps(config,indent=2,allow_nan=False,ensure_ascii=False)+'\n',encoding='utf8')
    return images,results


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spp',type=int,default=512)
    parser.add_argument('--cached',action='store_true')
    options=parser.parse_args()
    if not options.cached:
        trace(options.spp)
    images,results=evaluate()
