"""Design diagrams and native-grid evidence for the oblique single-shot edition."""
from __future__ import annotations

import argparse
import math
import cv2
import numpy as np
from PIL import Image, ImageDraw
from make_upright_views import font
from oblique_evidence import ROOT, DATA, DEST, FIGS, FAMILIES, NAMES, HEADS, REPLAY, PLAN, CFG, load

INK,BLUE,TEAL,GOLD,PURPLE='#142F49','#1A5B91','#007064','#9F5219','#663880'
TINT={BLUE:'#EAF3FC',TEAL:'#E7F6F1',GOLD:'#FCF2E6',PURPLE:'#F3EDF8',INK:'#EFF4F7'}


class Art:
    def __init__(self,w,h):
        self.img=Image.new('RGB',(w,h),'white');self.d=ImageDraw.Draw(self.img)
    def text(self,x,y,t,size=42,c=INK,b=False,maxw=0):
        f=font(size,b)
        if maxw and self.d.textlength(t,font=f)>maxw:raise ValueError(t)
        self.d.text((x,y),t,font=f,anchor='mm',fill=c)
    def box(self,x,y,w,h,title,*lines,c=BLUE):
        self.d.rounded_rectangle((x,y,x+w,y+h),22,fill=TINT[c],outline=c,width=4)
        self.text(x+w/2,y+53,title,47,c,True,w-18)
        for i,s in enumerate(lines):self.text(x+w/2,y+127+i*62,s,40,INK,False,w-15)
    def arrow(self,points,c=INK,dashed=False):
        a,b=np.array(points[-2:],float);v=(b-a)/np.linalg.norm(b-a);perp=np.array([-v[1],v[0]])
        if dashed:
            for j in range(0,len(points)-1):
                x,y=np.array(points[j:j+2],float);n=max(1,int(np.linalg.norm(y-x)/27))
                for i in range(n):self.d.line([tuple(x+(y-x)*i/n),tuple(x+(y-x)*(i+.61)/n)],fill=c,width=5)
        else:self.d.line(points,fill=c,width=6)
        self.d.polygon([tuple(b),tuple(b-v*25+perp*14),tuple(b-v*25-perp*14)],fill=c)
    def pic(self,img,x,y,w,h):
        im=img if isinstance(img,Image.Image) else Image.fromarray(img)
        self.img.paste(im.resize((w,h),Image.Resampling.LANCZOS),(x,y))
    def save(self,name):self.img.save(FIGS/(name+'.png'),dpi=(360,360))


