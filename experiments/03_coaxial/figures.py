"""Plots and minimal data for linked panel / image / cloud views."""
from score import *
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Circle,Rectangle
from matplotlib.colors import LinearSegmentedColormap
plt.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                     'axes.spines.top':False,'axes.spines.right':False,'font.size':11,'figure.facecolor':'white',
                     'text.color':'#153449','axes.labelcolor':'#334E62','xtick.color':'#455D6D','ytick.color':'#455D6D'})
ink='#12384B';muted='#526D7C';mint='#008578';red='#B64523';silver='#DAE4E8'
cmap=LinearSegmentedColormap.from_list('depth',['#49358E','#126FA4','#008876','#DF850C'])
out=HERE/'comparison'
def data(p):
    pos=read(p/'positions.csv')
    hits=read(p/'decoded'/'observations.csv')
    scored=read(p/'decoded'/'convex_scored.csv')
    light=[];points=[];other=[]
    for a,b in zip(pos,scored):
        assert a['id']==b['id']
        f=int(a['frame'])
        light.append([f,float(a['x_mm']),float(a['y_mm']),int(b['recovered'])])
        if b['recovered']=='0':continue
        xyz=np.array([float(b[k]) for k in 'xyz'])-O
        points.append([f,float(b['u_px'])-1223.5,1023.5-float(b['v_px']),xyz@X,xyz@Y,xyz@Z,float(b['abs_slant_mm'])])
    for a in hits:
        if a['convex']!='1':
            other.append([int(a['frame']),float(a['u_px'])-1223.5,1023.5-float(a['v_px']),float(a['signal'])])
    return [np.array(v) for v in (light,points,other)]
def frame(a):
    a.set_aspect('equal')
    a.axis('off')
    a.set_xlim(-125,125);a.set_ylim(-84,84)
    a.add_patch(Rectangle((-120,-80),240,160,facecolor='#f7f9fb',ec='#87A2B1'))
    a.add_patch(Circle((0,0),32,facecolor='white',ec='#92AAB7',ls='--'))
    a.text(0,0,'通光孔',color=muted,fontsize=10,ha='center',va='center')
def disk(a):
    a.set_xlim(-565,565);a.set_ylim(-565,565)
    a.set_aspect('equal');a.axis('off')
    a.add_patch(Circle((0,0),F*R/np.sqrt(350**2-R**2),facecolor='#F3F7F9',ec='#87A2B1'))
def title(ax,text):
    ax.set_title(text,fontsize=14,weight='bold',pad=10,color=ink)
def color(f):return cmap((f-1)/9)
def plot(n,vals):
    L,P,G=vals
    fig=plt.figure(figsize=(13,9))
    fig.text(.055,.94,f'同轴单屏   /   每帧 {n} 个亮点，10 帧共恢复 {len(P)} 个前表面点',size=21,weight='bold',color=ink)
    fig.text(.055,.895,'Speos 理想仿真     ·     颜色从紫到橙表示从第 1 帧到第 10 帧     ·     使用凸面约束     ·     不插值，不补点',size=12,color=muted)
    a=fig.add_axes([.043,.489,.4,.318])
    frame(a);title(a,'屏幕上的亮点  /  240 × 160 mm')
    a.scatter(*L[:,1:3].T,s=14,c=color(L[:,0]),edgecolor='none')
    missing=L[L[:,3]==0]
    a.scatter(*missing[:,1:3].T,s=70,marker='x',c=red,lw=1.8)
    a.text(0,-94,f'红叉标出 {len(missing)} 个未能排除歧义的灯位',color=red,ha='center',fontsize=11)
    a=fig.add_axes([.51,.46,.39,.373])
    disk(a);title(a,'相机正视图  /  外圆为完整球轮廓')
    a.scatter(*P[:,1:3].T,s=10,c=color(P[:,0]),edgecolor='none')
    a.text(0,-590,'只画恢复点，圆心和球缘均有空白',ha='center',color=muted)
    a=fig.add_axes([.079,.121,.369,.215])
    title(a,'点云侧视图  /  横纵等比例')
    a.scatter(P[:,3],P[:,5],c=color(P[:,0]),s=10,edgecolor='none')
    a.set_xlabel('横向位置 (mm)');a.set_ylabel('沿光轴朝向相机 (mm)')
    a.set_xlim(-21,21);a.set_ylim(27,42);a.set_aspect('equal',adjustable='box')
    b=fig.add_axes([.55,.121,.395,.215])
    title(b,'各点的斜距绝对误差  /  mm')
    b.scatter(P[:,0]+.24*P[:,3]/20,P[:,6],s=14,c=color(P[:,0]),edgecolor='none',alpha=.85)
    b.set_xlabel('曝光帧号');b.set_xticks(np.arange(1,11));b.set_ylim(0,.063);b.set_xlim(.45,10.55)
    y=np.percentile(P[:,6],95)
    b.axhline(y,color=ink,ls='--',lw=1)
    b.text(10.5,y+.002,f'P95  {y:.4f}',ha='right',size=11,bbox=dict(fc='white',ec='none',pad=1))
    fig.text(.055,.025,'屏幕距球心 100 mm，相机距球心 350 mm。点符号已放大。图中的点数与连续屏幕的几何可达面积分别统计。',color=muted)
    fig.savefig(out/f'cloud{n}.png',dpi=175);plt.close(fig)
    if n!=30:return
    fig,axes=plt.subplots(2,3,figsize=(14,8),gridspec_kw={'height_ratios':[.8,1.1]})
    fig.subplots_adjust(left=.025,bottom=.092,right=.975,top=.79,wspace=.08,hspace=.15)
    fig.text(.046,.925,'从内圈向屏幕四周扩展',weight='bold',fontsize=22,color=ink)
    fig.text(.046,.875,'上排为单帧亮点，下排为相机中所有候选亮斑的中心。绿色为保留的前表面点，灰色为其余候选。',color=muted,fontsize=12)
    for j,f in enumerate([1,5,10]):
        a,b=axes[:,j]
        frame(a);title(a,f'第 {f} 帧')
        a.scatter(*L[:,1:3].T,s=6,c=silver,edgecolor='none')
        a.scatter(*L[L[:,0]==f,1:3].T,s=30,c=mint,edgecolor='none')
        disk(b)
        keep=P[P[:,0]==f];others=G[G[:,0]==f]
        b.scatter(*others[:,1:3].T,s=11,c='#9EACB4',edgecolor='none')
        b.scatter(*keep[:,1:3].T,s=23,c=mint,edgecolor='none')
        b.text(0,-605,f'共 {len(keep)+len(others)} 个亮斑区域，保留 {len(keep)} 点',ha='center')
    fig.savefig(out/'frames.png',dpi=155);plt.close(fig)
if __name__=='__main__':
    raw={}
    for n,p in [(20,'main'),(30,'thirty')]:
        vals=data(HERE/'native'/p)
        plot(n,vals)
        raw[n]=[a.round(4).tolist() for a in vals]
    (out/'plot.json').write_text(json.dumps(raw,separators=(',',':')))
