"""Render the fixed 601 predictions, never geometry-fitted to the reference."""
from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageDraw
from controlled_results import DEST,DATA,MODELS,FAMILIES,NAMES,label,ASSETS,BLUE,INK,GREEN,RED


def surface(height,mask):
    y,x=np.indices(height.shape)
    z=390-height
    focal=350*96/139.28
    return np.stack([(x+.5-48)*z/focal,(40-y-.5)*z/focal,height],axis=-1)[mask]


def project(points):
    x,y,h=points.T
    horiz=x*.83-y*.558
    depth=x*.558+y*.83
    return horiz, .61*depth+.79*h, .61*h-.79*depth


def draw_surface(page,points,cx,cy):
    draw=ImageDraw.Draw(page)
    def screen(p):
        u,v,_=project(np.array([p]))
        return cx+3.3*u[0],cy-3.3*v[0]
    for g in range(-40,41,20):
        for ends in [[(-50,g,0),(50,g,0)],[(g,-50,0),(g,50,0)]]:
            draw.line([screen(a) for a in ends],fill='#d2deea',width=2)
    anchors=np.array([[28,67,130],[26,141,176],[57,183,139],[238,198,69],[218,90,46]])
    u,v,w=project(points)
    colors=np.stack([np.interp(points[:,2],[0,20,40,60,80],c) for c in anchors.T],axis=-1).astype(int)
    for i in np.argsort(w):
        x,y=cx+u[i]*3.3,cy-v[i]*3.3
        draw.ellipse([x-3.2,y-3.2,x+3.2,y+3.2],fill=tuple(colors[i]))


def make_demo():
    # The last 3 geometries are disjoint even from the 12 test shapes.
    arms=['RGB_L','J_L','qu_blind','qu_L','qu_stack','qu_full']
    predictions={arm:np.load(MODELS/(arm+'_demo.npz')) for arm in arms}
    methods=['reference','RGB_L','qu_L','qu_full']
    page=Image.new('RGB',(2160,1630),'white')
    chart=Image.new('RGB',(2100,720),'white')
    payload=[]
    for i,title in enumerate(['第一交点真值','普通 RGB ＋ 灯态','DoFP 双分支 ＋ 灯态','再加物理与配对监督']):
        label(page,350+510*i,59,title,41,BLUE if i==1 else GREEN if i==2 else INK)
    for i,(obj,name) in enumerate(zip(FAMILIES,NAMES)):
        ref=np.load(DATA/f'demo_{obj}_00.npz')
        height=ref['height']; mask=ref['mask']
        record={'name':name,'states':[]}
        top=110+i*475
        label(page,78,top+211,name,33,INK)
        for b in (0,1):
            idx=i*2+b
            state={}
            for arm in ['reference',*arms]:
                if arm=='reference':
                    h,m=height,mask
                else:
                    h=predictions[arm]['height'][idx]
                    m=predictions[arm]['probability'][idx]>.5
                points=surface(h,m)
                err=float(np.abs(h[mask]-height[mask]).mean())
                if arm!='reference':
                    expected=np.load(MODELS/(arm+'_601.npz'))['demo'][i,1+3*b,0]
                    np.testing.assert_allclose(err,expected,atol=0.01)
                state[arm]={'points':points.round(3).tolist(),'error':round(err,3)}
                if b==1 and arm in methods:
                    x=350+510*methods.index(arm)
                    draw_surface(page,points,x,top+315)
                    label(page,x,top+438,'模拟表面' if arm=='reference' else f'MAE  {err:.2f} mm',33,INK,False)
            record['states'].append(state)
        payload.append(record)
        draw=ImageDraw.Draw(chart)
        left=112+686*i
        label(chart,left+278,54,name+'中心行',40,INK)
        for t in (0,20,40,60,80):
            yy=533-5*t
            draw.line((left,yy,left+560,yy),fill='#d4dfe9',width=2)
            label(chart,left-43,yy,str(t),29,INK,False)
        for x in (0,24,48,72,95):
            label(chart,left+x*5.9,568,str(x),25,INK,False)
        for j,(arm,color) in enumerate([('RGB_L',BLUE),('qu_L',GREEN),('reference',INK)]):
            h,m=(height,mask) if arm=='reference' else (predictions[arm]['height'][i*2+1],predictions[arm]['probability'][i*2+1]>.5)
            prev=None
            for x in range(96):
                point=(left+x*5.9,533-h[40,x]*5) if m[40,x] else None
                if point and prev: draw.line([prev,point],fill=color,width=5 if j<2 else 3)
                prev=point
    label(page,1080,1583,'固定样例  |  右侧灯，倾角 45°，源轴 45°，功率 1×。蓝至红表示高度 0 至 80 mm，显示预测掩膜内的点。',33,INK,False)
    for x,title,color in [(320,'第一交点真值',INK),(980,'普通 RGB ＋ 灯态',BLUE),(1640,'DoFP 双分支 ＋ 灯态',GREEN)]:
        label(chart,x,632,title,35,color)
    label(chart,1050,693,'横轴为图像列号，纵轴为台面以上高度（mm）。空白区表示无可见目标或预测未覆盖。',29,INK,False)
    page.save(ASSETS/'predicted_surfaces.png',dpi=(360,360))
    chart.save(ASSETS/'predicted_profiles.png',dpi=(360,360))
    document=(Path(__file__).parent/'surface_viewer.html.in').read_text(encoding='utf8')
    (DEST/'三维重建演示.html').write_text(document.replace('/*DATA*/',json.dumps(payload,allow_nan=False,separators=(',',':'))),encoding='utf8')


if __name__=='__main__':
    make_demo()
