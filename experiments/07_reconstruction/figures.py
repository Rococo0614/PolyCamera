"""Static figures. All score and display transforms are downstream of inference."""
from evaluate import *
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap,Normalize
from matplotlib.lines import Line2D
folder=base/'figures';folder.mkdir(exist_ok=True)
font=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name()
ink='#192f46';sub='#4e6073';teal='#087e80';orange='#c74e1c'
mpl.rcParams.update({'font.family':font,'axes.unicode_minus':False,'font.size':12,'text.color':ink,
                     'axes.labelcolor':ink,'axes.edgecolor':'#ccd4db','ytick.color':sub,'xtick.color':sub,'axes.titleweight':'medium'})
ch=dict(zip(names,['平板','球体','圆柱','三级台阶','自由曲面','透明小鱼']))
lt=dict(zip(cases,['四向合成 · 素色','四向合成 · 棋盘','四向合成 · 移位','Speos · 白墙','Speos · 棋盘']))
def table(k):
    with (out/(k+'.csv')).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
score={(a['shape'],a['light']):a for a in table('rgb')}
others={(a['shape'],a['light'],a['method']):a for a in table('depth') if a['zone']=='far'}
def data(s,m):
    return np.load(out/(s+'.npz')),np.load(base/'surfaces'/s/(m+'.npz'))
def rgb(s,m):return cv2.imread(str(locations(m)[0]/s/(m+'.png')))[:,:,::-1]
cmap=LinearSegmentedColormap.from_list('near',['#182647','#245789','#179296','#8dc988','#ffe88c'])
def colored(a):
    l,h=np.nanpercentile(a,[1,99])
    return cmap(np.clip((a-l)/max(1.e-6,h-l),0,1) if h-l>1e-6 else np.where(np.isfinite(a),.5,np.nan))
def normimg(a):return np.where(np.isfinite(a),np.clip((a+1)*.5,0,1),1)
def heading(fig,title,desc):
    fig.text(.035,.977,title,ha='left',va='top',weight='bold',fontsize=21)
    fig.text(.035,.938,desc,ha='left',va='top',fontsize=12,color=sub)
def small(ax):
    ax.set_xticks([]);ax.set_yticks([])
    for spine in ax.spines.values():spine.set_visible(False)
def baseline(key):
    fig,ax=plt.subplots(6,5,figsize=(12.3,15.1))
    fig.subplots_adjust(left=.113,right=.984,bottom=.052,top=.861,wspace=.03,hspace=.045)
    heading(fig,'单张 RGB 能看出多少表面形状？     '+lt[key],
        '前两组深度图各自拉伸显示，黄色近、蓝色远。法向按相机右、上、朝相机编码为红、绿、蓝。')
    for a,title in zip(ax[0],['单张 RGB','真实前表面','Depth Anything V2','真实法向','ClearGrasp']):
        a.set_title(title,pad=10,fontsize=13)
    for row,s in enumerate(names):
        ref,g=data(s,key)
        item=score[s,key]
        rho=float(item['da_rho'])
        for a,arr in zip(ax[row],[rgb(s,key),colored(-ref['z']),colored(g['da']),normimg(ref['n']),normimg(g['n'])]):
            a.imshow(arr);small(a)
        a=ax[row,0]
        for j,txt in enumerate([ch[s],('ρ  '+format(rho,'.3f') if np.isfinite(rho) else 'ρ  无定义'),
                         '角误差 '+format(float(item['normal_med']),'.1f')+'°']):
            a.text(-.07,.62-.14*j,txt,ha='right',transform=a.transAxes,fontsize=[13,10,10][j],color=[ink,sub,sub][j],weight='bold' if j==0 else 'regular')
    fig.text(.035,.022,'ρ 表示物体内部真实远近与预测远近的秩相关。角误差取中位数。两套网络仅看第一列的单张图，均未接收真值或测距点。',color=sub,fontsize=11)
    fig.savefig(folder/('raw_'+key+'.png'),dpi=135);plt.close(fig)
def axes_style(a):
    for j in ['top','right']:a.spines[j].set_visible(False)
    a.tick_params(labelsize=10);a.grid(axis='y',color='#e1e7ec',lw=.7)
