"""Re-decode every six-exposure sequence from the detector. Unchanged 07 spot algorithm.
The four common pilot exposures are identified by their bank IDs (1,2,6,10);
two new masks occupy slots 4 and 8 internally, then lamp IDs are mapped to the panel bank.
"""
from spots import *
import estimate,re,json,hashlib
from design import native
from scipy import ndimage
KINDS=['fixed','rgb_slope','geometry','priority']
def extract(d,index):
    name='LED%03d'%index
    p=d/'camera'/name
    m=native.Xmp(p/'Entrance.xmp')
    assert (m.w,m.h)==(1184,1184)
    s=np.stack(list(m.planes(False))).astype(float)
    cnt=np.frombuffer(m.section('SensorGeometryMap.pixelNumberMap'),'<i4',offset=32).reshape(m.h,m.w)
    r=native.report(p,True)
    assert cnt.sum()==int(re.search(r'Number of integrated rays:\s*(\d+)',m.comments)[1])
    assert np.all(np.linalg.norm(s[1:],axis=0)<=s[0]*(1+2.e-5))
    assert abs(s[0].sum()*1e-6-r['flux_html_W'])<=r['flux_html_W']*1e-5
    total=json.loads((d/'input1'/(name+'.json')).read_text())['unique_samples']
    ratio=s[0]*(total*1e-6)
    labels,n=ndimage.label((ratio>.007)&(ratio<.155),structure=np.ones((3,3)))
    y,x=np.where(labels)
    label=labels[y,x]
    wt=lambda v:np.bincount(label,weights=v,minlength=n+1)[1:]
    I,Q,U,V=[wt(a[y,x]) for a in s]
    u=wt((x+632)*s[0,y,x])/I;v=wt((y+432)*s[0,y,x])/I
    hits=wt(cnt[y,x])
    return np.c_[u*0,u,v,I,Q/I,U/I,hits,V/I],dict(shape=d.name,job=index,received=cnt.sum(),blobs=n,
        emitted=r['emitted'],errors=r['errors'],flux=r['flux_html_W'])
def measured(blobs,ids):
    a=blobs[blobs[:,6]>=12]
    mapping=np.arange(300).reshape(10,30)
    for i,l in zip(FIXED,ids):mapping[i-1]=np.array(l)-1
    assert len(np.unique(mapping[np.array(PILOT+FIXED)-1]))==180
    previous=estimate.L
    try:
        estimate.L=LIGHTPOS[mapping]
        hypotheses=measure.candidates(a[:,:7])
    finally:estimate.L=previous
    hypotheses[:,7]=mapping.ravel()[hypotheses[:,7].astype(int)]
    b=measure.resolve(hypotheses,None,None)
    z=(b[:,10:13]-C)@(-Z)
    dup=(b[:,7,None]==b[None,:,7])&(np.linalg.norm(b[:,None,1:3]-b[None,:,1:3],axis=-1)<110)
    b=b[~(dup&(z[:,None]>z[None,:]+1)).any(1)]
    assert len(b)>=10
    return Geometry(b,np.ones(len(b)))
def main():
    logs=[]
    with (OUT/'jobs.csv').open(encoding='utf-8-sig') as f:jobs=list(csv.DictReader(f))
    for s in MORE:
        src=OUT/'native'/s
        info=json.loads((src/'done.json').read_text())
        assert hashlib.sha256((OUT/'spots.csv').read_bytes()).hexdigest()==info['spots_sha256']
        det={}
        for i in info['lights']:
            det[i],j=extract(src,int(i))
            logs.append(j)
        old=np.loadtxt(SRC/'points'/s/'blobs.csv',delimiter=',',skiprows=1,ndmin=2)
        # Positive control: repeat original readout on the first available pilot.
        check,_=extract(SRC/'native'/s,1)
        assert np.allclose(check,old[old[:,0]==0])
        for m in IMAGES:
            for method in KINDS:
                a=old[np.isin(old[:,0]+1,PILOT)]
                ids=[]
                for f,slot in zip([5,6],FIXED):
                    if method=='fixed':
                        new=old[old[:,0]+1==slot]
                        lamps=list(range((slot-1)*30+1,slot*30+1))
                    else:
                        idx,=[r['job'] for r in jobs if (r['shape'],r['mode'],r['strategy'],int(r['exposure']))==(s,m,method,f)]
                        new=det[idx].copy();new[:,0]=slot-1
                        lamps=info['lights'][idx]
                    a=np.vstack([a,new])
                    ids.append(lamps)
                g=measured(a,ids)
                if method=='fixed':
                    original=decode(s,PILOT+FIXED)
                    assert np.allclose(g.a,original.a)
                ok=gate(g,image_depth(s,m))
                z,conf=project(g,ok)
                assert z is not None
                folder=OUT/'recovered'/s;folder.mkdir(exist_ok=True,parents=True)
                np.savez_compressed(folder/(m+'_'+method+'.npz'),z=z,conf=conf,accepted=ok,obs=g.a)
        print(s,len(det),flush=True)
    save(OUT/'direct.csv',logs)
if __name__=='__main__':main()
