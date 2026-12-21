"""Recompute stored full-development normal scores and time online B0/B2 forward calls."""
import json
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

import run_oblique as ob
from sfpuel_same_models import Samples,batch,forward,ROOT,NAMES


@torch.inference_mode()
def run():
    ob.init()
    folder=ROOT/'cache/oblique_sf_full'
    spec=json.loads((ROOT/'polar_representation/evidence/sfpuel_training_split_v1.json').read_text())
    ids=spec['development']
    assert len(ids)==2007 and not set(x[:5] for x in ids)&set(x[:5] for x in spec['fit'])
    assert all(i in ids for i in NAMES)
    back={a:ob.backbone(a=='B2') for a in ('polar','B2')}
    models={};results={};recomputed={}
    for seed in ob.CFG['seeds']:
        results[seed]=json.loads((folder/f'run{seed}.json').read_text())
        assert results[seed]['ids']==ids
        for arm,sha in results[seed]['weights'].items():
            path=folder/f'{arm}_{seed}.pt'
            assert ob.exp.digest(path)==sha
            model=ob.make_net(arm,seed).eval()
            model.load_state_dict(torch.load(path,map_location='cuda',weights_only=True))
            models[seed,arm]=model
            recomputed[seed,arm]=[]
    loader=DataLoader(Samples(ids,True),batch_size=2,num_workers=3,pin_memory=True)
    with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
        for block,raw in enumerate(loader):
            j,qu,x,n,mask=batch(raw)
            prior={a:ob.p.rgb_prior(m,j) for a,m in back.items()}
            for (seed,arm),model in models.items():
                pred=forward(model,arm,j,qu,x,prior['B2' if arm=='B2' else 'polar'])
                angle=(pred*n).sum(1,keepdim=True).clamp(-1,1).acos().rad2deg()
                recomputed[seed,arm].extend(ob.p.masked(angle,mask).cpu().tolist())
            if block%250==0:print('replay',block,flush=True)
    worst=0.
    for key,values in recomputed.items():
        expected=results[key[0]]['scores'][key[1]]
        np.testing.assert_allclose(values,expected,rtol=.0002,atol=.003)
        worst=max(worst,float(np.max(np.abs(np.array(values)-expected))))
    # Fixed first twelve inputs; preprocessing excluded from both model times.
    inputs=[batch(row)[:3] for row in DataLoader(Samples(ids[:12],True),batch_size=1)]
    blocks=[]
    with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
        for seed in ob.CFG['seeds']:
            for r in range(3):
                for arm in (['polar','B2'] if (seed+r)%2 else ['B2','polar']):
                    def infer(args):
                        return forward(models[seed,arm],arm,*args,ob.p.rgb_prior(back[arm],args[0]))
                    for item in inputs:infer(item)
                    torch.cuda.synchronize()
                    times=[]
                    for item in inputs*5:
                        t=time.perf_counter_ns();pred=infer(item);torch.cuda.synchronize()
                        times.append((time.perf_counter_ns()-t)/1e6)
                    assert torch.isfinite(pred).all()
                    blocks.append(dict(seed=seed,arm=arm,ms=times))
    summary={}
    for arm in back:
        arr=np.array([x['ms'] for x in blocks if x['arm']==arm])
        summary[arm]=dict(mean_median=float(np.median(arr,axis=1).mean()),p95=float(np.percentile(arr,95)),
                          parameters=sum(v.numel() for net in (back[arm],models[601,arm]) for v in net.parameters()))
    record=dict(summary=summary,blocks=blocks,replayed=len(recomputed),images=len(ids),max_delta=worst,
                inputs=ids[:12],device=torch.cuda.get_device_name(),precision='BF16 autocast, FP32 normals, batch one',
                source_sha=ob.exp.digest(Path(__file__)))
    with (folder/'timing.json').open('x') as f:json.dump(record,f,indent=2,allow_nan=False)
    print(summary,'max replay change',worst)


if __name__=='__main__':run()
