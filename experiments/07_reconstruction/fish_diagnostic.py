"""Diagnostic control only. No model changes. No GT input to the fallback."""
from fish_tail import *
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap,LogNorm
import csv
rows=[]
for limit in [None,np.inf,5,10,15,20,30,40]:
    delta=after-before
    used=np.zeros_like(delta,bool) if limit is None else abs(delta)<=limit
    test=np.where(used,after,before)
    err=abs(test[far]-gt[far])
    rows.append(dict(limit_mm='global' if limit is None else limit,returned_to_global=(~used[far]).sum(),
                     med=np.median(err),p95=np.percentile(err,95),p99=np.percentile(err,99),maximum=err.max()))
with (base/'scores/fish_control.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
tailmap=np.zeros_like(gt,bool);tailmap[far]=tail
cc,num=label(tailmap,np.ones((3,3)))
print('Largest connected region',max(np.bincount(cc.ravel())[1:]))
print('Tail n, negative errors, max original abs',tail.sum(),(e1[tailmap]<0).sum(),abs(e0[tailmap]).max())
np.savetxt(base/'scores/fish_worst_pixels.csv',np.c_[uv[tailmap],gt[tailmap],before[tailmap],after[tailmap],e1[tailmap],p[ix[tail]],a[ix[tail],7]+1,res[ix[tail]]],delimiter=',',header='u,v,reference_z,global_z,local_z,error_z,anchor_u,anchor_v,assigned_lamp,delta_mm',comments='')
plt.rcParams['font.family']=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name()
ink='#182f48';sub='#475e75'
fig,ax=plt.subplots(1,3,figsize=(13,5.45))
fig.subplots_adjust(left=.024,right=.976,bottom=.185,top=.835,wspace=.032)
fig.text(.024,.931,'小鱼的误差集中在腹部和下鳍',fontsize=19,color=ink,weight='bold')
fig.text(.024,.866,'左、中两图显示可见前表面的轴向绝对误差。P95 只统计离最近测点至少 20 个原始像素的区域。',fontsize=11,color=sub)
cmap=LinearSegmentedColormap.from_list('abs',['#173363','#286e9c','#63b6b4','#f1e7bb','#efa152','#c42322','#88123a'])
for i,(q,txt) in enumerate([(e0,'全局定标   ·   P95  3.50 mm'),(e1,'局部校正   ·   P95  52.31 mm')]):
    im=ax[i].imshow(abs(q),cmap=cmap,norm=LogNorm(vmin=.1,vmax=75),interpolation='nearest')
    ax[i].set_title(txt,fontsize=13,pad=10,color=ink)
raw=cv2.imread(str(base/'rgb_speos/fish/grid.png'))[:,:,::-1]
b=ax[2]
b.imshow(raw,extent=(-.5,295.5,295.5,-.5))
b.imshow(np.where(tailmap,1.,np.nan),cmap=matplotlib.colors.ListedColormap(['#dc1536']),alpha=.9,interpolation='nearest')
b.set_title('远区误差最大的 5%   ·   705 个像素',fontsize=13,pad=10,color=ink)
top=np.argsort(-np.bincount(ix[tail],minlength=len(p)))[:4]
st=(p[top]-[633.5,433.5])/4
b.scatter(*st.T,s=40,facecolor='#ffdd45',edgecolor='#182f48',lw=1.3,zorder=5)
for aa in ax:
    aa.set(xlim=(0,295),ylim=(237,48))
    aa.set_axis_off()
cax=fig.add_axes([.053,.19,.557,.026]);cb=fig.colorbar(im,cax=cax,orientation='horizontal')
cb.set_ticks([.1,.3,1,3,10,30,75],labels=['≤0.1','0.3','1','3','10','30','75 mm'])
cb.minorticks_off();cb.outline.set_visible(False);cb.ax.tick_params(length=0,pad=5,labelsize=10,colors=sub)
fig.text(.676,.186,'红色为最差 5%，黄色为四个主要误测点',fontsize=10,color=ink)
fig.text(.024,.042,'四个测点决定了 631 个像素的局部校正量。它们的测距值均偏近约 52 至 54 mm。',color=sub,fontsize=11)
fig.savefig(base/'figures/fish_tail.png',dpi=130)
