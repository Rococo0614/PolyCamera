"""Top-view, one-factor DoFP preview. Requires Mitsuba 3.9.1, NumPy, SciPy and Pillow.

All distances are mm. One virtual camera frame per illumination; no Speos
hardware calibration, fitted material parameters or cross-frame fusion.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np
from scipy import ndimage
from PIL import Image, ImageDraw, ImageFont
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'polar_representation/src'))
from polrep.color_dofp import sample_color_dofp, reconstruct_angle_rgb_tent
from polrep.sfp import angle_rgb_from_stokes, stokes_from_angle_rgb

CACHE = ROOT / 'cache/dofp_topview'
OUT = ROOT / 'demo/pre_unit/dofp_topview'
W, H = 612, 512
SUBJECTS = ('step', 'sphere', 'cup')
# Azimuth relative to object X, polar angle from vertical, source transmission
# axis from the local s direction toward the local p direction, relative power.
CASES = {
    'base': (0, 45, 0, 1), 'half': (0, 45, 0, 0.5), 'double': (0, 45, 0, 2),
    'az90': (90, 45, 0, 1), 'tilt30': (0, 30, 0, 1), 'tilt60': (0, 60, 0, 1),
    'neutral': (0, 45, None, 1), 'pol45': (0, 45, 45, 1),
    'pol90': (0, 45, 90, 1), 'pol135': (0, 45, 135, 1),
    'tt90': (0, 45, 0, 1),
}


def glass_cup(mi, geometry=None):
    """Watertight revolved tumbler: OD 76, ID 70, H 80, base 5, 1.5 mm rolled rim."""
    segments = 256
    ring = [(37,0), (38,1)]
    ring += [(36.5+1.5*math.cos(a),78.5+1.5*math.sin(a)) for a in np.linspace(0,math.pi,17)]
    ring += [(35,6), (34,5)]
    verts = [(r*math.cos(a),r*math.sin(a),z) for r,z in ring
             for a in np.arange(segments)*(2*math.pi/segments)]
    lower, upper = len(verts), len(verts)+1
    verts.extend([(0,0,0),(0,0,5)])
    faces = []
    for i in range(segments):
        j = (i+1)%segments
        a,b = i,j
        faces.append((lower,b,a))
        for _ in ring[1:]:
            faces.extend([(a,b,b+segments),(a,b+segments,a+segments)])
            a,b = a+segments,b+segments
        faces.append((upper,a,b))
    if geometry:
        sx,sy,sz = geometry['scale']
        dx,dy = geometry['offset_mm']
        verts = [(dx+x*sx,dy+y*sy,z*sz) for x,y,z in verts]
    props = mi.Properties()
    props['bsdf'] = mi.load_dict(dielectric(1.52))
    mesh = mi.Mesh('cup',len(verts),len(faces),props)
    params = mi.traverse(mesh)
    params['vertex_positions'] = np.asarray(verts,dtype=np.float32).ravel()
    params['faces'] = np.asarray(faces,dtype=np.uint32).ravel()
    params.update()
    return mesh


def dielectric(index):
    return {'type':'dielectric','int_ior':index,'ext_ior':1.0}


def scene(mi, obj, az, tilt, pol, width, height, control=False, turn=0, *, spectral_rgb=False, geometry=None):
    T = mi.ScalarTransform4f
    look = T.look_at(origin=[0,0,390],target=[0,0,40],up=[0,1,0])
    cfg = {'type':'scene',
           'integrator':{'type':'stokes','nested':{'type':'volpath','max_depth':16,'rr_depth':8}},
           'camera':{'type':'perspective','to_world':look,'fov_axis':'x',
                     'fov':math.degrees(2*math.atan(139.28/700)),
                     'film':{'type':'hdrfilm','pixel_format':'luminance','width':width,'height':height,
                             'filter':{'type':'box'}}}}
    # A 120 mm square area source is aimed at the nominal measurement centre.
    # The ideal polarizer (or equal-throughput neutral filter) is 0.5 mm ahead.
    a,b = np.radians([az,tilt])
    radial = np.array([np.cos(a)*np.sin(b),np.sin(a)*np.sin(b),np.cos(b)])
    s = np.array([-np.sin(a),np.cos(a),0.0])
    origin = np.array([0,0,40])+290*radial
    frame = np.eye(4)
    frame[:3,:3] = np.column_stack((s,np.cross(-radial,s),-radial))
    frame[:3,3] = origin
    if control:
        frame = np.eye(4)
    cfg['source'] = {'type':'rectangle','to_world':T(frame)@T.scale([60,60,1]),
                     'emitter':{'type':'area','radiance':2.0}}
    cfg['sheet'] = {'type':'rectangle','to_world':T(frame)@T.translate([0,0,0.5])@T.scale([63,63,1]),
                    'bsdf':{'type':'polarizer','polarizing':pol is not None,'theta':-float(pol or 0)}}
    if spectral_rgb:
        # Use the same geometry as the monochrome preview. Remove the sheet for
        # ordinary illumination. Compensate ideal polarizer loss at the source.
        cfg['camera']['film']['pixel_format'] = 'rgb'
        cfg['source']['emitter']['radiance'] = {'type':'d65', 'scale':1.0 if pol is None else 2.0}
        if pol is None:
            del cfg['sheet']
    if control:
        return mi.load_dict(cfg)
    cfg['table'] = {'type':'rectangle','to_world':T.scale([500,500,1]),
                    'bsdf':{'type':'diffuse','reflectance':0.18}}
    sx,sy,sz = geometry['scale'] if geometry else (1.,1.,1.)
    dx,dy = geometry['offset_mm'] if geometry else (0.,0.)
    if obj == 'step':
        # An absorbing substrate, a depolarizing diffuse return and a rough
        # Fresnel lobe. The 5% is the effective diffuse component, not total R.
        black = {'type':'blendbsdf','weight':0.25,
                 'bsdf_0':{'type':'diffuse','reflectance':0.05/0.75},
                 'bsdf_1':{'type':'roughconductor','distribution':'ggx','alpha':0.22,
                           'eta':1.50,'k':0.0}}
        for i in range(4):
            h = 10*(i+1)*sz
            cfg[f'tread_{i}'] = {'type':'cube','bsdf':black,
                'to_world':T.translate([dx,dy,0])@T.rotate([0,0,1],turn)@T.translate([(-33.75+22.5*i)*sx,0,h/2+0.01])@T.scale([11.25*sx,25*sy,h/2])}
    elif obj == 'sphere':
        cfg['pmma'] = {'type':'sphere','center':[dx,dy,40*sz+0.01],'radius':40*sx,'bsdf':dielectric(1.49)}
    elif obj == 'cup':
        cfg['cup'] = glass_cup(mi,geometry)
        cfg['table']['to_world'] = T.translate([0,0,-0.01])@T.scale([500,500,1])
    else:
        raise ValueError(obj)
    return mi.load_dict(cfg)


def trace(mi, model, spp, seed):
    # In 3.9.1 the monochrome Stokes AOVs are returned as replicated triples.
    image = np.asarray(mi.render(model,spp=spp,seed=seed))
    if image.shape[-1] == 13:
        stokes = image[...,1::3]
    elif image.shape[-1] == 5:
        stokes = image[...,1:]
    else:
        raise ValueError(image.shape)
    if not np.allclose(image[...,0],stokes[...,0]) or not np.isfinite(stokes).all():
        raise ValueError('Stokes readout failed')
    return stokes.copy()


def polarizer_check(mi):
    for angle in (None,0,45,90,135):
        frame = trace(mi,scene(mi,None,0,0,angle,64,64,True),8,37)
        value = frame[31:33,31:33].mean(axis=(0,1))
        phi = math.radians(2*(angle or 0))
        expected = [1,0,0,0] if angle is None else [1,math.cos(phi),math.sin(phi),0]
        np.testing.assert_allclose(value, expected, atol=0.001)


def run(spp, target, small=False):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    polarizer_check(mi)
    print('Stokes axis / equal-throughput references passed',flush=True)
    target.mkdir(parents=True,exist_ok=True)
    width,height=(204,172) if small else (W,H)
    if spp < 32 or spp % 32:
        raise ValueError('spp must be a positive multiple of 32')
    for obj in SUBJECTS:
        results={}
        for name,(az,tilt,pol,gain) in CASES.items():
            if gain != 1:
                continue  # linear radiometry: scale before sensor sampling
            if name=='tt90' and obj!='step':
                continue  # a 90-degree rotation maps both axisymmetric geometries onto themselves
            model=scene(mi,obj,az,tilt,pol,width,height,turn=90 if name=='tt90' else 0)
            sums=np.zeros((2,height,width,4),np.float64)
            for i in range(spp//16):
                sums[i%2] += trace(mi,model,16,7100+i)
            s=(sums.sum(axis=0)*(16/spp)).astype('f')
            if name=='base':
                results['independent_half_delta']=((sums[0]-sums[1])*(32/spp)).astype('f')
            results[name]=s
            print(obj,name,'mean S0',round(float(s[...,0].mean()),6),flush=True)
        np.savez_compressed(target/f'{obj}_fields.npz',**results)
    (target/'trace.json').write_text(json.dumps({'renderer':mi.__version__, 'variant':mi.variant(),
        'spp':spp,'seeds':[7100+i for i in range(spp//16)],'size':[width,height],
        'turntable_deg':{name:90 if name=='tt90' else 0 for name in CASES},
        'reused_fields':{'half':'base × 0.5','double':'base × 2','tt90 for sphere and cup':'base by axial symmetry'},
        'axes':['azimuth_deg','tilt_from_vertical_deg','linear_axis_deg_from_s','power_ratio'],
        'conditions':CASES},indent=2),encoding='utf-8')


SCALE = 0.16  # relative analyzer radiance giving 4095 DN
LABEL = {'step':'低反射台阶','sphere':'实心亚克力球','cup':'空玻璃杯'}
SPEC = {'step':'90 × 50 × 40 mm，四级等高，漫反射分量 5%，另含粗糙表面反射',
        'sphere':'直径 80 mm，透明 PMMA，折射率 1.49，光滑球面',
        'cup':'直立、杯口朝上，外径 76 mm，高 80 mm，壁厚 3 mm，底厚 5 mm，折射率 1.52'}
ROWS = [('base','基准','1× · 灯倾角 45°'),('half','功率 0.5×','只改变输出功率'),('double','功率 2×','只改变输出功率'),
        ('tt90','转台转 90°','灯与相机均固定'),('az90','灯位方位 90°','工件固定，灯移到上方'),
        ('tilt30','灯倾角 30°','从竖直方向量起'),('tilt60','灯倾角 60°','更接近掠射'),
        ('neutral','非偏振参照','同透过功率'),('pol45','源偏振轴 45°','固定灯位与工件'),
        ('pol90','源偏振轴 90°','固定灯位与工件'),('pol135','源偏振轴 135°','固定灯位与工件')]
PATCH = {'step':(454,256,15,'最高一级踏面'), 'sphere':(381,256,8,'右侧方形高光'), 'cup':(486,256,4,'右侧杯沿')}
INK, BLUE, GREEN, GREY = '#172e46','#225c96','#087362','#43586d'


def sensor(field):
    # This is an achromatic projection of the repository's generic 4x4 CPFA.
    # Analyzers are spatially interleaved, not four independent exposures.
    s = ndimage.gaussian_filter(field[...,:3],(0.85,0.85,0),mode='reflect')
    ideal = angle_rgb_from_stokes(s[...,None])[...,0]
    assert ideal.min() > -1e-6
    raw = sample_color_dofp(np.repeat(ideal[...,None],3,axis=-1))
    dn = np.rint(np.clip(raw/SCALE,0,1)*4095).astype(np.uint16)
    angles = reconstruct_angle_rgb_tent(dn.astype(float)).mean(axis=-1)
    stokes = stokes_from_angle_rgb(angles[...,None])[...,0]
    s0 = stokes[...,0]
    saturated = ndimage.maximum_filter(dn,9) >= 4095
    good = (s0 >= 12) & ~saturated
    qu = stokes[...,1:]/np.maximum(s0[...,None],1e-8)
    rho = np.linalg.norm(qu,axis=-1)
    return dn, angles, s0/2, rho, good, saturated, qu


@lru_cache(maxsize=None)
def font(size,bold):
    return ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc',size)


def label(canvas,x,y,text,size=32,color=INK,bold=False,anchor='mm'):
    ImageDraw.Draw(canvas).text((x,y),text,font=font(size,bold),anchor=anchor,fill=color)


def sheet(w,h,head,sub):
    page=Image.new('RGB',(w,h),'white')
    label(page,38,52,head,46,INK,True,'lm')
    label(page,40,119,sub,30,GREY,False,'lm')
    ImageDraw.Draw(page).line((40,161,w-40,161),fill=BLUE,width=4)
    return page


def thumbnail(values,kind='intensity',valid=None,sat=None):
    if kind=='intensity':
        # One fixed transfer for every material, condition and analyzer.
        x=np.arcsinh(values/4)/np.arcsinh(4095/4)
        rgb=np.repeat(np.uint8(255*np.clip(x,0,1))[...,None],3,axis=-1)
    elif kind=='rho':
        x=np.clip(values,0,1)
        rgb=np.stack([np.interp(x,[0,0.2,0.5,1],ch) for ch in
                      [(16,18,57,255),(33,107,197,231),(63,149,172,96)]],axis=-1).astype('uint8')
        rgb[~valid]=[37,36,41]
        rgb[sat]=[191,60,78]
    else:
        x=np.clip(values,-1,1)
        rgb=np.stack([np.interp(x,[-1,0,1],ch) for ch in
                      [(32,240,177),(86,240,37),(158,240,46)]],axis=-1).astype('uint8')
        rgb[~valid]=[60,60,66]
    return Image.fromarray(rgb)


def place(page,cell,x,y,w,h):
    page.paste(cell.resize((w,h),Image.Resampling.LANCZOS),(x,y))


def reference_roi(obj, rotated=False):
    # Fixed interior patches in the pinhole projection, not a GT quality mask.
    y,x=np.mgrid[:H,:W]
    fx=W*350/139.28
    r=np.hypot(x-(W-1)/2,y-(H-1)/2)
    if obj=='step':
        X,Y=(x-(W-1)/2)*350/fx,(y-(H-1)/2)*350/fx
        if rotated:
            X,Y=-Y,X
        return (abs(Y)<19)&(abs(X)<36)&(abs(X)>4)&(abs(abs(X)-21)>4)
    if obj=='sphere':
        return r<fx*40/math.sqrt(350**2-40**2)-6
    return (r>fx*35/310-4)&(r<fx*38/310+4)


def patch_values(obj,ang):
    x,y,r,_ = PATCH[obj]
    vals=ang[y-r:y+r,x-r:x+r].mean(axis=(0,1))
    return np.r_[vals.mean(),vals]


def detail_sheet(pictures, metrics):
    page=sheet(2000,1280,'平均亮度相近，四个检偏方向的亮暗却会互换',
               '固定相机、工件、灯位与光功率，只旋转光源偏振轴。黄色框为选取的局部示例，数值是区域内的模拟灰度均值。')
    draw=ImageDraw.Draw(page)
    for x,name in zip((219,575,838,1080,1310,1540,1770),
                      ('取样位置','光源偏振轴','四通道平均','检偏 0°','检偏 45°','检偏 90°','检偏 135°')):
        label(page,x,226,name,37,INK,True)
    for i,obj in enumerate(SUBJECTS):
        top=272+i*287
        x,y,r,name=PATCH[obj]
        patch=pictures[obj,'pol45'][0].copy()
        ImageDraw.Draw(patch).rectangle((x-r-4,y-r-4,x+r+3,y+r+3),outline='#ffca17',width=6)
        place(page,patch,84,top,264,221)
        label(page,220,top+245,LABEL[obj]+' · '+name,27,INK,True)
        for line,case in enumerate(('pol45','pol135')):
            yy=top+66+line*116
            color=(BLUE,GREEN)[line]
            draw.rounded_rectangle((440,yy-51,1950,yy+51),radius=15,fill=('#edf4fd','#e8f7f4')[line])
            label(page,575,yy,('45°','135°')[line],43,color,True)
            vals=metrics[obj][case]['patch_mean_and_analyzer_dn']
            for j,(xx,val) in enumerate(zip((838,1080,1310,1540,1770),vals)):
                if j in (2,4) and val>vals[6-j]:
                    draw.rounded_rectangle((xx-103,yy-42,xx+103,yy+42),radius=13,fill=color)
                    label(page,xx,yy,f'{val:.1f}',43,'white',True)
                else:
                    label(page,xx,yy,f'{val:.1f}',43,INK,j==0)
    label(page,39,1169,'深色块标出 45° 和 135° 检偏通道中较亮的一路。按行比较同一取样区，不代表整个工件的平均值。',31,INK,False,'lm')
    label(page,39,1232,'Mitsuba 单色偏振预览  |  12 bit 相对灰度，未标定到实机；取样区用于解释现象，未测重建误差。',30,GREY,False,'lm')
    return page


def closeups(pictures):
    page=sheet(2000,1230,'只转光源偏振片  |  同一区域的两路亮度交换',
               '每行固定同一取景窗口。先比较两侧的平均强度，再看 45° 和 135° 两个检偏通道。全部图像使用相同的灰度映射。')
    for col,(key,angle,color) in enumerate([('pol45',45,BLUE),('pol135',135,GREEN)]):
        left=226+884*col
        label(page,left+420,211,f'光源偏振轴 {angle}°',42,color,True)
        for i,title in enumerate(('平均强度','检偏 45°','检偏 135°')):
            label(page,left+139+i*286,277,title,34,INK,i>0)
        for row,obj in enumerate(SUBJECTS):
            x,y,_,desc=PATCH[obj]
            cy=315+row*266
            dx,dy=((95,82),(56,48),(49,42))[row]
            if col==0:
                label(page,114,cy+88,LABEL[obj],30,INK,True)
                label(page,114,cy+146,desc,27,GREY)
            for i,channel in enumerate((0,2,4)):
                view=pictures[obj,key][channel].crop((x-dx,y-dy,x+dx,y+dy))
                place(page,view,left+286*i,cy,278,238)
    label(page,40,1161,'顶视 DoFP 模拟局部放大  |  灯在右侧，倾角 45°，光功率、曝光和样件姿态固定。下一页给出中心小区域的读数。',29,GREY,False,'lm')
    return page


def check_repeat():
    """Held-out path samples, same optical geometry, for the two illustrative source axes."""
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    stats=json.loads((OUT/'preview.json').read_text(encoding='utf-8'))
    checks={}
    for obj in SUBJECTS:
        checks[obj]={}
        for axis in (45,135):
            model=scene(mi,obj,0,45,axis,W,H)
            s=sum(trace(mi,model,16,20261220+i).astype('d') for i in range(32))/32
            values=patch_values(obj,sensor(s)[1])
            ref=stats['diagnostics'][obj][f'pol{axis}']['patch_mean_and_analyzer_dn']
            assert (values[2]-values[4])*(ref[2]-ref[4])>0
            checks[obj][str(axis)]=values.tolist()
        print(obj,checks[obj],flush=True)
    (OUT/'repeat.json').write_text(json.dumps({'seeds':'20261220..20261251','spp':512,
        'patch_mean_and_analyzer_dn':checks},indent=2)+'\n',encoding='utf-8')


def panels(cache):
    trace_info = json.loads((cache/'trace.json').read_text(encoding='utf-8'))
    if trace_info['size']!=[W,H] or trace_info['conditions']!={k:list(v) for k,v in CASES.items()}:
        raise ValueError('Cached render size or lighting schedule differs from this preview')
    OUT.mkdir(exist_ok=True)
    pictures={}
    metrics={}
    for obj in SUBJECTS:
        raw={}
        data={}
        roi=reference_roi(obj)
        with np.load(cache / f'{obj}_fields.npz',allow_pickle=False) as z:
            base=z['base']
            # A solver split and a neutral light linearity check use unclipped S0.
            full=base[...,0].mean()
            metrics[obj]={'base_S0_half_split_L1_over_mean':float(abs(z['independent_half_delta'][...,0]).mean()/full),
                          'neutral_vs_half_orthogonal_sum_L1_over_mean':float(abs(z['neutral']-(base+z['pol90'])/2).mean()/full)}
            for key,(_,_,_,power) in CASES.items():
                field=z[key] if key in z else base*power
                if key not in z and not (power!=1 or (key=='tt90' and obj!='step')):
                    raise ValueError(key)
                dn,ang,mean,rho,valid,sat,qu=sensor(field)
                raw[key]=dn
                pictures[obj,key]=[thumbnail(mean)]+[thumbnail(x) for x in ang.transpose(2,0,1)]+[
                    thumbnail(rho,'rho',valid,sat),thumbnail(qu[...,0],'q',valid,sat),thumbnail(qu[...,1],'u',valid,sat)]
                data[key]=(mean,qu,valid)
                region=reference_roi(obj,rotated=True) if key=='tt90' else roi
                metrics[obj][key]={'roi_valid_fraction':float((valid&region).sum()/region.sum()),
                    'roi_saturated_raw_fraction':float((dn[region]==4095).mean()),
                    'roi_median_intensity_dn':float(np.median(mean[region]))}
                if key in ('pol45','pol135'):
                    metrics[obj][key]['patch_mean_and_analyzer_dn']=patch_values(obj,ang).tolist()
            # Equal-power, incoherent mixture. The intensity sweep alone does
            # not alter the source degree of linear polarization.
            _,_,j,rho,valid,sat,_=sensor((z['neutral']+base)/2)
            pictures[obj,'partial']=[thumbnail(j),thumbnail(rho,'rho',valid,sat)]
            for key in ('half','double','pol45','pol90','pol135','neutral'):
                ref,q0,m0=data['base']
                light,q,m=data[key]
                ok=roi & m & m0
                delta=np.linalg.norm(q-q0,axis=-1)
                match=ok & (abs(light-ref) <= 0.05*ref)
                metrics[obj][key].update({'common_pixels':int(ok.sum()),'median_dqu':float(np.median(delta[ok])),
                    'matched_brightness_pixels':int(match.sum()),
                    'matched_median_dqu':float(np.median(delta[match])) if match.any() else None})
            # Clip and quantization apply *after* power scaling, never to Stokes.
            assert np.max(abs(raw['half'].astype(float)*2-raw['base'])[raw['base']<4095])<=1
            assert np.max(abs(raw['double'].astype(float)-raw['base'].astype(float)*2)[raw['double']<4095])<=1
        np.savez_compressed(cache/f'{obj}_raw12.npz',**raw)
        print(obj,'pol90',metrics[obj]['pol90'],'half',metrics[obj]['half']['median_dqu'],flush=True)

    trace_info.update({'relative_full_scale':SCALE,'bit_depth':12,'gaussian_sigma_px':0.85,
        'angle_order':[0,45,90,135],'sampling':'polrep.color_dofp generic 4x4, equal monochrome bands, tent',
        'roi':'step tread interiors / sphere interior / cup rim band; per reference_roi()',
        'model':SPEC,'diagnostics':metrics,'patch_xy_halfwidth_name':PATCH,
        'partial':'equal radiance incoherent mixture of neutral and base before the sensor'})
    (OUT/'preview.json').write_text(json.dumps(trace_info,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    pages=[]
    def output(page,name):
        page.save(OUT/(name+'.png'))
        pages.append(page)

    page=sheet(2030,1190,'顶视 DoFP  |  三件样品在同一灯态下的画面',
        '相机竖直向下，单盏面光源位于画面右侧，距竖直方向 45°，源偏振轴 0°。各方向由一帧交错采样重建。')
    for i,title in enumerate(('平均强度','检偏 0°','检偏 45°','检偏 90°','检偏 135°','线偏振度')):
        label(page,365+298*i,207,title,33,BLUE,True)
    for j,obj in enumerate(SUBJECTS):
        y=250+j*267
        label(page,115,y+90,LABEL[obj],30,INK,True)
        label(page,115,y+143,('90×50×40','Ø80 mm','Ø76×80')[j],26,GREY)
        for i,pic in enumerate(pictures[obj,'base'][:6]):
            place(page,pic,222+298*i,y,286,239)
    label(page,38,1078,'灰度图共用同一亮度映射。线偏振度：深蓝 0 → 青绿 0.5 → 黄 1；暗灰为弱信号，红色为饱和邻域。',30,INK,False,'lm')
    label(page,38,1140,'Mitsuba 偏振光线追迹与通用 DoFP 采样预览  |  单色相对值，未标定到实机。',28,GREY,False,'lm')
    output(page,'00_overview')
    output(closeups(pictures),'00_channels')
    output(detail_sheet(pictures,metrics),'00_detail')
    comparisons=[
        ('01_polarizer','只转光源偏振轴','base','pol90','光源偏振轴 0°','光源偏振轴 90°',
         '观察相同位置的两路亮度如何重新分配。物体、灯位、通光功率和曝光固定。'),
        ('02_strength','只改光源强度','half','double','相对功率 0.5×','相对功率 2×',
         '两侧功率相差 4 倍，由原始辐射场线性缩放后再采样。未饱和且量化充分时，归一化偏振量应基本不变。'),
        ('03_azimuth','只改光源方位','base','az90','灯在画面右侧 · 0°','灯在画面上侧 · 90°',
         '相机和样件固定，灯与偏振片整体绕竖轴移动；偏振轴相对灯的局部入射面不变。'),
        ('04_tilt','只改照射倾角','tilt30','tilt60','距竖直 30° · 较陡','距竖直 60° · 较斜',
         '灯距中心不变，角度针对测量中心定义。改变倾角需要移动灯，水平转台不能替代。'),
        ('05_turntable','只转样件','base','tt90','转台 0°','转台 90°',
         '相机和灯固定。仅台阶需重新求解；理想球与圆杯绕轴转 90° 后几何重合，两行复用原场。')]
    for name,title,key1,key2,title1,title2,tip in comparisons:
        page=sheet(2030,1220,'顶视 DoFP  |  '+title,tip)
        for group,(key,desc) in enumerate(((key1,title1),(key2,title2))):
            x=222+group*901
            label(page,x+431,214,desc,40,(BLUE,GREEN)[group],True)
            for i,head in enumerate(('平均强度','检偏 0°','检偏 90°')):
                label(page,x+143+294*i,277,head,32)
            for j,obj in enumerate(SUBJECTS):
                y=315+268*j
                label(page,115,y+111,LABEL[obj],30,INK,True)
                for i,idx in enumerate((0,1,3)):
                    place(page,pictures[obj,key][idx],x+294*i,y,286,239)
        label(page,40,1161,'每格相同视场、相同曝光和统一灰度映射  |  全部四个检偏方向见分样件图。',30,GREY,False,'lm')
        output(page,name)
    page=sheet(2030,1220,'顶视 DoFP  |  同光功率，只改变光源线偏振度',
               '固定灯位与工件。50% 条件由非偏振和全线偏振的辐射场等权混合后再采样；输出为相机接收到的线偏振度。')
    for i,key in enumerate(('neutral','partial','base')):
        left=230+590*i
        label(page,left+288,210,('光源 0%','光源 50%','光源 100%')[i],38,BLUE,True)
        label(page,left+141,270,'平均强度',30)
        label(page,left+432,270,'线偏振度',30)
        for j,obj in enumerate(SUBJECTS):
            y=312+j*265
            label(page,115,y+119,LABEL[obj],30,INK,True)
            place(page,pictures[obj,key][0],left,y,280,234)
            place(page,pictures[obj,key][1 if key=='partial' else 5],left+292,y,280,234)
    label(page,36,1154,'相机线偏振度：深蓝 0 → 青绿 0.5 → 黄 1。非偏振光经界面反射后也可能具有偏振。',30,INK,False,'lm')
    output(page,'06_degree')
    for obj in SUBJECTS:
        page=sheet(2330,2660,'顶视 DoFP  |  '+LABEL[obj],SPEC[obj]+'。基准：灯从右侧照向中心，倾角 45°，源偏振轴 0°。')
        for i,head in enumerate(('平均强度','检偏 0°','检偏 45°','检偏 90°','检偏 135°','线偏振度','q','u')):
            label(page,450+i*248,212,head,34,BLUE,True)
        for j,(key,title,desc) in enumerate(ROWS):
            y=257+207*j
            label(page,170,y+63,title,36,INK,True)
            label(page,170,y+124,desc,25,GREY)
            for i,im in enumerate(pictures[obj,key]):
                place(page,im,330+248*i,y,236,197)
        label(page,40,2571,'线偏振度：深蓝 0 → 青绿 0.5 → 黄 1。q、u：蓝 −1 → 白 0 → 红 +1。暗灰为低信号或无效区。',32,INK,False,'lm')
        label(page,40,2623,'每行只改变所列条件。灰度按统一反双曲正弦映射；偏振量由线性观测计算。',28,GREY,False,'lm')
        output(page,obj)
    pages[0].save(OUT/'顶视DoFP_三工件对照.pdf',resolution=170,save_all=True,append_images=pages[1:],quality=95)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spp',type=int,default=512)
    parser.add_argument('--output',type=Path,default=CACHE,help='Directory for linear fields and RAW frames')
    parser.add_argument('--small',action='store_true')
    parser.add_argument('--plots-only',action='store_true')
    parser.add_argument('--check-repeat',action='store_true')
    args=parser.parse_args()
    if args.small and args.output==CACHE:
        args.output=CACHE/'pilot'
    if args.check_repeat:
        check_repeat()
    else:
        if not args.plots_only:
            run(args.spp,args.output,args.small)
        if not args.small:
            panels(args.output)
