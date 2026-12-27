"""Match two independently rendered scans without loading any mesh/labels until the audit."""
from recover_patch import *
from native_decode import write
def read(f):return np.loadtxt(f,delimiter=',',skiprows=1,ndmin=2)
def filter_pair(name):
    f=f'{name}_native_votes.csv'
    a=read(D/f);b=read(D/'resample'/f)
    def key(a):return a[:,[1,2,7]]*[1,1,1.e4]
    d,j=cKDTree(key(a)).query(key(b))
    rev=cKDTree(key(b)).query(key(a))[1]
    ok=(d<=2)&(rev[j]==np.arange(len(j)))&(abs(b[:,9]-a[j,9])<=1)
    ans=b[ok]
    # Retain the larger-bundle run measurement as-is. No point is averaged or snapped.
    np.savetxt(D/f'{name}_repeat.csv',ans,delimiter=',',header=cols.replace('pixels','hits'),comments='')
    save_xyz(D/f'{name}_repeat.ply',ans[:,10:13])
    return np.flatnonzero(ok),d[ok],abs(b[ok,9]-a[j[ok],9])
def audit_results(sel):
    sys.path.insert(0,str(ROOT))
    from audit import errors
    lo,m,feat=mask_and_features()
    y,x=np.mgrid[944:1104,1144:1304]
    q=np.c_[x.ravel(),y.ravel()]
    stats=[];full=[]
    for name in 'AB':
        use,disp,repeat=sel[name]
        a=read(D/f'{name}_repeat.csv')
        t=read(D/'resample'/f'{name}_votes_errors.csv')[use]
        assert np.allclose(t[:,5],a[:,9]) and np.allclose(t[:,1],a[:,7]+1)
        np.savetxt(D/f'{name}_repeat_errors.csv',np.c_[t,disp,repeat],delimiter=',',fmt='%.10g',
           header='frame,lamp,u,v,hits,est_mm,ref_mm,err_mm,distance_to_lamp_front_px,matched,good_1mm,shift_px,repeat_difference_mm',comments='')
        stats.append(dict(case=name,n=len(t),lamps=len(np.unique(a[:,7])),source_ok=int(t[:,9].sum()),good01=int(np.sum((t[:,9]==1)&(t[:,7]<=.1))),
                   good1=int(t[:,10].sum()),max_err=t[:,7].max(),median_hits=np.median(a[:,6]),repeat_p95=np.percentile(repeat,95),**errors(t[:,7])))
        ref=np.load(D/f'{name}_votes_patch.npz')['ref']
        pred=interpolate(a,q,feat,lo)
        p0=interpolate(a,op.A0[None],feat,lo)[0]
        np.savez_compressed(D/f'{name}_repeat_patch.npz',ref=ref,nearest=pred[:,0].reshape(160,160),plain=pred[:,1].reshape(160,160),guided=pred[:,2].reshape(160,160))
        save_xyz(D/f'{name}_interpolated.ply',C+op.sight(q)*pred[:,1,None])
        for j,method in ((1,'plain'),(2,'guided')):
            e=abs(pred[:,j]-ref.ravel())
            for zone,mask in [('all',pred[:,0]>=0),('near5',pred[:,0]<=5),('gap30',pred[:,0]>30)]:
                full.append(dict(case=name,method=method,zone=zone,center_est=p0[j],center_nearest_px=p0[0],pixels=mask.sum(),
                  fraction_pct=mask.mean()*100,**errors(e[mask])))
    write(D/'repeat_consistency.csv',stats);write(D/'repeat_surface.csv',full)
    a,b=[read(D/f'{name}_repeat_errors.csv') for name in 'AB']
    i,j=np.where((a[:,None,2:4]==b[None,:,2:4]).all(-1))
    rows=[]
    for m,k in zip(i,j):
        delta=a[m,5]-b[k,5]
        truth=a[m,6]-b[k,6]
        rows.append(dict(u=a[m,2],v=a[m,3],radius_px=norm(a[m,2:4]-op.A0),
              lampA=int(a[m,1]),lampB=int(b[k,1]),rangeA=a[m,5],rangeB=b[k,5],refA=a[m,6],refB=b[k,6],
              measured_difference=delta,true_difference=truth,absolute_error=abs(delta-truth)))
    write(D/'common_pixels.csv',sorted(rows,key=lambda x:x['radius_px']))
if __name__=='__main__':audit_results({name:filter_pair(name) for name in 'AB'})
