"""Same fixed evaluation region for all scan sets. Geometry is only used here for scoring."""
from baseline import *
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
D=HERE/'above';D.mkdir(exist_ok=True)
def underside():
    # Tag downward-facing faces connected to the foot contact at the lowest GT vertex.
    bottom=np.argmin((model['v']-O)@A[1])
    ids=model['t']
    m=normals.mean(1)
    down=m[:,1]<-np.sqrt(.5)*norm(m)
    t=ids[down]
    graph=coo_matrix((np.ones(t.size),(t.ravel(),np.roll(t,1,axis=1).ravel())),shape=(len(model['v']),)*2)
    _,label=connected_components(graph,directed=False)
    base=down&(label[ids[:,0]]==label[bottom])
    assert base.sum()>0 and np.all(label[ids[base]]==label[bottom])
    return base
def evaluate(repeat=False):
    tag='_repeat' if repeat else ''
    d=np.load(HERE/('comparison'+tag+'.npz'))
    a=np.load(HERE/'combined.npz')
    base=underside()
    low=gt[base];top=low[:,:,1].max()
    print('underside faces, area, highest y:',base.sum(),area(low).sum()/area(gt).sum(),top)
    p,j,b=sample(gt,len(d['p']),SEED+int(repeat))
    assert np.array_equal(p,d['p'])
    ok=~base[j]
    match=Nearest(low)
    def onbase(x,dist):
        cand=np.flatnonzero(x[:,1]-top<=dist+1e-7)
        res=np.zeros(len(x),bool)
        res[cand]=match(x[cand],dist[cand]+.000001)<=dist[cand]+1.e-8
        return res
    # Only horizontal, then add upper oblique and top views. No negative-elevation data.
    q=d['q'][:300000];out=d['out'][:len(q)];w=d['weights'][:len(q)]
    faceok=~onbase(q,out)
    rows=[]
    for stage in (12,13,14):
        gap=d['gap'][stage-12]
        k=faceok&(np.arange(len(q))<(200000+50000*(stage-12)))
        gtgap=gap[ok];e=out[k];weight=w[k]
        rs=[row(stage,'gt_to_output',gtgap),row(stage,'output_to_gt',e,weight),
            row(stage,'equal_directions',np.r_[e,gtgap],np.r_[weight/weight.sum(),np.full(len(gtgap),1/len(gtgap))]),
            row(stage,'up_only',gap[d['n'][:,1]>np.sqrt(.5)]),
            row(stage,'side_only',gap[abs(d['n'][:,1])<=np.sqrt(.5)]),
            row(stage,'up_and_side',gap[d['n'][:,1]>=-np.sqrt(.5)])]
        rows.extend(rs)
        print(stage, [(r['region'],*[round(float(r[c]),4) for c in ('mean','p95','within1')]) for r in rs[:4]],flush=True)
    save('above/metrics'+tag+'.csv',rows)
    if not repeat:
        use=a['pview']<14
        v=a['patch'][use];err=d['vertex'][use]
        vertexok=~onbase(v,err)
        assert (a['pview'][use]==13).any()
        assert abs(np.max(err[vertexok])-np.max(err))<1.e-6
        np.savez_compressed(D/'masks.npz',gt=ok,vertex=vertexok,area=faceok,excluded=base)
        print('included',ok.sum(),'of',len(ok),'output area included',w[faceok].sum()/w.sum(),'vertex',vertexok.sum(),len(vertexok))
if __name__=='__main__':
    evaluate()
    evaluate(True)
