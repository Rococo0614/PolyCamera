"""Figures read only numerical outputs. No inpainting or hulls."""
from geometry import *
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.colors import to_rgb,LogNorm
import math
plt.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                     'axes.spines.top':False,'axes.spines.right':False,'axes.titleweight':'bold',
                     'font.size':10,'text.color':'#192F41','axes.labelcolor':'#244058',
                     'xtick.color':'#486174','ytick.color':'#486174','axes.edgecolor':'#A9BDCB'})
NAMES=dict(plate='平板',sphere='球体',cylinder='圆柱',pit='凹坑球',free='自由曲面')
KEYS=['arc100','retro_fixed','retro_move']
BG='#F4F7FA';INK='#142F45';TEAL='#008875';MUTED='#526A80'
BASE=['#00AF92','#253E54','#DA643B','#9063B5','#B78C48','#DB5497','#78B8F7']
LABEL=['可达','无光源','自身阻断或面元无效','相机受挡','机架挡光','另屏挡光','开孔']
POL=['#11A084','#253E54','#EC904D','#8C68AD']
PLABEL=['局部稳定且仅一个正解','不可达','两个正解','单正解但灵敏度不足']
def legend(fig,colors,labs,ncol,y=.02):
    fig.legend(handles=[Patch(facecolor=c,label=l) for c,l in zip(colors,labs)],loc='lower center',
               ncol=ncol,frameon=False,bbox_to_anchor=(.5,y),handlelength=1.2)
def title(fig,a,b,x=.045,y=.97):
    fig.text(x,y,a,va='top',weight='bold',size=18,color=INK)
    fig.text(x,y-.046,b,va='top',size=10.5,color=MUTED)
def save(fig,path,dpi=135):
    fig.savefig(path,dpi=dpi,facecolor=BG)
    plt.close(fig)
class Crop:
    def __init__(self,f):
        u,v=f['u'],f['v']
        self.u=u-u.min()+8;self.v=v-v.min()+8
        self.hw=self.v.max()+9,self.u.max()+9
    def mount(self,a):
        img=np.full(self.hw,np.nan,'f4')
        img[self.v,self.u]=a
        return img
    def draw(self,ax,w,colors,step=3,dots=False):
        palette=np.array([to_rgb(x) for x in colors+[BG]])
        palette=(palette*255+.5).astype('u1')
        ar=np.full(self.hw,len(colors),'u1')
        ar[self.v,self.u]=w
        ax.imshow(palette[ar[::step,::step]],interpolation='nearest')
        if dots:
            ok=w==0
            ax.scatter(self.u[ok]/step,self.v[ok]/step,c='#FFCE59',s=5 if step<3 else 2,edgecolors='none')
        ax.set_axis_off()
def overview(out,index):
    fig,axs=plt.subplots(2,3,figsize=(12.8,8.9))
    fig.subplots_adjust(left=.102,right=.98,bottom=.10,top=.81,hspace=.24,wspace=.095)
    title(fig,'同一台相机，改变光从哪里来','前表面单次反射的几何可达率   /   2448 × 2048   /   右两列保留 v7 机架和背板遮挡')
    for i,name in enumerate(('sphere','free')):
        root=out/'full'/name
        with np.load(root/'truth.npz') as f,np.load(root/'coverage.npz') as cov:
            crop=Crop(f)
            for j,key in enumerate(KEYS):
                row=index[name,key];ax=axs[i,j]
                c=cov[key];c=np.where(c==2,2,np.where(c==0,0,1))
                crop.draw(ax,c,BASE[:3],2,j==0)
                pct=float(row['coverage'])
                if not i:
                    label=['原 100 灯  /  1 mm 圆片','固定三屏  /  贪心入选','单屏三姿态  /  贪心入选'][j]
                    ax.text(.5,1.21,label,ha='center',va='center',transform=ax.transAxes,weight='bold',size=12)
                ax.set_title(f"{pct:.4f}%" if j==0 else f"{pct:.2f}%",pad=7,size=14,color=TEAL if j else INK)
        fig.text(.041,.66-i*.396,NAMES[name],ha='left',weight='bold',size=12)
    legend(fig,['#FFCE59',BASE[0],BASE[1],BASE[2]],['中心命中，标记放大','屏幕可达','其余盲区','自身阻断或无效面元'],4,.038)
    fig.text(.50,.018,'原灯组为无遮挡基准。所有比率均使用原始像素计数，未用凸包或插值。',ha='center',color=MUTED,size=9.5)
    save(fig,out/'comparison.png',145)
