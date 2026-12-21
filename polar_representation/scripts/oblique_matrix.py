"""WSL paired 4x3x3 matrix: decode each native RAW first, stream matched batches to all heads."""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

import run_oblique as ob
from polrep.lucid_sampling import Mosaic, decode_polar, tone


L=ob.CFG['lamp']
POOL=ob.ROOT/'cache/oblique_features'
OUT=ob.ROOT/'cache/oblique_matrix'
STATES=[[a,t,b,g] for a,t in L['positions'] for b in L['axes'] for g in L['gain']]
assert len(STATES)==36


@torch.no_grad()
def pack(limit=None):
    POOL.mkdir(exist_ok=True)
    net=ob.backbone()
    wh=ob.CFG['native_wh']
    by,cp=[Mosaic(wh,[ob.W,ob.H],polar,'cuda') for polar in (False,True)]
    t0=time.monotonic()
    records=[(i,o,p,a) for a in range(3) for p in range(4) for i,o in enumerate(ob.RECORDS)]
    for cnt,(i,o,p,a) in enumerate(records[:limit]):
        target=POOL/f'{36*i+9*p+3*a+2:04d}.npz'
        if target.exists():continue
        path=ob.DATA/f"{o['id']}_{p}_{a}.sha256"
        t=time.monotonic()
        while not path.exists():
            if time.monotonic()-t>600:raise FileNotFoundError(path)
            time.sleep(5)
        with ob.field(o,p,a) as z:
            for g in range(3):
                raw=torch.tensor(z[f'g{g}'],device='cuda',dtype=torch.float32)
                rgb=tone(by(raw[0])[0]).half()
                ds,unclip=cp(raw[1]);j,qu=decode_polar(ds,unclip)
                inp=torch.cat((rgb,j.half()),dim=0)
                prior=ob.p.rgb_prior(net,inp.float())
                sample={'rgb':rgb[0],'j':inp[1],'qu':qu[0],'dirs':ds[0]}
                for k,level in enumerate(prior):sample[str(k)]=level
                frame=36*i+9*p+3*a+g
                ob.save(POOL/f'{frame:04d}.npz',**{k:v.half().cpu().numpy() for k,v in sample.items()})
        if cnt%10==0:print('packed',cnt+1,'/',len(records),'seconds',round(time.monotonic()-t0),flush=True)
    if not limit:
        assert all((POOL/f'{i:04d}.npz').is_file() for i in range(len(ob.RECORDS)*36))
        (POOL/'ready.json').write_text(json.dumps(dict(states=STATES,plan=ob.exp.digest(ob.DATA/'plan.json'))))


def fetch(frame):
    with np.load(POOL/f'{frame:04d}.npz') as z:
        return [z[k] for k in ('rgb','j','qu','dirs','0','1','2','3')]


def prefetch(blocks):
    with ThreadPoolExecutor(4) as pool:
        def submit(ids):return [pool.submit(fetch,int(i)) for i in ids]
        pending=submit(blocks[0])
        for k,ids in enumerate(blocks):
            ready=pending
            if k+1<len(blocks):pending=submit(blocks[k+1])
            batch=[torch.from_numpy(np.stack(x)).cuda(non_blocking=True).float() for x in zip(*(f.result() for f in ready))]
            yield torch.as_tensor(ids,device='cuda'),batch


def forward(arm,model,data,codes,frames):
    rgb,j,qu,d,*features=data
    idx=0 if arm in ('RGB','RGB_L') else 1
    x=rgb if idx==0 else j
    if idx==0 or arm=='J_L':side=x.repeat(1,4,1,1)
    elif arm=='raw_L':side=tone(2*d)
    else:side=qu
    return model(x,side,codes,[f[:,idx] for f in features],frames=frames)


def grouped(seed):
    rng=np.random.default_rng(seed)
    obj=rng.choice(ob.SPLIT['fit'],size=(ob.CFG['steps'],1))
    pattern=rng.integers(1,3,size=(len(obj),1))
    pattern[::2]=0
    select=3*pattern+rng.integers(0,3,size=pattern.shape)
    return obj*36+ob.p.group_indices().cpu().numpy()[select[:,0]]


def pairs(seed):
    # Same frame count per update as the oblique fixed protocol (two pairs, or one K4 group).
    v=ob.p.batches(np.random.default_rng(seed),ob.SPLIT['fit'],36,ob.CFG['steps']).cpu().numpy()
    return v[:,[0,1,8,9]]


