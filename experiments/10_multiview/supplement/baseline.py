from extra import B,HERE,poses,src
from nearest import *
from capture import X,Y,Z,O
import csv
SEED=20261228
N=200000
A=np.stack([X,Y,Z])
model=np.load(src('bunny2')/'part.npz')
gt=((model['v']-O)@A.T)[model['t']]
normals=(model['n']@A.T)[model['t']]
orig=np.load(B/'clouds'/'merged.npz')
horizontal=orig['patch'][orig['tri']]
def row(stage,zone,err,weights=None):
    if weights is None:
        mean=err.mean();med,p95,p99=np.percentile(err,[50,95,99])
        good=(err<=1).mean();bad=(err>5).mean()
    else:
        weights=weights/np.sum(weights)
        order=np.argsort(err);c=np.cumsum(weights[order])
        mean=np.dot(err,weights);med,p95,p99=err[order[np.searchsorted(c,[.5,.95,.99])]]
        good=weights[err<=1].sum();bad=weights[err>5].sum()
    return dict(stage=stage,region=zone,N=len(err),mean=mean,median=med,p95=p95,p99=p99,
        within1=good,over5=bad,maximum=err.max())
def save(file,rows):
    with (HERE/file).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def reference(k,seed):
    p,f,w=sample(gt,k,seed)
    n=np.einsum('ijk,ij->ik',normals[f],w); n/=norm(n)[:,None]
    return p,n
def evaluate(k=N,seed=SEED,name='baseline'):
    p,n=reference(k,seed)
    q,j,w=sample(horizontal,k,seed+1)
    match=Nearest(gt)
    out=match(q)
    print(row('level','output_to_gt',out),flush=True)
    gap=Nearest(horizontal)(p)
    print(row('level','gt_to_output',gap),flush=True)
    vertex=match(orig['patch'])
    print(row('level','vertices_to_gt',vertex),flush=True)
    np.savez_compressed(HERE/(name+'.npz'),p=p,n=n,q=q,out=out,gap=gap,vertex=vertex)
if __name__=='__main__':evaluate()