def gallery(root,name,index,crop,cov,pol,polar=False):
    keys=list(cov.files)
    ncol=5;nrow=math.ceil(len(keys)/ncol)
    fig,axs=plt.subplots(nrow,ncol,figsize=(16,nrow*2.99+1.7))
    fig.subplots_adjust(left=.027,right=.973,bottom=.048,top=.91,hspace=.27,wspace=.12)
    a,b=(POL,PLABEL) if polar else (BASE,LABEL)
    fig.text(.034,.982,NAMES[name]+('   /   偏振测距的条件筛选' if polar else '   /   可达区域与盲区归因'),va='top',size=18,weight='bold')
    fig.text(.034,.953,'百分比为全部可见像素中的'+('稳定单正解占比。双正解优先标出，灵敏度为一阶噪声预测。' if polar else '几何可达占比。原灯组的命中位置用放大圆点辅助显示。'),va='top',size=11,color=MUTED)
    for ax in axs.ravel():ax.set_axis_off()
    for k,ax in zip(keys,axs.ravel()):
        row=index[name,k];w=cov[k]
        if polar:
            hit=w==0
            two=np.unpackbits(pol[k+'_two'],count=int(hit.sum())).astype(bool)
            stable=np.unpackbits(pol[k+'_mask'],count=len(w)).astype(bool)
            w=np.ones_like(w)
            w[hit]=np.where(two,2,3)
            w[stable]=0
        pct=float(row['stable_unique_pct' if polar else 'coverage'])
        ax.set_title(f'{k}    {pct:.2f}%' if pct>=.1 else f'{k}    {pct:.4f}%',size=10.5,pad=5)
        crop.draw(ax,w,a,3,k.startswith('arc') and not polar)
    legend(fig,a,b,len(b),.008)
    save(fig,root/('polar_layouts.png' if polar else 'coverage_blind.png'),112)
def directions_plot(root,name):
    fig,axs=plt.subplots(1,2,figsize=(13.6,5.3))
    fig.subplots_adjust(left=.075,right=.985,top=.73,bottom=.16,wspace=.25)
    fig.text(.047,.945,NAMES[name]+'   /   理想发光位置分布',size=17,weight='bold',va='top')
    fig.text(.047,.855,'R = 290 mm 球壳，去除自身阻断。β 相对相机轴，φ 从图像上方向右为正。每格 Δβ = 3°，Δφ = 5°，灰色为零。',color=MUTED)
    with np.load(root/'directions.npz') as data:
        for ax,k,t in zip(axs,['count','density_per_sr'],['像素计数  /  px 每格','立体角密度  /  px · sr⁻¹']):
            q=data[k];w=q[q>0];ax.set_facecolor('#DFE6ED')
            im=ax.imshow(np.ma.masked_less_equal(q,0),extent=(-180,180,180,0),aspect='auto',
                       norm=LogNorm(vmin=w.min(),vmax=w.max()),cmap='viridis',interpolation='nearest')
            ax.set_xlabel('φ  (°)');ax.set_ylabel('β  (°)');ax.set_title(t,pad=8)
            ax.set_xticks(np.arange(-180,181,60));ax.set_yticks(np.arange(0,181,30))
            c=fig.colorbar(im,ax=ax,pad=.025,aspect=23)
            c.ax.tick_params(labelsize=9)
    save(fig,root/'directions.png')
