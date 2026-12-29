"""Export the exact support of the selected example as a post-score inspection table."""
from collect11 import *
def run():
    s='bunny2';d=ROOT/'results'/s
    w=np.load(d/'winners.npz');a=np.load(target(s,list(PLAN)[0]))
    rows=load(d/'anchors.csv')
    j=next(i for i,b in enumerate(rows) if b['view']=='0' and b['lamp']=='60' and abs(float(b['v'])-619.492)<.001)
    ix=np.where(w['index']==j)[0]
    e=np.load(d/'slant.npz')['supported_grid'];q=a['uv'][ix];z=a['depth'][ix];cos0=-op.sight(q)@Z
    records=[]
    for h,k in enumerate(ix):
        records.append(dict(grid=int(k),u=q[h,0],v=q[h,1],source_anchor_index=int(j),distance_px=w['dist'][k],predicted_axial_mm=z[h],
            gt_axial_mm=z[h]-e[k]*cos0[h],range_error_mm=e[k],hit=int(np.isfinite(e[k]))))
    save(ROOT/'spot_region.csv',sorted(records,key=lambda r:r['distance_px']))
    assert len(ix)==58 and np.isnan(e[ix]).sum()==23 and (abs(e[ix])<=1.).sum()==28
    assert ix[np.nanargmin(e[ix])]==3590 and ix[np.argmin(w['dist'][ix])]==2976
    assert np.isclose(e[3590],-2.60226) and np.isclose(e[2976],-.136405)
    print('Checked 58 outputs, 28 within one mm, 7 above one mm, 23 misses.')
if __name__=='__main__':run()
