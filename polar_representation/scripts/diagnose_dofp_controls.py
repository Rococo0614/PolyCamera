"""WSL, post-hoc controls for the frozen single-frame pilot. Writes only to a fresh cache run."""
from __future__ import annotations

import argparse
import json
import platform

import numpy as np
import torch
import torch.nn.functional as F

import run_controlled_surface as pilot
from polrep.color_dofp import COLOR_LAYOUT


CFG = pilot.CFG
FAMILIES = ('step', 'sphere', 'cup')


@torch.no_grad()
def rgb_only_features(groups, original):
    """Re-index one already quantized Bayer image as if all analyzers saw S0/2.

    The generic layout has the SAME color at each photosite. No CPFA values,
    second exposure or optical Stokes field enter this software-only null.
    """
    np.testing.assert_array_equal(COLOR_LAYOUT, np.tile([[0, 1], [1, 2]], (2, 2)))
    decoder = pilot.Decode(*reversed(CFG['sensor_wh'])).cuda()
    flat = torch.full((1, 2, *reversed(CFG['sensor_wh'])), 100., device='cuda')
    assert decoder(flat)[3][:, 9:].abs().max().item() < 1e-6
    intensity, side = [], []
    for obj in groups:
        with np.load(pilot.DATA / (obj['id'] + '.npz'), allow_pickle=False) as data:
            bayer = torch.from_numpy(data['raw'][:, :1].astype('f')).cuda()
        rgb, j, _, qu, _, _ = decoder(torch.cat([bayer, bayer / 2], 1))
        # Half scaling is in floating point. A saturated Bayer sample stays invalid.
        qu = qu * (F.max_pool2d(bayer, 10, 2, 4) < 4095)
        intensity.append(j.half())
        side.append(qu.half())
        start = (len(side) - 1) * len(rgb)
        torch.testing.assert_close(rgb.half(), original[start:start + len(rgb)], rtol=0, atol=0)
    return torch.cat(intensity), torch.cat(side)


def sphere_from_outline(outline, rays, camera_z, focal):
    """Known sphere on a calibrated table, no fitted scale or pose from the test GT."""
    area = outline.sum((2, 3), keepdim=True)
    centroid = (outline * rays).sum((2, 3), keepdim=True) / area.clamp_min(1)
    # On-axis area-equivalent radius; correct the small perspective centroid offset.
    radius_px = (area / torch.pi).sqrt()
    sine = radius_px / (radius_px.square() + focal**2).sqrt()
    radius = camera_z * sine / (1 + sine)
    depth = camera_z - radius
    xy = centroid * (depth.square() - radius.square()) / depth
    a = 1 + rays.square().sum(1, keepdim=True)
    b = depth + (rays * xy).sum(1, keepdim=True)
    c = xy.square().sum(1, keepdim=True) + depth.square() - radius.square()
    disc = b.square() - a * c
    # Score every reference pixel. Missed rays use the closest approach, never a GT fill.
    return camera_z - (b - disc.clamp_min(0).sqrt()) / a, disc >= 0


@torch.no_grad()
def spatial_checks(model, arm, ids, inputs, prior, codes, gt, groups, rays, meta):
    results = {}
    for i in ids:
        family = groups[i]['obj']
        idx = torch.arange(len(codes), device='cuda') + i * len(codes)
        h, fg, *_ = pilot.compute(arm, model, idx, inputs, prior, codes)
        height, normal, mask, _ = [v[i:i+1] for v in gt]
        def record(key, value):
            results.setdefault(key, []).append(value.cpu().numpy())
        if family == 'step':
            top = mask * (normal[:, 2:3] > .999)
            levels = (height * 4 / height.max()).round()
            for name, value in [('ref', height), ('pred', h)]:
                means = torch.stack([pilot.masked(value, top * (levels == k)) for k in range(1, 5)])
                if name == 'ref':
                    reference = means.diff(dim=0)
                else:
                    record('step_rise_mae_mm', (means.diff(dim=0) - reference).abs().mean(0))
        elif family == 'cup':
            record('cup_top_band_mae_mm', pilot.masked((h - height).abs(), mask * (height >= height.max() - 1.5)))
        elif family == 'sphere' and arm == 'RGB_L':
            for key, outline in [('rgb_mask', (fg > 0).float()), ('oracle_mask', mask.expand_as(h))]:
                estimate, hit = sphere_from_outline(outline, rays, meta['camera_z_mm'], meta['focal_px'])
                record(key + '_sphere_mae_mm', pilot.masked((estimate - height).abs(), mask))
                record(key + '_sphere_hit_fraction', pilot.masked(hit.float(), mask))
    return {k: np.stack(v) for k, v in results.items()}


