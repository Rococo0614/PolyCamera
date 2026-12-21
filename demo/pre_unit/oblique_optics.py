"""Measure linear-state redundancy, photometric rank and first-interface integration checks."""
from __future__ import annotations

import argparse
import numpy as np
from scipy import sparse, ndimage
from scipy.sparse.linalg import spsolve

from oblique_evidence import DATA,DEST,CFG,FAMILIES,OBJECTS,PLAN,SEEDS,REPLAY,load,dump,sha


def field(key,p,a,repeat=False):
    f=DATA/f"{key}_{p}_{a}{'_repeat' if repeat else ''}.npz"
    assert f.with_suffix('.sha256').read_text()==sha(f)
    with np.load(f) as z:return z['reference'].astype(float).mean(axis=-1)


def ps():
    az,tilt=np.deg2rad(CFG['lamp']['positions']).T
    lights=np.stack([np.cos(az)*np.sin(tilt),np.sin(az)*np.sin(tilt),np.cos(tilt)],axis=1)
    axes=np.array(PLAN['axes'])
    assert np.linalg.matrix_rank(lights[[0,2,3]])==2 and np.linalg.matrix_rank(lights)==3
    result=dict(lights=lights.tolist(),sv=np.linalg.svd(lights,compute_uv=False).tolist(),
                condition=float(np.linalg.cond(lights)),coplanar_rank=2,rows=[])
    for o in OBJECTS:
        with np.load(DATA/(o['id']+'_gt.npz')) as z:
            m=z['mask'];n=z['normal'][m]@axes
        y=np.stack([field(o['id'],p,0)[:,:,0][m] for p in range(4)],axis=-1)
        g=y@np.linalg.pinv(lights).T
        residual=np.linalg.norm(g@lights.T-y,axis=1)/np.maximum(np.linalg.norm(y,axis=1),1e-9)
        a=(g*n).sum(1)/np.maximum(np.linalg.norm(g,axis=1),1e-9)
        angle=np.rad2deg(np.arccos(np.clip(a,-1,1)))
        valid=((y*4095/.16>=12)&(y*4095/.16<4095)).all(1)
        result['rows'].append(dict(obj=o['id'],fraction=float(valid.mean()),
                                   angle_deg=float(angle[valid].mean()) if valid.any() else None,
                                   median_residual=float(np.median(residual[valid])) if valid.any() else None))
    for kind in FAMILIES:
        result[kind]={k:float(np.mean([r[k] for r in result['rows'] if kind in r['obj'] and r[k] is not None]))
                      for k in ('fraction','angle_deg','median_residual')}
        print(kind,result[kind])
    dump(DEST/'photometric.json',result)


def mueller():
    # Orthogonal source pairs are complements. Compare observed Y to a basis fit, not to object GT.
    states=np.array([[1,0,0],[1,0,1],[1,0,-1],[1,1,0],[1,-1,0]],float)
    analyzers=.5*np.array([[1,1,0],[1,0,1],[1,-1,0],[1,0,-1]],float)
    design=np.kron(states,analyzers)
    result=dict(states=states.tolist(),rank3=int(np.linalg.matrix_rank(states[:3])),rank5=int(np.linalg.matrix_rank(states)),
                rank_design=int(np.linalg.matrix_rank(design)),rank_design3=int(np.linalg.matrix_rank(design[:12])),
                sensor_rank=int(np.linalg.matrix_rank(analyzers)),cases=[])
    assert [result['rank3'],result['rank5'],result['rank_design3'],result['rank_design']]==[2,3,6,9]
    for kind in FAMILIES:
        obj=f'demo_{kind}_00'
        with np.load(DATA/f'{obj}_gt.npz') as z:mask=z['mask']
        for p in range(4):
            a=np.stack([field(obj,p,i)[mask] for i in range(5)])
            v=a.transpose(0,2,1).reshape(5,-1)
            def norm(x):return float(np.linalg.norm(x)/np.linalg.norm(v[0]))
            def centroid(x):return x.sum(0)
            # Effective rank of state-by-Stokes data (not Fisher information on shape).
            s=np.linalg.svd(v,compute_uv=False)
            q=s*s/(s@s)
            stats=dict(obj=kind,pos=p,energy=q.tolist(),r_eff=float(np.exp(-q@np.log(q.clip(1e-16)))),
                       relative_pair45=norm(v[1:3].mean(0)-v[0]),relative_pair0=norm(v[3:5].mean(0)-v[0]),
                       integrated=[centroid(x).tolist() for x in a])
            if p==0:
                repeat=np.array([field(obj,p,i,True)[mask].T.ravel() for i in range(5)])
                stats['repeat_rms']=norm(v-repeat)/np.sqrt(5)
                stats['single_pair_noise_proxy']=norm((v[1:3]-repeat[1:3]).mean(0)-(v[0]-repeat[0]))/np.sqrt(2)
            result['cases'].append(stats)
    for key in ('relative_pair45','relative_pair0','r_eff'):
        a=[r[key] for r in result['cases']];result[key]=[min(a),float(np.median(a)),max(a)]
    print('pair45 / pair0 / effective',result['relative_pair45'],result['relative_pair0'],result['r_eff'])
    print('repeat',[(r['obj'],r['relative_pair45'],r['single_pair_noise_proxy']) for r in result['cases'] if r['pos']==0])
    dump(DEST/'mueller.json',result)


