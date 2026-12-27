"""Additional six scenes for fresh testing of a rule motivated by the first holdout.
The 08 primary code, predictions and reference roles remain unchanged.
"""
from inventory import *
import numpy as np
import shutil,time
MORE=['ring2','jump2','bunny2','ripple2','heart','gourd']
names.update(dict(zip(MORE,['斜置窄环','高台阶','转姿小兔','转姿波纹板','心形块','葫芦形块'])))
EXT=BASE/'confirmation'
def blended(key):
    from scipy.ndimage import map_coordinates
    from skimage.measure import marching_cubes
    from capture import tr,unit
    from capture import X,Y,Z,O
    step=.47
    x,y,z=np.ogrid[-43:43:step,-43:43:step,-26:26:step]
    def ell(cx,cy,cz,rx,ry,rz,tilt):
        sn=np.sin(np.deg2rad(tilt));cs=np.cos(np.deg2rad(tilt))
        u=x-cx;v=y-cy
        return (np.sqrt(((u*cs+v*sn)/rx)**2+((v*cs-u*sn)/ry)**2+((z-cz)/rz)**2)-1)*min(rx,ry,rz)
    if key=='heart':
        d=ell(-11,2,0,18,33,13,33);other=[((11,2,0,18,33,13,-33),5),((0,-20,0,9,13,8,0),3)]
    else:
        d=ell(-14,-2,0,20,22,18,-15);other=[((16,3,0,15,16,12,2),4),
            ((1,0,0,17,9,9,6),3),((31,5,0,6,5,4,-15),1.8)]
    for spec,k in other:
        b=ell(*spec);d=np.minimum(d,b)-.25/k*np.maximum(0,k-abs(d-b))**2
    v,t,_,_=marching_cubes(d,0,allow_degenerate=False)
    r=np.stack([X,Y,Z])
    n=unit(np.stack([map_coordinates(g,v.T,order=1) for g in np.gradient(d)],1))
    obj=tr.Body.__new__(tr.Body)
    obj.v=O+([-43,-43,-26]+v.astype(float)*step)@r
    obj.t=t;obj.n=n@r
    return obj
def setup():
    import new_scenes as ns
    ns.poses.update({
      'ring2':('ring',(1.06,.83,.9),(29,10,-27),(-2,4,4)),
      'jump2':('step',(.77,.8,1.45),(-3,5,21),(2,1,-4)),
      'bunny2':('bunny',(.96,.96,.96),(12,-28,3),(-3,2,8)),
      'ripple2':('ripple',(.9,.9,1.25),(8,-7,-10),(-4,-1,-4)),
      'heart':('heart',(1.,1.,1.),(4,17,-5),(4,0,-3)),
      'gourd':('gourd',(1.,1.,1.),(5,13,-20),(0,1,4))
    })
    ns.original_backup=ns.original
    ns.original=lambda key:blended(key) if key in ('heart','gourd') else ns.original_backup(key)
    return ns
def speos():
    import direct,spectral
    direct.base=spectral.base=BASE
    for s in MORE:
        direct.start=time.monotonic()
        direct.run(s)
    for m in ['plain','grid']:
        spectral.solve(BASE/'spectral_cpu'/m,m=='grid',MORE,False)
def decode():
    import measure,cv2,native
    from prepare08 import output
    import csv
    measure.base=BASE
    log=['object,frame,status,emitted,received,blobs,errors,flux_W'.split(',')]
    out=EXT/'rgb_speos'
    info=[]
    for s in MORE:
        log.extend(measure.record(BASE/'native'/s))
        for m in LIGHTS[:2]:
            d=BASE/'spectral_cpu'/m/s
            spec=native.Xmp(d/'Radiance.xmp')
            rgb=np.stack(list(spec.planes(True))[::-1],-1)[::-1]
            report=native.report(d,False)
            assert np.all(rgb.mean((0,1))>.005) and report['passes']==64 and report['engine']=='CPU'
            info.append(dict(object=s,mode=m,**report))
            c=np.clip(rgb,0,1)
            bgr=np.round(255*np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)).astype('uint8')[:,:,::-1]
            (out/s).mkdir(exist_ok=True,parents=True)
            assert cv2.imwrite(str(out/s/(m+'.png')),bgr)
    output(EXT/'direct.csv',log)
    with (EXT/'inverse.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=info[0].keys());w.writeheader();w.writerows(info)
def infer(mode):
    import frozen,json
    frozen.root=EXT
    source,dest=('passive','raw') if mode=='passive' else ('rgb_speos','raw_speos')
    frozen.run('da',source,dest)
    log=json.loads((EXT/dest/'da.json').read_text())
    old=json.loads((OLD/dest/'da.json').read_text())
    assert log['after']==log['before']==old['after'] and log['weight']==old['weight']
    for d in [source,dest]:
        for s in MORE:
            (BASE/d/s).mkdir(exist_ok=True,parents=True)
            for f in (EXT/d/s).glob('*'):
                if f.suffix in ('.npy','.png'):shutil.copyfile(f,BASE/d/s/f.name)
if __name__=='__main__':
    mode=sys.argv[1]
    EXT.mkdir(exist_ok=True)
    if mode=='speos':speos()
    elif mode=='decode':
        import measure
        decode();infer(mode)
    else:
        ns=setup()
        if mode in ['inspect','emit','passive']:
            import emit
            emit.BASE=BASE;ns.cap.BASE=EXT
            ns.cap.sample=emit.sample=ns.sample
            for s in sys.argv[2:] or MORE:
                if mode=='inspect': print(s,len(ns.sample(s).t),flush=True)
                elif mode=='emit' and not (BASE/'native'/s/'done.json').exists():emit.active(s)
                elif mode=='passive' and not (EXT/'score_only'/(s+'.npz')).exists():ns.cap.passive(s)
            if mode=='passive':infer(mode)
        elif mode=='predict':
            import predict08
            for s in MORE:predict08.run(s,LIGHTS)
        elif mode=='score':
            import score08,report_tables
            score08.measure('confirmation',MORE);report_tables.build('confirmation')
