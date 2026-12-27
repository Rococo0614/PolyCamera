"""Stokes only. Input is the detector map, frame index, camera and illumination calibration."""
from pathlib import Path
import re,sys,json,csv
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent/'04_intensity'))
from estimate import candidates,resolve,clusters,np,op,C,Z,low_angle
from design import native
from scipy import ndimage
cols='frame0,u,v,S0,q,u_norm,hits,lamp0,residual_deg,range_mm,X,Y,Z,nX,nY,nZ,angle_candidates'
def record(d):
    log=[];blobs=[]
    for i in range(10):
        fr=f'LED{i+1:03}';folder=d/'camera'/fr
        if (d/'input1'/(fr+'.empty')).exists():
            log.append([d.name,i+1,'no_launch',0,0,0,0,0])
            continue
        m=native.Xmp(folder/'Entrance.xmp')
        assert (m.w,m.h)==(1184,1184)
        s=np.stack(list(m.planes(False))).astype(float)
        cnt=np.frombuffer(m.section('SensorGeometryMap.pixelNumberMap'),'<i4',offset=32).reshape(m.h,m.w)
        r=native.report(folder,True)
        assert cnt.sum()==int(re.search(r'Number of integrated rays:\s*(\d+)',m.comments)[1])
        assert np.all(np.linalg.norm(s[1:],axis=0)<=s[0]*(1+2.e-5))
        assert abs(s[0].sum()*1e-6-r['flux_html_W'])<=r['flux_html_W']*1e-5
        # Suppress high-throughput paths incompatible with one reflected sample per pixel.
        total=json.loads((d/'input1'/(fr+'.json')).read_text())['unique_samples']
        ratio=s[0]*(total*1e-6)
        labels,n=ndimage.label((ratio>.007)&(ratio<.155),structure=np.ones((3,3)))
        y,x=np.where(labels)
        label=labels[y,x]
        wt=lambda v:np.bincount(label,weights=v,minlength=n+1)[1:]
        I,Q,U,V=[wt(a[y,x]) for a in s]
        u=wt((x+632)*s[0,y,x])/I;v=wt((y+432)*s[0,y,x])/I
        hits=wt(cnt[y,x])
        blobs.extend(np.c_[u*0+i,u,v,I,Q/I,U/I,hits,V/I])
        log.append([d.name,i+1,'solved',r['emitted'],cnt.sum(),n,r['errors'],r['flux_html_W']])
    observed=np.array(blobs).reshape(-1,8)
    # Fixed for all shapes. No access to per-ray paths, labels, shape, normals or RGB.
    a=candidates(observed[observed[:,6]>=12,:7])
    b=resolve(a,None,None)
    out=base/'points'/d.name;out.mkdir(exist_ok=True,parents=True)
    np.savetxt(out/'blobs.csv',observed,delimiter=',',header=cols.split(',lamp')[0]+',v_norm',comments='')
    for fn,m in [('hypotheses',a),('selected',b)]:
        np.savetxt(out/(fn+'.csv'),m,delimiter=',',header=cols,comments='')
    print(d.name,len(observed),len(a),len(b),np.percentile((b[:,10:13]-C)@(-Z),[0,5,50,95,100]) if len(b) else None,flush=True)
    return log
if __name__=='__main__':
    log=[]
    for d in sorted((base/'native').iterdir()):log.extend(record(d))
    with (base/'points'/'log.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow('object,frame,status,emitted,received,blobs,errors,flux_W'.split(','));w.writerows(log)
