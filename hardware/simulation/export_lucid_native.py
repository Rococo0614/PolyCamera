"""Windows: K=1 U, one full-raster polarized light field per object, paired sensor grids."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

import cv2
import numpy as np

import preview_dofp_topview as scene_def


ROOT = scene_def.ROOT
DEST = ROOT / 'cache/dofp_lucid_native'
CFG = json.loads((ROOT / 'polar_representation/configs/lucid_sampling.json').read_text())
CAM = json.loads((ROOT / 'hardware/simulation/speos/optical_baseline_v1.json').read_text(encoding='utf8'))['camera']
SPLIT = ROOT / 'cache/dofp_geometry/index.json'
W, H = CAM['resolution_px']
OW, OH = CFG['output_wh']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trace(mi, model, seed):
    import drjit as dr
    # One native-raster sample per launch keeps live paths bounded on a 16 GB GPU.
    acc = mi.render(model, spp=1, seed=seed)
    for k in range(1, CFG['spp']):
        acc = acc + mi.render(model, spp=1, seed=seed+k)
        dr.eval(acc)
    film = np.asarray(acc / CFG['spp'])
    assert film.shape == (H, W, 15) and np.isfinite(film).all()
    np.testing.assert_allclose(film[..., :3], film[..., 3:6], rtol=1e-5, atol=1e-6)
    field = film[..., 3:12].copy().reshape(H, W, 3, 3)
    for s in range(3):
        field[:, :, s] = cv2.GaussianBlur(field[:, :, s], (0, 0), CFG['psf_sigma_native_px'],
                                          borderType=cv2.BORDER_REFLECT)
    return field


def first_surface(mi, model):
    y, x = np.mgrid[:OH, :OW].astype('f')
    uv = mi.Point2f(((x+.5)/OW).ravel(), ((y+.5)/OH).ravel())
    ray, _ = model.sensors()[0].sample_ray(0, .5, uv, [.5, .5])
    si = model.ray_intersect(ray)
    p, n = [np.asarray(v).T.reshape(OH, OW, 3).copy() for v in (si.p, si.n)]
    mask = (p[..., 2] > .002) & (p[..., 2] < 95)
    assert mask.any() and not (mask[[0,-1]].any() or mask[:, [0,-1]].any())
    xy = np.stack([x+.5-OW/2, OH/2-y-.5], axis=-1)
    np.testing.assert_allclose(p[..., :2]*(350*OW/139.28)/(390-p[..., 2:]), xy, atol=.01)
    np.testing.assert_allclose(np.linalg.norm(n[mask], axis=-1), 1, atol=.001)
    return dict(height=np.where(mask, p[..., 2], 0), normal=n, mask=mask)


def integrate_pixels(field, w, h):
    if field.shape[:2] == (h, w):
        return field
    return np.stack([cv2.resize(field[:, :, k], (w, h), interpolation=cv2.INTER_AREA)
                     for k in range(3)], axis=2)


def mosaics(field):
    """Nominal top-left phase. Each 2x2 analyzer tile shares a Bayer color."""
    h, w = field.shape[:2]
    raw = np.empty((3, h, w), np.uint16)
    bayer = [[0, 1], [1, 2]]
    def quantize(x):
        return np.rint(np.clip(x / scene_def.SCALE, 0, 1)*4095).astype(np.uint16)
    for y in range(4):
        for x in range(4):
            pix = field[y::4, x::4]
            c = bayer[y//2][x//2]
            axis = CAM['polarizer_tile_deg'][y%2][x%2]
            s0, q, u = pix[..., 0, c], pix[..., 1, c], pix[..., 2, c]
            delta = {0:q, 45:u, 90:-q, 135:-u}[axis]
            raw[0, y::4, x::4] = quantize(pix[..., 0, bayer[y%2][x%2]])
            raw[1, y::4, x::4] = quantize((s0 + delta)*.5)
            raw[2, y::4, x::4] = quantize(s0*.5)
    return raw


def export(mi, obj, seed, path):
    az, tilt, axis, gain = CFG['lamp_az_tilt_axis_gain']
    assert axis is None and gain == 1
    model = scene_def.scene(mi, obj['obj'], az, tilt, axis, W, H, turn=obj['yaw'],
                            spectral_rgb=True, geometry=obj)
    data = first_surface(mi, model)
    field = trace(mi, model, seed)
    for w, h in CFG['raw_wh']:
        data[f'raw{w}'] = mosaics(integrate_pixels(field, w, h))
    # Unmosaiced reference for diagnostics only. Not a network input.
    data['optical'] = integrate_pixels(field, OW, OH)
    tmp = path.with_suffix('.partial.npz')
    np.savez(tmp, **data)
    tmp.replace(path)


def main(limit):
    import mitsuba as mi
    mi.set_variant('cuda_ad_spectral_polarized')
    assert platform.system() == 'Windows' and CAM['model'] == CFG['camera']
    assert CAM['color_filter_pattern'] == 'BayerRG' and CAM['adc_bits'] == 12
    assert [W,H] == CFG['raw_wh'][-1] == [OW*4, OH*4]
    assert CAM['polarizer_tile_deg'] == [[90,45],[135,0]] and 0 < CFG['spp'] <= 1000
    old = json.loads((ROOT / 'demo/pre_unit/dofp_geometry/training.json').read_text())
    assert sha(SPLIT) == old['input_sha256']
    groups = json.loads(SPLIT.read_text())['instance']
    specs = [{k:o[k] for k in ('id','obj','split','scale','offset_mm','yaw')} for o in groups]
    for i, o in enumerate(specs):
        o['seed'] = CFG['render_seed'] + i*1000
    jobs = [dict(o, id=o['id']+'_repeat', split='repeat', seed=o['seed']+500)
            for o in specs if o['split']=='demo']
    # Render the three displays first for early geometry and sensor checks.
    jobs = sorted(specs, key=lambda o:o['split'] != 'demo') + jobs
    meta = dict(config=CFG, source_sha256=sha(SPLIT), camera=CAM, mitsuba=mi.__version__,
                variant=mi.variant(), axes=['bayer','cpfa','cpfa_no_linear_polarization'],
                scene_sha256=sha(Path(scene_def.__file__)), exporter_sha256=sha(Path(__file__)),
                jobs=jobs)
    DEST.mkdir(exist_ok=True)
    plan = DEST/'plan.json'
    if plan.exists():
        assert json.loads(plan.read_text()) == meta, 'Different export settings in existing cache'
    else:
        plan.write_text(json.dumps(meta, indent=2)+'\n')
    records = []
    for o in jobs[:limit]:
        path = DEST/(o['id']+'.npz')
        start = time.monotonic()
        if not path.exists():
            export(mi, o, o['seed'], path)
        rec = dict(**o, sha256=sha(path))
        records.append(rec)
        print(len(records), o['id'], round(time.monotonic()-start, 2), flush=True)
    if len(records) == len(jobs):
        index = DEST/'index.json'
        payload = dict(plan_sha256=sha(plan), records=records)
        if index.exists():
            assert json.loads(index.read_text()) == payload
        else:
            index.write_text(json.dumps(payload, indent=2)+'\n')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--limit', type=int)
    main(cli.parse_args().limit)
