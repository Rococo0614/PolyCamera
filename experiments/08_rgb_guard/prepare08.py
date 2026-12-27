"""Prepare the new observations through the frozen 07 routines."""
from inventory import *
import numpy as np,json,csv,hashlib,cv2,shutil
def output(dst,rows):
    with dst.open('w',newline='') as f:
        w=csv.writer(f);w.writerows(rows)
def receive():
    import measure
    measure.base=BASE
    log=['object,frame,status,emitted,received,blobs,errors,flux_W'.split(',')]
    for obj in HOLD:
        log.extend(measure.record(BASE/'native'/obj))
    output(BASE/'points/log.csv',log)
def convert():
    sys.path.insert(0,str(BASE.parents[1]/'PolyCamera100'))
    import native
    out=BASE/'rgb_speos';out.mkdir(exist_ok=True)
    log=[]
    for mode in ['plain','grid']:
        # The matching empty images are only used for the PLY silhouette.
        shutil.copyfile(OLD/'rgb_speos'/(mode+'_empty.png'),out/(mode+'_empty.png'))
        for obj in HOLD:
            d=BASE/'spectral_cpu'/mode/obj
            m=native.Xmp(d/'Radiance.xmp')
            rgb=np.stack(list(m.planes(True))[::-1],-1)[::-1]
            info=native.report(d,False)
            assert np.all(rgb.mean((0,1))>.005) and info['passes']==64 and info['engine']=='CPU'
            log.append(dict(object=obj,mode=mode,**info))
            c=np.clip(rgb,0.,1.)
            bgr=np.round(255*np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)).astype('uint8')[:,:,::-1]
            (out/obj).mkdir(exist_ok=True)
            assert cv2.imwrite(str(out/obj/(mode+'.png')),bgr)
    with (out/'jobs.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=log[0].keys());w.writeheader();w.writerows(log)
def da(s):
    import frozen
    frozen.root=BASE
    src,dst=('passive','raw') if s=='passive' else ('rgb_speos','raw_speos')
    assert len(list((BASE/src).glob('*/*.png')))==len(HOLD)*(3 if s=='passive' else 2)
    frozen.run('da',src,dst)
    meta=json.loads((BASE/dst/'da.json').read_text())
    old=json.loads((OLD/dst/'da.json').read_text())
    assert meta['before']==meta['after']==old['after'] and meta['weight']==old['weight']
    print('Matched original frozen network, before and after',len(meta['inputs']),meta['after'])
if __name__=='__main__':
    for mode in sys.argv[1:]:
        if mode=='receive':receive()
        elif mode=='spectral':convert();da(mode)
        elif mode=='passive':da(mode)
        else:raise ValueError(mode)
