"""Compare edge branch with exactly the same measured plane offsets and no input edges."""
from figures08 import *
from edge_scenes import POSES,EDGE
lookup=dict(lowrise='低台阶',highrise='高台阶 B',rotated='旋转台阶',flatcheck='平板对照',**names)
def render_edges(mode):
    subs=['jump2','lowrise','highrise','rotated','flatcheck']
    fig,axes=plt.subplots(len(subs),5,figsize=(14,15))
    fig.subplots_adjust(left=.096,right=.99,top=.899,bottom=.052,hspace=.178,wspace=.05)
    fig.text(.02,.96,'平行台面上的深度间断',fontsize=21,weight='bold')
    bg='棋盘' if mode=='grid' else '白墙'
    fig.text(.02,.928,'Speos '+bg+'背景  /  深蓝为误差不超过 1 mm，橙色为超过 1 mm。图下标出达标面积占比和 P95。',color=subtle)
    for a,title in zip(axes[0],['光强图与保留点','常规筛点＋切平面','分层，无图像边缘','分层＋RGB 边缘','提前复核＋边缘']):
        a.set_title(title,fontsize=12,pad=10)
    for i,s in enumerate(subs):
        t=np.load(EDGE/'pred'/s/'reference.npy')
        h=dict(np.load(EDGE/'pred'/s/(mode+'.npz')))
        alt=dict(np.load(EDGE/'early'/s/(mode+'.npz')))
        v=np.isfinite(t)
        a=axes[i,0];a.imshow(rgb(s,mode))
        xy=(h['uv'][h['accepted']]-[632.5,432.5])/2
        a.scatter(*xy.T,s=13,c='#00ffff',edgecolors='#001b47',linewidths=.6)
        note=lookup[s]+'\n'+dict(jump2='11.6 mm',lowrise='4.8 mm',highrise='12.8 mm',rotated='8.8 mm',flatcheck='单层')[s]
        a.text(-.07,.5,note,ha='right',va='center',fontsize=11,weight='bold',transform=a.transAxes)
        a.set_xlabel('%d 点  ·  识别 %d 层'%(len(xy),h['ngroups']),fontsize=10)
        for j,r in enumerate([h['baseline'],h['bisector'],h['edge'],alt['edge']]):
            a=axes[i,j+1];e=abs(t-r)
            pic=np.ones((*v.shape,3))
            pic[v]=mpl.colors.to_rgb('#204f77')
            pic[e>1]=mpl.colors.to_rgb('#e67934')
            a.imshow(pic,interpolation='nearest')
            a.set_xlabel('%.1f%%     %.3f mm'%(100*np.mean(e[v]<=1),np.percentile(e[v],95)),fontsize=10.5)
        for a in axes[i]:clean(a)
    fig.text(.022,.013,'首行为提出规则时用的样件，其余四件独立验证第三、四列。最后一列在看过全部样件后追加。青点是第三、四列用的实测位置。',fontsize=10.5,color=subtle)
    store(fig,'edges_'+mode)
def clouds():
    R=np.stack([x,y,np.ones_like(x)],-1)
    for s in ['plate','step','tiltstep','tiltplate','jump2',*POSES]:
        out=EDGE/'clouds'/s;out.mkdir(exist_ok=True,parents=True)
        t=np.load(EDGE/'pred'/s/'reference.npy');valid=np.isfinite(t)
        ply(out/'reference.ply',R[valid]*t[valid,None])
        for m in ['plain','grid']:
            a=dict(np.load(EDGE/'pred'/s/(m+'.npz')))
            v=sil(s,m)
            for k in ['baseline','bisector','edge','early']:
                z=a[k] if k!='early' else np.load(EDGE/'early'/s/(m+'.npz'))['edge']
                ply(out/(m+'_'+k+'.ply'),R[v]*z[v,None])
if __name__=='__main__':
    for key in ['plain','grid']:render_edges(key)
    clouds()