def design(art=Art):
    a=art(2100,1020)
    for i,(name,c) in enumerate([('A　近距斜视 · 几何测量',BLUE),('B　顶端朝外 · 介质成像',TEAL)]):
        x=1050*i
        a.text(x+520,60,name,51,c,True)
        a.d.rounded_rectangle((x+124,775,x+906,818),10,fill='#7992A5')
        a.d.arc((x+168,254,x+862,1278),180,360,fill='#A1AFB9',width=16)
        a.d.rectangle((x+413,703,x+617,772),fill='#4E736E')
        a.d.rounded_rectangle((x+368,674,x+662,709),12,fill=TEAL)
        a.d.line((x+405,250,x+625,250),fill='#6B869D',width=19)
        if i==0:
            a.d.ellipse((445,532,585,672),fill='#E8DBF1',outline=PURPLE,width=5)
            a.d.polygon([(774,312),(834,252),(904,322),(844,382)],fill=BLUE)
            a.arrow([(797,345),(548,582)],BLUE,True)
            a.text(770,199,'相机 · 23 mm 参考镜头',38,BLUE,True)
            a.d.rounded_rectangle((193,380,298,439),10,fill=GOLD)
            a.arrow([(296,444),(447,565)],GOLD)
            a.text(170,319,'可调斜灯',42,GOLD,True)
            a.text(698,516,'斜视 45°',41,BLUE,True)
            a.text(338,626,'工件转台',38,TEAL,True)
            a.d.arc((376,649,651,724),0,162,fill=TEAL,width=7)
            a.text(515,894,'锁定样件后切灯，检验偏振线索',43,c,True)
            a.text(515,965,'换姿态时重投影到工件坐标',39)
        else:
            a.d.rounded_rectangle((x+466,148,x+564,244),10,fill=TEAL)
            a.arrow([(x+515,149),(x+515,96)],TEAL)
            a.text(x+232,186,'同一台相机换位',41,TEAL,True)
            a.text(x+790,184,'独立镜头与标定',38,TEAL,True)
            a.text(x+515,434,'沿外向光轴布置散射介质',43,INK,True)
            a.text(x+515,513,'同一场景采集清晰与退化参考',39)
            a.text(x+515,894,'冻结编码器，接入图像恢复头',43,c,True)
            a.text(x+515,965,'两工位分时使用，不构成双目',39)
    a.d.line((1048,0,1048,1010),width=3,fill='#C5D2DB');a.save('stations')

    a=art(2230,782)
    items=[('单次曝光','2448 × 2048 RAW','四方向交错采样'),('标定与解码','颜色、方向对齐','总强度与 q / u'),('局部朝向','外观与偏振融合','法向与可靠区域'),('透视几何','尺度、边界约束','深度与可见点云')]
    for i,(title,s,t) in enumerate(items):
        x=11+563*i
        a.box(x,28,508,244,title,s,t,c=[BLUE,BLUE,TEAL,PURPLE][i])
        if i<3:a.arrow([(x+508,151),(x+563,151)])
        a.arrow([(x+254,272),(x+254,411)],GOLD,True)
    for i,lines in enumerate([('观测对照','光源与相机交叉','曝光、功率匹配'),('零偏振对照','采样前清除方向差','检查边缘伪偏振'),('网络对照','关闭门控或损失','角误差、计算代价'),('独立测量','扫描或接触测量','级差、误差与覆盖')]):
        a.box(11+563*i,412,508,244,*lines,c=GOLD)
    a.text(1115,729,'上排为单帧数据流，下排为各环节的独立检验。',44,INK,True);a.save('workflow')

    a=art(2380,1100)
    a.box(15,340,375,235,'同一帧观测','612 × 512','线性域解码',c=INK)
    a.box(490,22,700,250,'外观分支','三色强度 → 冻结 MiT','四尺度各投影为 12 通道',c=BLUE)
    a.box(490,332,700,230,'局部外观','两级卷积 → 24 通道','与四尺度特征拼接',c=BLUE)
    a.box(490,627,700,236,'偏振分支','逐色 q、u、偏振度、有效位','12 → 20 → 24 通道',c=TEAL)
    for y,c in [(143,BLUE),(445,BLUE),(744,TEAL)]:a.arrow([(390,457),(440,457),(440,y),(489,y)],c)
    a.box(1310,181,445,240,'外观特征 V','48 + 24 → 40','153 × 128',c=BLUE)
    a.box(1310,620,445,240,'方向特征 P','24 → 40','153 × 128',c=TEAL)
    a.arrow([(1190,140),(1250,140),(1250,256),(1308,256)],BLUE)
    a.arrow([(1190,443),(1250,443),(1250,352),(1308,352)],BLUE)
    a.arrow([(1190,742),(1308,742)],TEAL)
    a.box(1860,286,508,252,'空间与通道门控','G = sigmoid(卷积[V,P])','F = V + G ⊙ P',c=PURPLE)
    a.arrow([(1755,306),(1807,306),(1807,360),(1859,360)],BLUE)
    a.arrow([(1755,742),(1807,742),(1807,468),(1859,468)],TEAL)
    a.arrow([(2115,538),(2115,620)],PURPLE)
    a.box(1860,621,508,241,'解码与输出','上下文与跳连融合','像素重排恢复分辨率',c=PURPLE)
    a.d.rounded_rectangle((18,923,2360,1084),20,fill=TINT[INK]);a.text(1190,971,'法向头：三维单位向量       联合输出：高度、前景、边界       训练辅助：Stokes 预测',45,INK,True)
    a.text(1190,1042,'固定灯态时把常量调制并入特征；可选灯态向量仅用于条件对照。',42);a.save('network')

    a=art(2180,990)
    a.box(14,45,465,239,'单帧检偏观测','强度与方向分量','各通道有效标记',c=BLUE)
    a.box(634,45,865,239,'双分支网络 · 共享解码特征','直接输入方向特征，或仅用强度前向','训练时按组加入光学与几何损失',c=TEAL)
    a.box(1655,45,510,239,'部署输出','单位法向与前景','可见表面与高度',c=PURPLE)
    a.arrow([(479,164),(633,164)]);a.arrow([(1499,164),(1654,164)])
    for i,strings in enumerate([('测量重投影','预测 Stokes → 检偏强度','与同帧测量的对数差'),('方位一致性','法向投影 → 双角方向','与 q / u 的夹角偏差'),('切向正交','相邻三维点 → 局部切向','与预测法向的点积')]):
        x=20+i*736
        a.box(x,448,664,244,*strings,c=GOLD)
        a.arrow([(1066,284),(1066,365),(x+332,365),(x+332,447)],GOLD,True)
        a.arrow([(x+332,693),(x+332,786)],GOLD,True)
    a.d.rounded_rectangle((22,788,2157,966),22,fill=TINT[INK])
    a.text(1090,843,'总损失反向更新可训练分支和任务头，视觉主干冻结',48,INK,True)
    a.text(1090,917,'逐项移除约束，分别复核测量残差、法向误差、边界高度和有效覆盖。',41)
    a.save('training')


