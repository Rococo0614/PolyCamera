"""Orthographic scientific renders using actual triangle hits. No point splatting or gap filling."""
from collect11 import *
from scipy.spatial import cKDTree
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt, font_manager as fm
from matplotlib.patches import Circle
fm.fontManager.addfont('C:/Windows/Fonts/msyh.ttc')
mpl.rcParams['font.family']=fm.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name()
mpl.rcParams['axes.unicode_minus']=False
INK='#19364b';MUTE='#536973';TEAL='#15877a';GOLD='#eca21d';RED='#cf5048';DUST='#b8c7ce'
FIG=ROOT/'figures';FIG.mkdir(exist_ok=True)
def render(s):
    r=ROOT/'results'/s
    d=np.load(r/'evaluation.npz');raw=np.load(r/'raw.npz')
    part=np.load(initial(s)/'part.npz')
    v=(part['v']-O)@A.T;t=part['t'];n=part['n']@A.T
    low=underside(v,t,n)
    angle,el={'bunny2':(-19,26),'fish':(-25,20),'step':(31,25),'plate':(-34,30),'sphere':(-55,30),'cylinder':(-25,33),'free':(-18,31),'gourd':(-33,19)}.get(s,(-24,26))
    az,h=np.deg2rad([angle,el]);z=np.array([np.sin(az),0,np.cos(az)]);a=np.array([0.,1.,0.])
    R=np.stack([[np.cos(az),0,-np.sin(az)],np.cos(h)*a-np.sin(h)*z,np.sin(h)*a+np.cos(h)*z])
    base=v@R.T
    center=.5*(base.min(0)+base.max(0));size=np.ptp(base,axis=0).max()*.59
    yy,xx=np.mgrid[1:-1:464j,-1:1:464j]
    org=(np.c_[xx.ravel()*size,yy.ravel()*size,np.full(xx.size,250.)]+center)@R
    def cast(v,t):
        scene=tr.meshes.Scene(v,t)
        ids=[];pts=[];tri=[]
        for k in range(0,len(org),44000):
            u=org[k:k+44000];out=scene.cast(u,np.tile(-R[2],(len(u),1)))
            sel=np.flatnonzero(out['primID']>=0)
            ids.append(sel+k);tri.append(out['primID'][sel]);pts.append(u[sel]-out['tfar'][sel,None]*R[2])
        return [np.concatenate(r) for r in (ids,pts,tri)]
    def paint(idx,color):
        arr=np.ones((len(org),3));arr[idx]=np.clip(color,0.,1.)
        return np.rint(arr.reshape(*xx.shape,3)*255).astype('uint8')
    def lighting(n):
        return (.56+.52*np.clip((n@R.T)@[-.36,.48,.80],0,1))[:,None]
    j,q,f=cast(v,t)
    sel=cKDTree(d['p']).query(q)[1]
    col=np.array([mpl.colors.to_rgb(x) for x in [TEAL,GOLD,RED,DUST]])
    bright=lighting(d['n'][sel])
    def overlay(idx):
        key=np.digitize(d['gaps'][idx,sel],[1,3],right=True);key[low[f]]=3
        return paint(j,col[key]*bright)
    def mesh(k):
        x=raw['patch'];tri=raw['tri'];tri=tri[raw['pview'][tri[:,0]]<k]
        if not len(tri):return paint(np.empty(0,int),np.empty((0,3)))
        i,p,m=cast(x,tri)
        dots=x[tri[m]]
        n=np.cross(dots[:,1]-dots[:,0],dots[:,2]-dots[:,0]);n/=np.maximum(norm(n)[:,None],1.e-15)
        n[n@R[2]<0]*=-1.
        z=np.clip(.84+.34*(p@R[2]-center[2])/size,.52,1.1)
        return paint(i,np.array([.22,.60,.71])*z[:,None]*lighting(n))
    np.savez_compressed(FIG/(s+'.npz'),m12=mesh(12),m14=mesh(14),g12=overlay(0),g14=overlay(2),az=angle,el=el)
    print('rendered',s,flush=True)
def sheet(cases,path,ncol):
    nrow=len(cases)//ncol;w=5.38*ncol;h=nrow*3.23+1.38
    fig=plt.figure(figsize=(w,h),facecolor='white')
    def label(x,y,txt,size=11,col=INK,al='left',**kw):fig.text(x/w,1-y/h,txt,color=col,fontsize=size,va='center',ha=al,**kw)
    def line(x0,x1,y):
        fig.add_artist(mpl.lines.Line2D([x0/w,x1/w],[1-y/h]*2,color='#d6e1e7',linewidth=.85))
    label(.26,.30,'透明实心件的高光测距与整件重建',18,weight='bold')
    label(w-.26,.32,'12 个水平方位  +  斜上 45°  +  正上方',12,MUTE,'right')
    label(.26,.72,'左图为实际面片，右图标出 GT 到面片的最近距离',11,MUTE)
    for j,(name,c,dx) in enumerate([('≤ 1 mm',TEAL,5.44),('1–3 mm',GOLD,4.21),('＞ 3 mm',RED,2.97),('不计底区',DUST,1.66)]):
        x=w-dx
        fig.add_artist(mpl.patches.Ellipse((x/w,1-.72/h),.112/w,.112/h,facecolor=c,transform=fig.transFigure))
        label(x+.12,.72,name,10,MUTE)
    for k,s in enumerate(cases):
        y=.98+(k//ncol)*3.23;x=(k%ncol)*5.38
        line(x+.24,x+5.13,y)
        d=np.load(FIG/(s+'.npz'));r=row(s)
        label(x+.27,y+.24,CN[s],13,weight='bold')
        label(x+5.1,y+.24,'GT 覆盖 %.1f%%   ·   双向 P95 %.2f mm'%(100*r['coverage14'],r['p9514']),10.5,MUTE,'right')
        for j,field in enumerate(['m14','g14']):
            ax=fig.add_axes([(x+.26+j*2.49)/w,1-(y+2.79)/h,2.38/w,2.38/h]);ax.axis('off')
            ax.imshow(d[field],interpolation='lanczos')
        label(x+.27,y+2.965,'高光 {:,} 个，{:.1%} 误差 ≤ 1 mm'.format(r['accepted'],r['anchor_ok1']),10.2,MUTE)
        label(x+5.1,y+2.965,'平均 %.3f mm'%r['mean14'],10.5,INK,'right')
    label(.26,h-.22,'高光按沿视线的斜距评分。平均与 P95 按两方向各占一半的表面距离评分。各样件图像独立缩放。',10.2,MUTE)
    fig.savefig(path,dpi=134,bbox_inches='tight',pad_inches=.16)
    plt.close(fig)
def run():
    while True:
        todo=[s for s in OBJECTS if not (FIG/(s+'.npz')).exists()]
        if not todo:break
        worked=False
        for s in todo:
            if ready(s):render(s);worked=True
        if '--ready' in sys.argv:break
        if not worked:time.sleep(12)
    selected=['bunny2','fish','free','gourd','cylinder','step']
    if all((FIG/(s+'.npz')).exists() for s in selected):sheet(selected,ROOT/'overview.png',3)
    if all((FIG/(s+'.npz')).exists() for s in ORDER):
        for i in [0,1]:sheet(ORDER[i*10:i*10+10],ROOT/('atlas%d.png'%(i+1)),2)
if __name__=='__main__':run()
