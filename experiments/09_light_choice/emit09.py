"""Regroup precomputed individual emission directions. No detector or reference input.
Only read after spots.csv has been fixed. No selection on path type or on returned flux.
"""
from spots import *
from shutil import copyfile
import emit,hashlib,json
def main():
    with (OUT/'spots.csv').open(encoding='utf-8-sig') as f:data=list(csv.DictReader(f))
    summary=[]
    for s in MORE:
        folder=OUT/'native'/s
        dst=folder/'input1';dst.mkdir(parents=True,exist_ok=True)
        src=SRC/'native'/s
        copyfile(src/'part.npz',folder/'part.npz')
        banks={}
        for frame in [3,4,5,7,8,9]:
            fn=src/'input1'/('LED%03d.ray'%frame)
            if not fn.exists():
                assert fn.with_suffix('.empty').exists()
                continue
            meta=json.loads(fn.with_suffix('.json').read_text())
            a=np.fromfile(fn,dtype='<f4',offset=28,count=26*meta['unique_samples']).reshape(-1,2,13)
            assert np.array_equal(a[:,0,:6],a[:,1,:6])
            v=a[:,0,:6].astype(float)
            d,j=cKDTree(LIGHTPOS.reshape(10,30,3)[frame-1]).query(v[:,:3])
            assert max(d)<.5001
            for k in range(30):banks[(frame-1)*30+k+1]=v[j==k]
        groups={}
        for m in IMAGES:
            for kind in ['geometry','priority','rgb_slope']:
                for f in ['5','6']:
                    ids=tuple(int(r['lamp']) for r in data if (r['shape'],r['mode'],r['strategy'],r['exposure'])==(s,m,kind,f))
                    assert len(ids)==len(set(ids))==30
                    i=groups.setdefault(ids,len(groups)+1)
                    summary.append(dict(shape=s,mode=m,strategy=kind,exposure=f,job=i))
        for ids,i in groups.items():
            rays=np.vstack([banks.get(k,np.empty((0,6))) for k in ids])
            fn=dst/f'LED{i:03}.ray'
            if not len(rays):fn.with_suffix('.empty').write_text('no geometrical samples')
            elif not fn.exists():
                repeat=max(24,min(384,800000//len(rays)))
                emit.save_rays(dst,i-1,rays,repeat)
            else:
                meta=json.loads(fn.with_suffix('.json').read_text())
                assert meta['unique_samples']==len(rays)
                old=np.fromfile(fn,dtype='<f4',offset=28,count=26*len(rays)).reshape(-1,2,13)[:,0,:6]
                assert np.array_equal(old,rays)
        (folder/'done.json').write_text(json.dumps({'lights':{i:ids for ids,i in groups.items()},
                 'spots_sha256':hashlib.sha256((OUT/'spots.csv').read_bytes()).hexdigest()}))
        print(s,len(groups),len(list(dst.glob('*.ray'))),flush=True)
    save(OUT/'jobs.csv',summary)
if __name__=='__main__':main()
