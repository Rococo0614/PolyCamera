"""Design-only check for AoLP gating. No measured camera AoLP, no multi-light rendering.
The known sphere only generates the ideal input ray and polarization axis.
gate() depends solely on observed ray, transverse electric axis, camera and candidates.
"""
from pathlib import Path
import csv,json
import numpy as np
from geometry import C,O,X,Y,Z,directions,unit,length,dot,savecsv
here=Path(__file__).resolve().parent
src=here/'runs/verified_20261226_0044'
out=here/'coverage_notes'
out.mkdir(exist_ok=True)
def read(path):
    with path.open(encoding='utf-8-sig') as stream:return list(csv.DictReader(stream))
def gate(v,e,camera,L):
    baseline=L-camera
    b=length(np.cross(v[:,None,:],baseline[None,:,:]))
    ratio=np.abs(e@baseline.T)/np.where(b>1e-7,b,np.nan)
    return np.degrees(np.arcsin(np.clip(ratio,0,1)))

def design():
    L=np.loadtxt(src/'arc100.csv',delimiter=',',skiprows=1)[:,1:]
    pts=np.loadtxt(src/'ideal_points.csv',delimiter=',',skiprows=1)
    assert np.array_equal(pts[:,0],np.arange(1,101))
    v=directions(pts[:,1],pts[:,2])
    n=unit(pts[:,3:6]-O)
    e=unit(np.cross(v,n))
    np.testing.assert_allclose(dot(v,e),0,atol=1e-10)
    ang=gate(v,e,C,L)
    assert np.nanmax(ang.diagonal())<1e-7
    same=ang<1e-6
    assert np.array_equal(same,same.T)
    assert np.unique(same,axis=0).shape[0]==19
    assert np.array_equal(same.sum(1),np.tile([10]+[5]*18+[10],5))
    assert np.all(ang[~same]>1.)
    # Alternate the azimuth indices on each ring. Opposite end positions never co-occur.
    j=np.arange(100);batch=2*(j//20)+j%2+1
    assert np.array_equal(np.bincount(batch)[1:],np.full(10,10))
    within=batch[:,None]==batch[None,:]
    assert np.all(((ang<=1)&within).sum(1)==1)
    data=[]
    for i in j:
        data.append(dict(led_id=i+1,beta_deg=(i//20)*6+46,phi_deg=-90+(i%20)*180/19,
            axis_group=(i%20)%19+1,ideal_all_count=same[i].sum(),
            coplanar_ids=' '.join(str(x) for x in np.flatnonzero(same[i])+1),
            proposed_frame=batch[i],ideal_candidates_1deg_in_frame=np.sum(within[i]&(ang[i]<=1)),
            next_in_frame_deg=ang[i,within[i]&(j!=i)].min()))
    savecsv(out/'arc100_aolp_groups.csv',data)
    print('Ideal all-on groups',np.unique(same,axis=0).shape[0],
          'closest other group deg',ang[~same].min(),
          'closest within proposed frame deg',ang[within&~np.eye(100,dtype=bool)].min())
    print('LED 55',data[54])
    print('frame1',j[batch==1]+1)
    print('distance LED 15..95',length(L[14]-L[94]))
def test_screen():
    layout=next(r for r in read(src/'layouts.csv') if r['layout']=='retro_fixed' and r['step']=='2')
    def vec(k):return np.array([float(layout[k+'_'+s]) for s in 'xyz'])
    row=next(r for r in read(src/'native/independent_solutions.csv') if r['id']=='104')
    v=directions(np.asarray(float(row['u_px'])),np.asarray(float(row['v_px'])))
    lamp=np.array(json.loads((src/'native/settings.json').read_text())['lamps_mm']['104'])
    # Direction implied by the known source, not an AoLP measurement.
    e=unit(np.cross(v,lamp-C))
    offsets=np.array([[0,0],[0,20],[0,-20],[3,0],[5,0],[10,0],[0,60]])
    L=lamp+offsets@np.stack([vec('horizontal'),vec('vertical')])
    angle=gate(v[None],e[None],C,L)[0]
    savecsv(out/'screen_B_aolp_example.csv',[dict(x_mm=x,y_mm=y,ideal_angle_error_deg=d,
        within_1deg=int(d<=1)) for (x,y),d in zip(offsets,angle)])
    print('B hypothetical angle differences deg',angle)
if __name__=='__main__':
    design()
    test_screen()
