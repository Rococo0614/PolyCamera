"""Matched normal-only B0/B2 comparison for the short opening report. K=1, native DoFP."""
from __future__ import annotations

import argparse
import json
import platform
import time
import urllib.request
from pathlib import Path

import numpy as np
import torch
from torch import nn

import run_lucid_sampling as exp
from audit_lucid_sampling import DEST, evaluate
from polrep.lucid_sampling import Mosaic, decode_polar


P = exp.pilot
CFG = exp.CFG
CACHE = exp.ROOT/'cache/dofp_capacity_b2'
RESULTS = exp.ROOT/'demo/pre_unit/dofp_resolution/backbone_pair.json'
REV = '3bb39e8739149c3777d0325349b2a6c32c6413db'
SHA = '4500b5665471b593e6757e15bcca5034f433fe3902fe8ec2b7230774a57f264f'


def download():
    CACHE.mkdir(exist_ok=True)
    for name in ('config.json','pytorch_model.bin'):
        path = CACHE/name
        if not path.exists():
            url = f'https://huggingface.co/nvidia/mit-b2/resolve/{REV}/{name}'
            with urllib.request.urlopen(url,timeout=150) as f:
                data = f.read()
            if name.endswith('bin') and P.digest(data)!=SHA:
                raise ValueError('Unexpected MiT-B2 weights')
            path.write_bytes(data)
        print(name,exp.digest(path))


def model(key, seed):
    torch.manual_seed(seed)
    net = P.SurfaceNet('qu_blind')
    if key=='B2':
        # Only change the four input widths. Other randomly initialized weights match B0.
        net.proj = nn.ModuleList(nn.Conv2d(c,12,1) for c in (64,128,320,512))
    return net.to('cuda',memory_format=torch.channels_last)


def fit(net, sensor, ids, gt):
    opt = torch.optim.AdamW(net.parameters(),lr=CFG['lr'],weight_decay=1e-4,fused=True)
    lr = torch.optim.lr_scheduler.CosineAnnealingLR(opt,len(ids),eta_min=.08*CFG['lr'])
    for batch in ids:
        opt.zero_grad(set_to_none=True)
        with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
            pred = exp.predict(net,sensor,batch)[2]
        loss = P.masked(1-(pred*gt[1][batch]).sum(1,keepdim=True),gt[2][batch]).mean()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
        opt.step()
        lr.step()


@torch.inference_mode()
def benchmark(nets, backbones, mosaic, raw, images, gt, test, records, scores, seed):
    # No cached backbone features in either scope. Shared sample and timing order.
    def predict(key, i, scope):
        if scope=='raw':
            j,side = decode_polar(*mosaic(raw[i]))
        else:
            j,side = images[0][i:i+1],images[1][i:i+1]
        j = j.half().float()
        prior = [t.half().float() for t in P.rgb_prior(backbones[key],j)]
        return nets[key](j,side.half().float(),code,prior)[2]
    code = torch.zeros(1,7,device='cuda')
    rows = []
    for key in nets:
        for i in test:
            n = predict(key,i,'raw')
            angle = (n*gt[1][i]).sum(1).clamp(-1,1).acos().rad2deg()[gt[2][i].bool()].mean()
            np.testing.assert_allclose(angle.item(),scores[key][records[i]['id']][0],atol=.04)
    for r in range(3):
        for scope in ['model','raw']:
            for key in (['B0','B2'] if (r+seed)%2 else ['B2','B0']):
                for i in test:
                    predict(key,i,scope)
                torch.cuda.synchronize()
                times = []
                for i in test*5:
                    start = time.perf_counter_ns()
                    n = predict(key,i,scope)
                    torch.cuda.synchronize()
                    times.append((time.perf_counter_ns()-start)/1e6)
                assert torch.isfinite(n).all()
                rows.append(dict(key=key,scope=scope,seed=seed,block=r,ms=times))
    return rows


