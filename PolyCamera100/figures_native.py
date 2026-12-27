"""Static figures of native observations and independent post-inversion errors."""
import sys
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
from matplotlib.patches import Circle
from recover import read

base=Path(sys.argv[1])
blue='#185997'
gold='#bd5c13'
green='#00776b'
red='#b82244'
ink='#162e43'
grid='#d7e1e8'
plt.rcParams.update({'font.family':'Microsoft YaHei','font.size':11,'axes.unicode_minus':False,
                     'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#9aaab6',
                     'axes.labelcolor':ink,'text.color':ink,'xtick.color':ink,'ytick.color':ink,
                     'axes.titleweight':'bold','axes.titlesize':14,'legend.frameon':False})
def col(rows,key):
    return np.array([float(r[key]) for r in rows])


def title(fig,a,b):
    fig.text(.055,.93,a,size=22,weight='bold',color=ink)
    fig.text(.055,.868,b,size=12,color='#48647c')


def save(fig,stem):
    fig.savefig(base/(stem+'.png'),dpi=150,facecolor='white')
    plt.close(fig)


rows=read(base/'per_lamp.csv')
cloud=read(base/'combined/points.csv')
spots=read(base/'scan/candidates.csv')
ambiguous={int(r['id']) for r in rows if r['status']=='multiple'}
later={int(r['id']) for r in rows if r['retry_status']=='multiple'}-ambiguous
spots.extend(r for r in read(base/'retry/candidates.csv') if int(r['id']) in later)
ambiguous |= later
retry={int(r['id']) for r in rows if r['source']=='retry'}
fig=plt.figure(figsize=(13.8,7.4))
title(fig,'透明球前表面   |   Speos 逐灯亮斑与三维反演',
      f'100 个独立灯位  ·  首轮单峰 {len(cloud)-len(retry)}  ·  补测新增 {len(retry)}  ·  保留歧义 {len(ambiguous)}  ·  互易光路反演 {len(cloud)} 点')
ax=fig.add_axes([.055,.173,.4,.6])
ax.set_title('全图坐标中的高光候选',pad=12)
ax.set(xlim=(631.5,1815.5),ylim=(1615.5,431.5),xlabel='u  (px)',ylabel='v  (px)')
ax.set_aspect('equal')
ax.add_patch(Circle((1223.5,1023.5),4760*40/np.sqrt(350**2-40**2),fc='#f4f8fa',ec='#94aabc',lw=1.1))
for data,lab,c,m,s in [([r for r in cloud if int(r['id']) not in retry],'首轮唯一亮斑',blue,'o',19),
                        ([r for r in cloud if int(r['id']) in retry],'补测唯一亮斑',green,'D',40),
                        ([r for r in spots if int(r['id']) in ambiguous],'多峰，未反演',red,'x',64)]:
    ax.scatter(col(data,'u_px'),col(data,'v_px'),color=c,marker=m,s=s,label=lab,zorder=4)
    if c==red:
        for r in data:
            a,b=float(r['u_px']),float(r['v_px'])
            off={49:(-30,51),50:(-4,56),56:(38,32)}[int(r['id'])] if b<1000 else (6,8)
            ax.annotate(r['id'],(a,b),xytext=off,
                        textcoords='offset points',color=red,weight='bold',
                        arrowprops=dict(arrowstyle='-',color=red,lw=.8) if b<1000 else None)
ax.legend(loc='lower center',bbox_to_anchor=(.5,-.215),ncol=3,fontsize=10,
          handletextpad=.2,columnspacing=1.)
ax3=fig.add_axes([.47,.168,.49,.60],projection='3d',computed_zorder=False)
ax3.set_title('世界坐标中的反演点   /   mm',pad=12)
x,y,z=[col(cloud,k+'_mm') for k in 'xyz']
sc=ax3.scatter(x,y,z,c=col(cloud,'id'),cmap='viridis',s=30,edgecolor='white',
               linewidth=.45,depthshade=False,vmin=1,vmax=100,zorder=5)
ax3.set(xlabel='X',ylabel='Y',zlabel='Z')
ax3.view_init(33,34)
ax3.set_box_aspect(np.ptp(np.array([x,y,z]),axis=1),zoom=1.05)
for axis in [ax3.xaxis,ax3.yaxis,ax3.zaxis]:
    axis.set_pane_color((.964,.979,.99,1))
    axis._axinfo['grid'].update(color=grid)
cb=fig.colorbar(sc,cax=fig.add_axes([.56,.095,.31,.017]),orientation='horizontal',
                ticks=[1,20,40,60,80,100])
cb.set_label('灯号')
save(fig,'spots')

fig,axes=plt.subplots(2,1,figsize=(13.8,8),gridspec_kw={'height_ratios':[1.2,1]})
fig.subplots_adjust(left=.087,right=.963,top=.765,bottom=.095,hspace=.52)
title(fig,'斜距与球面径向误差   |   Speos 原生观测',
      '上图比较首轮单峰的相同灯位，下图列出互易验证的两类误差。分位数按有效点统计，空帧和多峰未填值。')
ax,ax2=axes
for a in axes:
    a.set_xlim(-.5,102)
    a.set_xticks([1,10,20,30,40,50,60,70,80,90,100])
    a.grid(axis='y',color=grid,lw=.8)
    a.set_axisbelow(True)
    for i in (20.5,40.5,60.5,80.5):
        a.axvline(i,color=grid,lw=.9)
ax.set_title('绝对斜距误差   /   对数坐标',loc='left',pad=13)
ax.set_yscale('log')
ax.set_ylabel('误差  (mm)')
for t in (.1,1.):
    ax.axhline(t,ls='--',color='#667d90',lw=.9)
for group,lab,c,marker in [('original','原始定向',gold,'o'),('paired','配对定向',blue,'v'),
                           ('blind','配对互易',green,'o')]:
    data=read(base/group/'points.csv')
    err=col(data,'abs_range_error_mm')
    ax.scatter(col(data,'id'),err,label=f'{lab}   P95 {np.percentile(err,95):.3f} mm',
               s=24,marker=marker,color=c,alpha=.85)
ax.legend(loc='lower right',bbox_to_anchor=(1,1.01),ncol=3,fontsize=10,handletextpad=.2)
ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:g}'))
ax2.set_title('互易验证含补测   /   每点绝对误差',loc='left',pad=13)
ax2.scatter(col(cloud,'id'),col(cloud,'abs_range_error_mm'),s=29,color=green,label='斜距')
ax2.scatter(col(cloud,'id'),col(cloud,'abs_radial_error_mm'),s=24,marker='x',color=blue,label='球面径向')
ax2.legend(loc='lower right',bbox_to_anchor=(1,1.01),ncol=2)
ax2.set_xlabel('灯号')
ax2.set_ylabel('误差  (mm)')
ax2.set_ylim(bottom=0)
save(fig,'errors')