def color_n(n):return np.uint8(np.clip((n+1)*127.5,0,255))
def heat(a,v=80):return cv2.applyColorMap(np.uint8(255*np.clip(a/v,0,1)),cv2.COLORMAP_INFERNO)[:,:,::-1]
def tone(q):return np.uint8(np.clip(np.arcsinh(q/8)/np.arcsinh(4095/8),0,1)*255)
def masked(rgb,m):return np.where(m[...,None],rgb,[244,247,248]).astype('uint8')


def inputs(canvas=Art):
    a=canvas(1830,1530);b=canvas(2160,1365)
    for i,t in enumerate(['检偏前总强度','台面相对高度','可见面法向']):a.text(464+i*541,53,t,48,INK,True)
    for i,t in enumerate(['参考法向','B0 预测','B2 预测','B0 角误差','B2 角误差']):b.text(367+i*395,56,t,46,INK,True)
    for r,(obj,label) in enumerate(zip(FAMILIES,NAMES)):
        key='demo_'+obj+'_00'
        y=125+440*r
        gt=np.load(DATA/(key+'_gt.npz'));raw=np.load(DATA/(key+'_0_0.npz'))
        a.text(94,y+202,label,39,BLUE,True)
        for k,img in enumerate([tone(raw['reference'][:,:,0,:]*4095/.16),masked(heat(gt['height']),gt['mask']),masked(color_n(gt['normal']),gt['mask'])]):
            a.pic(img,217+k*541,y,494,413)
        key='test_'+obj+'_00';gt=np.load(DATA/(key+'_gt.npz'));m=gt['mask']
        y=116+r*385;b.text(88,y+161,label,39,BLUE,True)
        b.pic(masked(color_n(gt['normal']),m),183,y,369,309)
        for k,name in enumerate(['polar','B2']):
            n=np.load(REPLAY/f'2448_N_{name}_601_{key}.npz')['n']
            angle=np.rad2deg(np.arccos((n*gt['normal']).sum(-1).clip(-1,1)))
            for j,img in enumerate([color_n(n),heat(angle,20)]):b.pic(masked(img,m),183+(1+k+2*j)*395,y,369,309)
            b.text(367+(1+k)*395,y+345,f"MAE {angle[m].mean():.2f}°",39,TEAL if k==0 else BLUE,True)
    for art,high,tag,unit in [(a,80,'objects',' mm'),(b,20,'capacity','°')]:
        cx=art.img.width//2;cy=art.img.height-49
        art.pic(heat(np.linspace(0,1,650)[None,:],1),cx-325,cy-20,650,40)
        art.text(cx-422,cy,'0'+unit,39);art.text(cx+435,cy,str(high)+unit,39);art.save(tag)

    key='demo_cup_00'
    offset=next(i for i,o in enumerate(PLAN['records']) if o['id']==key)*36+1
    pack=np.load(ROOT/f'cache/oblique_features/{offset:04d}.npz')
    a=canvas(2190,650)
    for y in range(4):
        for x in range(4):
            c=x//2+y//2;u,v=15+x*133,105+y*113
            a.d.rounded_rectangle((u,v,u+126,v+105),12,fill=['#FAE6E1','#DFF3EB','#DEEDFB'][c])
            a.text(u+63,v+52,'RGB'[c]+str([[90,45],[135,0]][y%2][x%2])+'°',34,INK,True)
    a.text(273,48,'名义 4 × 4 阵列',44,BLUE,True)
    for i,t in enumerate(['同帧强度','有符号 q','有符号 u']):
        a.text(836+i*534,48,t,46,TEAL,True)
        if i==0:img=np.uint8(255*pack['j'].transpose(1,2,0).clip(0,1))
        else:
            q=pack['qu'][(i-1)*3+1].astype(float).clip(-1,1)
            img=np.uint8(np.stack([224+q*187,224-abs(q)*190,224-q*190],2).clip(0,255));img[pack['qu'][7]==0]=[40,47,56]
        a.pic(img,577+534*i,116,515,431)
    a.text(1095,602,'单帧玻璃杯  ｜  绿色通道的方向分量：红为正，蓝为负，深灰为无效。',42);a.save('mosaic')