def main():
    assert 'microsoft' in platform.release().lower()
    assert not RESULTS.exists(), 'Use a fresh results path for a new benchmark'
    torch.set_float32_matmul_precision('high')
    torch.backends.cudnn.benchmark = False
    torch.set_num_threads(3)
    records = exp.dataset(False)
    fit_ids = [i for i,o in enumerate(records) if o['split']=='fit']
    test = [i for i,o in enumerate(records) if o['split']=='test']
    assert len(test)==12 and len(fit_ids)==36
    assert exp.digest(P.MODEL/'pytorch_model.bin')==P.CFG['sha256']
    assert exp.digest(CACHE/'pytorch_model.bin')==SHA
    backbones = {}
    for key,path in [('B0',P.MODEL),('B2',CACHE)]:
        net,info = P.SegformerModel.from_pretrained(str(path),local_files_only=True,output_loading_info=True)
        assert not any(info[k] for k in ('missing_keys','mismatched_keys','error_msgs'))
        backbones[key] = net.cuda().eval().requires_grad_(False)
    wh = CFG['raw_wh'][-1]
    bank,gt,_ = exp.prepare(wh,records,backbones['B0'],False)
    images = bank['polar'][:2]
    sensors = {'B0':bank['polar']}
    del bank
    with torch.no_grad():
        chunks = [P.rgb_prior(backbones['B2'],x.float()) for x in images[0].split(2)]
        sensors['B2'] = (*images,tuple(torch.cat(v).half() for v in zip(*chunks)))
    del chunks
    mosaic = Mosaic(wh,CFG['output_wh'],True,'cuda')
    raw = {}
    for i in test:
        with np.load(exp.DATA/(records[i]['id']+'.npz')) as z:
            raw[i] = torch.tensor(z['raw2448'][1],device='cuda',dtype=torch.float32)
    results = dict(scripts_sha256=exp.digest(Path(__file__)),b2_revision=REV,b2_sha256=SHA,
                   b0_sha256=P.CFG['sha256'],device=torch.cuda.get_device_name(),torch=torch.__version__,
                   index_sha256=exp.digest(exp.DATA/'index.json'),config=CFG,test=[records[i]['id'] for i in test],
                   counts={},runs=[],timing=[],summary={})
    for seed in CFG['seeds']:
        rows = np.random.default_rng(seed).choice(fit_ids,size=(CFG['steps'],CFG['batch']))
        old = json.loads((DEST/f'2448_polar_{seed}.json').read_text())
        assert P.digest(rows.tobytes())==old['schedule_sha256']
        nets,scores = {},{}
        for key in ('B0','B2'):
            net = model(key,seed)
            path = (DEST if key=='B0' else CACHE)/f'2448_polar_{seed}.pt'
            if key=='B0':
                assert exp.digest(path)==old['weights_sha256']
            else:
                fit(net,sensors[key],torch.from_numpy(rows).cuda(),gt)
                torch.save(net.state_dict(),path)
            net.load_state_dict(torch.load(path,map_location='cuda',weights_only=True))
            nets[key] = net.eval()
            scores[key] = evaluate(net,sensors[key],gt,records)
            if key=='B0':
                for obj in results['test']:
                    np.testing.assert_allclose(scores[key][obj],old['scores'][obj],atol=.002)
            results['counts'][key] = [sum(p.numel() for p in module.parameters()) for module in (backbones[key],net)]
            results['runs'].append(dict(seed=seed,key=key,weights=exp.digest(path),schedule=old['schedule_sha256'],
                                        test_metrics=[scores[key][name] for name in results['test']]))
            print(seed,key,np.mean(results['runs'][-1]['test_metrics'],axis=0),flush=True)
        results['timing'].extend(benchmark(nets,backbones,mosaic,raw,images,gt,test,records,scores,seed))
    for k in ('B0','B2'):
        a = np.array([r['test_metrics'] for r in results['runs'] if r['key']==k])
        d = dict(params=sum(results['counts'][k]),metrics=a.mean((0,1)).tolist(),by_seed=a[:,:,0].mean(1).tolist())
        for scope in ('model','raw'):
            arr = np.array([r['ms'] for r in results['timing'] if r['key']==k and r['scope']==scope])
            assert arr.shape==(9,60)
            d[scope] = dict(ms=float(np.median(arr,axis=1).mean()),p95=float(np.percentile(arr,95)))
        results['summary'][k]=d
    print(results['summary'])
    with RESULTS.open('x') as f:
        json.dump(results,f,indent=2,allow_nan=False)


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--download',action='store_true')
    if cli.parse_args().download:
        download()
    else:
        main()
