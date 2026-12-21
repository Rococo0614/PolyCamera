"""WSL: frozen-checkpoint lamp interventions and replay of held-out predictions."""
from __future__ import annotations

import json
import platform
import numpy as np
import torch

from run_controlled_surface import (OUTPUT,SUMMARY,CFG,SurfaceNet,load_data,
                                    prior_features,compute,digest,evaluate,lamp_vector)


def main():
    if 'microsoft' not in platform.release().lower():
        raise RuntimeError('Use WSL for inference')
    torch.set_float32_matmul_precision('high')
    torch.set_num_threads(3)
    meta,inputs,gt=load_data()
    prior,_=prior_features(inputs)
    states=meta['lights']
    groups=meta['instance']
    ids=[i for i,o in enumerate(groups) if o['split']=='test']
    index=torch.tensor([i*len(states)+j for i in ids for j in range(len(states))],device='cuda')
    codes=torch.tensor([lamp_vector(*s) for s in states],dtype=torch.float,device='cuda')
    records=json.loads((SUMMARY/'training.json').read_text())['records']
    # For each perturbation, change only one supplied condition. The images,
    # learned weights and output heads are identical. 45/135 swap excludes U.
    swaps={}
    for key in ('axis','position','power'):
        perm=[]
        for az,tilt,beta,power in states:
            if key=='axis' and beta is not None:
                beta=180-beta
            if key=='position':
                if tilt==45: az=90-az
                else: tilt=90-tilt
            if key=='power': power=1/power
            perm.append(states.index([az,tilt,beta,power]))
        assert sorted(perm)==list(range(len(states)))
        swaps[key]=torch.tensor(perm,device='cuda')
    results=[]
    for seed in CFG['training_seeds']:
        model=SurfaceNet('qu_L').to('cuda',memory_format=torch.channels_last).eval()
        file=OUTPUT/f'qu_L_{seed}.pt'
        r=next(x for x in records if x['seed']==seed and x['arm']=='qu_L')
        assert digest(file.read_bytes())==r['weights_sha256']
        model.load_state_dict(torch.load(file,map_location='cuda',weights_only=True))
        correct=evaluate('qu_L',model,index,inputs,prior,codes,gt)
        orig=np.load(file.with_suffix('.npz'))['test']
        np.testing.assert_allclose(correct,orig,atol=0.002,rtol=0.0002)
        for key,perm in swaps.items():
            bad=evaluate('qu_L',model,index,inputs,prior,codes,gt,perm)
            select=perm.cpu().numpy()!=np.arange(len(states))
            np.testing.assert_allclose(correct[:,~select],bad[:,~select],atol=0.0001)
            delta=(bad[:,select]-correct[:,select]).mean(1)
            results.append(dict(seed=seed,changed=key,posthoc=True,states=int(select.sum()),
                                mean=delta.mean(0).tolist(),object_deltas=delta.tolist()))
        # Conditional consistency test: no changes to the first frame when a
        # neighbouring sample is replaced, for the single-exposure encoder.
        with torch.no_grad():
            a=index[:4]; b=torch.cat((a[:1],index[-3:]))
            x=compute('qu_L',model,a,inputs,prior,codes)[0]
            y=compute('qu_L',model,b,inputs,prior,codes)[0]
            torch.testing.assert_close(x[0],y[0],atol=1e-4,rtol=1e-5)
    (SUMMARY/'lamp_interventions.json').write_text(json.dumps(results,indent=2)+'\n')
    for key in swaps:
        print(key,np.mean([x['mean'] for x in results if x['changed']==key],0))


if __name__=='__main__':
    main()