def train(seed,frames,arms,codes,gt,geo,smoke):
    schedule=pairs(seed) if frames==1 else grouped(seed)
    if smoke:schedule=np.array([[0,0,1,1],[0,1,1,2]])
    rnd=np.random.default_rng(seed+1753)
    nets={};opts={};lr={}
    for arm in arms:
        model=ob.make_net(arm,seed)
        nets[arm]=model
        opts[arm]=torch.optim.AdamW(model.parameters(),lr=ob.CFG['lr'],weight_decay=1e-4,fused=True)
        lr[arm]=torch.optim.lr_scheduler.CosineAnnealingLR(opts[arm],len(schedule),eta_min=ob.CFG['lr']*.08)
    begin=time.monotonic()
    for j,(ids,data) in enumerate(prefetch(schedule)):
        target=[v[ids[::frames]//36] for v in gt]
        for arm,net in nets.items():
            opt=opts[arm];opt.zero_grad(set_to_none=True)
            c=codes[ids%36] if arm!='qu_shuffle' else codes[torch.as_tensor(rnd.integers(36,size=len(ids)),device='cuda')]
            with torch.autocast(device_type='cuda',dtype=torch.bfloat16):pred=forward(arm,net,data,c,frames)
            if frames==1 and arm in ('qu_pair','qu_full'):
                assert (ids[::2]//36==ids[1::2]//36).all()
            cost=ob.loss(arm,pred,target,data[2],data[3],geo)
            cost.backward();torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
            opt.step();lr[arm].step()
        if j%100==0:print('step',seed,frames,j,round(time.monotonic()-begin,1),flush=True)
    for arm,net in nets.items():
        net.eval()
        if smoke:continue
        path=OUT/f'K{frames}_{arm}_{seed}.pt'
        torch.save(net.state_dict(),path)
        net.load_state_dict(torch.load(path,map_location='cuda',weights_only=True))
    return nets,ob.p.digest(schedule.tobytes())


def wrong_state(ids,what):
    v=ids%36
    if what=='axis':return torch.where(v%9>=3,v//9*9+(3-v%9//3)*3+v%3,v)
    if what=='position':return (v//9^1)*9+v%9
    if what=='gain':return v//3*3+2-v%3
    return (v+12)%36


@torch.no_grad()
def evaluate(nets,frames,seed,codes,gt,geo,schedule_hash,smoke):
    groups=np.arange(36).reshape(36,1) if frames==1 else ob.p.group_indices().cpu().numpy()
    records={key:{} for key in nets}
    for split in ('test','dev','demo'):
        rows={key:[] for key in nets};wrong={k:[] for k in ('axis','position','gain')}
        for i in ([0] if smoke else ob.SPLIT[split]):
            o=ob.RECORDS[i]
            local={k:[] for k in (*nets,*wrong)}
            batches=[np.array([0,1,1,2])] if smoke else list(np.split((36*i+groups).ravel(),9))
            for bi,(ids,data) in enumerate(prefetch(batches)):
                target=[v[ids[::frames]//36] for v in gt]
                for arm,net in nets.items():
                    state=wrong_state(ids,'all') if arm=='qu_shuffle' else ids%36
                    pred=forward(arm,net,data,codes[state],frames)
                    value=ob.metrics(pred,target,o['obj'],geo,False,arm=='qu_nohead')
                    local[arm].append(value.cpu().numpy())
                    if not smoke and split=='demo' and seed==601 and bi==0 and arm in ('RGB_L','qu_L','qu_full','J_L'):
                        ob.save(OUT/f"K{frames}_{arm}_{o['obj']}.npz",height=pred[0][:,0].cpu().numpy(),normal=pred[2].cpu().numpy(),fg=(pred[1][:,0]>0).cpu().numpy())
                    if frames==1 and arm=='qu_L' and split=='test':
                        for k in wrong:
                            alt=forward(arm,net,data,codes[wrong_state(ids,k)],frames)
                            local[k].append(ob.metrics(alt,target,o['obj'],geo).cpu().numpy())
            for k in nets:rows[k].append(np.concatenate(local[k]))
            if frames==1 and split=='test':
                for k in wrong:wrong[k].append(np.concatenate(local[k]))
        for arm in nets:records[arm][split]=np.stack(rows[arm])
        if frames==1 and split=='test':records['qu_L'].update({k:np.stack(val) for k,val in wrong.items()})
    if not smoke:
        for arm,rec in records.items():
            assert rec['test'].shape==(12,len(groups),len(ob.METRICS)) and np.isfinite(rec['test'][...,1]).all()
            path=OUT/f'K{frames}_{arm}_{seed}.pt'
            ob.save(path.with_suffix('.npz'),**rec,weights=ob.exp.digest(path),schedule=schedule_hash,metrics=ob.METRICS)
            print('done',frames,arm,seed,flush=True)


def main(smoke):
    if not smoke:
        assert json.loads((POOL/'ready.json').read_text())['plan']==ob.exp.digest(ob.DATA/'plan.json')
    OUT.mkdir(exist_ok=True)
    gt,geo=ob.ground()
    codes=torch.tensor([ob.p.lamp_vector(*state) for state in STATES],device='cuda')
    for seed in ob.CFG['seeds'][:1] if smoke else ob.CFG['seeds']:
        for k,arms in ((1,ob.CFG['single']),(4,ob.CFG['multi'])):
            if not smoke and all((OUT/f'K{k}_{a}_{seed}.npz').exists() for a in arms):continue
            nets,sig=train(seed,k,arms,codes,gt,geo,smoke)
            evaluate(nets,k,seed,codes,gt,geo,sig,smoke)
            del nets
    print('matrix complete',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pack',action='store_true')
    parser.add_argument('--limit',type=int)
    parser.add_argument('--smoke',action='store_true')
    opts=parser.parse_args()
    ob.init()
    if opts.pack:pack(opts.limit)
    else:main(opts.smoke)