def restore(art=Art):
    a=art(1910,1595)
    for i,t in enumerate(['退化输入','冻结几何编码器 + 新任务头','清晰参考']):a.text(467+565*i,65,t,39,INK,True)
    for r,(name,t) in enumerate([('test_step_00_2','合成雾'),('S19_MPol_C03_NTU17p2_DoFPraw','水下①'),('S08_LPol_C07_NTU37p4_DoFPraw','水下②')]):
        data=np.load(HEADS/f'geometry_{name}.npz')
        y=120+r*485;a.text(89,y+214,t,43,TEAL,True)
        for i,key in enumerate(['src','pred','target']):
            values=data[key].transpose(1,2,0).clip(0,1)
            pixels=tone(values*4095) if r==0 else np.uint8(values*255)
            if r:pixels=np.rot90(pixels,2).copy()
            a.pic(pixels,198+565*i,y,536,448)
    a.save('heads')


def points(art=Art):
    a=art(2060,1455)
    for k,t in enumerate(['首界面参考','普通 RGB','偏振门控融合','门控 + 物理约束']):a.text(397+465*k,64,t,45,INK,True)
    y,x=np.mgrid[:512,:612];f=350*612/180
    direction=np.stack(((x-305.5)/f,(255.5-y)/f,-np.ones_like(x)),axis=2)@np.array(PLAN['axes'])
    origin=np.array(PLAN['camera_origin'])
    for r,(obj,t) in enumerate(zip(FAMILIES,NAMES)):
        name='demo_'+obj+'_00';gt=np.load(DATA/(name+'_gt.npz'))
        a.text(90,314+r*415,t,40,BLUE,True)
        for i,arm in enumerate([None,'rgb','polar','attn_physics']):
            if arm:
                pred=np.load(REPLAY/f'2448_J_{arm}_601_{name}.npz');z=pred['height'];m=pred['fg']
            else:z=gt['height'];m=gt['mask']
            p=origin+(direction*((z-origin[2])/direction[:,:,2])[...,None])[m]
            if not arm:np.testing.assert_allclose(p,gt['point'][m],atol=.004)
            # Same orthographic display on all four columns, no GT alignment or filling.
            east=np.array([-.62,.7846,0]);toward=np.array([.7846,.62,.65]);toward/=np.linalg.norm(toward)
            up=np.cross(toward,east);offset=p-[0,0,39]
            px=np.rint((offset@east)*6.2+443).astype(int);py=np.rint(-(offset@up)*6.2+380).astype(int)
            colors=cv2.applyColorMap(np.uint8(np.clip(p[:,2]/85,0,1)*255),cv2.COLORMAP_TURBO)[:,0,::-1]
            order=np.argsort(offset@toward)
            im=np.full((770,889,3),249,np.uint8)
            for u in (0,1,2):
                for v in (0,1,2):
                    good=order[(px[order]>=0)&(px[order]<886)&(py[order]>=0)&(py[order]<767)]
                    im[py[good]+u,px[good]+v]=colors[good]
            a.pic(im,176+i*465,115+415*r,443,384)
    a.text(1030,1400,'工位高度由蓝至红（0 至 85 mm） ｜  预测列使用各自前景，不以参考几何补点。',39)
    a.save('points')


