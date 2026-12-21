"""WSL GPU pilot on Windows-rendered mosaics. All trainable paths see one frame at a time."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import platform
import sys
import time

import numpy as np
import torch
from torch.nn import functional as F
from transformers import SegformerModel

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'polar_representation/src'))
from polrep.controlled_surface import Decode, SurfaceNet, lamp_vector, objective, rgb_prior

DATA=ROOT/'cache/dofp_geometry'
MODEL=ROOT/'cache/dofp_mit_b0'
CFG=json.loads((ROOT/'polar_representation/configs/controlled_dofp_pilot.json').read_text())
OUTPUT=ROOT/'cache/dofp_network'
SUMMARY=ROOT/'demo/pre_unit/dofp_geometry'
DEVICE='cuda'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_data():
    meta=json.loads((DATA/'index.json').read_text())
    for field in ('split_per_family','power','source_axes','light_positions','sensor_wh','output_wh','spp','split_seed'):
        assert CFG[field]==meta['config'][field],field
    assert meta['host']=='Windows'
    assert meta['lights']==[[a,t,b,g] for a,t in CFG['light_positions'].values()
                            for b in CFG['source_axes'].values() for g in CFG['power']]
    groups=meta['instance']
    assert len({(o['obj'],*o['scale']) for o in groups})==len(groups)
    for split,n in CFG['split_per_family'].items():
        for family in ('step','sphere','cup'):
            assert sum(o['obj']==family and o['split']==split for o in groups)==n
    decoder=Decode(*reversed(CFG['sensor_wh'])).to(DEVICE)
    dataset=[]; truth=[]
    for o in groups:
        blob=(DATA/(o['id']+'.npz')).read_bytes()
        assert digest(blob)==o['sha256']
        with np.load(io.BytesIO(blob),allow_pickle=False) as z:
            raw=torch.from_numpy(z['raw'].astype('f')).to(DEVICE)
            dataset.append([f.half() for f in decoder(raw)])
            truth.append([torch.from_numpy(z[k].astype('f')) for k in ('height','normal','mask')])
    h,n,m=[torch.stack(v).to(DEVICE) for v in zip(*truth)]
    h,m=h[:,None],m[:,None]
    edge=(F.max_pool2d(h,3,1,1)+F.max_pool2d(-h,3,1,1)>4).float()
    inputs=[torch.cat(x) for x in zip(*dataset)]
    return meta,inputs,(h,n.permute(0,3,1,2),m,edge)


@torch.no_grad()
def prior_features(inputs):
    assert digest((MODEL/'pytorch_model.bin').read_bytes())==CFG['sha256']
    model,info=SegformerModel.from_pretrained(str(MODEL),local_files_only=True,output_loading_info=True)
    if info['missing_keys'] or info['mismatched_keys'] or info['error_msgs']:
        raise ValueError(info)
    model.requires_grad_(False).eval().cuda()
    nparams=sum(p.numel() for p in model.parameters())
    assert nparams==3319392
    features=[]
    for view in inputs[:2]:
        chunks=[rgb_prior(model,x.float()) for x in view.split(48)]
        features.append([torch.cat(v).half() for v in zip(*chunks)])
    return features,nparams


def batches(rng,train_ids,lamps,steps):
    # Same schedule in all arms. Half the pairs differ in source axis, half
    # differ in illumination direction under ordinary light. Single-frame loss
    # is present for both members, even when lambda_pair is zero.
    B=CFG['batch_pairs']
    pairs=[]
    for _ in range(steps):
        rows=[]
        for i in range(B):
            obj=int(rng.choice(train_ids));p=int(rng.integers(4));g=int(rng.integers(3))
            if i<B//2:
                duo=[p*9+g,((p+int(rng.integers(1,4)))%4)*9+g]
            else:
                duo=[p*9+g+3,p*9+g+6]
            rows.extend(obj*lamps+k for k in duo)
        pairs.append(rows)
    return torch.tensor(pairs,device=DEVICE)


def compute(arm,net,idx,inputs,prior,codes,override=None,frames=1):
    bayer,j,raw4,qu,_,ang=inputs
    use_rgb=arm in ('RGB','RGB_L')
    x=(bayer if use_rgb else j)[idx].float()
    # Matching the second branch with repeated intensity removes sample-specific
    # polarization while keeping it prediction-active, including for RGB.
    if use_rgb or arm=='J_L':
        side=x.repeat(1,4,1,1)
    elif arm=='raw_L':
        side=raw4[idx].float()
    else:
        side=qu[idx].float()
    condition=codes[(idx if override is None else override)%len(codes)]
    pyramid=[f[idx].float() for f in prior[0 if use_rgb else 1]]
    return net(x,side,condition,pyramid,frames=frames)


def group_indices():
    groups=[[9*pose+3*axis+gain for pose,axis in enumerate(pattern)]
            for pattern in ((0,0,0,0),(1,2,1,2),(2,1,2,1)) for gain in range(3)]
    return torch.tensor(groups,device=DEVICE)


def grouped_runs(seed,steps,smoke,inputs,prior,codes,gt,splits,rays,records):
    subsets=group_indices()
    rng=np.random.default_rng(seed)
    b=CFG['batch_pairs']//2
    objects=rng.choice(splits['fit'],size=(steps,b))
    pattern=rng.integers(1,3,size=(steps,b))
    pattern[:,:b//2]=0
    select=3*pattern+rng.integers(0,3,size=(steps,b))
    schedule=torch.tensor(objects,device=DEVICE)[:,:,None]*len(codes)+subsets[torch.tensor(select,device=DEVICE)]
    for arm in CFG['group_arms']:
        torch.manual_seed(seed)
        net=SurfaceNet(arm).to(DEVICE,memory_format=torch.channels_last)
        opt=torch.optim.AdamW(net.parameters(),lr=CFG['lr'],weight_decay=1e-4,fused=True)
        sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,steps,eta_min=CFG['lr']*0.08)
        for ids in schedule:
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
                pred=compute(arm,net,ids.flatten(),inputs,prior,codes,frames=4)
            cur=[v[ids[:,0]//len(codes)] for v in gt]
            loss=objective(arm,pred,cur,None,None,rays,CFG['loss'])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),2.0,error_if_nonfinite=True)
            opt.step();sched.step()
        print(seed,'K4',arm,'loss',round(loss.item(),5),flush=True)
        if smoke: continue
        net.eval()
        scores={}
        with torch.no_grad():
            for split in ('test','dev','demo'):
                ids=torch.tensor(splits[split],device=DEVICE)[:,None,None]*len(codes)+subsets[None]
                rows=[]
                for idx in ids.flatten(0,1).split(8):
                    h,fg,n,_,_=compute(arm,net,idx.flatten(),inputs,prior,codes,frames=4)
                    target,normal,mask,edge=[t[idx[:,0]//len(codes)] for t in gt]
                    err=(h-target).abs()
                    angle=torch.rad2deg((n*normal).sum(1,keepdim=True).clamp(-1,1).acos())
                    iou=((fg>0)*mask).sum((1,2,3))/((mask+(fg>0))>0).sum((1,2,3))
                    rows.append(torch.stack([masked(err,mask),masked(err,mask*edge),masked(angle,mask),iou],dim=1))
                scores[split]=torch.cat(rows).cpu().numpy().reshape(-1,9,4)
        path=OUTPUT/f'K4_{arm}_{seed}.pt'
        torch.save(net.state_dict(),path)
        np.savez_compressed(path.with_suffix('.npz'),**scores)
        records.append(dict(seed=seed,arm='K4_'+arm,trainable=sum(p.numel() for p in net.parameters()),
                            weights_sha256=digest(path.read_bytes()),scores_sha256=digest(path.with_suffix('.npz').read_bytes()),
                            schedule_sha256=digest(schedule.cpu().numpy().tobytes())))


def masked(x,mask):
    return ((x*mask).sum((1,2,3))/mask.sum((1,2,3)).clamp_min(1))


@torch.no_grad()
def evaluate(arm,net,ids,inputs,prior,codes,gt,override=None):
    out=[]
    for idx in ids.split(48):
        cond=override[idx%len(codes)] if override is not None else None
        h,fg,n,_,_=compute(arm,net,idx,inputs,prior,codes,cond)
        target,normal,mask,edge=[t[idx//len(codes)] for t in gt]
        err=(h-target).abs()
        angle=torch.rad2deg((n*normal).sum(1,keepdim=True).clamp(-1,1).acos())
        binary=fg>0
        iou=(binary*mask).sum((1,2,3))/((mask+binary)>0).sum((1,2,3))
        out.append(torch.stack([masked(err,mask),masked(err,mask*edge),masked(angle,mask),iou],dim=1))
    return torch.cat(out).cpu().numpy().reshape(-1,len(codes),4)


def run(smoke=False):
    if 'microsoft' not in platform.release().lower():
        raise EnvironmentError('Run the software training stage under WSL')
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark=False
    torch.set_float32_matmul_precision('high')
    meta,inputs,gt=load_data()
    prior,nprior=prior_features(inputs)
    groups=meta['instance']; lights=meta['lights']; count=len(lights)
    splits={key:[i for i,o in enumerate(groups) if o['split']==key] for key in CFG['split_per_family']}
    def frame_index(key):
        return torch.tensor([i*count+j for i in splits[key] for j in range(count)],device=DEVICE)
    codes=torch.tensor([lamp_vector(*p) for p in lights],device=DEVICE,dtype=torch.float)
    w,h=CFG['output_wh']; yy,xx=torch.meshgrid(torch.arange(h),torch.arange(w),indexing='ij')
    rays=(torch.stack([xx+.5-w/2,h/2-yy-.5])[None].cuda()/meta['focal_px'])
    print('Loaded',len(groups),'instances; MiT-B0',nprior,torch.cuda.get_device_name(0),flush=True)
    steps=3 if smoke else CFG['steps']
    seeds=CFG['training_seeds'][:1] if smoke else CFG['training_seeds']
    records=[]
    if not smoke:
        SUMMARY.mkdir(exist_ok=True); OUTPUT.mkdir(exist_ok=True)
    for seed in seeds:
        schedule=batches(np.random.default_rng(seed),splits['fit'],count,steps)
        wrong=(torch.arange(count,device=DEVICE)+12)%count
        rng=np.random.default_rng(seed+1753)
        mismatched=torch.tensor(rng.integers(count,size=schedule.shape),device=DEVICE)
        for arm in CFG['arms']:
            start=time.monotonic()
            torch.manual_seed(seed)
            model=SurfaceNet(arm).to(DEVICE,memory_format=torch.channels_last)
            opt=torch.optim.AdamW(model.parameters(),lr=CFG['lr'],weight_decay=1e-4,fused=True)
            sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,steps,eta_min=CFG['lr']*0.08)
            model.train()
            for iteration,idx in enumerate(schedule):
                opt.zero_grad(set_to_none=True)
                with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
                    pred=compute(arm,model,idx,inputs,prior,codes,mismatched[iteration] if arm=='qu_shuffle' else None)
                batch_gt=[v[idx//count] for v in gt]
                valid=inputs[3][idx,6:9].float().amin(1,keepdim=True)
                loss=objective(arm,pred,batch_gt,inputs[5][idx].float(),valid,rays,CFG['loss'])
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(),2.0,error_if_nonfinite=True)
                opt.step();sched.step()
            model.eval()
            if smoke:
                print('smoke',arm,round(loss.item(),5),flush=True)
                continue
            scores={}
            for key in ('dev','test','demo'):
                v=evaluate(arm,model,frame_index(key),inputs,prior,codes,gt,wrong if arm=='qu_shuffle' else None)
                if not np.isfinite(v).all(): raise ValueError(arm)
                scores[key]=v
            if arm=='qu_L':
                scores['wrong_at_test']=evaluate(arm,model,frame_index('test'),inputs,prior,codes,gt,wrong)
            if seed==seeds[0]:
                demo=frame_index('demo').reshape(-1,count)[:,[1,4]].flatten()
                with torch.no_grad():
                    hh,ff,nn,ee,_=compute(arm,model,demo,inputs,prior,codes,wrong[demo%count] if arm=='qu_shuffle' else None)
                np.savez_compressed(OUTPUT/(arm+'_demo.npz'),height=hh[:,0].cpu().numpy(),
                    probability=ff[:,0].sigmoid().cpu().numpy(),normal=nn.cpu().numpy(),edge=ee[:,0].sigmoid().cpu().numpy(),
                    bayer=inputs[0][demo].cpu().numpy(),cpfa_j=inputs[1][demo].cpu().numpy())
            path=OUTPUT/f'{arm}_{seed}.pt'
            torch.save(model.state_dict(),path)
            np.savez_compressed(OUTPUT/f'{arm}_{seed}.npz',**scores)
            print(seed,arm,'dev height',round(float(scores['dev'][:,:,0].mean()),3),'seconds',round(time.monotonic()-start,2),flush=True)
            records.append(dict(seed=seed,arm=arm,trainable=sum(p.numel() for p in model.parameters()),
                                weights_sha256=digest(path.read_bytes()),scores_sha256=digest(path.with_suffix('.npz').read_bytes()),
                                schedule_sha256=digest(schedule.cpu().numpy().tobytes())))
        grouped_runs(seed,steps,smoke,inputs,prior,codes,gt,splits,rays,records)
    if smoke: return
    summary=dict(protocol=CFG,platform=platform.release(),torch=torch.__version__,gpu=torch.cuda.get_device_name(0),
                 prior_parameters=nprior,input_sha256=digest((DATA/'index.json').read_bytes()),
                 splits={s:[groups[i]['id'] for i in ids] for s,ids in splits.items()},lights=lights,
                 metrics=['height_mae_mm','edge_height_mae_mm','normal_mae_deg','iou'],records=records)
    (SUMMARY/'training.json').write_text(json.dumps(summary,indent=2)+'\n')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--smoke',action='store_true')
    run(cli.parse_args().smoke)
