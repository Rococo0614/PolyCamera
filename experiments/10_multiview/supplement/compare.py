"""Both sides of the mesh comparison use area measure, never view count as weight."""
from baseline import *
from extra import NEW
import score10
def run(name='baseline',seed=SEED,tag=''):
    base=np.load(HERE/(name+'.npz'))
    merged=np.load(HERE/'combined.npz')
    p,n,q,out,gap,vertex=[base[k] for k in ['p','n','q','out','gap','vertex']]
    patch,pv,f=[merged[k] for k in ['patch','pview','tri']]
    assert np.array_equal(orig['patch'],patch[:len(orig['patch'])])
    assert np.array_equal(orig['tri'],f[:len(orig['tri'])])
    levelarea=area(horizontal).sum()
    masks=dict(whole=np.ones(len(n),bool),side=np.abs(n[:,1])<=np.sqrt(.5),
        up=n[:,1]>np.sqrt(.5),down=n[:,1]<-np.sqrt(.5))
    meas=Nearest(gt)
    tri=patch[f];i=pv[f[:,0]]
    score10.ROOT=HERE
    rows=[];hits=[];contrib=[];checks=[];gapall=[gap];exact=[]
    qlist=[q];states=['12','13','14','15'];perpose=[]
    weights=np.full(len(out),levelarea/len(out))
    oldray=abs(np.load(B/'scores'/'audit.npz')['pe'])
    fullray=oldray.copy()
    def rays(label,h):
        d=abs(h);valid=np.isfinite(d)
        return dict(view=label,N=len(d),no_hit=int((~valid).sum()),mean=np.nanmean(d),p95=np.nanpercentile(d,95),
            within1=np.mean(d<=1),over10=int((d>10).sum()))
    hits.append(rays('level',oldray))
    for j,key in enumerate(states):
        if j:
            s=list(NEW)[j-1]
            k=11+j
            t=tri[i==k]
            ar=area(t).sum()
            xx,_,_=sample(t,50000,seed+j+1)
            er=meas(xx);vx=meas(patch[pv==k]);qlist.append(xx)
            err,h,ok,closure=score10.errors(s);assert closure<1.e-8
            hits.append(rays(s,h));fullray=np.r_[fullray,abs(h)]
            print(s, 'checking omitted areas',flush=True)
            alt=Nearest(t)(p,gap)
            gapall.append(np.minimum(alt,gapall[-1]))
            exact.append(alt)
            perpose.append(dict(pose=s,**row(key,'pose_to_gt',er)))
            for region,mask in masks.items():
                miss=(gap>1)&mask
                contrib.append(dict(pose=s,region=region,base_missing=miss.sum(),
                    recovered_alone=((alt<=1)&miss).sum(),added_in_order=((gapall[-1]<=1)&(gapall[-2]>1)&mask).sum(),
                    fraction_recovered=((alt<=1)&miss).sum()/max(1,miss.sum())))
            out=np.r_[out,er];weights=np.r_[weights,np.full(len(er),ar/len(er))]
            vertex=np.r_[vertex,vx]
        current=gapall[-1]
        rows.append(row(key,'output_to_gt',out,weights))
        rows.append(row(key,'vertices_to_gt',vertex))
        for region,mask in masks.items():
            rows.append(row(key,'gt_to_output_'+region,current[mask]))
        rows.append(row(key,'bidirectional_equal_weight',np.r_[out,current],
            np.r_[weights/weights.sum(),np.full(len(p),1/len(p))]))
        print(key, 'mean/p95/within1',*(np.round([r['mean'],r['p95'],r['within1']],4) for r in rows[-7:] if r['region']!='vertices_to_gt'),flush=True)
    hits.append(rays('all',fullray))
    save('metrics'+tag+'.csv',rows)
    save('by_pose'+tag+'.csv',perpose)
    save('contributions'+tag+'.csv',contrib)
    save('slant'+tag+'.csv',hits)
    assert np.all(np.diff(gapall,axis=0)<=0)
    np.savez_compressed(HERE/('comparison'+tag+'.npz'),gap=gapall,p=p,n=n,alt=exact,pe=fullray,
        q=np.vstack(qlist),out=out,weights=weights,vertex=vertex)
if __name__=='__main__':run()
