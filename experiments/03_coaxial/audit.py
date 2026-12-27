"""Run on retained, already-decoded native datasets. Tests do not supply observations."""
from score import *
def audit(folder):
    tab=read(folder/'positions.csv')
    acquired=read(folder/'decoded'/'observations.csv')
    n=len(tab)//10
    L=np.array([[float(a[c]) for c in 'XYZ'] for a in tab])
    assert np.max(abs((L-C)@Z+250))<1e-8
    assert cKDTree(L).query(L,k=2)[0][:,1].min()>1
    assert 32>250*R/np.sqrt(350**2-R**2)
    rows=[]
    for f,xy in enumerate(panel('fan',100,n),1):
        axis=folder/'camera'/f'LED{f:03}'
        src=folder/'input24'/f'LED{f:03}.ray'
        ht=(folder/f'LED{f:03}'/'OneDisk.html').read_text(encoding='utf8',errors='ignore')
        assert all(key in ht for key in ('Source: LED','Optic (Index 1.49, Absorption 0)','Optical Polished','Mirror Reflectance 0 %'))
        beam=np.memmap(src,'<f4','r',offset=28).reshape(-1,2,13)
        assert np.array_equal(beam[:,0,:12],beam[:,1,:12]) and np.all(beam[:,:,12]==[0,1])
        assert np.all(beam[:,:,6:8]==[550,1])
        dist,idx=cKDTree(world(xy,100)).query(beam[:,0,:3])
        assert dist.max()<.5001 and len(set(idx))==n
        rays=np.fromfile(axis/'Entrance.ray','<f4')[7:].reshape(-1,13).astype(float)
        k=rays[:,3:6]
        assert np.isfinite(rays).all() and np.all(k@Z>.95) and np.all(rays[:,6]==550)
        assert np.allclose(norm(k),1) and np.allclose(norm(rays[:,8:11]),1)
        assert abs((k*rays[:,8:11]).sum(1)).max()<1e-5
        q=rays[:,:3]-C
        radius=norm(q-k*((q@Z)/(k@Z))[:,None])
        assert radius.max()<.501
        rows.append(dict(n=n,f=f,emitter_sites=len(set(idx)),max_source_offset=dist.max(),
            rays=len(k),max_aperture_offset=radius.max(),min_kZ=(k@Z).min()))
    write(HERE/'comparison'/f'check{n}.csv',rows)
    print('Verified',n,len(acquired),sum(r['rays'] for r in rows))
    rows=[]
    for hits,gate_deg in [(16,2),(32,1),(32,2),(32,3),(64,2)]:
        chosen=[]
        for f in range(1,11):
            obs=[{k:float(r[k]) for k in ('u_px','v_px','q','t','hits')} for r in acquired if int(r['frame'])==f]
            match(obs,L[(f-1)*n:f*n],hits,gate_deg)
            chosen.extend((f,x) for x in obs if x.get('convex'))
        P,U,*_=truth(L)
        ids=np.array([(f-1)*n+x['slot']-1 for f,x in chosen])
        uv=np.array([[x['u_px'],x['v_px']] for f,x in chosen])
        e=abs([x['d'] for f,x in chosen]-norm(P[ids]-C))
        rows.append(dict(n=n,hits=hits,gate=gate_deg,selected=len(chosen),matched=(norm(uv-U[ids])<=2).sum(),p95=np.percentile(e,95)))
    write(HERE/'comparison'/f'thresholds{n}.csv',rows)
    print(rows)
if __name__=='__main__':
    for f in ('main','thirty'):audit(HERE/'native'/f)
