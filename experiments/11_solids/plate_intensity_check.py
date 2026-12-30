"""Read-only reanalysis of already retained view-0 plate spots; no retraining or solver calls.
Run python plate_intensity_check.py in experiments/11_solids with the original XMPs present.
The trial keeps frame, LED and connected component fixed. No GT in candidate selection.
The adjacent-view test assumes a single plane, and deliberately excludes the test view.
The near and guided runs recompute the range separately on both halves. "Near" is a
heuristic, not a physical interpretation of the rear path's apparent range.
Geometric masks use GT after estimation for interpretation only, not per-ray path labels.
"""
from pathlib import Path
from collections import Counter
import json
import numpy as np
from scipy import ndimage
from plate_audit import ROOT, PLAN, C, A, op, F, L, load, save, native, initial, folder


def measure(uv, stokes, lamp):
    i, q, u = stokes.sum(0)
    rho = np.hypot(q, u) / i
    xy = np.average(uv, axis=0, weights=stokes[:,0])
    d, _ = op.invert(lamp[None,:], xy[None,:], np.array([rho]))
    return xy, float(d[0]), rho


def split_or_keep(uv, stokes):
    # An elongated component may contain two lobes. Use the shape alone for the cut.
    centered = uv - uv.mean(axis=0)
    w, v = np.linalg.eigh(centered.T @ centered)
    aspect = np.sqrt(w[-1]/w[0])
    all_pixels = np.ones(len(uv),dtype=bool)
    if aspect < 1.5:
        return all_pixels, aspect
    half = (centered @ v[:,-1]) >= 0
    i = stokes[:,0]
    a, b = i[half].mean(), i[~half].mean()
    return (half if a>b else ~half if b>a else all_pixels), aspect


def neighboring_plane():
    # 0 deg is held out. Planarity is an explicit extra assumption for this diagnostic.
    cloud = np.load(ROOT/'results'/'plate'/'raw.npz')
    pts = cloud['xyz'][np.isin(cloud['view'], [1,11])]
    print('Neighboring views (+/-30 deg), anchors:', len(pts))
    center = pts.mean(axis=0)
    _,_,axes = np.linalg.svd(pts-center,full_matrices=False)
    return center,axes[-1]


def plane_range(xy,plane):
    # Same calibrated frame as decode11.py. +Z points to the camera.
    center,normal = plane
    origin = np.array([0.,0.,350.])
    direction = op.sight(xy[None,:])[0] @ A.T
    return ((center-origin) @ normal) / (direction @ normal)


def observe():
    plane = neighboring_plane()
    rows = [r for r in load(ROOT/'results'/'plate'/'anchors.csv') if int(r['view'])==0]
    path = folder('plate',list(PLAN)[0])
    for frame in sorted({int(r['frame']) for r in rows}):
        name = f'LED{frame:03d}'
        m = native.Xmp(path/'camera'/name/'Entrance.xmp')
        planes = np.stack(list(m.planes(False))[:3]).astype(float)
        samples = json.loads((path/'input1'/(name+'.json')).read_text())['unique_samples']
        ratio = planes[0]*samples*1.e-6
        labels, _ = ndimage.label((ratio>.007)&(ratio<.155), structure=np.ones((3,3)))
        y,x = np.where(labels>0)
        ids,power = labels[y,x],planes[0,y,x]
        uv = np.c_[x+632,y+432]
        centers = np.column_stack([np.bincount(ids,power*c)[1:]/np.bincount(ids,power)[1:] for c in uv.T])
        for row in rows:
            if int(row['frame']) != frame:
                continue
            lamp = int(row['lamp'])
            pos = L.reshape(-1,3)[lamp-1]
            err = np.linalg.norm(centers - [float(row[k]) for k in ('u','v')],axis=1)
            assert np.min(err)<1.e-7 and int(row['angle_candidates'])==1
            inside = ids == np.argmin(err)+1
            p = uv[inside]
            st = planes[:,y[inside],x[inside]].T
            old_xy, old_d, _ = measure(p,st,pos)
            assert abs(old_d-float(row['range_mm'])) < 1.e-5
            keep,aspect = split_or_keep(p,st)
            xy,d,rho = measure(p[keep],st[keep],pos)
            options = [(xy, d, rho)]
            if not keep.all():
                options.append(measure(p[~keep],st[~keep],pos))
            idx = int(np.argmin([abs(dist-plane_range(coord,plane)) for coord,dist,_ in options]))
            near = min(options, key=lambda item:item[1])
            alt,alt_d,alt_rho = options[idx]
            assert all(np.isfinite(item[1]) and 0<item[2]<1 for item in options)
            yield dict(frame=frame,lamp=lamp,aspect=aspect,split=int(not keep.all()),
                       kept_pixels=int(keep.sum()),u=xy[0],v=xy[1],dolp=rho,range_mm=d,
                       original_range_mm=old_d,prior_d_original_pixel=plane_range(old_xy,plane),
                       other_half_d=options[1][1] if len(options)>1 else '',
                       prior_changes_choice=idx,prior_u=alt[0],prior_v=alt[1],prior_rho=alt_rho,
                       prior_pick_d=alt_d,near_u=near[0][0],near_v=near[0][1],near_d=near[1]),p,st[:,0],keep,old_xy


