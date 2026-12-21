"""Re-score the oblique normal/height outputs, export surface data and time paired backbones."""
import argparse
import json
from pathlib import Path

import numpy as np
import torch

import run_oblique as ob
from compare_lucid_backbones import benchmark
from polrep.lucid_sampling import Mosaic

OUT=ob.ROOT/'cache/oblique_replay'


def net_for(tag,arm,seed):
    w=ob.OUT/f'{tag}.pt'
    with np.load(w.with_suffix('.npz')) as rec:
        assert str(rec['weights'])==ob.exp.digest(w)
    model=ob.make_net(arm,seed)
    model.load_state_dict(torch.load(w,weights_only=True,map_location='cuda'))
    return model.eval()


@torch.no_grad()
def replay():
    gt,geo=ob.ground();back=ob.backbone()
    changes={}
    for wh in ob.CFG['scales']:
        inputs,qu,dirs,diagnostics=ob.fixed_sensors(wh,back,ob.RECORDS,gt)
        np.testing.assert_allclose(diagnostics,np.load(ob.OUT/f'quality_{wh[0]}.npz')['sensor'],atol=1e-5)
        if wh==ob.CFG['native_wh']:
            inputs['B2']=(*inputs['polar'][:2],ob.pyramid(ob.backbone(True),inputs['polar'][0]))
        for seed in ob.CFG['seeds']:
            for arm,sensor in inputs.items():
                for head in ('N','J'):
                    tag=f'{wh[0]}_{head}_{arm}_{seed}'
                    path=ob.OUT/(tag+'.npz')
                    if not path.exists():continue
                    net=net_for(tag,arm,seed)
                    result=ob.evaluate(net,sensor,gt,geo,head=='N',tag,False)
                    with np.load(path) as z:
                        for key,arr in result.items():
                            np.testing.assert_allclose(arr,z[key],atol=.002,rtol=.0002,equal_nan=True)
                        changes[tag]=float(np.nanmax(np.abs(result['test']-z['test'])))
                    if wh[0]==2448 and arm in ('polar','rgb','attn_physics','phase','B2'):
                        for i in ob.SPLIT['test']+ob.SPLIT['demo']:
                            idx=torch.tensor([i],device='cuda')
                            pred=ob.exp.predict(net,sensor,idx)
                            values=dict(n=pred[2][0].permute(1,2,0).cpu().numpy())
                            if head=='J':
                                values.update(height=pred[0][0,0].cpu().numpy(),fg=(pred[1][0,0]>0).cpu().numpy(),
                                              edge=pred[3][0,0].sigmoid().cpu().numpy())
                            ob.save(OUT/f"{tag}_{ob.RECORDS[i]['id']}.npz",**values)
                    if wh[0]==2448 and head=='J' and arm in ('polar','phase','attn_physics','tangent','optical'):
                        residuals=[]
                        for i in ob.SPLIT['test']:
                            idx=torch.tensor([i],device='cuda')
                            pred=ob.exp.predict(net,sensor,idx)
                            vals=ob.physical('attn_physics',pred,[t[idx] for t in gt],qu[idx].float(),dirs[idx].float(),geo)
                            residuals.append([float(vals[k]) for k in ('meas','geom','phase')])
                        ob.save(OUT/f'{tag}_residual.npz',loss=residuals)
            print('replayed',wh,seed,len(changes),flush=True)
        del inputs,dirs,qu
    assert len(changes)==99
    (OUT/'replay.json').write_text(json.dumps(changes,indent=2))


@torch.inference_mode()
def timing():
    gt,_=ob.ground();wh=ob.CFG['native_wh']
    test=ob.SPLIT['test']
    dec=Mosaic(wh,ob.CFG['score_wh'],True,'cuda')
    raw={};images=[torch.empty((len(ob.RECORDS),ch,ob.H,ob.W),device='cuda',dtype=torch.float16) for ch in (3,12)]
    for i in test:
        with ob.field(ob.RECORDS[i]) as z:raw[i]=torch.tensor(z['g1'][1],device='cuda',dtype=torch.float32)
        x,q=ob.decode_polar(*dec(raw[i]));images[0][i]=x[0];images[1][i]=q[0]
    back={'B0':ob.backbone(),'B2':ob.backbone(True)}
    timing=[];counts={}
    for seed in ob.CFG['seeds']:
        nets={};scores={}
        for key,arm in [('B0','polar'),('B2','B2')]:
            tag=f'2448_N_{arm}_{seed}'
            nets[key]=net_for(tag,arm,seed)
            rec=np.load(ob.OUT/f'{tag}.npz')['test']
            scores[key]={ob.RECORDS[i]['id']:rec[j] for j,i in enumerate(test)}
            counts[key]=sum(v.numel() for net in (nets[key],back[key]) for v in net.parameters())
        timing.extend(benchmark(nets,back,dec,raw,images,gt,test,ob.RECORDS,scores,seed))
    result=dict(counts=counts,timing=timing,torch=torch.__version__,device=torch.cuda.get_device_name())
    with (OUT/'timing.json').open('x') as f:json.dump(result,f,allow_nan=False)
    print(counts,'timing complete')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument('--timing',action='store_true')
    ob.init();OUT.mkdir(exist_ok=True)
    if cli.parse_args().timing:timing()
    else:replay()
