"""Error & agreement map. Show coverage for each scene, normalized to its full visible region."""
from figures08 import *
def support_map():
    fig,ax=plt.subplots(2,6,figsize=(14,6.65))
    fig.subplots_adjust(left=.027,right=.99,top=.761,bottom=.144,wspace=.045,hspace=.34)
    fig.text(.023,.927,'局部测量能支撑多大一片表面？',fontsize=20,weight='bold')
    fig.text(.023,.862,'每组左图用青色标出三灯支持区，灰色为其余可见面。右图显示 RGB 筛点后，切平面重建的实际绝对误差。',color=subtle)
    fig.text(.023,.809,'六件新样件  /  Speos 棋盘背景  /  各样件只用真实轮廓计分和绘图',color=subtle,fontsize=10.5)
    for i,s in enumerate(MORE):
        z,d,h=data(s,'grid')
        valid=np.isfinite(z)
        a,b=ax[i//3,i%3*2:i%3*2+2]
        sel=h['confident']&valid
        c=np.ones((*valid.shape,3))
        c[valid]=mpl.colors.to_rgb('#d9e0e6');c[sel]=mpl.colors.to_rgb(teal)
        a.imshow(c,interpolation='nearest')
        e=abs(h['anchor_tangent']-z)
        im=b.imshow(np.maximum(e,.1),norm=LogNorm(.1,30),cmap=hot,interpolation='nearest')
        a.set_xlabel('%s   %.0f%%'%(names[s],100*sel.sum()/valid.sum()),weight='bold',fontsize=11)
        b.set_xlabel('整面 P95   %.2f mm'%np.nanpercentile(e,95),fontsize=10.5,color=subtle)
        clean(a);clean(b)
    fig.text(.023,.042,'支持条件为 80 像素内至少三盏不同灯的预测距局部中位数不超过 1 mm。',fontsize=10,color=subtle)
    cax=fig.add_axes([.56,.082,.40,.019])
    cb=fig.colorbar(im,cax=cax,orientation='horizontal')
    cb.set_ticks([.1,.3,1,3,10,30],labels=['≤0.1','0.3','1','3','10','≥30 mm'])
    cb.minorticks_off();cb.outline.set_visible(False);cb.ax.tick_params(length=0,pad=4,labelsize=10,colors=subtle)
    store(fig,'support')
if __name__=='__main__':
    support_map();chart()
