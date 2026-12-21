"""Make teaching views from the v7 STL partition, TT03 geometry and frozen irradiance maps.

The +Z axis points up on the page. This changes the viewing convention only.
The two locally cached meshes and the GT package are from the v7 run (0af8529).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / 'images/opening_v3'
SPEOS = ROOT / 'hardware/simulation/speos'
RESULTS = SPEOS / 'results'
INK, BLUE, TEAL, RUST, PURPLE = '#172942', '#235b94', '#086654', '#b63742', '#601076'
PALE = '#f1f5fa'


def checked(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Unexpected v7 input: {path}')
    return path


@lru_cache(maxsize=60)
def font(size, bold):
    return ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc', size)


def text(im, x, y, s, size=38, color=INK, bold=False):
    ImageDraw.Draw(im).text((x,y), s, font=font(size,bold), anchor='mm', fill=color)


def resize(im, w, h):
    return im.resize((w,h), Image.Resampling.LANCZOS)


def upright_cad():
    # Orthographic front elevation, slightly above the work surface. A depth
    # buffer keeps the rear frame behind the stage even on long, thin faces.
    folder = ROOT / 'cache/v7_l0_matrix'
    meshes = []
    for name, digest in [('fixed','37f0f64be1c27a5e8c9f7dd4901755d99c3feb7bd2f20d7ec66e711f5f6f942b'),
                         ('rotating','8bc42acf23e45e433e0baa4a6bbe962e0e191f5d26c999d1eaf9be9410813e96')]:
        file = checked(folder / f'{name}_context_tt00.stl', digest)
        meshes.append(np.fromfile(file, offset=84, dtype=[('n','3f'),('v','(3,3)f'),('id','u2')])['v'])
    tri = np.concatenate(meshes)
    if len(tri) != 412722:
        raise ValueError('Incomplete v7 partition')
    normal = np.cross(tri[:,1]-tri[:,0], tri[:,2]-tri[:,0])
    normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-10)
    shade = 0.56 + 0.44 * np.abs(normal @ [-0.31,-0.45,0.83])
    colors = np.tile([168,184,196],(len(tri),1))
    colors[len(meshes[0]):] = [34,172,151]
    center = tri.mean(axis=1)
    colors[np.linalg.norm(center-[175,175,247.49],axis=1)<75] = [52,121,193]
    colors = (colors*shade[:,None]).astype('uint8')
    a, e = np.radians([32,22])
    right = np.array([np.cos(a),np.sin(a),0])
    toward = np.array([np.sin(a)*np.cos(e),-np.cos(a)*np.cos(e),np.sin(e)])
    up = np.cross(toward,right)
    axes = np.stack((right,-up,toward))
    pts = tri @ axes.T
    lo, hi = pts.min(axis=(0,1)), pts.max(axis=(0,1))
    scale = min(2060/(hi[0]-lo[0]),1720/(hi[1]-lo[1]))
    offset = np.array([1080,910])-(lo[:2]+hi[:2])*scale/2
    pts[:,:,:2] = pts[:,:,:2]*scale+offset
    zbuf = np.full((1820,2160), -1e4, np.float32)
    image = np.full((*zbuf.shape,3), 255, np.uint8)
    start = np.ceil(pts[:,:,:2].min(axis=1)).astype(int)
    extent = np.floor(pts[:,:,:2].max(axis=1)).astype(int)-start+1
    area = extent.prod(axis=1)
    # Rasterise triangles in bounded batches. Barycentrics supply true depth.
    ids = np.flatnonzero(area>0)
    stops = np.cumsum(area[ids])
    i = 0
    while i < len(ids):
        j = max(i+1, np.searchsorted(stops, (stops[i-1] if i else 0)+450000))
        batch = ids[i:j]
        i = j
        count = area[batch]
        k = np.repeat(batch,count)
        local = np.arange(len(k))-np.repeat(np.cumsum(count)-count,count)
        x = start[k,0]+local%extent[k,0]
        y = start[k,1]+local//extent[k,0]
        p = pts[k,0]
        u, v = pts[k,1]-p, pts[k,2]-p
        dx, dy = x-p[:,0], y-p[:,1]
        det = u[:,0]*v[:,1]-u[:,1]*v[:,0]
        with np.errstate(divide='ignore', invalid='ignore'):
            b = (dx*v[:,1]-dy*v[:,0])/det
            c = (dy*u[:,0]-dx*u[:,1])/det
            z = (p[:,2]+b*u[:,2]+c*v[:,2]).astype('f')
            valid = (b>=0)&(c>=0)&(b+c<=1)&(np.abs(det)>1e-8)
        x,y,z,k = x[valid],y[valid],z[valid],k[valid]
        np.maximum.at(zbuf,(y,x),z)
        front = z >= zbuf[y,x]
        image[y[front],x[front]] = colors[k[front]]
    edges = cv2.morphologyEx(zbuf,cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))>14
    image[edges & (zbuf>-1e4)] = [43,61,79]
    im = Image.fromarray(image)
    return resize(im,1080,910)


def geometry():
    file = RESULTS/'v7_tt03_camera_geometry_gt_v1/tt03_near_sphere_80_camera_geometry_gt_float32.npz'
    with np.load(checked(file,'3f0b5da1b4d93cd95d9b081132cffedaef7d1cef1a92cbcda8a4dd8e92165023')) as g:
        transform = g['T_camera_world_m']
        intrinsics = g['intrinsics_render_px']
        mask = g['target_visibility_mask'].astype('uint8')
    # +Z_W projects towards increasing source row, so roll the display by 180°.
    # The canonical linear-analyser angles are periodic in 180°.
    if transform[1,2] <= 0 or mask.shape != (512,612):
        raise ValueError('Unexpected TT03 camera axes')
    return transform, intrinsics, mask[::-1,::-1].copy()


def stairs(angle, camera, K):
    # v7_mode_a_scene_matrix_v2: 4 rises along local X, 0.1 mm contact gap.
    a = np.radians(angle)
    rotation = np.array([[np.cos(a),-np.sin(a),0],[np.sin(a),np.cos(a),0],[0,0,1]])
    x = np.array([-45,-45,-22.5,-22.5,0,0,22.5,22.5,45,45])
    z = np.array([-40,-30,-30,-20,-20,-10,-10,0,0,-40])+0.1
    xyz = np.vstack([np.column_stack((x,np.full_like(x,y),z)) for y in (-25,25)])@rotation.T
    pc = xyz @ camera[:3,:3].T + 1000*camera[:3,3]
    xy = np.array([305.5,255.5])-pc[:,:2]/pc[:,2:]*K.diagonal()[:2]
    norm = (xy+0.5)/[612,512]
    margin = 100*min(norm.min(),1-norm.max())
    im = Image.new('RGB',(612,512),'#f6f8fc')
    draw = ImageDraw.Draw(im)
    # Back-to-front faces of the extruded step profile, culled in object space.
    eye = (-camera[:3,:3].T @ camera[:3,3]*1000)@rotation
    side = 10 if eye[1]>0 else 0
    draw.polygon([tuple(p) for p in xy[side:side+10]], fill='#336b9f',outline=INK,width=3)
    for i in (range(9) if eye[0]>0 else reversed(range(9))):
        if i%2==0 and (eye[0]-x[i])*(z[i+1]-z[i])>=0:
            continue
        draw.polygon([tuple(p) for p in xy[[i,i+1,i+11,i+10]]],
                     fill=('#82bde3' if i%2 else '#1e4974'),outline=INK,width=3)
    draw.rectangle((31,26,580,485),outline='#cf751b',width=5)
    draw.rectangle((0,0,611,511),outline=TEAL if margin>=5 else RUST,width=8)
    return im,margin


def analyzer_maps(mask):
    audit = json.loads((SPEOS/'v7_tt03_camera_polarization_matrix_validation_v1.json').read_text('utf-8'))
    config = json.loads((SPEOS/'v7_tt03_camera_polarization_matrix_config_v1.json').read_text('utf-8'))
    meta = audit['extractor_validation']['deterministic_npz']
    with np.load(checked(ROOT/meta['path'],meta['sha256'])) as raw:
        states = raw['detector_state_ids'].tolist()
        angles = raw['source_polarizer_angles_deg'].tolist()
        order = [states.index(s) for s in ('DA090','DA045','DA000','DA135')]
        values = raw['maps_w_m2'].sum(axis=2)[:,order,::-1,::-1]
    if angles != [c['source_polarizer_angles_deg'] for c in config['polarization_cases']]:
        raise ValueError('Lamp order changed')
    norm = np.percentile(values[values>0],99)
    display = (255*np.sqrt(np.clip(values/norm,0,1))).astype('uint8')
    contours,_ = cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    matrix=[]
    for row in display:
        cells=[]
        for channel in row:
            heat=cv2.applyColorMap(channel,cv2.COLORMAP_INFERNO)
            heat[channel==0]=(28,17,9)
            cv2.drawContours(heat,contours,-1,(169,163,138),4)
            cells.append(Image.fromarray(heat[:,:,::-1]))
        matrix.append(cells)
    return angles, matrix, audit['quantitative_validation']['source_summed_integrated_linear_dolp']


def station_grid(poses, projections):
    sheet = Image.new('RGB',(2400,828),'white')
    draw = ImageDraw.Draw(sheet)
    for i,(pose,im) in enumerate(zip(poses,projections,strict=True)):
        x,y=600*(i%4),414*(i//4)
        ok=pose['stair_status']=='passed'
        color=TEAL if ok else RUST
        draw.rounded_rectangle((x+8,y+7,x+592,y+405),radius=26,fill='#e3f6ee' if ok else '#fdf0ef')
        sheet.paste(resize(im,366,306),(x+28,y+51))
        text(sheet,x+491,y+75,pose['turntable_station_id'],45,INK,True)
        text(sheet,x+491,y+160,f"{pose['commanded_angle_deg']:.0f}°",58,BLUE,True)
        text(sheet,x+491,y+260,f"{pose['stair_minimum_field_margin_percent']:+.1f}%",41,color,True)
        text(sheet,x+491,y+329,'达标' if ok else '裁切',39,color)
    sheet.save(OUT/'v7_field_comparison.png')


def polar_grid(angles,matrix,dolp):
    sheet = Image.new('RGB',(1740,1000),'white')
    draw=ImageDraw.Draw(sheet)
    for x,title in ((116,'灯 A'),(316,'灯 B'),(1555,'积分 DoLP')):
        text(sheet,x,63,title,48,INK,True)
    for i,a in enumerate((0,45,90,135)):
        text(sheet,530+234*i,63,f'检偏 {a}°',45,BLUE,True)
    for row,((a,b),cells,d) in enumerate(zip(angles,matrix,dolp,strict=True)):
        y=222+219*row
        color=(INK,BLUE,INK,TEAL)[row]
        draw.rounded_rectangle((9,y-104,1730,y+104),radius=19,fill=('#f4f6f9','#e9f2fc','#f4f6f9','#e2f6ef')[row])
        text(sheet,116,y,f'{a}°',56,color,True)
        text(sheet,316,y,f'{b}°',56,color,True)
        for i,img in enumerate(cells):
            sheet.paste(resize(img,224,187),(418+234*i,y-93))
        text(sheet,1555,y,f'{d:.1%}',65,color,True)
    sheet.save(OUT/'v7_glass_comparison.png')


def poster(cad):
    im=Image.new('RGB',(1600,900),'white')
    im.paste(resize(cad,1008,849),(0,25))
    draw=ImageDraw.Draw(im)
    # The sphere and sightline are callouts, not a trace from the solver.
    draw.ellipse((464,423,544,503),fill='#e6d1f6',outline=PURPLE,width=5)
    for i in range(10):
        draw.line((540+20*i,422-20*i,551+20*i,411-20*i),fill=BLUE,width=5)
    for p,y,color,heading,detail in [((797,164),158,BLUE,'固定相机与环灯','从斜上方看向样件'),
                                    ((505,463),414,PURPLE,'样件位置示意','换灯态时保持静止'),
                                    ((545,519),655,TEAL,'电动转台','绕竖直轴，每次转 45°')]:
        draw.line([p,(1002,y),(1062,y)],fill='white',width=12)
        draw.line([p,(1002,y),(1062,y)],fill=color,width=6)
        draw.ellipse((p[0]-12,p[1]-12,p[0]+12,p[1]+12),fill=color,outline='white',width=3)
        text(im,1318,y,heading,53,color,True)
        text(im,1318,y+77,detail,42)
    return im


def clip(first,poses,projections,angles,matrix,dolp):
    # 24-second explanation, assembled separately from the archived CAD movie.
    movie=OUT/'v7_upright.mp4'
    encoder=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24',
                              '-s','1600x900','-r','10','-i','-','-c:v','libx264','-crf','16',
                              '-pix_fmt','yuv420p','-movflags','+faststart',str(movie)],stdin=subprocess.PIPE)
    def hold(im,frames):
        pixels=im.tobytes()
        for _ in range(frames):
            encoder.stdin.write(pixels)
    try:
        hold(first,40)
        for i,(pose,projected) in enumerate(zip(poses,projections,strict=True)):
            im=Image.new('RGB',(1600,900),'white')
            a=int(pose['commanded_angle_deg'])
            text(im,800,80,'①  转动台阶样件，保持相机与环灯固定',62,PURPLE,True)
            text(im,430,206,f"{pose['turntable_station_id']}    样件转角 {a}°",52,BLUE,True)
            im.paste(projected,(125,285))
            text(im,1150,225,'转台俯视示意',50,TEAL,True)
            draw=ImageDraw.Draw(im)
            draw.ellipse((965,343,1335,713),fill=PALE,outline=TEAL,width=6)
            for j in range(8):
                r=np.radians(45*j)
                text(im,1150+247*np.cos(r),528-226*np.sin(r),f'{45*j}°',38,BLUE if i==j else INK,i==j)
            r=np.radians(a)
            end=(1150+146*np.cos(r),528-146*np.sin(r))
            draw.line([(1150,528),end],fill=BLUE,width=12)
            draw.ellipse((end[0]-19,end[1]-19,end[0]+19,end[1]+19),fill=BLUE)
            text(im,800,854,'左：台阶几何投影，橙框为 5% 余量线　｜　右：蓝点表示台阶上升方向',37)
            hold(im,15)
        for (a,b),row,d in zip(angles,matrix,dolp,strict=True):
            im=Image.new('RGB',(1600,900),'white')
            text(im,800,83,'②  玻璃球固定在 TT03，只改两灯的偏振轴',60,PURPLE,True)
            text(im,800,220,f'灯 A：{a}°        灯 B：{b}°',65,BLUE,True)
            for i,cell in enumerate(row):
                im.paste(resize(cell,360,301),(50+380*i,300))
                text(im,230+380*i,650,f'检偏 {i*45}°',43,INK,True)
            text(im,800,757,f'双灯合计积分线偏振度：{d:.1%}',56,TEAL,True)
            text(im,800,850,'四个检偏方向分别仿真，细线标出玻璃球轮廓。',38)
            hold(im,20)
    finally:
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError('Could not encode the upright view')


def build():
    camera,K,mask=geometry()
    poses=json.loads((SPEOS/'v7_mode_a_l0_matrix_engineering_summary_v1.json').read_text('utf-8'))['field_and_occlusion_screen']['pose_results']
    projections=[]
    for station in poses:
        projection,margin=stairs(station['commanded_angle_deg'],camera,K)
        if abs(margin-station['stair_minimum_field_margin_percent'])>0.01:
            raise ValueError((station['turntable_station_id'],margin,station['stair_minimum_field_margin_percent']))
        projections.append(projection)
    angles,matrix,dolp=analyzer_maps(mask)
    cad=upright_cad()
    cad.save(OUT/'v7_cad_level.png')
    station_grid(poses,projections)
    polar_grid(angles,matrix,dolp)
    first=poster(cad)
    first.save(OUT/'v7_upright.png')
    clip(first,poses,projections,angles,matrix,dolp)


if __name__=='__main__':
    build()