def detail():
    fig,ax=plt.subplots(3,5,figsize=(14,8.7),gridspec_kw={'width_ratios':[1,1,1,1,1.55]})
    fig.subplots_adjust(left=.088,right=.982,bottom=.117,top=.805,hspace=.21,wspace=.1)
    fig.text(.025,.951,'只换背景，冻结模型对同一表面的判断会变吗？',fontsize=21,weight='bold')
    fig.text(.025,.894,'同一行的两张预测共用色阶，亮色更近。右侧为中央水平截线，显示相对逆深度原值。',fontsize=12,color=sub)
    for a,t in zip(ax[0],['白墙输入','白墙预测','棋盘输入','棋盘预测','Depth Anything V2 原值']):
        a.set_title(t,fontsize=13,pad=11)
    for i,s in enumerate(['step','free','fish']):
        ax[i,0].text(-.07,.5,ch[s],ha='right',va='center',transform=ax[i,0].transAxes,fontsize=13,weight='bold')
        ds=[np.load(base/'raw_speos'/s/(m+'_da.npy')) for m in ['plain','grid']]
        limits=np.percentile(ds,[.5,99.5])
        for j,m in enumerate(['plain','grid']):
            a,b=ax[i,j*2:j*2+2];small(a);small(b)
            a.imshow(rgb(s,m));b.imshow(ds[j],cmap=cmap,vmin=limits[0],vmax=limits[1])
            ax[i,-1].plot(np.arange(592),ds[j][296],c=[teal,orange][j],lw=2,label=['白墙','棋盘'][j])
        axes_style(ax[i,-1]);ax[i,-1].set_xlim(0,592);ax[i,-1].set_xticks([0,148,296,444,592])
        if i==0:
            for xx in (206,389):ax[i,-1].axvline(xx,ls=':',lw=1,color=sub)
        if i<2:ax[i,-1].set_xticklabels([])
        ax[i,-1].yaxis.tick_right()
        for j in ax[i,-1].get_yticklabels():j.set_fontsize(9)
    fig.legend(*ax[0,-1].get_legend_handles_labels(),ncol=2,loc='upper right',bbox_to_anchor=(.975,.98),frameon=False)
    fig.text(.025,.045,'台阶的三层真实轴向深度依次为 350、342、334 mm。虚线标出两个阶边附近。纵轴是原始模型值，没有毫米单位。',fontsize=11,color=sub)
    fig.savefig(folder/'background.png',dpi=142,bbox_inches='tight',pad_inches=.22);plt.close(fig)
def comparisons(key):
    fig,ax=plt.subplots(6,6,figsize=(15.3,15.5))
    fig.subplots_adjust(left=.087,right=.982,bottom=.062,top=.855,wspace=.045,hspace=.23)
    heading(fig,'稀疏偏振测距与 RGB 融合     '+lt[key],
          '同一行采用相同的毫米色阶，越亮越近。首列红点为参与计算的候选。每幅重建下方列出远离测点区域的中位误差与 P95。')
    for a,t in zip(ax[0],['候选位置','真实深度','测点切平面','RGB 两参数定标','RGB 加局部校正','法向加局部校正']):
        a.set_title(t,pad=10,fontsize=13)
    for i,s in enumerate(names):
        ref,g=data(s,key)
        mask=g['mask'];z=ref['z'];p,_,_,keep=points(s)
        a=ax[i,0];a.imshow(rgb(s,key));pp=((p[keep]-[632.5,432.5])/2)
        a.scatter(*pp.T,s=4,color='#ed3523',edgecolors='#ffffff',linewidths=.2)
        a.text(-.05,.54,ch[s],ha='right',transform=a.transAxes,fontsize=13,weight='bold')
        a.text(-.05,.39,str(keep.sum())+' 点',ha='right',color=sub,transform=a.transAxes,fontsize=11)
        mn,mx=np.floor(np.nanmin(z))-2,np.ceil(np.nanmax(z))+2
        ax[i,1].imshow(-z,cmap=cmap,vmin=-mx,vmax=-mn)
        ax[i,1].set_xlabel(f'{mn:.0f} 至 {mx:.0f} mm',fontsize=10,color=sub)
        for j,k in enumerate(['tangent','da_scale','da_plus','cg_plus']):
            a=ax[i,j+2];a.imshow(np.where(mask,-g[k],np.nan),cmap=cmap,vmin=-mx,vmax=-mn)
            item=others[s,key,k]
            a.set_xlabel('%.2f   /   %.2f  mm'%(float(item['med']),float(item['p95'])),fontsize=10,color=ink)
        for a in ax[i]:small(a)
    fig.text(.035,.022,'远区指距最近候选至少 20 个原始像素。重建图用空场差分轮廓裁切，误差按真实可见区统计。超出色阶的值在图中饱和，评分保留原值。',fontsize=11,color=sub)
    fig.savefig(folder/('comparison_'+key+'.png'),dpi=126);plt.close(fig)
if __name__=='__main__':
    detail()
    for key in ['grid','plain','studio','tiles']:
        baseline(key);comparisons(key)
