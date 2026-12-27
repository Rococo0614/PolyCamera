"""Draw a scientific comparison from the numerical outputs, no simulated image retouching."""
from pathlib import Path
import csv
import numpy as np
import matplotlib as mpl
mpl.use("Agg")
from matplotlib import pyplot as plt, font_manager as fm
from matplotlib.patches import Circle, Rectangle
from matplotlib.lines import Line2D
from layout import F,R,N,W,H
base=Path(__file__).resolve().parent
def read(p):
    with (base/'reference'/p).open(encoding='utf8') as f:
        return list(csv.DictReader(f))
def font(b=False):
    names=['Noto Sans CJK JP','Microsoft YaHei','SimHei','PingFang SC','WenQuanYi Zen Hei']
    path=next((f for f in fm.fontManager.ttflist if f.name in names and
               (str(f.weight) in ['700','bold','600'])==b),None)
    return fm.FontProperties(fname=path.fname) if path else fm.FontProperties(family=names,weight='bold' if b else 'normal')
reg,bold=font(),font(True)
ink='#17314a'; gray='#496579'; sea='#00766c'; orange='#c94c23'; blue='#2262a6'
fig=plt.figure(figsize=(13,7.65),dpi=150,facecolor='#f8fafb')
def tx(x,y,t,size=12,b=False,c=ink,ha='left'):
    fig.text(x,y,t,ha=ha,va='center',fontproperties=bold if b else reg,fontsize=size,color=c)
def line(x,x1,y,clr='#cdd7dc',lw=.85):
    fig.add_artist(Line2D([x,x1],[y,y],transform=fig.transFigure,color=clr,lw=lw))
def rect(x,y,w,h,clr):
    fig.add_artist(Rectangle((x,y),w,h,color=clr,transform=fig.transFigure,linewidth=0,zorder=-1))
tx(.045,.95,'POLYCAMERA    /    01     光学预验证',10,True,sea)
tx(.954,.95,'独立几何光学计算   ·   未经 Speos 求解',10,True,orange,'right')
tx(.044,.88,'同样 100 个灯位，弧形排布让高光分布更广',22,True)
tx(.045,.817,'固定相机和透明球，逐灯曝光。圆盘为球的像面投影，每点代表一帧的前表面反射。橙色点超过布儒斯特角。',11,False,gray)
line(.045,.955,.777)
D={r['layout']:r for r in read('summary.csv')}
for j,(name,title) in enumerate([('panel45','对侧灯板  /  极角 45°'),('panel14','对侧灯板  /  极角 14°'),('arc100','分布式灯位  /  5 条半圆弧')]):
    cx=[.19,.5,.81][j]
    a=fig.add_axes([cx-.098,.382,.196,.196*13/7.65])
    a.set(xlim=(-1.04,1.04),ylim=(1.04,-1.04),aspect='equal')
    a.axis('off')
    x,y=np.meshgrid(np.linspace(-1,1,500),np.linspace(-1,1,500))
    z=np.sqrt(np.maximum(0,1-x*x-y*y))
    g=np.clip(.68*z-.2*x-.38*y,.03,1)
    col=np.array([0.12,.23,.305])[None,None]+g[:,:,None]*np.array([.14,.155,.18])[None,None]
    a.imshow(np.dstack((col,(x*x+y*y<=1)*1.)),extent=[-1,1,1,-1],origin='upper')
    a.add_patch(Circle((0,0),1,fill=False,color='#354c5b',lw=.75))
    for d in [.25,.5,.75]:
        a.add_patch(Circle((0,0),d,fill=False,color='#cedfe5',alpha=.27,lw=.5))
    for b in np.arange(0,180,30):
        t=np.radians(b)
        a.plot(np.cos(t)*np.array([-1,1]),np.sin(t)*np.array([-1,1]),color='#cedfe5',alpha=.19,lw=.48)
    rows=read(name+'/front.csv')
    rp=F*R/np.sqrt(350**2-R**2)
    uv=(np.array([[float(r['u_px']),float(r['v_px'])] for r in rows])-[(W-1)/2,(H-1)/2])/rp
    over=np.array([float(r['angle_deg'])>np.degrees(np.arctan(N)) for r in rows])
    for sel,color in [(~over,'#75ffe1'),(over,'#ff985f')]:
        a.scatter(*uv[sel].T,s=9 if j==2 else 2.7,c=color,edgecolors='none',zorder=5)
    m=D[name]
    tx(cx,.737,title,12,True,ink,'center')
    tx(cx,.356,'测点凸包占比  %.2f%%'%float(m['image_hull_pct']),13.3,True,sea if j==2 else ink,'center')
    tx(cx,.315,'入射角 %.1f° – %.1f°    ·    越界 %s 个'%(float(m['angle_min']),float(m['angle_max']),m['above_B']),10,False,gray,'center')
line(.045,.955,.277)
tx(.045,.241,'弧形布局的斜距误差',14,True)
tx(.945,.24,'下列数据均假设已找对前表面高光',10,False,gray,'right')
noise=next(r for r in read('noise.csv') if r['layout']=='arc100' and r['sigma_rho']=='0.001' and r['sigma_px']=='0.1')
cam=[r for r in read('arc100/detector.csv') if r['algorithm']=='psf_fit' and r['mode']=='single' and r['sigma_psf_px']=='0.85'][0]
for cx,r,label in [(.045,noise,'假设偏振度噪声 σ = 0.001，定位 σ = 0.1 px'),(.515,cam,'单帧微偏振阵列示例，光斑 σ = 0.85 px，已校正采样')]:
    tx(cx,.189,label,10.3,False,gray)
    tx(cx,.136,'中位数 %.2f mm     /     P95 %.2f mm'%(float(r['med_mm']),float(r['p95_mm'])),14,True,sea if cx<.5 else ink)
rect(0,0,1,.086,'#e9eff2')
tx(.045,.045,'凸包占比按球的投影圆盘计算，包含未测空白。单帧示例采用单色 2 × 2 偏振阵列、峰值 8,000 电子和已知光斑模型。',9.6,False,gray)
fig.savefig(base/'PolyCamera_100.png',dpi=140)
