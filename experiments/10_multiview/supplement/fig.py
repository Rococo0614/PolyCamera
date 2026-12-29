"""Render the same visible GT samples, with the color showing distance to the union of patches."""
from compare import *
from capture import tr
from matplotlib import pyplot as plt,font_manager as fm
import matplotlib as mpl
from matplotlib.patches import FancyBboxPatch
from matplotlib.lines import Line2D
font='C:/Windows/Fonts/msyh.ttc'
fm.fontManager.addfont(font)
mpl.rcParams.update({'font.family':fm.FontProperties(fname=font).get_name(),'axes.unicode_minus':False})
teal='#21897F';gold='#EFA136';red='#D9493F';ink='#153143';mute='#516979'
def render(az,el):
    a,e=np.deg2rad([az,el])
    z=np.array([np.sin(a),0,np.cos(a)]);y=np.array([0,1,0])
    R=np.stack([[np.cos(a),0,-np.sin(a)],np.cos(e)*y-np.sin(e)*z,np.sin(e)*y+np.cos(e)*z])
    b=tr.Body.__new__(tr.Body)
    b.v=(model['v']-O)@A.T;b.n=model['n']@A.T;b.t=model['t'];b.mesh=tr.meshes.Scene(b.v,b.t)
    cam=b.v@R.T
    center=(cam.max(0)+cam.min(0))/2
    yy,xx=np.mgrid[36:-36:-.12,-34:34:.12]
    org=(np.c_[xx.ravel(),yy.ravel(),100+0*xx.ravel()]+center)@R
    I=[];P=[];N=[]
    for k in range(0,len(org),40000):
        u=org[k:k+40000];i,p,n=b.cast(u,np.tile(-R[2],(len(u),1)))
        I.append(i+k);P.append(p);N.append(n)
    i,p,n=map(np.concatenate,(I,P,N))
    colors=np.array(list(map(mpl.colors.to_rgb,[teal,gold,red])))
    lum=.61+.5*np.clip((n@R.T)@[-.28,.38,.88],0,1)
    d=np.load(HERE/'comparison.npz')
    # Project the fixed statistical samples to these orthographic rays for display only.
    s=cKDTree(d['p']).query(p)[1]
    im=[]
    for g in d['gap'][[0,-1]]:
        image=np.ones((len(org),3))
        image[i]=np.clip(colors[np.digitize(g[s],[1,3])]*lum[:,None],0,1)
        im.append(image.reshape(*xx.shape,3))
    return im
def run():
    fig=plt.figure(figsize=(11.5,7.5),facecolor='white')
    fig.text(.043,.924,'补拍前后，兔子还有哪些地方没建好？',size=19,weight='bold',color=ink)
    fig.text(.044,.876,'同一件 GT 表面按到最近重建面片的距离着色，包含顶底。',size=11.5,color=mute)
    for x,title,s in [(.18,'水平一圈 · 12 个机位','整件 P95   3.91 mm'),(.475,'补拍后 · 15 个机位','整件 P95   2.39 mm')]:
        fig.text(x,.808,title,ha='center',size=13.5,weight='bold',color=ink)
        fig.text(x,.770,s,ha='center',size=11,color=mute)
    for j,(el,key,rates) in enumerate([(55,'朝上表面','49.9%  →  91.3%'),(-55,'朝下表面','7.4%  →  35.2%')]):
        imgs=render(-28,el)
        y=.428-.338*j
        for i,img in enumerate(imgs):
            ax=fig.add_axes([.038+.295*i,y,.284,.327])
            ax.imshow(img[14:-14],interpolation='lanczos');ax.axis('off')
        fig.text(.655,y+.215,key,size=14,weight='bold',color=ink)
        fig.text(.655,y+.153,rates,size=19,weight='bold',color=teal if not j else '#B64432')
        fig.text(.655,y+.110,'距重建面 1 mm 以内的面积比例',size=10.5,color=mute)
        fig.text(.655,y+.064,'从斜上方查看' if not j else '从斜下方查看',size=10.5,color=mute)
    fig.add_artist(Line2D([.625,.625],[.11,.757],color='#dbe4e7',lw=1,transform=fig.transFigure))
    for x,c,label in zip([.048,.185,.34],[teal,gold,red],['≤ 1 mm','1 至 3 mm','> 3 mm']):
        fig.add_artist(Line2D([x],[.05],marker='o',ms=9,color=c,transform=fig.transFigure))
        fig.text(x+.016,.042,label,size=11,color=ink)
    fig.text(.473,.042,'朝上和朝下按外法线高于或低于水平面 45° 划分。',size=10.5,color=mute)
    fig.savefig(HERE/'gaps.png',dpi=144)
if __name__=='__main__':run()
