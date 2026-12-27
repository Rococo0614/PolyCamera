"""Post-hoc scoring only. Predictions are frozen and hashed before accessing mesh truth."""
from inventory import *
import csv,json,hashlib
from datetime import datetime,timezone
import numpy as np
from surfaces import uv,W,C,X,Y,Z,V,op
from evaluate import ref
from new_scenes import sample,poses,original,axes,O,Rotation
dest=BASE/'scores'
methods=['tangent','global_rgb','local','post10','fade_only','fade_post','median_guard','pre10','guard10','guard5','guard15','hybrid']
selectors=['original','median10','rgb5','rgb10','rgb15','hybrid']
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def save(p,rows):
    if not rows:return
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
def seal(group,names):
    folder=dest/group;folder.mkdir(exist_ok=True,parents=True)
    lock=folder/'provenance.json'
    files=[BASE/k for k in ['PROTOCOL.md','rules08.py','predict08.py','inventory.py','score08.py','new_scenes.py','solve08.py','prepare08.py']]
    for s in names:
        files+=[root(s)/'points'/s/'selected.csv']
        for key in LIGHTS:
            files.extend([BASE/'predictions'/s/(key+ext) for ext in ['.npz','.csv']])
            files.append(from_rgb(s,key)[1]/s/(key+'_da.npy'))
    hashes={p.relative_to(BASE.parent).as_posix():sha(p) for p in files}
    if lock.exists():
        assert hashes==json.loads(lock.read_text())['hashes'],'Locked inputs or algorithm changed'
    else:
        lock.write_text(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),hashes=hashes),indent=2))
def safe(a):
    return np.mean(a) if len(a) else np.nan
def fraction(n,d):
    return n/d if d else np.nan
def stats(d):
    v=np.abs(d);v=v[np.isfinite(v)]
    nt=len(v)
    if nt:med,p95,p99,maximum=np.percentile(v,[50,95,99,100])
    else:med=p95=p99=maximum=np.nan
    return dict(n=nt,med=med,p95=p95,p99=p99,mae=safe(v),maximum=maximum,good01=int((v<=.1).sum()),good1=int((v<=1.).sum()),
                bad10=int((v>10).sum()),bad20=int((v>20).sum()),within1=safe(v<=1.),over10=safe(v>10.))
def point_eval(pts,refz):
    ray=op.sight(np.c_[pts['u'],pts['v']])
    diff=pts['range_mm']-refz/(ray@(-Z))
    hit=np.isfinite(diff)
    good=(abs(diff)<=1)&hit
    bad=(abs(diff)>10)&hit
    for method in selectors:
        accept=pts[method].astype(bool)
        yield dict(method=method,initial=len(hit),initial_good=int(good.sum()),initial_bad=int(bad.sum()),
            accepted=int(accept.sum()),misses=int((accept&~hit).sum()),rejected_good=int((good&~accept).sum()),
            removed_bad=int((bad&~accept).sum()),retention=fraction((good&accept).sum(),good.sum()),
            rejected_bad_fraction=fraction((bad&~accept).sum(),bad.sum()),unique_lamps=len(np.unique(pts['lamp'][accept])),
            **stats(diff[accept]))
def differential(z,pred):
    diffs=[];signs=[]
    for ax in [0,1]:
        t=np.moveaxis(z,ax,0)
        r=np.moveaxis(pred,ax,0)
        dt=t[8:]-t[:-8];dr=r[8:]-r[:-8]
        valid=np.isfinite(dt);sel=valid&(abs(dt)>=1.)
        diffs.extend([abs(dt[valid]-dr[valid])]);signs.extend([(dt[sel]*dr[sel]>0)])
    a=np.concatenate(diffs)
    return dict(pair_med=np.median(a),pair_p95=np.percentile(a,95),pair_order=safe(np.concatenate(signs)))
def plateaus(s,z,pred):
    if s not in ['step','tiltstep']:return None
    axis=Z;h=8.;origin=O
    if s=='tiltstep':
        _,scale,angle,pos=poses[s]
        axis=Rotation.from_euler('xyz',angle,degrees=True).as_matrix()[:,2]@axes
        h=scale[2]*8;origin=O+np.array(pos)@axes
    f=(V@axes)@axis
    d=(C-origin)@axis
    true=d+f*z;estimate=d+f*pred
    levels=[];full=[]
    for k in range(3):
        keep=abs(true-h*k)<.01
        values=estimate[keep]
        levels.append(np.median(values));full.append(np.mean(abs(values-h*k)<=1))
    return dict(step_mm=h,first=levels[0],second=levels[1],third=levels[2],jump1=levels[1]-levels[0],
                jump2=levels[2]-levels[1],jump_mae=float(np.mean(abs(np.diff(levels)-h))),
                first_ok=full[0],second_ok=full[1],third_ok=full[2])
def measure(group,names):
    seal(group,names)
    out=dest/group
    dense=[];points=[];steps=[];shape=[]
    for s in names:
        body=original(s) if group=='development' else sample(s)
        z,n=ref(body,uv)
        valid=np.isfinite(z)
        assert valid.any()
        np.savez_compressed(out/(s+'.npz'),z=z,n=n)
        for light in LIGHTS:
            key=dict(group=group,shape=s,mode=light,source='speos' if light in LIGHTS[:2] else 'ideal')
            folder=BASE/'predictions'/s
            pts=np.genfromtxt(folder/(light+'.csv'),delimiter=',',names=True,ndmin=1)
            if light==LIGHTS[0]:
                p0=np.c_[pts['u'],pts['v']]
                refz,_=ref(body,p0)
                np.savetxt(out/(s+'_anchors.csv'),np.c_[p0,refz,pts['z']-refz,(pts['z']-refz)/(op.sight(p0)@(-Z))],
                           header='u,v,reference_z,signed_z_error,signed_range_error',delimiter=',',comments='')
            else:assert np.allclose(np.c_[pts['u'],pts['v']],p0)
            for row in point_eval(pts,refz):points.append({**key,**row})
            d=dict(np.load(folder/(light+'.npz')))
            regions=dict(all=valid,far=valid&(d['dist']>=20),near=valid&(d['dist']<20),
                        supported=valid&d['supported'],unsupported=valid&~d['supported'])
            for k in methods:
                a=d[k]
                assert np.isfinite(a).all()
                for zone,mask in regions.items():
                    dense.append({**key,'method':k,'zone':zone,'denominator':int(valid.sum()),
                                  'coverage':mask.sum()/valid.sum(),**stats((a-z)[mask])})
                delta=differential(z,a)
                step=plateaus(s,z,a)
                if step is not None:steps.append({**key,'method':k,**step})
                shape.append({**key,'method':k,**delta,'flat_trigger':int(d['flat']),'support':regions['supported'].sum()/valid.sum()})
        print(s,'scored',int(valid.sum()),flush=True)
    for filename,rows in dict(points=points,depth=dense,shape=shape,steps=steps).items():save(out/(filename+'.csv'),rows)
if __name__=='__main__':
    for group in sys.argv[1:]:
        measure(group,dict(development=TRAINLESS,holdout=HOLD)[group])
