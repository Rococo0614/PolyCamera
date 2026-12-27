"""Scientific figures. Reference values used here only to describe saved estimates."""
from cloud08 import *
from matplotlib import pyplot as plt,font_manager
from matplotlib.colors import LogNorm
from matplotlib.lines import Line2D
ink='#162d46';subtle='#476177';warm='#c05424';teal='#037d7b'
mpl.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),
                     'text.color':ink,'axes.labelcolor':ink,'axes.edgecolor':'#cdd7df',
                     'axes.titlecolor':ink,'xtick.color':subtle,'ytick.color':subtle,
                     'font.size':12,'axes.unicode_minus':False})
figs=BASE/'figures';figs.mkdir(exist_ok=True)
groupof={s:k for k,g in GROUPS.items() for s in g}
hot=LinearSegmentedColormap.from_list('error',['#1e3969','#286e9c','#50b3b3','#ebe3b8','#e9a23c','#cb3826','#871b43'])
def clean(a):
    a.set_xticks([]);a.set_yticks([])
    for s in a.spines.values():s.set_visible(False)
def store(fig,name):
    fig.savefig(figs/(name+'.png'),dpi=138)
    plt.close(fig)
def data(s,m):
    return (np.load(score/groupof[s]/(s+'.npz'))['z'],
            dict(np.load(BASE/'predictions'/s/(m+'.npz'))),
            dict(np.load(BASE/'stage2'/s/(m+'.npz'))))
def picture(samples,light,stem,title):
    N=len(samples)
    fig,ax=plt.subplots(N,5,figsize=(13.0,2.38*N+2.1))
    total=fig.get_figheight()
    fig.subplots_adjust(left=.102,right=.986,top=1-1.33/total,bottom=.8/total,hspace=.15,wspace=.052)
    fig.text(.025,1-.38/total,title,fontsize=20,weight='bold')
    fig.text(.025,1-.74/total,('棋盘' if light=='grid' else '白墙')+'背景  ·  每格下方为全可见面轴向绝对误差的中位数 / P95，单位 mm。蓝色误差小，红色误差大。',color=subtle,fontsize=12)
    for a,t in zip(ax[0],['Speos 输入','真实深度','原局部校正','先筛点，后校正','几何与 RGB 融合']):
        a.set_title(t,pad=8,fontsize=13)
    for i,s in enumerate(samples):
        z,d,h=data(s,light)
        ax[i,0].imshow(rgb(s,light))
        ax[i,0].text(-.065,.53,names[s],ha='right',va='center',fontsize=12,weight='bold',transform=ax[i,0].transAxes)
        z0,z1=np.nanmin(z),np.nanmax(z)
        ax[i,1].imshow(-z,vmin=-z1-.5,vmax=-z0+.5,cmap=cmap,interpolation='nearest')
        ax[i,1].set_xlabel('%.1f – %.1f'%(z0,z1),color=subtle,fontsize=10)
        for j,m in enumerate([d['local'],d['pre10'],h['blend']]):
            a=ax[i,2+j];e=abs(m-z)
            im=a.imshow(e,norm=LogNorm(.1,60),cmap=hot,interpolation='nearest')
            a.set_xlabel('%.2f   /   %.2f'%tuple(np.nanpercentile(e,[50,95])),fontsize=11)
        for a in ax[i]:clean(a)
    fig.text(.03,.26/total,'真值按行着色，亮色近。右侧三列共用误差色阶。',fontsize=10,color=subtle)
    cax=fig.add_axes([.48,.37/total,.475,.13/total])
    cb=fig.colorbar(im,cax=cax,orientation='horizontal')
    cb.set_ticks([.1,.3,1,3,10,30,60],labels=['≤0.1','0.3','1','3','10','30','≥60 mm'])
    cb.minorticks_off();cb.outline.set_visible(False);cb.ax.tick_params(length=0,pad=4,labelsize=10,colors=subtle)
    store(fig,stem)
