"""Additional diagnostic. Fixed-offset comparisons on the two native backgrounds."""
from evaluate import *
def compare(z,da,delta):
    first,second=[],[]
    for axis in range(2):
        a,b=(np.moveaxis(arr,axis,0) for arr in (z,da))
        dz=a[delta:]-a[:-delta];dr=b[delta:]-b[:-delta]
        ok=abs(dz)>=1
        first.append(dz[ok]);second.append(dr[ok])
    dz=np.concatenate(first);dr=np.concatenate(second)
    return len(dz),np.mean((dr*dz<0)+.5*(dr==0)) if len(dz) else np.nan
if __name__=='__main__':
    rows=[]
    for s in names:
        z=np.load(base/'score_only'/(s+'.npz'))['z']
        v,u=np.indices(z.shape);r=np.hypot(v-295.5,u-295.5)
        for key in cases:
            da=np.load(locations(key)[1]/s/(key+'_da.npy')).astype(float)
            row=dict(shape=s,light=key)
            ok=np.isfinite(z)
            row['central_rho']=corr(r[ok],z[ok])
            for delta in [16,48]:
                n,acc=compare(z,da,delta)
                row[f'n_{delta}']=n;row[f'accuracy_{delta}']=acc
                row[f'center_{delta}']=compare(z,-r,delta)[1]
            rows.append(row)
    save('detail',rows)