def integrate(normals,rays,valid,z0,weight):
    # Minimize log-depth differences inferred by n·(Pj-Pi)=0. Anchor to predicted depth, not test labels.
    n=valid.sum();index=np.full(valid.shape,-1,int);index[valid]=np.arange(n)
    left=[];right=[]
    for dim in (0,1):
        a,b=(index[:-1],index[1:]) if dim==0 else (index[:,:-1],index[:,1:])
        ok=(a>=0)&(b>=0);left.append(a[ok]);right.append(b[ok])
    i,j=np.concatenate(left),np.concatenate(right)
    nn=normals[valid];rr=rays[valid];z=z0[valid]
    nn=nn[i]+nn[j]
    x=-(nn*rr[i]).sum(1);y=-(nn*rr[j]).sum(1)
    ok=(x>.15)&(y>.15)&(np.abs(z[i]-z[j])<4.)
    i,j=i[ok],j[ok];delta=np.log(x[ok]/y[ok])
    B=sparse.coo_matrix((np.tile([-1.,1.],len(i)),(np.arange(len(i)).repeat(2),np.stack((i,j),axis=1).ravel())),shape=(len(i),n)).tocsr()
    solution=spsolve((B.T@B+weight*sparse.eye(n)).tocsc(),B.T@delta+weight*np.log(z))
    out=z0.copy();out[valid]=np.exp(solution)
    return out


def geometry():
    w,h=CFG['score_wh'];y,x=np.mgrid[:h,:w]
    f=w*CFG['camera']['radius_mm']/CFG['camera']['width_mm']
    rays=np.stack(((x+.5-w/2)/f,(h/2-y-.5)/f,-np.ones_like(x)),axis=-1)
    axes=np.array(PLAN['axes']);origin=np.array(PLAN['camera_origin'])
    dz=rays@axes[:,2]
    out=[]
    for o in OBJECTS:
        with np.load(DATA/(o['id']+'_gt.npz')) as z:
            m=z['mask'];gt=z['height'];true_z=z['depth'];n=z['normal'];points=z['point']
            np.testing.assert_allclose((rays*true_z[...,None])@axes+origin,points,atol=.003)
        discontinuity=(ndimage.maximum_filter(gt,3)-ndimage.minimum_filter(gt,3))>4
        for seed in SEEDS:
            name=f"2448_J_polar_{seed}_{o['id']}.npz"
            with np.load(REPLAY/name) as data:
                z0=(data['height']-origin[2])/dz;predmask=data['fg'];predn=data['n']
            only=np.load(REPLAY/name.replace('_J_','_N_'))['n']
            for tag,d in [('height',z0),('joint',integrate(predn,rays,predmask,z0,.02)),
                          ('two_models',integrate(only,rays,predmask,z0,.02))]:
                err=np.abs(origin[2]+d*dz-gt)
                assert np.isfinite(err).all()
                out.append(dict(id=o['id'],seed=seed,model=tag,mae=float(err[m].mean()),edge=float(err[m&discontinuity].mean()),
                                axis=float(np.abs(d-true_z)[m].mean())))
    summary={k:{m:float(np.mean([row[m] for row in out if row['model']==k])) for m in ('mae','edge','axis')}
             for k in ('height','joint','two_models')}
    print(summary)
    dump(DEST/'integration.json',dict(rows=out,summary=summary,anchor='predicted log depth, weight 0.02, no GT anchors'))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('parts',nargs='+',choices=['ps','mueller','geometry'])
    DEST.mkdir(exist_ok=True)
    for part in cli.parse_args().parts:globals()[part]()
