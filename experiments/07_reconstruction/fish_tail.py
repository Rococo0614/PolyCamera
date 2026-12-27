from surfaces import *
from scipy.ndimage import label
a=np.loadtxt(base/'points/fish/selected.csv',delimiter=',',skiprows=1)
p,z,_,keep=points('fish')
ref=np.loadtxt(base/'scores/fish_errors.csv',delimiter=',',skiprows=1)
assert np.array_equal(keep,ref[:,4].astype(bool))
p,z,a,ref=p[keep],z[keep],a[keep],ref[keep]
e=z-ref[:,3]
m=np.load(base/'surfaces/fish/grid.npz')
gt=np.load(base/'scores/fish.npz')['z']
far=np.isfinite(gt)&(m['dist']>=20)
before=m['da_scale']; after=m['da_plus']
e0=before-gt;e1=after-gt
res=z-sample2(before,p)
d,j=cKDTree(p).query(uv[far],k=10)
weights=1/(64+d**2)
weights/=weights.sum(axis=1,keepdims=True)
def medianidx(res):
    ii=np.argsort(res[j],axis=1)
    cum=np.cumsum(np.take_along_axis(weights,ii,axis=1),axis=1)
    r=np.arange(len(j))
    return j[r,ii[r,np.argmax(cum>=.5,axis=1)]]
ix=medianidx(res)
assert np.allclose(e0[far]+res[ix],e1[far])
p95=np.percentile(abs(e1[far]),95)
tail=abs(e1[far])>=p95
def desc(a):return np.round(np.percentile(a,[0,5,50,95,100]),3)
def detail():
    print('area',far.sum(),p95,'tail',tail.sum(),'num responsible',len(np.unique(ix[tail])))
    print('npix gt',desc(gt[far][tail]),'before',desc(before[far][tail]),'after',desc(after[far][tail]))
    for k,q in dict(before_err=e0[far],after_err=e1[far],correction=res[ix],anchor_error=e[ix],dmin=d[:,0],w_frac=(((e[j]<-40)*weights).sum(1)),count_lt40=(e[j]<-40).sum(1)).items():
        print(k,desc(q[tail]),'count',np.sum(q[tail]<0))
    print('n, n_anchor, npix',[(i,(abs(e)>i).sum(),(abs(e1[far])>i).sum()) for i in [1,3,5,10,20,30,40,50]])
    for i in [1,3,10,40,52]:
        l,num=label(far&(abs(e1)>=i),structure=np.ones((3,3)))
        counts=np.bincount(l.ravel())[1:]
        print(i,num,'largest',np.sort(counts)[::-1][:8])
        if i>=40:
            for f in (np.argsort(counts)[::-1]+1)[:4]:
                y,x=np.where(l==f)
                print('   ',len(y),x.min(),x.max(),y.min(),y.max(),'cent',int(x.mean()),int(y.mean()))
    print('winning anchors')
    c=np.bincount(ix[tail],minlength=len(p))
    for i in np.argsort(c)[::-1][:18]:
        print(i,c[i],int(a[i,7])+1,np.round(p[i],1),np.round([z[i],e[i],res[i],a[i,8],a[i,16]],3))
    q=np.argmin(abs(e1[far]+p95));print('example',uv[far][q],gt[far][q],before[far][q],after[far][q],ix[q])
    print(np.round(np.c_[j[q],a[j[q],7]+1,z[j[q]],e[j[q]],res[j[q]],d[q],weights[q]],3))
if __name__=='__main__':detail()