def train(arm, seed, schedule, inputs, prior, codes, gt):
    """Match pilot.run for arms without pair, measurement or tangent losses."""
    assert arm in ('J_L', 'qu_L', 'RGB')
    torch.manual_seed(seed)
    model = pilot.SurfaceNet(arm).to('cuda', memory_format=torch.channels_last)
    opt = torch.optim.AdamW(model.parameters(), lr=CFG['lr'], weight_decay=1e-4, fused=True)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, len(schedule), eta_min=.08*CFG['lr'])
    for idx in schedule:
        opt.zero_grad(set_to_none=True)
        with torch.autocast(device_type='cuda', dtype=torch.bfloat16):
            pred = pilot.compute(arm, model, idx, inputs, prior, codes)
        targets = [v[idx // len(codes)] for v in gt]
        loss = pilot.objective(arm, pred, targets, None, None, None, CFG['loss'])
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 2., error_if_nonfinite=True)
        opt.step()
        sched.step()
    return model.eval()


def balanced(values):
    # Last axis: 4 positions x 3 source states x 3 gains.
    by_axis = values.reshape(*values.shape[:-1], 4, 3, 3).mean(axis=(-3, -1))
    return by_axis @ [.5, .25, .25]


def paired(delta):
    per_obj = delta.mean(0).reshape(3, 4)
    draws = np.random.default_rng(1902).integers(0, 4, (10000, 3, 4))
    boot = per_obj[np.arange(3)[None, :, None], draws].mean(axis=(1, 2))
    return dict(mm=delta.mean(), interval=np.quantile(boot, [.025, .975]).tolist(),
                wins=int((per_obj > 0).sum()), per_seed=delta.mean(1).tolist())


def summarize(scores, spatial, meta):
    summary, heights = {}, {}
    for name, runs in scores.items():
        test, dev = (np.stack([r[s] for r in runs]).astype(float) for s in ('test', 'dev'))
        h = balanced(test[..., 0])
        heights[name] = h
        u = [i for i, light in enumerate(meta['lights']) if light[2] is None]
        choice = u[dev[:, :, u, 0].mean((0, 1)).argmin()]
        by_family = h.mean(0).reshape(3, 4).mean(1)
        summary[name] = dict(height_mm=h.mean(), by_family_mm=by_family.tolist(),
                             U_mm=test[:, :, u, 0].mean(), dev_selected_U=meta['lights'][choice],
                             selected_U_mm=test[:, :, choice, 0].mean(),
                             normal_deg=balanced(test[..., 2]).mean(0).reshape(3, 4).mean(1).tolist())
        if name in spatial:
            for k in spatial[name][0]:
                summary[name][k] = balanced(np.stack([r[k] for r in spatial[name]]).astype(float)).mean()
    contrasts = {f'{a} - {b}': paired(heights[a] - heights[b]) for a, b in (
        ('J_L', 'qu_L'), ('bayer_J', 'bayer_qu'), ('bayer_qu', 'qu_L'),
        ('RGB_L', 'bayer_native_qu'), ('bayer_native_qu', 'qu_L'))}
    contrasts['direction_gain_difference'] = paired((heights['J_L'] - heights['qu_L']) -
                                                     (heights['bayer_J'] - heights['bayer_qu']))
    return dict(family_order=FAMILIES, summary=summary, paired=contrasts)


def main(run):
    if 'microsoft' not in platform.release().lower() or not run.replace('_', '').isalnum():
        raise ValueError('Use WSL and a new alphanumeric run name')
    out = pilot.ROOT / 'cache' / run
    out.mkdir(exist_ok=False)
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark = False
    torch.set_float32_matmul_precision('high')
    original = json.loads((pilot.SUMMARY / 'training.json').read_text())
    assert original['protocol'] == CFG
    assert pilot.digest((pilot.DATA / 'index.json').read_bytes()) == original['input_sha256']
    meta, inputs, gt = pilot.load_data()
    groups = meta['instance']
    splits = {s: [i for i, o in enumerate(groups) if o['split'] == s] for s in ('fit', 'dev', 'test')}
    for split, ids in splits.items():
        assert [groups[i]['id'] for i in ids] == original['splits'][split]
    assert [groups[i]['obj'] for i in splits['test']] == [k for k in FAMILIES for _ in range(4)]
    codes = torch.tensor([pilot.lamp_vector(*s) for s in meta['lights']], device='cuda', dtype=torch.float)
    frames = {s: torch.tensor([i*len(codes)+j for i in splits[s] for j in range(len(codes))], device='cuda')
              for s in ('test', 'dev')}
    w, h = CFG['output_wh']
    y, x = torch.meshgrid(torch.arange(h), torch.arange(w), indexing='ij')
    rays = torch.stack([x+.5-w/2, h/2-y-.5])[None].cuda() / meta['focal_px']
    prior, _ = pilot.prior_features(inputs)
    j, side = rgb_only_features(groups, inputs[0])
    # Privileged silhouette diagnostic: no lamp code, class, pose or appearance.
    masks = gt[2].expand(-1, 3, -1, -1).half()
    (mask_prior, j_prior), _ = pilot.prior_features([masks, j])
    tiled_masks = masks.repeat_interleave(len(codes), 0)
    tiled_prior = [f.repeat_interleave(len(codes), 0) for f in mask_prior]
    controls = {
        'bayer_J': ('J_L', [None, j, None, None, None, None], [None, j_prior]),
        'bayer_qu': ('qu_L', [None, j, None, side, None, None], [None, j_prior]),
        'bayer_native_qu': ('qu_L', [None, inputs[0], None, side, None, None], [None, prior[0]]),
        'oracle_outline': ('RGB', [tiled_masks, None, None, None, None, None], [tiled_prior, None]),
    }
    scores, spatial, records = {}, {}, []
    for seed in CFG['training_seeds']:
        schedule = pilot.batches(np.random.default_rng(seed), splits['fit'], len(codes), CFG['steps'])
        schedule_hash = pilot.digest(schedule.cpu().numpy().tobytes())
        for arm in ('RGB_L', 'J_L', 'qu_L'):
            path = pilot.OUTPUT / f'{arm}_{seed}.pt'
            ref = next(r for r in original['records'] if r['seed'] == seed and r['arm'] == arm)
            assert ref['schedule_sha256'] == schedule_hash
            assert ref['weights_sha256'] == pilot.digest(path.read_bytes())
            assert ref['scores_sha256'] == pilot.digest(path.with_suffix('.npz').read_bytes())
            model = pilot.SurfaceNet(arm).to('cuda', memory_format=torch.channels_last).eval()
            model.load_state_dict(torch.load(path, map_location='cuda', weights_only=True))
            with np.load(path.with_suffix('.npz')) as data:
                base = {s: data[s] for s in frames}
            replay = pilot.evaluate(arm, model, frames['test'], inputs, prior, codes, gt)
            np.testing.assert_allclose(replay, base['test'], atol=.002, rtol=.0002)
            scores.setdefault(arm, []).append(base)
            local = spatial_checks(model, arm, splits['test'], inputs, prior, codes, gt, groups, rays, meta)
            spatial.setdefault(arm, []).append(local)
            np.savez_compressed(out / f'{arm}_{seed}_local.npz', **local)
        for name, (arm, features, pyramid) in controls.items():
            model = train(arm, seed, schedule, features, pyramid, codes, gt)
            result = {s: pilot.evaluate(arm, model, idx, features, pyramid, codes, gt) for s, idx in frames.items()}
            assert all(np.isfinite(v).all() for v in result.values())
            scores.setdefault(name, []).append(result)
            path = out / f'{name}_{seed}.pt'
            torch.save(model.state_dict(), path)
            np.savez_compressed(path.with_suffix('.npz'), **result)
            records.append(dict(name=name, seed=seed, schedule_sha256=schedule_hash,
                                weights_sha256=pilot.digest(path.read_bytes()),
                                scores_sha256=pilot.digest(path.with_suffix('.npz').read_bytes())))
            print(seed, name, 'finished', flush=True)
    result = summarize(scores, spatial, meta)
    print(json.dumps(result, indent=2, allow_nan=False))
    result.update(posthoc=True, protocol=CFG, records=records, input_sha256=original['input_sha256'])
    (out / 'diagnostics.json').write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', default='dofp_pilot_diagnostics')
    main(parser.parse_args().run)
