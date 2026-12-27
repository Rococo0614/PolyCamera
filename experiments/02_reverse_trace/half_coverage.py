"""Compare upper and lower image regions using only saved layout masks."""
from pathlib import Path
import csv
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import to_rgb
from matplotlib.patches import Patch

here=Path(__file__).resolve().parent
root=here/'runs/verified_20261226_0044'
dest=here/'coverage_notes'
dest.mkdir(exist_ok=True)
plt.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                     'text.color':'#153049','axes.titlecolor':'#153049','font.size':11})
fg='#153049'
bg='#F6F8FA'
colors=['#DAE3EB','#008775','#2772C1','#AB56A1','#D56640',bg]
lut=(np.array([to_rgb(x) for x in colors])*255+.5).astype(np.uint8)
fig,axs=plt.subplots(1,4,figsize=(13.8,4.65))
fig.subplots_adjust(top=.72,bottom=.18,left=.015,right=.985,wspace=.04)
fig.text(.027,.907,'球体下半区也有反射光路',fontsize=17,weight='bold')
fig.text(.027,.828,'虚线为图像水平中线。上、下百分比分别用各自半区的可见像素数作分母。',color='#486074',fontsize=11)
legend=['未覆盖','灯带或屏位 A','屏位 B','屏位 D','自身阻断或面元无效']
fig.legend(handles=[Patch(facecolor=c,label=k) for c,k in zip(colors,legend)],ncol=5,loc='lower center',frameon=False,bbox_to_anchor=(.5,.007))
rows=[]
for obj in ['sphere','free']:
    base=root/'full'/obj
    with np.load(base/'truth.npz') as g,np.load(base/'coverage.npz') as masks,np.load(base/'screen_xy.npz') as xy:
        u,v=g['u'],g['v']
        top=v<1023.5
        abc=np.zeros(len(v),np.uint8)
        for step in [1,2,3]:
            sub=xy[f'retro_fixed_{step}_index']
            assert not abc[sub].any()
            abc[sub]=step
        assert np.array_equal(abc>0,masks['retro_fixed_as_move']==0)
        for k in ('arc100','band','belt360','band_mount','belt360_mount','hemisphere','above','retro_one','retro_move','retro_fixed_as_move','shell','screen_A','screen_B','screen_D'):
            mask=abc==('ABD'.index(k[-1])+1) if k.startswith('screen_') else masks[k]==0
            r=dict(sample=obj,layout=k)
            for name,half in [('upper',top),('lower',~top),('all',np.ones(len(v),bool))]:
                r[name+'_hit']=int(mask[half].sum())
                r[name+'_visible']=int(half.sum())
                r[name+'_pct']=100*mask[half].mean()
            rows.append(r)
            if obj=='sphere' and k in ('band','belt360','retro_fixed_as_move'):
                i=['band','belt360','retro_fixed_as_move'].index(k)
            elif obj=='free' and k=='retro_fixed_as_move': i=3
            else:continue
            ax=axs[i]
            img=np.full((1152,1152),5,np.uint8)
            cls=np.where(masks[k]==2,4,abc if i>=2 else mask.astype(int))
            img[v-448,u-648]=cls
            ax.imshow(lut[img],interpolation='antialiased')
            ax.axhline(575.5,color=fg,ls=(0,(4,3)),lw=.9)
            ax.set_axis_off()
            ax.set_title(['球体 · 连续原灯带','球体 · 同宽全周带','球体 · A+B+D','自由曲面 · A+B+D'][i],weight='bold',pad=6)
            ax.text(.5,-.073,f"上 {r['upper_pct']:.2f}%    下 {r['lower_pct']:.2f}%",ha='center',transform=ax.transAxes)
with (dest/'image_halves.csv').open('w',encoding='utf-8-sig',newline='') as f:
    wr=csv.DictWriter(f,fieldnames=list(rows[0]))
    wr.writeheader()
    wr.writerows(rows)
fig.savefig(dest/'image_halves.png',dpi=124,facecolor=bg)
plt.close(fig)
