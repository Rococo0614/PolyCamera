"""Speos radiance XMP to RGB. No shape, GT, active or Stokes input."""
from pathlib import Path
import sys,numpy as np,cv2,csv
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parents[1]/'PolyCamera100'))
import native
out=base/'rgb_speos';out.mkdir(exist_ok=True)
log=[]
for mode in ['plain','grid']:
    for name in ['empty','plate','sphere','step','cylinder','free','fish']:
        ok=False
        for job in ['spectral_cpu']:
            d=base/job/mode/name
            if not (d/'Radiance.xmp').exists():continue
            m=native.Xmp(d/'Radiance.xmp')
            rgb=np.stack(list(m.planes(True))[::-1],-1)[::-1]
            info=native.report(d,False)
            valid=bool(np.all(rgb.mean((0,1))>.005))
            log.append(dict(object=name,mode=mode,job=job,valid=valid,**info))
            if not valid:continue
            c=np.clip(rgb,0.,1.)
            bgr=np.round(255*np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)).astype('uint8')[:,:,::-1]
            if name=='empty':dst=out/(mode+'_empty.png')
            else:
                (out/name).mkdir(exist_ok=True)
                dst=out/name/(mode+'.png')
            assert cv2.imwrite(str(dst),bgr)
            print(name,mode,job,info['passes'],flush=True)
            ok=True
            break
        if not ok: print('no signal',name,mode)
with (out/'jobs.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(log[0]));w.writeheader();w.writerows(log)