def fields(root,name,crop,f):
    fig,axs=plt.subplots(2,3,figsize=(14,9.25))
    fig.subplots_adjust(left=.038,right=.967,top=.849,bottom=.049,wspace=.29,hspace=.25)
    title(fig,NAMES[name]+'   /   角度、偏振与测距灵敏度','R = 290 mm 理想球壳   /   下排误差为局部斜距标准差，单位 mm，对数色标。白色为无有效反射路径。')
    for ax,k,label,cm,lim in zip(axs.ravel(),['theta','dolp','d_rho_rad','sigma_uv_mm','sigma_dolp_mm','sigma_shell_mm'],
               ['局部入射角 θ  (°)','线偏振度 DoLP','d DoLP / dθ  (rad⁻¹)','像素误差贡献','偏振误差贡献','两项合成'],
               ['viridis','magma','RdBu_r','inferno','inferno','inferno'],[(0,90),(0,1),(-5,5),None,None,None]):
        q=f[k]
        q[f['self_block']]=np.nan
        kw=dict(vmin=lim[0],vmax=lim[1]) if lim else dict(norm=LogNorm(.001,10))
        im=ax.imshow(crop.mount(q)[::2,::2],cmap=cm,interpolation='nearest',**kw)
        ax.set_title(label,pad=8);ax.set_xticks([]);ax.set_yticks([])
        for sp in ax.spines.values():sp.set_visible(False)
        fig.colorbar(im,ax=ax,shrink=.76,pad=.035,extend='neither' if lim else 'both')
    save(fig,root/'sensitivity.png')
    fig,axs=plt.subplots(1,3,figsize=(14.5,5.3))
    fig.subplots_adjust(left=.03,right=.97,top=.78,bottom=.17,wspace=.13)
    fig.text(.035,.95,NAMES[name]+'   /   分支、陡坡与双平面交集',va='top',weight='bold',size=17)
    c=np.where(f['high_branch'],1,0)
    c[f['near_normal']]=2;c[f['near_brewster']]=3;c[f['self_block']]=4
    crop.draw(axs[0],c,['#078C79','#5475C0','#F1C752','#B0528B','#273E52'],2)
    axs[0].set_title('低角 / 高角分支与低灵敏度带')
    c=np.zeros(len(c),int)
    for i,k in enumerate(['convex','saddle','concave','depression'],1):
        if 'region_'+k in f:c[f['region_'+k]]=i
    crop.draw(axs[1],c,['#A5B6CA','#87C7BD','#7579B6','#E68B65','#E68B65'],2)
    q=crop.mount(f['region_steep'].astype(float))[::2,::2]
    axs[1].contour(q,levels=[.5],colors='#182F48',linewidths=.65)
    axs[1].set_title('局部分区，深色轮廓为 55° 边界')
    with np.load(root/'axial.npz') as ax:
        c=ax['near'].astype(int)+ax['far'].astype(int)*2
        crop.draw(axs[2],c,['#253E54','#F7B651','#B69CF0','#00AF92'],2)
    axs[2].set_title('法向平移，140 mm 与 200 mm')
    for ax,text in zip(axs,['绿 低角    蓝 高角    黄 近法向    紫红 近布儒斯特角\n深灰 自身阻断或无效面元',
                       '浅绿 凸面    紫蓝 鞍形    橙 凹面或凹坑\n浅灰 未按曲率分区','绿 两处均命中    黄 仅近处    紫 仅远处\n深灰 两处均未命中']):
        ax.text(.5,-.055,text,transform=ax.transAxes,va='top',ha='center',fontsize=9,color=MUTED)
    save(fig,root/'regions.png')
def render(out,index):
    overview(out,index)
    for name in NAMES:
        print('Plot',name,flush=True)
        root=out/'full'/name
        with np.load(root/'truth.npz') as f,np.load(root/'coverage.npz') as cov,np.load(root/'polar.npz') as pol:
            crop=Crop(f)
            for flag in (False,True):gallery(root,name,index,crop,cov,pol,flag)
            directions_plot(root,name)
            fields(root,name,crop,f)

