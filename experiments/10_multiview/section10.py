"""Audit the horizontal slice with the largest coherent outlier group."""
from figure10 import *
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
def section(y):
    geo=np.load(source('bunny2')/'part.npz')
    tri=((geo['v']-O)@A.T)[geo['t']]
    z=tri[:,:,1]-y
    r=np.roll(z,1,axis=1)
    i,j=np.where((z>=0)!=(r>=0))
    frac=z[i,j]/(z[i,j]-r[i,j])
    w=tri[i,j]+frac[:,None]*(tri[i,j-1]-tri[i,j])
    return w[:,[0,2]].reshape(-1,2,2)
def run():
    y=-11.5
    fig,ax=plt.subplots(1,2,figsize=(11,5.85),facecolor='white')
    fig.subplots_adjust(top=.815,bottom=.155,left=.07,right=.975,wspace=.15)
    fig.text(.045,.91,'同一水平截面，能看到一块脱离身体的假面',fontsize=17,color=INK,weight='bold')
    fig.text(.045,.852,'相对转台原点高度 −11.5 mm，取上下各 1 mm 的输出点。黑线为仿真真值在截面中心的交线。',fontsize=11,color=MUT)
    for i,(p,views,err,t) in enumerate([(xyz[ok],v[ok],e[ok],'筛选后高光点'),(q,pv,h,'三灯支持的切平面顶点')]):
        a=ax[i]
        take=np.flatnonzero(abs(p[:,1]-y)<=1.)
        u=take[views[take]!=5];w=take[views[take]==5]
        for ids,c in [(u,'#188782'),(w,BAD)]:
            a.scatter(p[ids,0],p[ids,2],c=c,s=16 if not i else 2,alpha=.83 if not i else .65,lw=0)
        a.add_collection(LineCollection(section(y),lw=1.45,colors=INK))
        a.set(xlim=(-31,38),ylim=(-52,35),aspect='equal',xlabel='X  (mm)',ylabel='Z  (mm)')
        a.grid(color='#e8eeef',linewidth=.7);a.set_axisbelow(True)
        a.spines[:].set_color('#deeaed');a.tick_params(colors=MUT,labelsize=9)
        a.text(.025,.94,t,color=INK,transform=a.transAxes,size=11,weight='bold',bbox=dict(fc='white',ec='none',pad=1))
        bad=w[err[w]<-20]
        assert len(bad)
        x,z=np.median(p[bad][:,[0,2]],axis=0)
        a.annotate('150° 误测区域',xy=(x-1,z),xytext=(-28,-37),arrowprops={'arrowstyle':'->','color':BAD,'lw':1.25},color=BAD,size=10)
    leg=[Line2D([0],[0],marker='o',c=c,linestyle='none',markersize=7) for c in ['#188782',BAD]]
    fig.legend([*leg,Line2D([0],[0],color=INK,lw=1.5)],['其他 11 个采集角度','150° 采集角度','仿真外表面'],loc='lower center',ncols=3,frameon=False,fontsize=11)
    fig.savefig(D/'section.png',dpi=150)
if __name__=='__main__':run()
