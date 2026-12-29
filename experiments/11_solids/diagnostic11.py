"""The measured Stokes intensity, independent optical footprint check and range errors."""
from figures11 import *
from matplotlib.colors import ListedColormap
from matplotlib.ticker import MaxNLocator
def draw():
    raw=load(ROOT/'plate_pixels.csv');out=load(ROOT/'plate_audit.csv')
    x=np.array([int(r['u']) for r in raw]);y=np.array([int(r['v']) for r in raw]);I=np.array([float(r['stokes_I']) for r in raw])
    c=np.array([2 if r['front']=='True' and r['rear']=='True' else 0 if r['front']=='True' else 1 if r['rear']=='True' else 3 for r in raw])
    assert len(c)==171 and (c==3).sum()==0
    assert (c==0).sum()==86 and (c==1).sum()==79
    v=np.median([float(r['signed_error']) for r in out if r['kind']=='both'])
    assert np.isclose(v,4.33189,atol=1.e-4)
    fig=plt.figure(figsize=(12.0,5.15),facecolor='white')
    label=lambda x,y,t,size=11,color=INK,**kw:fig.text(x,y,t,fontsize=size,color=color,va='center',**kw)
    label(.028,.925,'同一盏灯的两层反射，会被当成一个高光吗？',17,weight='bold')
    label(.028,.843,'8 mm 平板  /  水平 0°  /  第 1 帧  /  9 号灯',11,MUTE)
    cmap=mpl.colors.LinearSegmentedColormap.from_list('native',['#132e46','#417ea2','#55c0b6','#f9df7f'])
    for i,(left,col,title) in enumerate([(.057,I,'原始接收强度'),(.32,c,'灯位对应的几何范围')]):
        ax=fig.add_axes([left,.188,.205,.518])
        mat=np.full((21,17),np.nan)
        mat[y-643,x-1176]=col
        ax.imshow(mat,extent=(1175.5,1192.5,663.5,642.5),cmap=[cmap,ListedColormap([TEAL,RED,GOLD])][i],vmin=0,vmax=[max(I),2][i],interpolation='nearest')
        ax.set_xticks([1178,1184,1190]);ax.set_yticks([644,648,652,656,660])
        ax.set_title(title,color=INK,fontsize=12,pad=10)
        ax.tick_params(colors=MUTE,labelsize=9,length=0,pad=4)
        for spine in ax.spines.values():spine.set_color('#ccd8dd')
        if i==0:
            ax.scatter([np.average(x,weights=I)],[np.average(y,weights=I)],marker='+',s=130,c='white',lw=2.1)
            ax.set_ylabel('像素 v',color=MUTE)
    label(.159,.121,'白十字为合并后的质心',10,MUTE,ha='center')
    label(.159,.061,'斜距偏深 4.232 mm',10,INK,ha='center')
    label(.425,.121,'仅前面 86 个像素',10,TEAL,ha='center')
    label(.425,.061,'仅后面 79 个，重叠 6 个',10,RED,ha='center')
    ax=fig.add_axes([.614,.19,.35,.515])
    ax.set_title('同一机位的 64 个保留高光',color=INK,fontsize=12,pad=10)
    for k,(group,color) in enumerate([('front',TEAL),('both',RED)]):
        values=np.array(sorted([float(r['signed_error']) for r in out if r['kind']==group]))
        rng=np.random.default_rng(726+k);p=k+rng.uniform(-.17,.17,len(values))
        ax.scatter(p,values,c=color,s=19,alpha=.69,edgecolors='none',zorder=3)
        med=np.median(values);ax.plot([k-.22,k+.22],[med,med],color=INK,lw=1.2,zorder=4)
        ax.text(k,med+(.55 if k==0 else -.67),'中位数 %+.3f mm'%med,color=INK,fontsize=10,ha='center')
    ax.set_xticks([0,1],['只覆盖前面 · 10 个','同时覆盖两面 · 54 个']);ax.set_xlim(-.54,1.54)
    ax.set_ylim(-.48,5.02);ax.set_yticks(np.arange(6));ax.set_ylabel('斜距偏差  /  mm',color=MUTE)
    ax.grid(axis='y',color='#dbe4e7',lw=.75);ax.set_axisbelow(True)
    ax.spines[['left','right','top','bottom']].set_visible(False);ax.tick_params(axis='both',colors=MUTE,length=0,pad=6)
    label(.79,.06,'按理论反射范围事后分组，未用于选灯或修正深度',9.5,MUTE,ha='center')
    fig.savefig(ROOT/'plate.png',dpi=128);plt.close(fig)
if __name__=='__main__':draw()