def native_figure(out,frames,scores):
    # Labels from the raw independently detected peaks. The front position
    # appears only as a reference cross after all components were recorded.
    fig,axs=plt.subplots(2,3,figsize=(13.5,9.3))
    title(fig,'Speos  /  亮斑与前表面预测位置','原生辐亮度图的非零连通域，圆面积随积分信号增加。十字为独立前反射预测，圆点按积分信号排名。')
    fig.subplots_adjust(left=.065,right=.98,bottom=.096,top=.814,wspace=.21,hspace=.32)
    cases=[('55','full55','全图对照'),('6','scan','低采样'),('6','retry','加密复核'),
           ('101','new1024','三处亮斑'),('103','new1024','姿态 A'),('104','new1024','姿态 B')]
    settings=json.loads((out/'native/settings.json').read_text(encoding='utf8'))
    for ax,(key,group,label) in zip(axs.ravel(),cases):
        values=[r for r in scores if r['id']==key and r['group']==group]
        typ={'scan':128,'full55':16,'retry':1024,'new1024':1024}[group]
        label=f'{len(values)} 处亮斑' if key=='101' else label
        ax.set_title(f'{int(key):03}   {label}    /   {typ} passes',pad=8,size=11.5)
        ax.set_aspect('equal');ax.set_facecolor('#E5EDF3')
        ax.set_xlim(630,1818);ax.set_ylim(1616,430)
        ax.set_xticks([800,1200,1600]);ax.set_yticks([600,1000,1400])
        ax.add_patch(plt.Circle(((W-1)/2,(H-1)/2),F*R/(D*D-R*R)**.5,fc='#203E56'))
        if key not in settings['lamps_mm']:continue
        u,v=forward(np.array([settings['lamps_mm'][key]]))[1][0]
        for row in values:
            x,y=float(row['u_px']),float(row['v_px'])
            ax.scatter(x,y,s=26+float(row['signal'])/30,c='#FFBD52',zorder=4)
            dx,dy=(-16,0) if x>1650 else (10,0)
            if key=='103' and row['rank']=='2':dx=-17
            if y<530:dy=-9
            ax.annotate(row['rank'],(x,y),(dx,dy),textcoords='offset points',color='white',va='center',weight='bold')
        ax.scatter(u,v,s=140,marker='+',linewidth=1.6,c='#43FCE4',zorder=6)
    fig.text(.5,.035,'全图像素坐标    u 向右、v 向下    /    球体轮廓为定位参照，符号大小不代表光斑尺寸',ha='center',color=MUTED)
    save(fig,out/'native_peaks.png')

def decision_plot(out,index):
    fig,axs=plt.subplots(1,2,figsize=(13.7,5.7))
    fig.subplots_adjust(left=.095,right=.98,top=.75,bottom=.21,wspace=.24)
    fig.text(.04,.944,'有光路的像素中，哪些还可以测距？',size=18,weight='bold',va='top')
    fig.text(.04,.852,'以相机原本可见的全部像素为分母。双正解优先归类，绿色还要求斜距标准差不超过 1 mm，并避开低灵敏度角区。',color=MUTED)
    colors=['#008B79','#EFAB4E','#966CAF','#DFE6EC']
    for ax,layout,lab in zip(axs,['retro_move','retro_fixed_as_move'],['A → B → C    /    优先几何覆盖','A → B → D    /    推荐首台样机']):
        ax.set_title(lab,pad=12)
        data=[index[k,layout] for k in NAMES]
        x=np.array([float(r['stable_unique_pct']) for r in data])
        y=np.array([100*int(r['two_positive'])/int(r['visible']) for r in data])
        hit=np.array([float(r['coverage']) for r in data])
        pos=np.arange(len(data));left=np.zeros_like(pos,dtype=float)
        for vals,col in zip([x,y,hit-x-y,100-hit],colors):
            ax.barh(pos,vals,left=left,height=.59,color=col)
            left+=vals
        for i,h in enumerate(hit):ax.text(h+1,i,f'{h:.1f}%',va='center',size=9)
        ax.set_yticks(pos,[f'{label}   {v:.2f}%' for label,v in zip(NAMES.values(),x)])
        ax.set_xlim(0,100);ax.invert_yaxis()
        ax.set_xticks(np.arange(0,101,20),[str(q)+'%' for q in range(0,101,20)])
        ax.spines['left'].set_visible(False);ax.tick_params(length=0,pad=7)
    legend(fig,colors,['稳定单正解（左侧数字）','两组正斜距','单正解但灵敏度不足','几何不可达（条内数字为总可达率）'],4,.04)
    save(fig,out/'decision.png')
