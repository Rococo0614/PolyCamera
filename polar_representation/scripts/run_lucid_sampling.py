"""WSL: vary single-frame sampling before demosaicing at a fixed output grid and budget."""
from __future__ import annotations

import argparse
import io
import json
import platform
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

import run_controlled_surface as pilot
from polrep.lucid_sampling import Mosaic, decode_bayer, decode_polar, verify_layout


ROOT = pilot.ROOT
DATA = ROOT/'cache/dofp_lucid_native'
OUT = ROOT/'cache/dofp_lucid_models'
CFG = json.loads((ROOT/'polar_representation/configs/lucid_sampling.json').read_text())
METRICS = ['normal_deg', 'height_mm', 'acc11', 'acc22', 'iou', 'step_rise_mm', 'cup_top_mm']


def digest(path):
    return pilot.digest(path.read_bytes())


def dataset(smoke):
    plan = json.loads((DATA/'plan.json').read_text())
    assert plan['config'] == CFG and plan['camera']['polarizer_tile_deg'] == [[90,45],[135,0]]
    assert plan['axes'] == ['bayer', 'cpfa', 'cpfa_no_linear_polarization']
    if smoke:
        return [dict(o, sha256=digest(DATA/(o['id']+'.npz'))) for o in plan['jobs'][:3]]
    index = json.loads((DATA/'index.json').read_text())
    assert index['plan_sha256'] == digest(DATA/'plan.json')
    records = index['records']
    assert [{k:v for k,v in r.items() if k!='sha256'} for r in records] == plan['jobs']
    ref = json.loads((pilot.SUMMARY/'training.json').read_text())
    for split, ids in ref['splits'].items():
        assert [r['id'] for r in records if r['split']==split] == ids
    assert plan['source_sha256'] == ref['input_sha256']
    return records


@torch.no_grad()
def prepare(wh, records, backbone, export):
    bayer = Mosaic(wh, CFG['output_wh'], False, 'cuda')
    polar = Mosaic(wh, CFG['output_wh'], True, 'cuda')
    gt, bank, diagnostics = [], [], {}
    for obj in records:
        blob = (DATA/(obj['id']+'.npz')).read_bytes()
        assert pilot.digest(blob) == obj['sha256']
        with np.load(io.BytesIO(blob), allow_pickle=False) as z:
            raw = torch.from_numpy(z[f'raw{wh[0]}']).cuda().float()
            assert raw.shape == (3, wh[1], wh[0]) and raw.max() <= 4095
            h, n, m = [torch.from_numpy(z[key]).cuda().float() for key in ('height','normal','mask')]
            gt.append((h[None], n.permute(2,0,1), m[None]))
            # This ideal reference never enters the feature bank or the loss.
            ref = torch.from_numpy(z['optical']).cuda().permute(2,3,0,1)
        rgb, grad = decode_bayer(*bayer(raw[0]))
        j, qu = decode_polar(*polar(raw[1]))
        nj, nq = decode_polar(*polar(raw[2]))
        bank.append(tuple(x.half() for x in (rgb,grad,j,qu,nj,nq)))
        q0, u0 = ref[1:] / ref[0].clamp_min(1e-8)
        valid = (m > 0) & (ref[0]*4095/.16 >= 12) & (qu[0,6:9] > 0) & (nq[0,6:9] > 0)
        error = torch.hypot(qu[0,:3]-q0, qu[0,3:6]-u0)
        diagnostics[obj['id']] = dict(fraction=float(valid.sum()/(3*m.sum())),
                                      qu_error=float(error[valid].mean()),
                                      pseudo_dolp=float(nq[0,9:][valid].mean()))
        if export and obj['split']=='demo':
            np.savez_compressed(OUT/f"{wh[0]}_{obj['obj']}_input.npz", rgb=rgb[0].cpu().numpy(),
                                qu=qu[0].cpu().numpy(), null=nq[0].cpu().numpy())
    del bayer, polar
    height, normal, mask = (torch.stack(a) for a in zip(*gt))
    boundary = (F.max_pool2d(height,3,1,1)+F.max_pool2d(-height,3,1,1)>4).float()
    rgb, grad, j, qu, nj, nq = [torch.cat(v) for v in zip(*bank)]
    del bank, gt

    def pyramid(x):
        chunks = [pilot.rgb_prior(backbone, b.float()) for b in x.split(2)]
        return tuple(torch.cat(v).half() for v in zip(*chunks))

    br, bp, bn = pyramid(rgb), pyramid(j), pyramid(nj)
    sensors = {'rgb':(rgb,None,br), 'rgb_grad':(rgb,grad,br), 'intensity':(j,None,bp),
               'polar':(j,qu,bp), 'null':(nj,nq,bn)}
    return sensors, (height,normal,mask,boundary), diagnostics


def predict(net, sensor, ids):
    x, side, prior = sensor
    rgb = x[ids].float()
    aux = rgb.repeat(1,4,1,1) if side is None else side[ids].float()
    return net(rgb, aux, rgb.new_zeros((len(ids),7)), [p[ids].float() for p in prior])


