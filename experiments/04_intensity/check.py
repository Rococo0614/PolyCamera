"""Ground-truth comparisons only after each reconstruction."""
from common import *
from trace import Body
from estimate import evaluate_frame
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
class Ref:
    def __init__(self,name):
        a=np.load(D/name/'reference.npz')
        self.b=Body(name)
        self.name=name
        f=a['truth']
        f=f[f[:,3]==0,:3]
        x=f[:,:2];lamp=f[:,2]
        p=cKDTree(x).query_pairs(1.45,output_type='ndarray')
        p=p[lamp[p[:,0]]==lamp[p[:,1]]]
        self.ng,self.ids=connected_components(coo_matrix((np.ones(len(p)),p.T),shape=(len(x),len(x))),directed=False)
        self.tree=cKDTree(np.c_[x,1000*lamp])
        self.site=lamp
        self.counts=dict(name=name,visible=int(a['visible']),blocked=int(a['blocked']),available=int(a['available']),
            continuous_pct=float(a['available']/a['visible']*100),sites=len(np.unique(lamp)),regions=self.ng)
    def score(self,rows):
        n=len(rows)
        j,p,_=self.b.cast(C,op.sight(rows[:,1:3]))
        err=np.full(n,np.inf)
        err[j]=abs(norm(p-C)-rows[j,9])
        dist,idx=self.tree.query(np.c_[rows[:,1:3],1000*rows[:,7]])
        same=(dist<=2)&np.isfinite(err)
        good=same&(err<=1)
        result=dict(accepted=n,wrong_source_or_lobe=int((~same).sum()),within01=int(np.sum(same&(err<=.1))),
             within1=int(good.sum()),correct_sites=len(set(rows[good,7])),
             correct_regions=len(set(self.ids[idx[good]])),p50_match=np.median(err[same]) if same.any() else '',
             p95_match=np.percentile(err[same],95) if same.any() else '',bad_fraction=float(1-good.mean()) if n else 0.)
        return result,np.c_[rows[:,1:3],same.astype(int),err,good.astype(int),rows[:,7]]
def main():
    out=[];details=[]
    for s in SHAPES:
        ref=Ref(s);ds=D/s
        for tag,rows,lobes in evaluate_frame(np.load(ds/'camera.npz')):
            persisted=np.loadtxt(ds/(tag+'.csv'),delimiter=',',skiprows=1,ndmin=2)
            assert np.allclose(persisted,rows)
            stats,a=ref.score(rows)
            out.append(dict(**ref.counts,tag=tag,lobes=lobes,**stats))
            np.savetxt(ds/(tag+'_audit.csv'),a,delimiter=',',header='u,v,same,abs_error,good_1mm,lamp0',comments='')
            print(s,tag,len(rows),stats['wrong_source_or_lobe'],stats['within1'],stats['correct_sites'],stats['correct_regions'],
                  np.round([stats['p50_match'],stats['p95_match']],3))
        details.append(ref.counts)
    write(D/'summary.csv',out)
    write(D/'geometry.csv',details)
if __name__=='__main__':main()