def chart():
    g='confirmation'
    methods=['local','post10','pre10','median_verify','anchor_tangent','blend']
    titles=['原局部校正','事后回退','先筛点再校正','中位深度筛点＋切平面','RGB 筛点＋切平面','几何与 RGB 融合']
    table=rows(g,'second_means')+rows(g,'matched_means')
    a=[sub(table,method=k,source='speos',zone='all')[0] for k in methods]
    fig,ax=plt.subplots(1,3,figsize=(13.5,5.4))
    fig.subplots_adjust(left=.183,right=.985,top=.735,bottom=.14,wspace=.22)
    fig.text(.018,.90,'六个验证场景的可见前表面误差',fontsize=20,weight='bold')
    fig.text(.018,.816,'每件两种背景，先在每幅图的可见前表面计算指标，再对 12 幅图等权平均。',color=subtle)
    for k,(field,tit) in enumerate([('med','中位误差  /  mm  ↓'),('p95','P95  /  mm  ↓'),('within1','1 mm 内占比  ↑')]):
        b=ax[k];val=[r[field] for r in a];top=max(val)
        colors=['#c86941','#9aaeba','#69889e','#496887','#146789','#00867d']
        b.barh(range(len(a)),val,height=.59,color=colors)
        for j,x1 in enumerate(val):
            b.text(x1+top*.03,j,('%.2f'%x1 if k<2 else '%.1f%%'%(x1*100)),va='center',fontsize=11)
        b.set(xlim=(0,top*1.33),ylim=(5.6,-.6));b.set_title(tit,loc='left',fontsize=12,pad=10)
        clean(b)
        if k==0:b.set_yticks(range(6),titles,fontsize=11)
        b.tick_params(length=0,pad=9)
    fig.text(.018,.04,'第四、五行采用相同的几何复核和切平面插值，仅更换筛点依据。最后一行在局部支持不足时尝试用 RGB 补面。',fontsize=10.5,color=subtle)
    store(fig,'methods')
def rejects():
    examples=['fish','ring','bunny','heart']
    fig,ax=plt.subplots(4,4,figsize=(12.3,12.8))
    fig.subplots_adjust(left=.105,right=.987,top=.864,bottom=.052,hspace=.195,wspace=.06)
    fig.text(.023,.962,'哪些点被 RGB 筛掉了？',fontsize=21,weight='bold')
    fig.text(.023,.922,'蓝色为保留，红色为剔除，黄色为跨帧几何复核救回。右列仅在评分时读取真值。',color=subtle,fontsize=12)
    for a,t in zip(ax[0],['单张 RGB','冻结相对逆深度','筛选与复核','实际斜距误差']):
        a.set_title(t,pad=12,fontsize=13)
    for i,s in enumerate(examples):
        g=groupof[s];m='grid';z,d,h=data(s,m)
        da=np.load(from_rgb(s,m)[1]/s/(m+'_da.npy'))
        p=np.genfromtxt(BASE/'predictions'/s/(m+'.csv'),delimiter=',',names=True)
        e=np.loadtxt(score/g/(s+'_anchors.csv'),delimiter=',',skiprows=1)[:,-1]
        im=rgb(s,m)
        ax[i,0].imshow(im);ax[i,0].text(-.07,.5,names[s],ha='right',va='center',fontsize=12,weight='bold',transform=ax[i,0].transAxes)
        ax[i,1].imshow(da,cmap=cmap,vmin=np.percentile(da,.5),vmax=np.percentile(da,99.5))
        xy=(np.c_[p['u'],p['v']]-[632.5,432.5])/2
        for j in [2,3]:
            a=ax[i,j]
            a.imshow(np.mean(im,axis=-1),vmin=0,vmax=255,cmap='gray',alpha=.53)
            keep=h['accepted'] if j==2 else abs(e)<=10
            restore=h['recovered'] if j==2 else np.zeros(len(e),bool)
            for idx,col,rad in [(keep&~restore,'#0d609a',4),(~keep,'#d83023',9),(restore,'#ffc719',8)]:
                a.scatter(*xy[idx].T,s=rad,color=col,edgecolors='#805302' if col=='#ffc719' else 'white',linewidths=.24)
        ax[i,2].set_xlabel('剔除 %d　救回 %d'%((~h['accepted']).sum(),h['recovered'].sum()),fontsize=10)
        ax[i,3].set_xlabel('红色为 >10 mm，共 %d 个'%(abs(e)>10).sum(),fontsize=10)
        for a in ax[i]:clean(a)
    fig.text(.023,.016,'示例均为 Speos 棋盘背景。前面三件用于分析，心形块来自最后的独立验证组。',color=subtle,fontsize=11)
    store(fig,'points')
if __name__=='__main__':
    for group in sys.argv[1:] or GROUPS:
        for m in ['grid','plain']:picture(GROUPS[group],m,group+'_'+m,
          dict(development='原六件复核',holdout='首轮新增八件',confirmation='第二轮新增六件')[group]+'   /   误差分布')
    if not sys.argv[1:] or 'confirmation' in sys.argv:
        chart();rejects()
        picture(['fish','ring','bunny','heart'],'grid','overview','从稀疏测距到稠密表面   /   四个样件')
