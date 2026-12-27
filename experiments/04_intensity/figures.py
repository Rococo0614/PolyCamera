from common import *
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle
plt.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                     'axes.spines.top':False,'axes.spines.right':False,'font.size':12,'figure.facecolor':'white',
                     'text.color':'#143548','axes.labelcolor':'#334E62','xtick.color':'#455D6D','ytick.color':'#455D6D'})
ink='#12384B';muted='#526D7C';mint='#007D73';red='#C34921';silver='#D0DCE4'
cmap=LinearSegmentedColormap.from_list('depth',['#6053AD','#126AA1','#007F78','#C57B13'])
names=['球体','平板','圆柱侧面','三级阶梯','起伏自由曲面']
def export(p,r):
    with p.open('w',encoding='ascii') as f:
        f.write('ply\nformat ascii 1.0\nelement vertex '+str(len(r))+'\nproperty double x\nproperty double y\nproperty double z\nend_header\n')
        np.savetxt(f,r[:,10:13],fmt='%.8f')
    assert np.allclose(np.loadtxt(p,skiprows=7),r[:,10:13])
def draw():
    fig,ax=plt.subplots(4,5,figsize=(16,12.8))
    fig.subplots_adjust(left=.094,right=.984,wspace=.06,bottom=.105,top=.855,hspace=.29)
    fig.text(.024,.946,'从强度图到局部三维点云',size=23,weight='bold')
    fig.text(.024,.901,'同一块屏幕，每帧 30 点，共 10 帧。增加 1 帧全白照明作为强度参考。五种对象使用相同的解码规则，未给定曲面类别。',color=muted,size=14)
    for i,name in enumerate(SHAPES):
        folder=D/name
        cam=np.load(folder/'camera.npz')
        figx=ax[0,i].get_position()
        fig.text((figx.x0+figx.x1)/2,.865,names[i],size=15,ha='center',weight='bold')
        wide=cam['wide'];x,y=cam['lo']-op.A0
        ext=(x-.5,x+wide.shape[1]-.5,y+wide.shape[0]-.5,y-.5)
        for a in ax[:,i]:
            a.set_xlim(-636,636);a.set_ylim(636,-636);a.set_aspect('equal')
            a.set_xticks([]);a.set_yticks([])
            for b in a.spines.values():b.set_visible(False)
        ax[0,i].set_facecolor('#0D2535')
        ax[0,i].imshow(wide,cmap=LinearSegmentedColormap.from_list('ref',['#0D2535','#619AAA','#EAF6E9']),
                        vmin=0,vmax=.09,extent=ext,interpolation='antialiased')
        for j,tag in [(1,'raw'),(2,'intensity_fused')]:
            a=ax[j,i];a.set_facecolor('#F0F5F7')
            aa=np.loadtxt(folder/(tag+'_audit.csv'),delimiter=',',skiprows=1,ndmin=2)
            good=aa[:,4]>0;g=aa[:,:2]-op.A0
            a.scatter(*g[good].T,c=mint,s=10 if i!=4 else 5,edgecolor='none')
            a.scatter(*g[~good].T,c=red,s=14 if i!=4 else 9,marker='x',lw=.9)
            a.text(.5,-.045,f'{good.sum()} / {len(aa)}',ha='center',va='top',transform=a.transAxes,size=13,color=ink)
        a=ax[3,i]
        t=np.loadtxt(folder/'intensity_fused.csv',delimiter=',',skiprows=1,ndmin=2)
        export(folder/'points.ply',t)
        p=t[:,10:13]-C
        xx=p@X;depth=p@Z
        mid=np.median(depth)
        a.set_aspect('auto');a.set_xlim(-45,45);a.set_ylim(mid-14,mid+14);a.set_facecolor('#F0F5F7')
        a.scatter(xx,depth-mid+mid,s=7 if i!=4 else 4,c=depth,cmap=cmap,edgecolor='none')
        a.plot([-39,-29],[mid-12,mid-12],color=muted,lw=1.5)
        a.text(-34,mid-11.2,'10 mm',ha='center',va='bottom',fontsize=9,color=muted)
    for i,title in enumerate(['全白照明\\n强度图','逐斑反演','强度与\\n邻域融合','点云侧视\\n深度放大']):
        p=ax[i,0].get_position()
        fig.text(.052,(p.y0+p.y1)/2,title.replace('\\n','\n'),ha='center',va='center',weight='bold',size=13)
    fig.text(.024,.057,'绿色为通过前反射位置核对且斜距误差 ≤ 1 mm 的点，红叉为其余输出。数字为达标点数 / 输出候选数。点云保留全部输出。',color=muted,size=12)
    fig.text(.024,.025,'独立单色光线模型，折射率 1.49，仅计前反射和一次内部反射。侧视横向宽 90 mm、纵向跨度 28 mm。理想像素结果，未模拟真实相机。',color=muted,size=12)
    fig.savefig(D/'comparison.png',dpi=156);plt.close(fig)
if __name__=='__main__':draw()
