"""Post-hoc evaluation of native image reconstruction only. Keep both sampling runs separate."""
from audit import *
from recover_patch import mask_and_features,interpolate,save_xyz
from common import L,Z,X,Y,stretch,unit,dot
ROOTRUN=D
def front_tree(body,s):
    # Densely sample the FRONT reflecting surface for scoring only, no path use by decoder.
    # Distance to projected circular emitter measured at sub-pixel positions near accepted points.
    trees=cKDTree(L.reshape(-1,3))
    a=[]
    def grids():
        for q in [9,10]:
            grid=(np.arange(168*q)+.5)/q-84
            u,v=np.meshgrid(grid,grid)
            uv=np.stack([u,v],-1).reshape(-1,2)+op.A0
            yield from np.array_split(uv,58)
    for block in grids():
        k=op.sight(block)
        j,p,n=body.cast(C,k)
        r=k[j]-2*stretch(dot(k[j],n))*n
        q=s*(p-C)
        t=(-250-q@Z)/np.maximum(1.e-7,r@Z)
        hit=C+q+stretch(t)*r
        dist,idx=trees.query(hit,distance_upper_bound=.5)
        m=np.flatnonzero((dist<=.5)&(r@Z>0)&(t>0))
        m=m[body.mesh.distance(p[m]+.001*r[m],r[m])>1000]
        a.append(np.c_[block[j[m]],idx[m]*1.e4])
    return cKDTree(np.vstack(a))
def test(folder):
    body=tr.Body('free')
    pri,m,feat=mask_and_features()
    yy,xx=np.mgrid[944:1104,1144:1304]
    xy=np.c_[xx.ravel(),yy.ravel()]
    stats=[];sur=[]
    for name,s in zip('AB',SCALES):
        tree=front_tree(body,s)
        j,p,_=body.cast(C,op.sight(xy))
        assert len(j)==len(xy)
        dtrue=s*norm(p-C)
        ctr=s*norm(body.cast(C,op.sight(op.A0[None]))[1]-C)[0]
        for mode in ['direct','cross','cross16','cross64','local','votes','votes4','votes6','hits4','hits8','hits16','hits32']:
            f=folder/f'{name}_native_{mode}.csv'
            if not f.exists():continue
            with warnings.catch_warnings():
                warnings.simplefilter('ignore',category=UserWarning)
                a=np.loadtxt(f,delimiter=',',skiprows=1,ndmin=2)
            stat=dict(case=name,mode=mode,n=len(a),source_ok=0,good01=0,good1=0)
            stats.append(stat)
            if not len(a):continue
            idx,p,_=body.cast(C,op.sight(a[:,1:3]))
            assert len(idx)==len(a)
            ref=s*norm(p-C)
            err=abs(ref-a[:,9])
            dist=tree.query(a[:,[1,2,7]]*[1,1,1.e4])[0]
            same=dist<=2.
            good=same&(err<=1)
            stat.update(lamps=len(set(a[:,7])),source_ok=int(same.sum()),good01=int((same&(err<=.1)).sum()),
                        good1=good.sum(),max_err=err.max(),median_hits=np.median(a[:,6]),**errors(err))
            if mode not in ['votes','hits32','cross']:continue
            pth=folder/f'{name}_{mode}_errors.csv'
            np.savetxt(pth,np.c_[a[:,0]+1,a[:,7]+1,a[:,1:3],a[:,6],a[:,9],ref,err,dist,same.astype(int),good.astype(int)],delimiter=',',
                       header='frame,lamp,u,v,hits,est_mm,ref_mm,err_mm,distance_to_lamp_front_px,matched,good_1mm',comments='',fmt='%.10g')
            if mode=='cross' or len(a)<12:continue
            save_xyz(folder/f'{name}_{mode}_points.ply',a[:,10:13])
            pred=interpolate(a,xy,feat,pri)
            predctr=interpolate(a,op.A0[None],feat,pri)[0]
            np.savez_compressed(folder/f'{name}_{mode}_patch.npz',ref=dtrue.reshape(160,160),nearest=pred[:,0].reshape(160,160),plain=pred[:,1].reshape(160,160),guided=pred[:,2].reshape(160,160))
            for ii,method in [(1,'plain'),(2,'guided')]:
                for tag,area in [('all',pred[:,0]>=0),('near5',pred[:,0]<=5),('gap30',pred[:,0]>30)]:
                    e=abs(dtrue[area]-pred[area,ii])
                    sur.append(dict(case=name,mode=mode,method=method,zone=tag,pixels=len(e),fraction_pct=100*area.mean(),
                                 center_nearest_px=predctr[0],center_ref=ctr,center_pred=predctr[ii],**errors(e)))
    name='repeat_' if folder!=D else ''
    save(name+'native_scores.csv',stats)
    save(name+'native_surfaces.csv',sur)
if __name__=='__main__':
    import sys
    test(D/sys.argv[1] if len(sys.argv)>1 else D)
