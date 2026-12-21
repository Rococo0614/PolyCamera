"""Replay the matched sampling arms and test foreground cosine supervision alone at native RAW."""
from __future__ import annotations

import json
import platform
from pathlib import Path

import numpy as np
import torch

import run_lucid_sampling as exp
from polrep.lucid_sampling import decode_polar, verify_layout


DEST = exp.OUT / 'normal_only'
CFG = exp.CFG
ARMS = CFG['arms'] + ['coincident_J', 'coincident_qu']


def reload_net(path):
    net = exp.pilot.SurfaceNet('qu_blind').to('cuda', memory_format=torch.channels_last)
    net.load_state_dict(torch.load(path, map_location='cuda', weights_only=True))
    return net.eval()


@torch.no_grad()
def coincident(records, backbone):
    """Counterfactual: 4 co-located analyzers before quantization, no mosaic/interpolation."""
    measurements = []
    for o in records:
        with np.load(exp.DATA/(o['id']+'.npz')) as z:
            s, q, u = torch.from_numpy(z['optical']).cuda().permute(2,3,0,1)
        # Integrate over a complete 4x4 cell first, then quantize each analyzer.
        dirs = (torch.cat((s+q,s+u,s-q,s-u))[None]*(.5*4095/.16)).round().clamp(0,4095)
        measurements.append(decode_polar(dirs, dirs.amax(1,keepdim=True)<4095))
    j, side = (torch.cat(seq).half() for seq in zip(*measurements))
    pyramids = [exp.pilot.rgb_prior(backbone, x.float()) for x in j.split(2)]
    prior = tuple(torch.cat(v).half() for v in zip(*pyramids))
    return {'coincident_J':(j,None,prior), 'coincident_qu':(j,side,prior)}


def fit(seed, sensor, schedule, gt):
    torch.manual_seed(seed)
    net = exp.pilot.SurfaceNet('qu_blind').to('cuda', memory_format=torch.channels_last)
    opt = torch.optim.AdamW(net.parameters(), lr=CFG['lr'], weight_decay=1e-4, fused=True)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(opt, len(schedule), eta_min=.08*CFG['lr'])
    for ids in schedule:
        opt.zero_grad(set_to_none=True)
        with torch.autocast(device_type='cuda', dtype=torch.bfloat16):
            n = exp.predict(net, sensor, ids)[2]
        loss = exp.pilot.masked(1-(n*gt[1][ids]).sum(1,keepdim=True),gt[2][ids]).mean()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 2., error_if_nonfinite=True)
        opt.step()
        scheduler.step()
    return net.eval()


@torch.no_grad()
def evaluate(net, sensor, gt, records, tag=None):
    scores = {}
    for i,o in enumerate(records):
        if o['split']=='fit':
            continue
        n = exp.predict(net, sensor, torch.tensor([i], device='cuda'))[2]
        angle = (n*gt[1][i]).sum(1).clamp(-1,1).acos().rad2deg()[gt[2][i].bool()]
        scores[o['id']] = [float(angle.mean()), float((angle<11.25).float().mean()),
                           float((angle<22.5).float().mean())]
        if tag and o['split']=='demo':
            np.savez_compressed(DEST/f"{tag}_{o['obj']}.npz",normal=n[0].cpu().numpy())
    return scores


def run():
    assert 'microsoft' in platform.release().lower()
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark = False
    torch.set_float32_matmul_precision('high')
    verify_layout('cuda')
    records = exp.dataset(False)
    ids = [i for i,o in enumerate(records) if o['split']=='fit']
    headers = json.loads((exp.OUT/'settings.json').read_text())
    assert headers['config'] == CFG and headers['index_sha256'] == exp.digest(exp.DATA/'index.json')
    for name,sha in headers['scripts'].items():
        folder = 'scripts' if name.startswith('run_') else 'src/polrep'
        assert exp.digest(exp.ROOT/'polar_representation'/folder/name) == sha
    assert exp.digest(exp.pilot.MODEL/'pytorch_model.bin') == headers['backbone_sha256']
    backbone = exp.pilot.SegformerModel.from_pretrained(str(exp.pilot.MODEL),local_files_only=True).cuda().eval()
    backbone.requires_grad_(False)
    DEST.mkdir(exist_ok=True)
    settings = dict(arms=ARMS, loss='object mean foreground cosine', script=exp.digest(Path(__file__)),
                    original=exp.digest(exp.OUT/'settings.json'), metrics=['normal_deg','acc11','acc22'])
    marker = DEST/'settings.json'
    if marker.exists():
        assert json.loads(marker.read_text()) == settings
    else:
        marker.write_text(json.dumps(settings,indent=2)+'\n')
    audit = {}
    for wh in CFG['raw_wh']:
        sensors, gt, _ = exp.prepare(wh, records, backbone, False)
        native = wh == CFG['raw_wh'][-1]
        if native:
            sensors.update(coincident(records, backbone))
        for seed in CFG['seeds']:
            rows = np.random.default_rng(seed).choice(ids, size=(CFG['steps'],CFG['batch']))
            schedule = torch.from_numpy(rows).cuda()
            sha = exp.pilot.digest(rows.tobytes())
            for name in CFG['arms']:
                tag = f'{wh[0]}_{name}_{seed}'
                old = json.loads((exp.OUT/f'{tag}.json').read_text())
                weights = exp.OUT/f'{tag}.pt'
                assert old['weights_sha256'] == exp.digest(weights) and sha == old['schedule_sha256']
                new = exp.evaluate(reload_net(weights),sensors[name],gt,records,None)
                assert new.keys()==old['scores'].keys()
                a, b = [np.array(list(d.values()), dtype=float) for d in (new,old['scores'])]
                np.testing.assert_allclose(a,b,atol=.002,rtol=.0002,equal_nan=True)
                audit[tag] = float(np.nanmax(np.abs(a-b)))
            print('replayed',wh,seed,flush=True)
            if not native:
                continue
            for name in ARMS:
                tag = f'{wh[0]}_{name}_{seed}'
                out, weights = DEST/f'{tag}.json', DEST/f'{tag}.pt'
                if not out.exists():
                    net = fit(seed,sensors[name],schedule,gt)
                    scores = evaluate(net,sensors[name],gt,records,tag if seed==CFG['seeds'][0] else None)
                    torch.save(net.state_dict(),weights)
                    row = dict(arm=name, wh=wh, seed=seed, weights_sha256=exp.digest(weights),
                               schedule_sha256=sha, scores=scores)
                    out.write_text(json.dumps(row,indent=2,allow_nan=False)+'\n')
                saved = json.loads(out.read_text())
                assert saved['weights_sha256']==exp.digest(weights) and saved['schedule_sha256']==sha
                replay = evaluate(reload_net(weights),sensors[name],gt,records)
                assert saved['scores'].keys()==replay.keys()
                a, b = [np.array(list(d.values())) for d in (replay,saved['scores'])]
                np.testing.assert_allclose(a,b,atol=.002,rtol=.0002)
                audit['normal_'+tag] = float(np.abs(a-b).max())
                print('normal only',tag,'verified',flush=True)
        del sensors, gt
    print('reloaded',len(audit),'largest absolute change',max(audit.values()))
    (DEST/'replay.json').write_text(json.dumps(audit,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    run()
