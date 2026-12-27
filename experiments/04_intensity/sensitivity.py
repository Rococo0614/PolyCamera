"""Synthetic robustness checks, separate from the unperturbed outputs."""
from check import *
def blur(data):
    uvf=data['xyf'];st=data['st']
    # Normalized 5x5 Gaussian PSF, 0.5 pixel standard deviation.
    x,y=np.mgrid[-2:3,-2:3].reshape(2,-1)
    ker=np.exp(-.5*(x*x+y*y)/.5**2);ker/=ker.sum()
    pos=(uvf[:,None,:]+np.c_[x,y,x*0]).reshape(-1,3)
    key,inv=np.unique(pos,axis=0,return_inverse=True)
    vals=np.zeros((len(key),3))
    np.add.at(vals,inv,(st[:,None,:]*ker[None,:,None]).reshape(-1,3))
    keep=vals[:,0]>.001
    return dict(xyf=key[keep],st=vals[keep],wide=ndi.gaussian_filter(data['wide'],.5),lo=data['lo'])
def main():
    out=[]
    for s in SHAPES:
        a=dict(np.load(D/s/'camera.npz'))
        ref=Ref(s)
        for tag,cam,noise,count in [('noise',a,.01,10),('gain+4%',dict(a,st=a['st']*1.04),0,1),('psf0.5',blur(a),0,1)]:
            for rep in range(count):
                for mode,r,_ in evaluate_frame(cam,noise,rep+380):
                    if mode in ('raw','intensity_resolve','intensity_fused','raw_resolve','raw_fused'):
                        stat,_=ref.score(r)
                        out.append(dict(name=s,condition=tag,rep=rep,mode=mode,**stat))
        write(D/'stress.csv',out)
        for tag in ('noise','gain+4%','psf0.5'):
            for mode in ('intensity_resolve','intensity_fused','raw_fused'):
                rows=[r for r in out if r['name']==s and r['mode']==mode and r['condition']==tag]
                print(s,tag,mode,np.round([np.mean([r[k] for r in rows]) for k in ('accepted','within1','correct_regions')],2),flush=True)
if __name__=='__main__':main()
