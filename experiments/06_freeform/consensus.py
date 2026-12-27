"""Exploratory native-only local consensus across exposures. Fixed parameters for both objects."""
from native_decode import *
def consensus(b,hmin=1,required=5,radius=30.,degrees=2.):
    a=candidates(b[b[:,6]>=hmin,:7],threshold=degrees)
    seed=np.flatnonzero(a[:,16]==1)
    tree=cKDTree(a[seed,1:3])
    cnt=np.zeros(len(a),int)
    for i,near in enumerate(tree.query_ball_point(a[:,1:3],radius)):
        j=seed[near]
        ok=(norm(a[i,1:3]-a[j,1:3])>1.5)&(a[i,0]!=a[j,0])
        ok&=(a[j,13:16]@a[i,13:16]>np.cos(np.deg2rad(30.)))
        ok&=abs(dot(a[i,10:13]-a[j,10:13],.5*(a[i,13:16]+a[j,13:16])))<=1.
        cnt[i]=len(np.unique(a[j[ok],0]))
    a=a[cnt>=required]
    _,inv,counts=np.unique(a[:,:3],axis=0,return_inverse=True,return_counts=True)
    return a[(counts[inv]==1)&(abs(a[:,1:3]-op.A0).max(1)<80)]
def run(folder):
    for name in 'AB':
        b=np.loadtxt(folder/f'{name}_speos_observed.csv',delimiter=',',skiprows=1)
        for tag,opts in [('votes',{}),('votes4',dict(required=4)),('votes6',dict(required=6)),
                         ('hits4',dict(hmin=4)),('hits8',dict(hmin=8)),('hits16',dict(hmin=16)),('hits32',dict(hmin=32))]:
            out=consensus(b,**opts)
            np.savetxt(folder/f'{name}_native_{tag}.csv',out,delimiter=',',header=cols.replace('pixels','hits'),comments='')
            print(name,tag,len(out),np.round(np.percentile(out[:,9],[5,50,95]),3) if len(out) else '-')
if __name__=='__main__':run(D/sys.argv[1] if len(sys.argv)>1 else D)
