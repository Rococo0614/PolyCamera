"""Figures for the short edition. Use --cad with the Windows Mitsuba environment."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from make_upright_views import checked, font, resize

BASE = Path(__file__).resolve().parent
SRC = BASE/'images/opening_v3'
OUT = BASE/'images/opening_brief'
ROOT = BASE.parents[1]
INK, BLUE, TEAL, AMBER, VIOLET = '#193149','#195B95','#047067','#9F5422','#643683'


def label(im, x, y, text, size=40, color=INK, bold=False, anchor='mm'):
    ImageDraw.Draw(im).text((x,y), text, fill=color, font=font(size,bold), anchor=anchor)


def render(mi, triangles, width, height, scale, elevation, origin, az=0):
    mesh=mi.Mesh('assembly',len(triangles)*3,len(triangles))
    params=mi.traverse(mesh)
    params['vertex_positions']=triangles.astype('f').ravel()
    params['faces']=np.arange(len(triangles)*3,dtype='uint32')
    params.update()
    scene=mi.load_dict({'type':'scene','assembly':mesh})
    a,e=np.deg2rad([az,elevation])
    right=np.array([np.cos(a),np.sin(a),0.])
    eye=np.array([np.sin(a)*np.cos(e),-np.cos(a)*np.cos(e),np.sin(e)])
    up=np.cross(eye,right)
    def project(point):
        return tuple(np.rint([width/2+scale*right@(point-origin),height/2-scale*up@(point-origin)]).astype(int))
    out=np.full((height,width,3),255,dtype='uint8')
    depth=np.zeros((height,width),'f')
    for top in range(0,height,160):
        y,x=np.mgrid[top:min(top+160,height),:width]
        rays=origin+eye*1600+((x.ravel()[:,None]+.5-width/2)*right-(y.ravel()[:,None]+.5-height/2)*up)/scale
        si=scene.ray_intersect(mi.Ray3f(mi.Point3f(rays.astype('f').T),mi.Vector3f(-eye)))
        valid=np.asarray(si.is_valid())
        if not valid.any():
            continue
        p=np.asarray(si.p).T[valid]
        n=np.asarray(si.n).T[valid]
        n=np.where((n@eye<0)[:,None],-n,n)
        depth[top:top+len(x)]=np.where(valid,np.asarray(si.t),0).reshape(x.shape)
        paint=np.tile([171.,188.,202.],(len(p),1))
        paint[p[:,2]<-119]=[107,137,162]
        paint[(np.hypot(p[:,0],p[:,1])<100)&(p[:,2]<-20)&(p[:,2]>-103)]=[23,161,145]
        for pt in ([215,0,180],[-215,0,180],[0,215,180],[0,-215,180]):
            paint[np.linalg.norm(p-pt,axis=1)<65]=[226,143,62]
        paint[np.linalg.norm(p-[175,175,247.49],axis=1)<85]=[51,124,201]
        light=np.array([-.42,-.45,.78])
        shade=.62+.39*np.maximum(0,n@light)+.06*(n@eye)
        # One offset shadow test. Nothing is moved to expose occluded parts.
        blocked=scene.ray_test(mi.Ray3f(mi.Point3f((p+n*.03).astype('f').T),mi.Vector3f(light)))
        shade*=np.where(np.asarray(blocked),.84,1.)
        out[top:top+len(x)].reshape(-1,3)[valid]=np.clip(paint*shade[:,None],0,255).astype('uint8')
    outline=cv2.morphologyEx(depth,cv2.MORPH_GRADIENT,np.ones((3,3),'uint8'))>8
    out[outline&(depth>0)]=[56,74,90]
    return Image.fromarray(out),project


def cad():
    import mitsuba as mi
    mi.set_variant('cuda_ad_rgb')
    file=checked(ROOT/'cache/v7_l0_matrix/authoritative_full_context.STL',
                 '6f1525a59d9546679effcba40c1c72f153fcd8531717caf59ae94f4eb3710794')
    t=np.fromfile(file,offset=84,dtype=[('n','3f'),('v','(3,3)f'),('id','u2')])['v']
    assert len(t)==412722
    rig,project=render(mi,t,1800,1610,2.32,13,np.array([0,0,70.]))
    im=Image.new('RGB',(2740,1610),'white')
    im.paste(rig,(470,0))
    d=ImageDraw.Draw(im)
    def pt(x,y,z):
        u,v=project(np.array([x,y,z]));return 470+int(u),int(v)
    sx,sy=pt(0,0,0)
    cx,cy=pt(175,175,247.49)
    for k in range(15):
        a,b=k/15,(k+.52)/15
        d.line([(sx+a*(cx-sx),sy+a*(cy-sy)),(sx+b*(cx-sx),sy+b*(cy-sy))],fill=BLUE,width=7)
    d.ellipse((sx-88,sy-88,sx+88,sy+88),fill='#E6D9F3',outline=VIOLET,width=6)
    for point,side,yy,color,t1,t2 in [((0,-43,373),0,158,INK,'顶部接口','远距工位预留'),
        ((-215,0,180),0,500,AMBER,'斜灯安装位','照向测量区'),
        ((0,0,0),0,865,VIOLET,'样件中心','台面上方 40 mm'),
        ((-285,-320,-145),0,1400,INK,'水平底架','铝型材支撑'),
        ((175,175,247.49),1,260,BLUE,'相机与环灯','斜向测量中心'),
        ((279,0,35),1,766,INK,'支撑框架','固定相对位置'),
        ((50,-40,-43),1,1150,TEAL,'工件台','负载板及定位销')]:
        x,y=pt(*point)
        end=2310 if side else 430
        points=[(x,y),(end+(-54 if side else 54),yy),(end,yy)]
        d.line(points,fill='white',width=15)
        d.line(points,fill=color,width=6)
        d.ellipse((x-14,y-14,x+14,y+14),fill=color,outline='white',width=4)
        tx=2515 if side else 221
        label(im,tx,yy-23,t1,59,color,True)
        label(im,tx,yy+58,t2,47)
    im.save(OUT/'base_elevation.png',dpi=(420,420))
    # The plate, stage and adapter remain in their installed world orientation.
    sel=(np.abs(t[:,:,0]).max(1)<120)&(np.abs(t[:,:,1]).max(1)<165)&(t[:,:,2].max(1)<-26)&(t[:,:,2].min(1)>-132)
    stage,_=render(mi,t[sel],940,700,2.25,24,np.array([0,0,-72.]))
    im=Image.new('RGB',(2250,810),'white')
    d=ImageDraw.Draw(im)
    cards=[('彩色偏振相机','LUCID PHX050S-QC',Image.open(SRC/'phoenix_polarized_product.jpg').crop((132,126,770,728)),BLUE),
           ('独立斜灯','TPL TSPOT4 系列',Image.open(SRC/'tspot4_product.jpg').crop((65,119,721,549)),AMBER),
           ('电动转台与负载板','Zaber X-RST120AK-DE50',stage,TEAL)]
    for i,(heading,name,pic,color) in enumerate(cards):
        xc=375+750*i
        label(im,xc,61,heading,57,color,True)
        d.line([(xc-300,124),(xc+300,124)],fill=color,width=5)
        factor=min(718/pic.width,500/pic.height)
        obj=resize(pic,round(factor*pic.width),round(factor*pic.height))
        im.paste(obj,(xc-obj.width//2,409-obj.height//2))
        label(im,xc,733,name,48,INK,True)
    im.save(OUT/'component_selection.png',dpi=(360,360))


def diagram():
    im=Image.new('RGB',(2250,866),'white');d=ImageDraw.Draw(im)
    def block(x,y,w,h,title,lines,color,fill):
        d.rounded_rectangle((x,y,x+w,y+h),radius=22,outline=color,fill=fill,width=4)
        label(im,x+w/2,y+62,title,49,color,True)
        for i,line in enumerate(lines):label(im,x+w/2,y+147+72*i,line,43)
    def arrow(points,c):
        x,y=points[-1];d.line(points,fill=c,width=7)
        d.polygon([(x-24,y-15),(x-24,y+15),(x,y)],fill=c)
    block(10,221,390,310,'一帧 RAW',['2448 × 2048','分色与方向对齐'],INK,'#F1F5F8')
    block(535,22,843,287,'外观分支',['三通道强度 → 冻结 MiT 主干','四尺度特征投影 + 局部卷积'],BLUE,'#EDF5FC')
    block(535,424,843,287,'偏振分支',['逐色 q、u、偏振度、有效标记','12 通道 → 两级卷积编码'],TEAL,'#ECF7F4')
    block(1500,220,390,310,'特征融合',['门控残差','空间解码'],VIOLET,'#F5F1FA')
    block(1960,220,280,310,'输出',['单位法向','612 × 512'],INK,'#F1F5F8')
    for y,c in [(166,BLUE),(568,TEAL)]:
        arrow([(400,376),(469,376),(469,y),(531,y)],c)
        yy=305 if y<200 else 453
        arrow([(1378,y),(1434,y),(1434,yy),(1497,yy)],c)
    arrow([(1890,375),(1957,375)],INK)
    label(im,1125,801,'联合训练时另读出高度、前景和边界；照明条件编码只在前置对照中启用。',44)
    im.save(OUT/'branches.png',dpi=(360,360))


def mosaic():
    im=Image.new('RGB',(2160,652),'white')
    d=ImageDraw.Draw(im)
    for row in range(4):
        for col in range(4):
            x,y=30+132*col,112+114*row
            band=(row//2)+(col//2)
            axis=[[90,45],[135,0]][row%2][col%2]
            d.rounded_rectangle((x,y,x+123,y+106),radius=9,fill=['#FCE5E3','#E3F3E9','#E0EFFB'][band])
            label(im,x+61,y+54,f"{'RGB'[band]}{axis}°",34,INK,True)
    label(im,293,56,'4 × 4 采样单元',47,BLUE,True)
    with np.load(ROOT/'cache/dofp_lucid_native/demo_cup_00.npz') as data:
        raw = data['raw2448'][1].astype('f')
    # Decode all three views from the same CPFA, with the network's normalized tent filter.
    labels=np.repeat(np.repeat([[0,1],[1,2]],2,0),2,1)+3*np.tile([[2,1],[3,0]],(2,2))
    ramp=np.array([1,2,3,4,5,4,3,2,1],dtype='f')
    def filt(x):return cv2.sepFilter2D(x,-1,ramp,ramp,borderType=cv2.BORDER_REFLECT_101)
    dirs=[]
    for k in range(12):
        m=np.tile((labels==k).astype('f'),(512,612))
        dirs.append(cv2.resize(filt(m*raw)/filt(m),(612,512),interpolation=cv2.INTER_AREA))
    s0=.5*np.sum(np.asarray(dirs).reshape(4,3,512,612),axis=0)
    j=(np.arcsinh(s0.transpose(1,2,0)/8)/np.arcsinh(4095/8)*255).clip(0,255).astype('uint8')
    with np.load(ROOT/'cache/dofp_lucid_models/2448_cup_input.npz') as data:
        qu = data['qu']
    np.testing.assert_allclose(qu[1],(dirs[1]-dirs[7])/s0[1].clip(1)*qu[7],atol=1e-5)
    for n,name in enumerate(['外观输入','有符号分量 q','有符号分量 u']):
        x=588+n*520
        label(im,x+250,56,name,46,TEAL if n else BLUE,True)
        if n:
            v=qu[1+3*(n-1)].clip(-1,1)
            rgb=np.stack((227+v*168,224-np.abs(v)*192,227-v*180),axis=-1).clip(0,255).astype('uint8')
            rgb[qu[7]==0]=[47,53,61]
        else:
            rgb=j
        im.paste(resize(Image.fromarray(rgb),500,418),(x,129))
    label(im,1080,611,'玻璃杯模拟帧  ｜  方向分量取绿色通道，红为正、蓝为负，深灰为无效区域',40)
    im.save(OUT/'mosaic.png',dpi=(360,360))


def examples():
    table=json.loads((SRC/'qualitative_metrics.json').read_text(encoding='utf8'))['rows']
    vals={(r['sample_id'],r['mode']):r['metrics']['mean'] for r in table if r['family']=='k1' and r['task']=='sfpuel'}
    source=Image.open(SRC/'k1_normals.png')
    im=Image.new('RGB',(2220,1500),'white')
    for j,t in enumerate(['参考法向','紧凑结构','共享结构','共享结构角误差']):
        label(im,390+460*j,55,t,47,BLUE if j==1 else INK,True)
    for i,(name,key) in enumerate([('鞋','02278_1Sho_004'),('茶壶','01882_1Tea_001'),('海星','00877_1Sta_002')]):
        y=119+454*i
        label(im,84,y+155,name,46,INK,True)
        label(im,84,y+218,key[:5],35)
        sy,ey=[(111,286),(392,578),(655,844)][i]
        for j,sx in enumerate([55,407,759,1162]):
            pic=source.crop((sx,sy,sx+231,ey))
            ph=round(435*pic.height/pic.width)
            im.paste(resize(pic,435,ph),(173+460*j,y+169-ph//2))
        for j,key2 in enumerate(['legacy_polar','shared_k1']):
            label(im,850+460*j,y+384,f"{vals[key,key2]:.2f}°",48,[BLUE,TEAL][j],True)
    im.paste(resize(source.crop((1398,309,1530,617)),205,478),(1990,506))
    im.save(OUT/'shoe_star.png',dpi=(350,350))


def perf():
    data=json.loads((BASE/'dofp_resolution/backbone_pair.json').read_text())
    im=Image.new('RGB',(2180,765),'white');d=ImageDraw.Draw(im)
    for i,(key,c) in enumerate([('B0',TEAL),('B2',BLUE)]):
        x=758+i*440
        d.rectangle((x,20,x+64,57),fill=c)
        label(im,x+90,36,'MiT-'+key,43,c,True,'lm')
    for i,(metric,name) in enumerate([('params','完整参数量 / 百万'),('model','网络时延 / ms'),('normal','法向 MAE / °')]):
        x=728*i+45
        label(im,x+315,146,name,50,INK,True)
        for j,(key,c) in enumerate([('B0',TEAL),('B2',BLUE)]):
            row=data['summary'][key]
            num={'params':row['params']/1e6,'model':row['model']['ms'],'normal':row['metrics'][0]}[metric]
            xx=x+138+285*j
            y=693-round(441*num/[26,9,4][i])
            d.rectangle((xx-85,y,xx+85,693),fill=c)
            label(im,xx,y-42,f'{num:.3f}',49,c,True)
        d.line((x+5,694,x+580,694),fill=INK,width=4)
    im.save(OUT/'speed_accuracy.png',dpi=(360,360))


def surface_panels():
    def heat(x,maximum):
        return cv2.applyColorMap(np.uint8(np.clip(x/maximum,0,1)*255),cv2.COLORMAP_INFERNO)[:,:,::-1]

    def paste(sheet,image,mask,xy,w):
        rgb=np.where(mask[...,None],image,[244,247,249]).astype('uint8')
        sheet.paste(resize(Image.fromarray(rgb),w,round(w*512/612)),xy)

    def normals(n):
        return np.uint8(np.clip((n+1)*127.5,0,255))

    simulation=Image.new('RGB',(1950,1590),'white')
    comparison=Image.new('RGB',(2200,1400),'white')
    for j,title in enumerate(['线性总强度（显示压缩）','首界面高度','参考法向']):
        label(simulation,477+j*590,62,title,45,INK,True)
    for j,title in enumerate(['参考法向','B0 预测','B2 预测','B0 角误差','B2 角误差']):
        label(comparison,370+j*408,61,title,48,INK,True)
    for r,(family,title) in enumerate([('step','台阶'),('sphere','亚克力球'),('cup','玻璃杯')]):
        with np.load(ROOT/f'cache/dofp_lucid_native/demo_{family}_00.npz') as z:
            fg,n,h=z['mask'],z['normal'],z['height']
            display=np.uint8(255*np.clip(np.arcsinh(z['optical'][:,:,0]*4095/.16/8)/np.arcsinh(4095/8),0,1))
        y=116+r*471
        label(simulation,95,y+224,title,41,BLUE,True)
        for k,pic in enumerate([display,heat(h,80),normals(n)]):
            paste(simulation,pic,fg if k else np.ones_like(fg),(215+590*k,y),528)
        name=f'test_{family}_00'
        with np.load(ROOT/f'cache/dofp_lucid_native/{name}.npz') as z:
            fg,n=z['mask'],z['normal']
        y=116+r*398
        label(comparison,85,y+155,title,39,BLUE,True)
        paste(comparison,normals(n),fg,(180,y),380)
        for i,key in enumerate(['B0','B2']):
            with np.load(ROOT/f'cache/dofp_capacity_b2/{key}_{name}.npz') as z:
                pred,ang=z['normal'],z['angle']
            paste(comparison,normals(pred),fg,(180+408*(i+1),y),380)
            paste(comparison,heat(ang,20),fg,(180+408*(i+3),y),380)
            label(comparison,370+408*(i+1),y+351,f'MAE {ang[fg].mean():.2f}°',39,TEAL if i==0 else BLUE,True)
    for im,limit,unit,file in [(simulation,80,' mm','simulated_objects'),(comparison,20,'°','paired_predictions')]:
        y=im.height-50
        center=im.width//2
        scale=np.tile(np.linspace(0,limit,670),(40,1))
        im.paste(Image.fromarray(heat(scale,limit)),(center-335,y-20))
        label(im,center-365,y,'0'+unit,41,INK,False,'rm')
        label(im,center+366,y,str(limit)+unit,41,INK,False,'lm')
        im.save(OUT/f'{file}.png',dpi=(360,360))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--cad',action='store_true')
    OUT.mkdir(exist_ok=True)
    if cli.parse_args().cad:
        cad()
    diagram()
    mosaic()
    examples()
    perf()
    surface_panels()