def optical(art=Art):
    a=art(2220,1260)
    for i,txt in enumerate(['普通光 · 半功率','普通光 · 基准','普通光 · 换灯位','源轴甲 · u','源轴乙 · u']):a.text(380+i*408,65,txt,41,BLUE if i<3 else TEAL,True)
    for r,(k,name) in enumerate(zip(FAMILIES,NAMES)):
        key=f'demo_{k}_00';top=136+344*r;a.text(87,top+155,name,39,INK,True)
        idx=36*next(i for i,o in enumerate(PLAN['records']) if o['id']==key)
        for i,frame in enumerate([0,1,10,4,7]):
            data=np.load(ROOT/f'cache/oblique_features/{idx+frame:04d}.npz')
            if i<3:im=np.uint8(255*data['rgb'].clip(0,1).transpose(1,2,0))
            else:
                u=data['qu'][4].astype(float).clip(-1,1)
                im=np.uint8(np.stack((225+u*205,225-abs(u)*192,225-u*201),2).clip(0,255));im[data['qu'][7]==0]=[40,46,58]
            a.pic(im,187+i*408,top,386,323)
    a.text(1110,1202,'左三列为普通 Bayer 采样，右两列为同灯位 DoFP 的绿色通道方向差，暗灰表示无效。',38);a.save('lighting')


def profiles(finish=None):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':14})
    fig,axs=plt.subplots(1,3,figsize=(16.2,4.75))
    for ax,(obj,title) in zip(axs,zip(FAMILIES,NAMES)):
        name=f'demo_{obj}_00';gt=np.load(DATA/(name+'_gt.npz'));m=gt['mask'];y=256
        cols=np.flatnonzero(m[y]);ax.set_title(title,loc='left',color=INK,weight='bold')
        ax.plot(cols,gt['height'][y,cols],color=INK,lw=2.8,label='参考高度')
        for key,label,c in [('rgb','普通 RGB',GOLD),('polar','门控偏振',TEAL),('attn_physics','门控与约束',PURPLE)]:
            p=np.load(REPLAY/f'2448_J_{key}_601_{name}.npz')
            ax.plot(cols,p['height'][y,cols],lw=1.65,color=c,label=label)
        ax.set_xlabel('图像列号');ax.set_ylim(-1,88 if obj!='step' else 52);ax.grid(axis='y',alpha=.3)
        ax.spines[['right','top']].set_visible(False)
    axs[0].set_ylabel('台面相对高度 / mm')
    fig.legend(*axs[0].get_legend_handles_labels(),loc='lower center',ncol=4,frameon=False)
    if finish:finish('profiles',fig)
    else:
        fig.tight_layout(rect=[0,.13,1,1]);fig.savefig(FIGS/'profiles.png',dpi=150)
    plt.close(fig)


