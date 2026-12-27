"""Reproduce the numerical figure panels, using only local experiment files."""
from audit import *
from matplotlib import pyplot as plt,colors,patches
import matplotlib as mpl
mpl.use('agg')
mpl.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                     'axes.edgecolor':'#e5edef','text.color':'#102f42','font.size':11,
                     'axes.titlesize':12,'axes.titleweight':'bold','axes.titlecolor':'#12344a'})
def square(ax):
    ax.set(xticks=[],yticks=[])
    ax.set_facecolor('#edf2f4')
    for b in ax.spines.values():b.set_visible(False)
def context():
    fig,ax=plt.subplots(1,4,figsize=(14,4.8))
    fig.subplots_adjust(left=.022,right=.978,top=.78,bottom=.17,wspace=.045)
    p=np.load(D/'passive.npz')['rgbst']
    rgb=p[:,:,:,0]
    ax[0].imshow(np.clip(rgb,0,1)**.45)
    rho=norm(p[:,:,1,1:])/np.maximum(p[:,:,1,0],1e-9)
    ax[1].imshow(rho,cmap='magma',vmin=0,vmax=1)
    for j,s in enumerate('AB'):
        im=list(native.Xmp(ROOT/'native'/s/'LED001'/'Radiance.xmp').planes(True))[1][::-1]
        peak=ndi.maximum_filter(im,6)
        ax[j+2].imshow(np.log1p(peak),vmin=0,vmax=4,cmap='inferno')
    for a,t in zip(ax,['远场 RGB   /   A、B 共有','线偏振度   /   A、B 共有','固定点阵   /   样件 A','固定点阵   /   样件 B']):
        square(a);a.set_title(t,pad=10)
        a.add_patch(patches.Rectangle((511.5,511.5),160,160,fill=False,color='#5deee3',lw=1.4))
    fig.text(.023,.91,'相同的单目外观，两个不同的绝对距离',fontsize=18,weight='bold')
    fig.text(.023,.097,'左两幅为独立远场仿真。右两幅为同样 30 个点亮起时的 Speos 辐亮度，亮斑仅为显示放大并取对数。',color='#406174',fontsize=11)
    fig.text(.023,.040,'青框是同一个 160 × 160 像素窗口。两件均为同形实心透明件，折射率 1.49。',color='#406174',fontsize=11)
    fig.savefig(D/'scene.png',dpi=150)
    plt.close(fig)
def native_fig(folder,which,mode='votes'):
    fig,ax=plt.subplots(2,4,figsize=(13.6,8.8))
    fig.subplots_adjust(left=.058,right=.969,top=.832,bottom=.159,wspace=.07,hspace=.16)
    fig.text(.056,.932,'自由曲面局部测距   /   '+('两轮重复检出的点' if mode=='repeat' else ('第二轮全部候选' if which=='native_repeat' else '第一轮全部候选')),fontsize=18,weight='bold')
    fig.text(.056,.89,'固定视野 160 × 160 像素，约 10 mm 见方。距离均为相机到可见前表面的斜距。',color='#3c596d')
    for a,t in zip(ax[0],['仿真真值','Speos 高光测点','切平面插值','插值绝对误差']):
        a.set_title(t,pad=11)
    levels=colors.Normalize(vmin=290,vmax=320,clip=True)
    cm='viridis_r'
    cmap=colors.LinearSegmentedColormap.from_list('err',['#edf5f3','#b3e0d8','#f9e2a3','#ef955f','#ac362d'])
    for i,s in enumerate("AB"):
        a=ax[i]
        for p in a:square(p)
        src=np.load(folder/f'{s}_{mode}_patch.npz')
        z,y=src['ref'],src['plain']
        im=a[0].imshow(z,cmap=cm,norm=levels)
        pts=np.loadtxt(folder/f'{s}_{mode}_errors.csv',delimiter=',',skiprows=1)
        a[1].set_aspect('equal')
        x,v=(pts[:,2:4]-[1144,944]).T
        a[1].scatter(x,v,c=pts[:,5],s=8,norm=levels,cmap=cm,linewidths=0)
        bad=pts[:,-1]==0
        a[1].scatter(x[bad],v[bad],c='#ca3b2e',s=22,marker='x',linewidths=1)
        a[1].set(xlim=(-.5,159.5),ylim=(159.5,-.5))
        a[2].imshow(y,norm=levels,cmap=cm)
        err=abs(y-z)
        h=a[3].imshow(err,vmin=0,vmax=4,cmap=cmap)
        a[0].set_ylabel('样件 '+s,fontsize=13,color='#12344a',weight='bold',labelpad=10)
        a[1].text(.04,.95,f'{len(pts)} 个测点',va='top',transform=a[1].transAxes,color='#193e4a',fontsize=10,bbox=dict(fc='white',alpha=.9,ec='none',pad=2))
        a[3].text(.04,.95,f'1 mm 内  {np.mean(err<=1)*100:.1f}%',va='top',transform=a[3].transAxes,color='#193e4a',fontsize=10,bbox=dict(fc='white',alpha=.9,ec='none',pad=2))
    cb=fig.colorbar(im,cax=fig.add_axes([.06,.107,.659,.016]),orientation='horizontal',ticks=np.arange(290,321,5))
    cb.ax.tick_params(labelsize=9,length=2)
    cb2=fig.colorbar(h,cax=fig.add_axes([.752,.107,.212,.016]),orientation='horizontal',ticks=[0,1,2,3,4])
    cb2.ax.set_xticklabels(['0','1','2','3','≥4']);cb2.ax.tick_params(labelsize=9,length=2)
    foot='第二列空白处没有重复检出的测点。第三列用这些测点估计整个窗口，超出测点分布的部分是外推。' if mode=='repeat' else '红叉为事后评分未通过灯位或 1 mm 距离检查的点，插值保留所有测点。'
    fig.text(.058,.030,'前三列共用色标。'+foot,fontsize=10,color='#405f74')
    fig.text(.753,.030,'绝对误差  /  mm',fontsize=10,color='#405f74')
    fig.savefig(D/f'{which}.png',dpi=142)
    plt.close(fig)
if __name__=='__main__':
    context();native_fig(D,'native_first')
    if (D/'resample/A_votes_patch.npz').exists():native_fig(D/'resample','native_repeat')
    if (D/'A_repeat_patch.npz').exists():native_fig(D,'pair','repeat')