def score(observations):
    xyz = (np.load(initial('plate')/'part.npz')['v'] - C) @ A.T * [1, 1, -1]
    z, thickness, hw = xyz[:, 2].min(), np.ptp(xyz[:, 2]), np.ptp(xyz[:, :2], axis=0)/2
    assert np.allclose([z,thickness,*hw],[346,8,39,34])
    audit = {(int(r['frame']),int(r['lamp'])):r for r in load(ROOT/'plate_audit.csv')}
    def gt(xy):
        return z*np.sqrt(1+np.sum(((xy-op.A0)/F)**2))
    for res,uv,I,keep,old_xy in observations:
        row = audit[res['frame'],res['lamp']]
        pos = (L.reshape(-1,3)[res['lamp']-1]-C) @ A.T
        res['original_error_mm'] = res['original_range_mm'] - gt(old_xy)
        assert abs(res['original_error_mm'] - float(row['signed_error'])) < 1.e-5
        res['trial_error_mm'] = res['range_mm'] - gt(np.array([res['u'],res['v']]))
        res['plane_error_mm'] = res['prior_d_original_pixel'] - gt(old_xy)
        res['guided_error_mm'] = res['prior_pick_d'] - gt(np.array([res['prior_u'],res['prior_v']]))
        res['near_error_mm'] = res['near_d'] - gt(np.array([res['near_u'],res['near_v']]))
        s = (uv-op.A0)*[1,-1]/F
        g = s/np.sqrt(1.49**2+(1.49**2-1)*np.sum(s**2, axis=1, keepdims=True))
        front = (2*z+pos[2])*s
        rear = front+2*thickness*g
        in_plate = (np.abs(z*s)<=hw+1.e-8).all(1)
        f = in_plate & (np.linalg.norm(front-pos[:2], axis=1)<=.5)
        b = in_plate & (np.abs(z*s+2*thickness*g)<=hw+1.e-8).all(1) & (np.linalg.norm(rear-pos[:2], axis=1)<=.5)
        masks = dict(front=f&~b,rear=b&~f,both=f&b,neither=~(f|b))
        counts = [int(row[k+'_pixels']) for k in ('front_only','rear_only','ambiguous','neither')]
        assert [int(np.sum(a)) for a in masks.values()] == counts
        res['kind'] = row['kind']
        res['peak_zone'] = '+'.join(k for k,v in masks.items() if np.any(v & (I==I.max())))
        res['peak_I'] = I.max()
        for zone,mask in masks.items():
            res[zone+'_pixels'] = int(mask.sum())
            res[zone+'_kept'] = int((mask & keep).sum())
            if zone in ('front','rear'):
                res[zone+'_mean'] = I[mask].mean() if mask.any() else ''
                res[zone+'_max'] = I[mask].max() if mask.any() else ''
                res[zone+'_sum'] = I[mask].sum() if mask.any() else ''
        yield res


if __name__ == '__main__':
    obs = list(observe())
    results = list(score(obs))
    both = [r for r in results if r['kind']=='both']
    assert len(results)==64 and len(both)==54
    print('peak zones including ties',Counter(r['peak_zone'] for r in both))
    for k in ('mean','max','sum'):
        ratios = np.array([r['front_'+k]/r['rear_'+k] for r in both])
        print('front/rear',k,'higher, equal, lower', (ratios>1).sum(), (ratios==1).sum(), (ratios<1).sum(), 'median',np.median(ratios))
    for rows in (results,both,[r for r in results if r['kind']=='front']):
        print(len(rows),'split',sum(r['split'] for r in rows),'more front than rear pixels selected',sum(r['front_kept']>r['rear_kept'] for r in rows))
        for k in ['original','trial','near','guided','plane']:
            err = np.array([abs(r[k+'_error_mm']) for r in rows])
            print(k,'median, p95, max, <=1mm, <=0.1mm',np.percentile(err,[50,95,100]),sum(err<=1),sum(err<=0.1))
    print('prior changed',sum(r['prior_changes_choice'] for r in results))
    print('guided vs nearer different',sum(r['near_d']!=r['prior_pick_d'] for r in results))
    save(Path(__file__).with_name('plate_intensity_check.csv'),results)
