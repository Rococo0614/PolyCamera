"""Diagram and independent per-pixel geometric obstruction map for the V7 annular plate."""
from fig import *
from plate import load
from capture import op,F
from matplotlib.patches import Rectangle
def plot():
    R=np.array([[1.,0,0],[0,0,1],[0,-1,0]])
    plate=load()
    v=(model['v']-O)@A.T
    obj=tr.meshes.Scene(v@R,model['t'])
    basis=poses.basis('v000_-45')@R
    c=350*basis[2]
    u=np.indices((1184,1184))[::-1].reshape(2,-1).T+[632,432]
    frame=np.full((len(u),3),1.)
    visible=blocked=0
    for j in range(0,len(u),50000):
        pix=u[j:j+50000]
        k=op.sight(pix)@A.T@basis
        a=plate.distance(c,k);b=obj.distance(c,k)
        valid=(b<1.e5)&(np.linalg.norm(pix-op.A0,axis=1)*250/F<=32)
        frame[j+np.flatnonzero(valid)]=mpl.colors.to_rgb(teal)
        frame[j+np.flatnonzero(valid&(a<b))]=mpl.colors.to_rgb(red)
        visible+=valid.sum();blocked+=(valid&(a<b)).sum()
    assert visible==335472 and blocked==326162
    fig=plt.figure(figsize=(11.2,5.3),facecolor='white')
    fig.text(.04,.906,'斜下 45° 补拍受承载板遮挡',size=18,color=ink,weight='bold')
    fig.text(.04,.848,'按 V7 承载板的 CAD 网格逐像素检查，保持原始安装位置。',size=11,color=mute)
    ax=fig.add_axes([.04,.14,.52,.65]);ax.set_aspect('equal')
    ax.scatter(v[:,2],v[:,1],s=.5,lw=0,c='#8AA7B2',alpha=.85)
    for x in [-80,25.4]:
        ax.add_patch(Rectangle((x,-52),54.6,12,fc='#1A3444'))
    ax.plot([0,40],[0,-40],lw=2,c=red,ls='--')
    ax.plot([40,89],[-40,-89],lw=2,c=red)
    ax.scatter([0],[0],color=ink,zorder=5,s=28)
    ax.scatter([40],[-40],color=red,zorder=5,s=58)
    ax.annotate('测量中心',xy=(0,0),xytext=(-78,17),color=ink,size=11,arrowprops=dict(arrowstyle='->',color=ink))
    ax.annotate('光轴在这里被挡',xy=(40,-40),xytext=(56,-6),ha='center',size=11,color=red,arrowprops=dict(arrowstyle='->',color=red))
    ax.text(-52,-48.4,'承载板',color='white',ha='center',size=10.5)
    ax.annotate('',xy=(25.4,-61),xytext=(-25.4,-61),arrowprops=dict(arrowstyle='<->',color=ink))
    ax.text(0,-71,'中心孔 50.8 mm',ha='center',size=10,color=ink)
    ax.text(58,-92,'通往斜下机位',ha='center',size=11,color=red)
    ax.set_xlim(-90,98);ax.set_ylim(-100,44);ax.axis('off')
    fig.text(.29,.107,'侧视剖面，板顶比测量中心低 40 mm',ha='center',size=10.5,color=mute)
    ax=fig.add_axes([.57,.20,.40,.62])
    ax.imshow(frame.reshape(1184,1184,3),interpolation='nearest')
    ax.axis('off')
    fig.text(.775,.172,'被遮挡 97.2%    /    剩余可见 2.8%',ha='center',size=13,color=ink,weight='bold')
    fig.text(.775,.111,'红色为被挡住的物体像素，青色为可见像素',ha='center',size=10,color=mute)
    fig.text(.04,.035,'只检查承载板对视线的遮挡，未加入转台本体、夹具和其他支架。',size=10.5,color=mute)
    fig.savefig(HERE/'obstruction.png',dpi=135)
if __name__=='__main__':plot()
