"""Static front and side orthographic views of estimated coordinates. CAD appears only in panels explicitly labelled as a reference."""
from poses10 import *
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,font_manager as fm
from capture import X,Y,Z,O,tr
A=np.stack([X,Y,Z])
font='C:/Windows/Fonts/msyh.ttc'
fm.fontManager.addfont(font)
mpl.rcParams.update({'font.family':fm.FontProperties(fname=font).get_name(),'axes.unicode_minus':False})
INK='#102a38';MUT='#486375';BG='#f3f7f8'
TEAL='#107976';BAD='#da4335';GOLD='#ed9b31';PURPLE='#9562c4'
D=ROOT/'figures';D.mkdir(exist_ok=True)
data=np.load(ROOT/'clouds'/'merged.npz');sc=np.load(ROOT/'scores'/'audit.npz')
xyz,v,ok,q,pv=[data[k] for k in ['xyz','view','keep','patch','pview']]
e,h=[sc[k] for k in ['ae','pe']]
def frame(az):
    t=np.radians(az)
    return np.array([[np.cos(t),0,-np.sin(t)],[0,1,0],[np.sin(t),0,np.cos(t)]])
def paint(ax,x,ang,col=None,err=None,dots=False):
    x,y,z=(x@frame(ang).T).T
    k=np.argsort(z)
    if err is not None:
        color=np.array([TEAL,GOLD,BAD,PURPLE])[np.select([~np.isfinite(err),abs(err)>5,abs(err)>1],[3,2,1],default=0)]
    else:
        soft=np.array(mpl.colors.to_rgb('#87dcd4' if not dots else '#459acf'))
        dark=np.array(mpl.colors.to_rgb('#003841' if not dots else '#002f53'))
        f=np.clip((z+26)/52,0,1)[:,None]**1.5
        color=dark+(soft-dark)*f
    ax.scatter(x[k],y[k],c=color[k],s=4.9 if dots else 1.35,marker='o',lw=0,rasterized=True)
def model(ax,ang):
    d=np.load(source('bunny2')/'part.npz')
    b=tr.Body.__new__(tr.Body);b.v=d['v'];b.t=d['t'];b.n=d['n'];b.mesh=tr.meshes.Scene(b.v,b.t)
    y,x=np.mgrid[45:-41:-.1,-39:39:.1]
    m=frame(ang)@A
    origin=O+np.c_[x.ravel(),y.ravel(),x.ravel()*0+100]@m
    img=np.ones((x.size,3))
    for j in range(0,len(origin),50000):
        block=origin[j:j+50000]
        i,p,n=b.cast(block,np.tile(-m[2],(len(block),1)))
        lum=(.18+.8*np.clip((n@m.T)@[-.45,.55,.7],0,1))[:,None]
        img[i+j]=[.09,.17,.23]+lum*[.72,.71,.69]
    ax.imshow(img.reshape(*x.shape,3),extent=(-39,39,-41,45),interpolation='bilinear')
def format_ax(ax):
    ax.set(xlim=(-39,39),ylim=(-41,45),aspect='equal')
    ax.axis('off')
def overview(ang=15):
    fig=plt.figure(figsize=(15,5.75),facecolor=BG)
    fig.text(.025,.913,'透明兔子  /  水平环扫一圈',size=20,weight='bold',color=INK)
    fig.text(.975,.918,'12 个方位    ×    10 帧    ×    30 个非偏振光点',ha='right',size=13,color=MUT)
    items=[('仿真原型','仅用于正向仿真和评分'),('偏振测距',f'{ok.sum():,} 个保留点'),('切平面拼接',f'{len(q):,} 个局部插值顶点'),('面片误差','按原始采集视线核对')]
    for i,(title,text) in enumerate(items):
        a=.022+i*.242
        ax=fig.add_axes([a,.131,.231,.665])
        format_ax(ax)
        ax.add_patch(plt.Rectangle((-39,-41),78,86,fc='white',ec='none',zorder=-2))
        if i==0:model(ax,ang)
        if i==1:paint(ax,xyz[ok],ang,dots=True)
        if i==2:paint(ax,q,ang)
        if i==3:paint(ax,q,ang,err=h)
        fig.text(a+.1155,.84,title,ha='center',size=14,color=INK,weight='bold')
        fig.text(a+.1155,.797,text,ha='center',size=11,color=MUT)
        if i==0:
            ax.plot([-35,-25],[-36,-36],color=INK,lw=1.7);ax.text(-30,-34.5,'10 mm',ha='center',color=INK,size=9)
    fig.text(.025,.056,f'统一查看方位 {ang}°   ·   未封顶、未封底，未填补缺口',color=MUT,size=11)
    for a,c,label in zip([.505,.615,.724,.824],[TEAL,GOLD,BAD,PURPLE],['≤ 1 mm','1 至 5 mm','> 5 mm','视线未碰到物体']):
        fig.text(a,.055,'●',size=11,color=c,ha='center')
        fig.text(a+.012,.056,label,color=INK,size=11)
    fig.savefig(D/'overview.png',dpi=117)
    plt.close(fig)
if __name__=='__main__':overview()
