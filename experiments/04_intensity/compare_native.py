"""S0 pixel support control; no native lamp labels, phase or depth claims."""
from common import *
from design import native
from matplotlib import pyplot as plt
def compare(base):
    logs=[]
    fig,axes=plt.subplots(1,5,figsize=(14,3.7))
    plt.rcParams['font.family']=['Microsoft YaHei','DejaVu Sans']
    for a,name,title in zip(axes,SHAPES,['球体','平板','圆柱','三级阶梯','自由曲面']):
        p=(base/name if name!='sphere' else OLD/'native/thirty')/'LED001'
        if not (p/'Radiance.xmp').exists():continue
        info,_=native.detect(p)
        im=list(native.Xmp(p/'Radiance.xmp').planes(True))[1][::-1]
        iq=np.c_[np.nonzero(im>0)[1]+632,np.nonzero(im>0)[0]+432]
        front=np.load(D/name/'reference.npz')['truth']
        q=front[(front[:,2]<30)&(front[:,3]==0)]
        lamps=np.unique(q[:,2])
        dist=cKDTree(iq).query(q[:,:2])[0]
        passed=np.unique(q[dist<=2,2])
        region=np.load(D/name/'camera.npz')['xyf']
        xy=region[region[:,2]==0,:2]
        hit=cKDTree(iq).query(xy)[0]<=2
        inverse=cKDTree(xy).query(iq)[0]<=2
        intensity=im[im>0].astype(float)
        frac=intensity[~inverse].sum()/intensity.sum()
        strong=intensity>=.10*intensity.max()
        logs.append(dict(name=name,front_sites=len(lamps),nearby_sites=len(passed),
            unmatched_signal_fraction=frac,strong_px=int(strong.sum()),strong_outside=int((strong&~inverse).sum()),
            predicted_active=len(xy),matched2=int(hit.sum()),speos_active=len(iq),speos_unmatched2=int((~inverse).sum()),**info))
        print(logs[-1])
        a.set_aspect('equal');a.set_xlim(-600,600);a.set_ylim(600,-600);a.set_facecolor('#eef4f6')
        a.set_xticks([]);a.set_yticks([])
        for b in a.spines.values():b.set_visible(False)
        a.scatter(*(iq[~inverse]-op.A0).T,c='#c24b25',s=2.0,edgecolors='none',alpha=.55)
        a.scatter(*(iq[inverse]-op.A0).T,c='#06796c',s=4,edgecolors='none')
        a.set_title(title+'    '+format(100*frac,'.1f')+'%',fontfamily='Microsoft YaHei',fontsize=12)
    write(D/'speos_comparison.csv',logs)
    fig.subplots_adjust(top=.82,bottom=.17,left=.02,right=.98,wspace=.05)
    fig.text(.02,.91,'首帧 Speos 成像  /  简化模型未解释位置的辐亮度占比',size=16,color='#13344c',weight='bold')
    fig.text(.02,.062,'绿色为距独立模型亮斑不超过 2 px 的原生像素，橙色为其他原生信号。模型包含前反射和一次内部反射，位置靠近不等于已识别光路。',size=11,color='#4b677c')
    fig.savefig(D/'speos.png',dpi=155)
if __name__=='__main__':compare(HERE/'native')
