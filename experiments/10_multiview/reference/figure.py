"""Display direct optical paths on the input CAD only. True area percentages from reach.csv."""
from reach import *
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,font_manager
from matplotlib.patches import Patch
mpl.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),
                     'text.color':'#153250','axes.titlecolor':'#153250','axes.labelcolor':'#153250','font.size':12})
levels=[(i,0) for i in range(0,360,10)]
triple=levels[::3]+[(i,e) for i in range(0,360,30) for e in [-45,45]]
angles=[[(0,0)],levels,triple]
codes=['single','36_level','36_three']
palette=['#bac4cf','#f1ad48','#088381']
colors=np.array([mpl.colors.to_rgb(c) for c in palette])
def project(s):
    source=EX/('07_reconstruction' if s=='fish' else '08_rgb_guard')/'native'/s/'part.npz'
    ob=tr.Body.__new__(tr.Body)
    with np.load(source) as a:ob.v,ob.t,ob.n=(a[key] for key in ['v','t','n'])
    ob.mesh=tr.meshes.Scene(ob.v,ob.t)
    az,el=np.deg2rad([20,14] if s=='bunny2' else [18,10])
    side=np.cos(az)*X-np.sin(az)*Z
    b=np.cos(az)*Z+np.sin(az)*X
    view=np.cos(el)*b+np.sin(el)*Y
    up=np.cos(el)*Y-np.sin(el)*b
    u,v=((ob.v-O)@np.stack([side,up]).T).T
    extent=max(np.ptp(u),np.ptp(v))*.52
    grid=np.linspace(-extent,extent,365)
    a,b=np.meshgrid(grid+(max(u)+min(u))/2,-grid+(max(v)+min(v))/2)
    origins=O+100*view+a.reshape(-1,1)*side+b.reshape(-1,1)*up
    idx,p,n=ob.cast(origins,np.tile(-view,(len(origins),1)))
    hits={pair:rays(ob.mesh,p,n,*pair)==2 for pair in set(levels+triple)}
    shade=np.clip(.70+.31*(n@unit((view-.38*side+.65*up)[None])[0]),.53,1.)
    for plan in angles:
        good=np.stack([hits[a] for a in plan]).sum(0)
        img=np.ones((a.size,3))
        img[idx]=colors[np.minimum(good,2)]*shade[:,None]
        yield img.reshape(*a.shape,3)
with (HERE/'reach.csv').open(encoding='utf-8-sig') as f:tab={(r['shape'],r['layout']):float(r['mirror']) for r in csv.DictReader(f)}
fig,axs=plt.subplots(2,3,figsize=(11.5,8))
fig.subplots_adjust(left=.05,right=.984,top=.794,bottom=.095,wspace=.03,hspace=.2)
fig.text(.038,.936,'同样 36 个视角，改变俯仰能补到哪里？',fontsize=20,weight='bold')
fig.text(.038,.88,'参考模型上的理想前反射光路   ·   百分比按整个物体的外表面积计算，含图中看不到的背面。',color='#52677b',fontsize=11.2)
for j,t in enumerate(['单一视角','同一高度绕一圈，36 个视角','平视、俯视、仰视，各 12 个视角']):
    axs[0,j].set_title(t,pad=10,fontsize=12.5,weight='bold')
for i,s in enumerate(['bunny2','fish']):
    for j,im in enumerate(project(s)):
        ax=axs[i,j];ax.imshow(im)
        ax.set_xlabel('可达 %.1f%%'%(100*tab[s,codes[j]]),labelpad=2)
        ax.set_xticks([]);ax.set_yticks([])
        for sp in ax.spines.values():sp.set_visible(False)
fig.legend(handles=[Patch(facecolor=c,label=t) for c,t in zip(palette,['没有可用前反射光路','仅 1 个视角可达','至少 2 个视角可达'])],ncol=3,frameon=False,loc='lower center',bbox_to_anchor=(.5,.001))
fig.savefig(HERE/'coverage.png',dpi=126)
