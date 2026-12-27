from poses10 import *
import numpy as np
import cv2,base64
def b64(data):
    return base64.b64encode(data).decode('ascii')
def layer(xyz,v,error,kept):
    flags=np.select([~np.isfinite(error),abs(error)>5,abs(error)>1],[3,2,1],default=0)
    data=np.c_[np.rint(xyz*100),v,flags,kept]
    assert np.max(abs(data))<32767
    return b64(data.astype('<i2').tobytes())
def cached():
    im=cv2.imread(str(PREV/'rgb_speos'/'bunny2'/'grid.png'))
    da=np.load(PREV/'raw_speos'/'bunny2'/'grid_da.npy')
    lo,hi=np.percentile(da,[.5,99.5])
    gray=np.clip(255*(da-lo)/(hi-lo),0,255).astype(np.uint8)
    thumb=lambda x:cv2.resize(x,(260,260),interpolation=cv2.INTER_AREA)
    return b64(cv2.imencode('.png',np.hstack([thumb(im),thumb(cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR))]))[1])
def extent(x):
    r=np.maximum(abs(x[:,1]-1.5),np.hypot(x[:,0],x[:,2]))
    return int(np.ceil(2*r.max()+3))
if __name__=='__main__':
    data=np.load(ROOT/'clouds'/'merged.npz')
    score=np.load(ROOT/'scores'/'audit.npz')
    xyz,v,ok,patch,pv=(data[k] for k in ['xyz','view','keep','patch','pview'])
    text=(ROOT/'viewer.template.html').read_text(encoding='utf8')
    raw,fit=extent(np.vstack([xyz,patch])),extent(np.vstack([xyz[ok],patch]))
    print('Field size mm',raw,fit)
    for k,val in dict(PRIOR=cached(),ANCHOR=layer(xyz,v,score['ae'],ok),
        SURFACE=layer(patch,pv,score['pe'],np.ones(len(pv))),RAW=raw,FIT=fit).items():
        text=text.replace('@@'+k+'@@',str(val))
    assert '@@' not in text
    (ROOT/'viewer.html').write_text(text,encoding='utf8')
