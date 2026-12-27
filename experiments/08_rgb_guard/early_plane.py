"""Mechanism check only, after the edge test. No new validation data.
Use detector S0 and plane consistency before spatial association loses isolated strata.
"""
from edge_rules import *
from types import SimpleNamespace
from report_tables import save
def early(s):
    g=Geometry(*raw_points(s))
    if not g.flat:return None
    a=np.loadtxt(root(s)/'points'/s/'hypotheses.csv',delimiter=',',skiprows=1,ndmin=2)
    samples=np.array([json.loads((root(s)/'native'/s/'input1'/('LED%03d.json'%(i+1))).read_text())['unique_samples'] for i in a[:,0]])
    f,clean,delta,ratio=flat_signal(a,samples)
    normal=normalize(np.median(g.a[:,13:16],axis=0))
    # Keep normal aligned, radiometrically plausible hypotheses, then the closer
    # candidate for a repeated local lamp. Discard unresolved associations.
    ok=(a[:,13:16]@normal>np.cos(np.deg2rad(2)))&(ratio>=.55)&(ratio<=1.45)
    a=a[ok]
    dup=(a[:,7,None]==a[None,:,7])&(np.linalg.norm(a[:,None,1:3]-a[None,:,1:3],axis=-1)<110)
    a=a[~(dup&(a[:,9,None]>a[None,:,9]+1)).any(1)]
    _,inv,n=np.unique(a[:,:3],axis=0,return_inverse=True,return_counts=True)
    a=a[n[inv]==1]
    k=SimpleNamespace(flat=True,p=a[:,1:3],a=a,frame=a[:,0].astype(int),clean=np.ones(len(a),bool))
    fac=layers(k)
    if fac is None:return None
    levels,z,n=fac
    dest=EDGE/'early'/s;dest.mkdir(exist_ok=True,parents=True)
    for m in ['grid','plain']:
        im=cv2.imread(str(from_rgb(s,m)[0]/s/(m+'.png')),0)
        r,l=render(k,fac,im)
        used=a[np.concatenate(levels)]
        np.savez_compressed(dest/(m+'.npz'),edge=r,lines=l,offsets=z,used=used)
    return dest
if __name__=='__main__':
    for s in TRAINLESS+HOLD+MORE+list(POSES):
        if early(s):print(s,flush=True)
