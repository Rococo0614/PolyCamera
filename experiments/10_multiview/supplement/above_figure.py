"""Orthographic display of actual triangles, plus coverage on the same simulated object."""
from fig import *
from above import D
def run():
    d=np.load(HERE/'comparison.npz');m=np.load(HERE/'combined.npz')
    excluded=np.load(D/'masks.npz')['excluded']
    a,e=np.deg2rad([-12,38])
    z=np.array([np.sin(a),0,np.cos(a)]);y=np.array([0,1,0])
    R=np.stack([[np.cos(a),0,-np.sin(a)],np.cos(e)*y-np.sin(e)*z,np.sin(e)*y+np.cos(e)*z])
    yy,xx=np.mgrid[38:-38:-.095,-32:32:.095]
    center=np.array([-2,1,4])@R.T
    org=(np.c_[xx.ravel(),yy.ravel(),100+0*xx.ravel()]+center)@R
    def cast(v,t):
        b=tr.meshes.Scene(v,t)
        ids=[];pts=[];tri=[]
        for k in range(0,len(org),48000):
            u=org[k:k+48000];h=b.cast(u,np.tile(-R[2],(len(u),1)))
            sel=np.flatnonzero(h['primID']>=0)
            ids.append(sel+k);tri.append(h['primID'][sel])
            pts.append(u[sel]-h['tfar'][sel,None]*R[2])
        return map(np.concatenate,[ids,pts,tri])
    def raster(idx,c):
        im=np.ones((len(org),3));im[idx]=np.clip(c,0,1)
        return im.reshape(*xx.shape,3)
    def lighting(n):return (.63+.47*np.clip((n@R.T)@[-.37,.44,.81],0,1))[:,None]
    i,p,f=cast((model['v']-O)@A.T,model['t'])
    sel=cKDTree(d['p']).query(p)[1]
    bright=lighting(d['n'][sel])
    colors=np.array(list(map(mpl.colors.to_rgb,[teal,gold,red,'#d0d9dc'])))
    def gaps(k):
        key=np.digitize(d['gap'][k,sel],[1,3]);key[excluded[f]]=3
        return raster(i,colors[key]*bright)
    def output(k):
        v=m['patch'];tri=m['tri'];t=tri[m['pview'][tri[:,0]]<k]
        j,q,l=cast(v,t)
        # Depth cue and triangle shading affect appearance only.
        poles=v[t[l]]
        n=np.cross(poles[:,1]-poles[:,0],poles[:,2]-poles[:,0]);n/=norm(n)[:,None]
        n[(n@R[2])<0]*=-1
        depth=np.clip(.77+.012*(q@R[2]),.45,1.1)
        return raster(j,np.array([.23,.61,.71])*lighting(n)*depth[:,None])
    items=[('水平一圈','12 视角 · 重建面片',output(12)),('加斜上和正上','14 视角 · 重建面片',output(14)),
           ('补拍前的缺口','GT 上 85.6% 在 1 mm 内',gaps(0)),('补拍后的缺口','GT 上 89.3% 在 1 mm 内',gaps(2))]
    fig=plt.figure(figsize=(13,5.25),facecolor='white')
    fig.text(.035,.914,'透明兔子  /  顶部与周身重建',size=17,weight='bold',color=ink)
    fig.text(.97,.916,'不计接触底面   ·   查看仰角 38°',ha='right',size=11,color=mute)
    for j,(title,caption,im) in enumerate(items):
        left=.02+.242*j+(j>=2)*.012
        fig.text(left+.116,.798,title,ha='center',size=13,color=ink,weight='bold')
        fig.text(left+.116,.747,caption,ha='center',size=10.5,color=mute)
        ax=fig.add_axes([left,.123,.232,.61]);ax.imshow(im,interpolation='lanczos');ax.axis('off')
    fig.add_artist(Line2D([.504,.504],[.13,.832],lw=1,color='#d6e4e6',transform=fig.transFigure))
    fig.text(.035,.065,'左侧显示实际面片，右侧显示 GT 到最近面片的距离。',size=10.3,color=mute)
    for x,c,label in zip([.536,.643,.764,.875],[teal,gold,red,'#c6d0d4'],['≤ 1 mm','1 至 3 mm','> 3 mm','底面不计']):
        fig.add_artist(Line2D([x],[.076],marker='o',color=c,ms=8,transform=fig.transFigure))
        fig.text(x+.013,.065,label,color=ink,size=10.2)
    fig.savefig(D/'upper.png',dpi=126)
if __name__=='__main__':run()