def effects(finish=None):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':14})
    d=load(DEST/'fixed.json')['paired'];fig,axes=plt.subplots(1,2,figsize=(13.8,5.0))
    for ax,head,labels,title in [(axes[0],'N',[('rgb','普通 RGB'),('rgb_grad','RGB 加梯度'),('intensity','同帧强度'),('null','清除线偏振'),('B2','大主干 B2')],'仅法向训练'),
                                (axes[1],'J',[('rgb','普通 RGB'),('intensity','同帧强度'),('neutral','固定中性输入'),('attn_off','直接相加'),('qu_shuffled','方向特征错位')],'联合几何训练')]:
        for i,(key,label) in enumerate(labels):
            r=d[f'2448_{head}_{key} - 2448_{head}_polar']['normal_deg']
            x=r['mean'];lo,hi=r['interval']
            ax.plot([lo,hi],[i,i],lw=3,color=BLUE);ax.scatter([x],[i],s=82,color=TEAL,zorder=4)
            ax.text(hi+.04,i,f'{x:.2f}°',va='center',fontsize=13)
        ax.set_title(title,loc='left',color=INK,weight='bold');ax.set_yticks(range(5),[k for _,k in labels]);ax.set_ylim(4.6,-.6)
        ax.axvline(0,ls='--',color='#6C747C');ax.set_xlabel('对照组减去 B0 门控偏振组的法向 MAE / °')
        ax.set_xlim(-.25,2.6);ax.spines[['top','right','left']].set_visible(False)
    if finish:finish('ablation',fig)
    else:
        fig.tight_layout();fig.savefig(FIGS/'ablation.png',dpi=155)
    plt.close(fig)


def public(full):
    source=ROOT/'cache'/('oblique_sf_full' if full else 'oblique_sf_sub')
    runs=[load(source/f'run{seed}.json') for seed in CFG['seeds']]
    rows={};ids=runs[0]['ids'];count=runs[0]['dev']
    for r in runs:
        assert r['ids']==ids and r['full']==full
        for arm,w in r['weights'].items():
            from oblique_evidence import sha
            assert sha(source/f"{arm}_{r['seed']}.pt")==w
    groups=np.array([name[:5] for name in ids[:count]])
    samples=['02278_1Sho_004','01882_1Tea_001','00877_1Sta_002']
    for key in runs[0]['scores']:
        vals=np.array([r['scores'][key] for r in runs])
        means=np.stack([vals[:,:count][:,groups==g].mean(1) for g in np.unique(groups)])
        rows[key]=dict(average=means.mean().item(),per_seed=means.mean(0).tolist(),example_means=vals[:,[ids.index(i) for i in samples]].mean(0).tolist())
        print(key,rows[key])
    from oblique_evidence import dump
    dump(DEST/('public_full.json' if full else 'public_sub.json'),dict(fit=runs[0]['fit'],development=count,groups=len(np.unique(groups)),summary=rows,runs=runs))
    public_panels(source,samples,full)


def public_panels(source,samples,full,art=Art):
    a=art(2180,1376)
    for i,t in enumerate(['同帧强度','参考法向','强度对照','偏振 B0','偏振 B2']):a.text(368+400*i,58,t,46,BLUE if i!=3 else TEAL,True)
    for r,(key,label) in enumerate(zip(samples,['鞋','茶壶','海星'])):
        y=102+r*418;a.text(85,y+164,label,44,INK,True)
        for j,arm in enumerate(['intensity','polar','B2']):
            with np.load(source/f'{arm}_{key}.npz') as data:
                m=data['mask'].astype(bool);n=data['n'].transpose(1,2,0)
                if not j:
                    a.pic(np.uint8(255*data['rgb'].transpose(1,2,0).clip(0,1)),192,y,350,350)
                    a.pic(masked(color_n(data['target'].transpose(1,2,0)),m),592,y,350,350)
                a.pic(masked(color_n(n),m),992+j*400,y,350,350)
                a.text(1167+400*j,y+382,f"{float(data['mae']):.2f}°",40,TEAL if j==1 else INK,True)
    a.save('public_full' if full else 'public_sub')