def train(seed, sensor, schedule, gt):
    torch.manual_seed(seed)
    net = pilot.SurfaceNet('qu_blind').to('cuda', memory_format=torch.channels_last)
    opt = torch.optim.AdamW(net.parameters(), lr=CFG['lr'], weight_decay=1e-4, fused=True)
    lr = torch.optim.lr_scheduler.CosineAnnealingLR(opt, len(schedule), eta_min=.08*CFG['lr'])
    for ids in schedule:
        opt.zero_grad(set_to_none=True)
        with torch.autocast(device_type='cuda', dtype=torch.bfloat16):
            pred = predict(net, sensor, ids)
        loss = pilot.objective('qu_blind', pred, [v[ids] for v in gt], None, None, None, pilot.CFG['loss'])
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 2., error_if_nonfinite=True)
        opt.step()
        lr.step()
    return net.eval()


@torch.no_grad()
def evaluate(net, sensor, gt, records, tag):
    scores = {}
    for i, o in enumerate(records):
        if o['split']=='fit':
            continue
        ids = torch.tensor([i], device='cuda')
        height, normal, mask, _ = (v[ids] for v in gt)
        h, fg, n, _, _ = predict(net, sensor, ids)
        delta = (height-h).abs()
        angle = torch.rad2deg((normal*n).sum(1, keepdim=True).clamp(-1,1).acos())
        def mean(v):
            return float(pilot.masked(v, mask))
        pred_fg = fg > 0
        iou = float((pred_fg * mask).sum()/((mask+pred_fg)>0).sum())
        rise, top = None, None
        if o['obj']=='step':
            levels = (height*4/height.max()).round()
            planes = [mask*(normal[:,2:3]>.999)*(levels==k) for k in range(1,5)]
            residual = torch.cat([pilot.masked(h-height, region) for region in planes])
            rise = float(residual.diff().abs().mean())
        elif o['obj']=='cup':
            top = float(pilot.masked(delta, mask*(height>=height.max()-1.5)))
        scores[o['id']] = [mean(angle), mean(delta), mean(angle<11.25), mean(angle<22.5), iou, rise, top]
        if tag and o['split']=='demo':
            np.savez_compressed(OUT/f"{tag}_{o['obj']}.npz", height=h[0,0].cpu().numpy(),
                                normal=n[0].cpu().numpy(), fg=pred_fg[0,0].cpu().numpy())
    return scores


def run(smoke):
    assert 'microsoft' in platform.release().lower()
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark = False
    torch.set_float32_matmul_precision('high')
    verify_layout('cuda')
    objects = dataset(smoke)
    assert digest(pilot.MODEL/'pytorch_model.bin') == pilot.CFG['sha256']
    backbone = pilot.SegformerModel.from_pretrained(str(pilot.MODEL),local_files_only=True).cuda().eval()
    backbone.requires_grad_(False)
    assert sum(p.numel() for p in backbone.parameters()) == 3319392
    fit = [i for i,o in enumerate(objects) if o['split']=='fit' or smoke]
    headers = dict(config=CFG, torch=torch.__version__, gpu=torch.cuda.get_device_name(),
                   metrics=METRICS, backbone_sha256=pilot.CFG['sha256'], loss=pilot.CFG['loss'])
    if not smoke:
        headers['index_sha256'] = digest(DATA/'index.json')
        headers['scripts'] = {p.name:digest(p) for p in (Path(__file__),Path(pilot.__file__),
            ROOT/'polar_representation/src/polrep/lucid_sampling.py',
            ROOT/'polar_representation/src/polrep/controlled_surface.py')}
        OUT.mkdir(exist_ok=True)
        marker = OUT/'settings.json'
        if marker.exists():
            assert json.loads(marker.read_text()) == headers, 'Refusing to mix runs'
        else:
            marker.write_text(json.dumps(headers, indent=2)+'\n')
    for wh in CFG['raw_wh']:
        start = time.monotonic()
        sensors, gt, diagnostic = prepare(wh, objects, backbone, not smoke)
        print('ready',wh,'seconds',round(time.monotonic()-start,1),'peak GiB',
              round(torch.cuda.max_memory_allocated()/2**30,2),flush=True)
        if not smoke:
            (OUT/f'{wh[0]}_sensor.json').write_text(json.dumps(diagnostic,indent=2,allow_nan=False)+'\n')
        for seed in CFG['seeds'][:1] if smoke else CFG['seeds']:
            schedule = np.random.default_rng(seed).choice(fit, size=(3 if smoke else CFG['steps'],CFG['batch']))
            ids = torch.from_numpy(schedule).cuda()
            for arm in CFG['arms']:
                tag = f'{wh[0]}_{arm}_{seed}'
                score, weights = OUT/(tag+'.json'), OUT/(tag+'.pt')
                if not smoke and score.exists():
                    assert json.loads(score.read_text())['weights_sha256'] == digest(weights)
                    continue
                start = time.monotonic()
                net = train(seed, sensors[arm], ids, gt)
                result = evaluate(net, sensors[arm], gt, objects, tag if not smoke and seed==CFG['seeds'][0] else None)
                if not smoke:
                    torch.save(net.state_dict(), weights)
                    rec = dict(wh=wh, seed=seed, arm=arm, weights_sha256=digest(weights),
                               params=sum(p.numel() for p in net.parameters()),
                               schedule_sha256=pilot.digest(schedule.tobytes()), scores=result)
                    tmp = score.with_suffix('.tmp')
                    tmp.write_text(json.dumps(rec,indent=2,allow_nan=False)+'\n')
                    tmp.replace(score)
                print(tag, 'seconds',round(time.monotonic()-start,2),flush=True)
        del sensors, gt


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke',action='store_true')
    run(parser.parse_args().smoke)
