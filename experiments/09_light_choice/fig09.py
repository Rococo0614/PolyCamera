"""Scientific plots for the exposure budget and the corresponding visible surface estimates."""
from spots import *
from figures08 import plt,mpl,ink,subtle,teal,warm,hot,clean,LogNorm,rgb
from matplotlib.patches import Circle
from matplotlib.lines import Line2D
def rows(fn):
    with (OUT/fn).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def plot(subjects,m,file):
    table=rows('spots.csv')
    N=len(subjects)
    fig,ax=plt.subplots(N,5,figsize=(15.2,2.85*N+2.35))
    total=fig.get_figheight()
    fig.subplots_adjust(left=.086,right=.988,top=1-1.53/total,bottom=.87/total,hspace=.23,wspace=.09)
    fig.text(.017,1-.42/total,'同一块屏幕，同样六帧，灯位改变以后',fontsize=21,weight='bold')
    fig.text(.017,1-.84/total,'前四帧固定。青点是保留的初测位置。蓝、橙分别是第 5、6 帧点亮的屏幕位置，各 30 点。圆孔留给相机。',color=subtle,fontsize=12.2)
    for a,k in zip(ax[0],['RGB 与初测点','固定灯位','按 RGB 分歧选灯','固定灯位的误差','自适应灯位的误差']):a.set_title(k,pad=9,fontsize=13)
    for i,s in enumerate(subjects):
        g=decode(s,PILOT)
        keep=gate(g,image_depth(s,m))
        view=ax[i,0]
        view.imshow(rgb(s,m))
        points=(g.p[keep]-[632.5,432.5])/2
        view.scatter(*points.T,c='#65ffff',edgecolors='#06455d',s=8,linewidths=.43)
        view.text(-.075,.5,names[s],ha='right',va='center',transform=view.transAxes,fontsize=11.5,weight='bold')
        view.set_xlabel('%d 个初测点'%len(points),fontsize=11)
        clean(view)
        for k,method in enumerate(['fixed','priority']):
            a=ax[i,k+1];a.set_aspect('equal')
            a.add_patch(Circle((0,0),32,facecolor='#e1e7eb'))
            a.set_xlim(-120,120);a.set_ylim(-80,80)
            a.set_xticks([-100,0,100]);a.set_yticks([-60,0,60] if k==0 else [])
            a.tick_params(length=0,pad=4,labelsize=9)
            a.set_facecolor('#f8fbfc')
            for j,c in enumerate(['#185da4','#d47323']):
                p=np.array([[float(r['x_mm']),float(r['y_mm'])] for r in table if
                    (r['shape'],r['strategy'],r['mode'],r['exposure'])==(s,method,m,str(5+j))])
                assert len(p)==30
                a.scatter(*p.T,s=19,marker=['o','^'][j],c=c,edgecolors='none')
            a.set_xlabel('屏幕坐标   /   mm',fontsize=9.5,color=subtle)
            z=np.load(SRC/'scores'/'confirmation'/(s+'.npz'))['z']
            v=np.load(OUT/'recovered'/s/(m+'_'+method+'.npz'))
            err=abs(v['z']-z)
            a=ax[i,3+k]
            im=a.imshow(np.maximum(.1,err),norm=LogNorm(.1,30),cmap=hot,interpolation='nearest')
            a.set_xlabel('%.2f   /   %.2f mm'%tuple(np.nanpercentile(err,[50,95])),fontsize=11)
            clean(a)
    label='棋盘' if m=='grid' else '白墙'
    fig.text(.017,.27/total,label+'背景。右两列为可见面的轴向绝对误差，图下为中位数 / P95。',fontsize=10.5,color=subtle)
    cax=fig.add_axes([.56,.405/total,.393,.135/total])
    cb=fig.colorbar(im,cax=cax,orientation='horizontal')
    cb.set_ticks([.1,.3,1,3,10,30],labels=['≤0.1','0.3','1','3','10','≥30 mm'])
    cb.minorticks_off();cb.outline.set_visible(False);cb.ax.tick_params(length=0,pad=4,labelsize=10,colors=subtle)
    fig.savefig(OUT/file,dpi=124);plt.close(fig)
if __name__=='__main__':
    for m in IMAGES:plot(MORE,m,m+'.png')
    plot(['bunny2','ripple2','jump2'],'grid','examples.png')