def field_analysis(finish=None):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':14})
    m=load(DEST/'mueller.json');p=load(DEST/'photometric.json')
    fig,ax=plt.subplots(1,2,figsize=(13,4.6))
    for j,(family,label) in enumerate(zip(FAMILIES,NAMES)):
        cases=[case for case in m['cases'] if case['obj']==family]
        energy=np.mean([x['energy'] for x in cases],0)
        ax[0].plot(range(1,6),100*energy,'o-',lw=2.2,ms=7,label=label,color=[BLUE,TEAL,GOLD][j])
    ax[0].set_yscale('log');ax[0].set_xticks(range(1,6));ax[0].set_xlabel('奇异分量序号');ax[0].set_ylabel('响应能量占比 / %（对数轴）')
    ax[0].legend(frameon=False);ax[0].set_title('同灯位五种入射状态 · 四灯位平均',loc='left')
    values=[100*p[k]['fraction'] for k in FAMILIES]
    ax[1].bar(NAMES,values,color=[BLUE,TEAL,GOLD],width=.55);ax[1].set_ylim(0,110)
    for i,v in enumerate(values):ax[1].text(i,v+1.5,f'{v:.1f}%',ha='center',color=INK)
    ax[1].set_title('普通光四灯位 · 共同可用区域',loc='left');ax[1].set_ylabel('参考前景覆盖 / %')
    for z in ax:z.spines[['top','right']].set_visible(False);z.grid(axis='y',alpha=.23)
    if finish:finish('field_analysis',fig)
    else:
        fig.tight_layout();fig.savefig(FIGS/'field_analysis.png',dpi=162)
    plt.close(fig)


def speed(art=Art):
    timing=load(DEST/'timing.json');metrics=load(DEST/'fixed.json')['model']
    a=art(2280,716)
    for i,(title,values) in enumerate([('完整参数 / 百万',[timing['counts'][k]/1e6 for k in ('B0','B2')]),
                      ('前向时间 / ms',[timing['summary'][k+'_model'][0] for k in ('B0','B2')]),
                      ('平均角误差 / °',[metrics['2448_N_'+k]['mean']['normal_deg'] for k in ('polar','B2')])]):
        x=760*i+35;a.text(x+340,54,title,48,INK,True)
        for j,(name,c) in enumerate([('MiT-B0',TEAL),('MiT-B2',BLUE)]):
            mid=x+169+j*338;y=604-int(402*values[j]/max(values))
            a.d.rectangle((mid-108,y,mid+108,604),fill=c)
            a.text(mid,y-49,f'{values[j]:.3f}',49,c,True)
            a.text(mid,660,name,44,c,True)
        a.d.line((x,604,x+680,604),fill=INK,width=4)
    a.save('speed')


def losses(art=Art):
    result=load(DEST/'fixed.json')
    residual=result['residual_meas_geom_phase'];models=result['model']
    a=art(2200,903)
    for i,(title,arm,idx) in enumerate([('检偏重投影','optical',0),('偏振方位','phase',2),('法向与切向','tangent',1)]):
        x=24+i*731
        a.d.rounded_rectangle((x,15,x+681,863),22,fill=TINT[INK])
        a.text(x+340,87,title,50,INK,True)
        for j,(key,c) in enumerate([('polar',BLUE),(arm,TEAL)]):
            value=residual[key][idx];bar=round(501*value/residual['polar'][idx])
            y=187+j*138
            a.text(x+119,y,'参照' if not j else '加约束',40,c,True)
            a.text(x+510,y,f'{value:.3f}',49,c,True)
            a.d.rounded_rectangle((x+84,y+48,x+84+bar,y+80),8,fill=c)
        a.d.line((x+48,450,x+625,450),fill='#BBCCD6',width=3)
        for j,(metric,name,unit) in enumerate([('normal_deg','法向','°'),('height_mm','高度',' mm'),('mae_drop4_mm','边缘',' mm')]):
            diff=models['2448_J_'+arm]['mean'][metric]-models['2448_J_polar']['mean'][metric]
            y=531+j*124
            a.text(x+125,y,name,44,INK,True)
            a.text(x+437,y,f'{diff:+.3f}'+unit,50,TEAL if diff<0 else GOLD,True)
    a.save('physical_deltas')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('parts',nargs='+',choices=['design','inputs','restore','points','optical','profiles','effects','subset','full','field_analysis','speed','losses'])
    FIGS.mkdir(exist_ok=True)
    for name in cli.parse_args().parts:
        if name in ('subset','full'):public(name=='full')
        else:globals()[name]()
