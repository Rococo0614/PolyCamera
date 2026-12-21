"""Read fixed oblique geometry features with a trainable restoration head, K=1 only."""
import json
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

import run_oblique as ob
from polrep.lucid_sampling import decode_polar, Mosaic

DEST=ob.ROOT/'cache/oblique_restore'
WATER=ob.ROOT/'cache/umpd_pairs'
MODES=('geometry','intensity','untrained')


def mono(raw):
    # UMPD audit: row-major 90,45,135,0. 8 bit, no real color channels.
    a=torch.as_tensor(raw,device='cuda',dtype=torch.float)[None,None]
    a=F.pixel_unshuffle(a,2)[:,[3,1,0,2]]
    a=F.avg_pool2d(a,2).repeat_interleave(3,1)*4095/255
    return a


def decoded(d):
    x,q=decode_polar(d,d.amax(1,keepdim=True)<4095)
    linear=(.5*d.unflatten(1,(4,3)).sum(1)/4095).clamp(0,1)
    return x,q,linear


def examples(task):
    if task=='water':
        items=json.loads((WATER/'pairs.json').read_text())
        for row in items:
            src=mono(np.load(WATER/(row['id']+'.npy')))
            gt=mono(np.load(WATER/(row['clear']+'.npy')))
            # UMPD convention: average analyzer intensities, not their sum.
            x,q,_=decoded(src)
            yield row['id'],row['scene'],row['split']=='fit',row['id']==row['clear'],x,q,src.mean(1,keepdim=True).expand(-1,3,-1,-1)/4095,gt.mean(1,keepdim=True).expand(-1,3,-1,-1)/4095
    else:
        sensor=Mosaic(ob.CFG['native_wh'],ob.CFG['score_wh'],True,'cuda')
        for row in ob.RECORDS:
            if row['split'] not in ('fit','test'):continue
            with ob.field(row) as z:
                a=torch.tensor(z['g1'][1],device='cuda',dtype=torch.float)
            with np.load(ob.DATA/(row['id']+'_gt.npz')) as z:
                distance=torch.tensor(z['depth'],device='cuda')[None,None]*ob.geometry()['rays'].norm(dim=1,keepdim=True)/1000
            gt=decoded(sensor(a)[0])[2]
            for i,beta in enumerate((0.,1.,2.,3.)):
                # A controlled, single-scattering synthetic perturbation, not a chamber measurement.
                t=F.interpolate((-distance*beta).exp(),scale_factor=4,mode='bilinear',align_corners=False)[0,0]
                # Fixed 8% horizontal airlight polarization, pixel phases of the same CPFA.
                air=torch.tensor([[.92,1.],[1.,1.08]],device='cuda').repeat(1024,1224)*.5*.30*4095
                raw=(a*t+air*(1-t)).round().clamp(0,4095)
                x,q,y=decoded(sensor(raw)[0])
                yield row['id']+f'_{i}',row['id'],row['split']=='fit',i==0,x,q,y,gt


@torch.no_grad()
def prepare(task,net):
    bank=[];rows=[];features=[]
    for name,group,train,clear,x,q,y,gt in examples(task):
        rows.append([name,group,train,clear])
        bank.append([t.half() for t in (x,q,y,gt)])
        features.append([t.half() for t in ob.p.rgb_prior(net,x.half().float())])
    assert len(rows)==(94 if task=='water' else 192)
    return rows,[torch.cat(v).cpu() for v in zip(*bank)],[torch.cat(v).cpu() for v in zip(*features)]


@torch.no_grad()
def extract(seed,mode,data,prior):
    encoder=ob.make_net('polar',seed).eval()
    if mode!='untrained':
        path=ob.OUT/f'2448_N_polar_{seed}.pt'
        assert str(np.load(path.with_suffix('.npz'))['weights'])==ob.exp.digest(path)
        encoder.load_state_dict(torch.load(path,weights_only=True,map_location='cuda'))
    encoder.requires_grad_(False)
    f=[]
    hook=encoder.fine.register_forward_hook(lambda mod,inp,out:f.append(out.half()))
    for i in range(0,len(data[0]),4):
        x,qu=[v[i:i+4].cuda().float() for v in data[:2]]
        p=[v[i:i+4].cuda().float() for v in prior]
        encoder(x,torch.zeros_like(qu) if mode=='intensity' else qu,x.new_zeros(len(x),7),p)
    hook.remove()
    return torch.cat(f)


def head(seed):
    torch.manual_seed(seed)
    return nn.Sequential(nn.Conv2d(80,48,3,padding=1),nn.SiLU(),nn.Conv2d(48,32,3,padding=1),nn.SiLU(),
                         nn.Conv2d(32,48,1),nn.PixelShuffle(4)).cuda()


def predict(f,x,model):
    return x+model(torch.cat((f.float(),F.pixel_unshuffle(x,4)),dim=1))


@torch.no_grad()
def measure(pred,gt):
    pred=pred.clamp(0,1)
    psnr=-10*torch.log10((pred-gt).square().mean().clamp_min(1e-10))
    def avg(x):return F.avg_pool2d(x,11,1)
    a,b=avg(pred),avg(gt)
    ss=((2*a*b+.01**2)*(2*(avg(pred*gt)-a*b)+.03**2)/((a*a+b*b+.01**2)*(avg(pred**2+gt**2)-a*a-b*b+.03**2))).mean()
    return [float(psnr),float(ss)]


def run(task,net):
    rows,data,prior=prepare(task,net)
    groups=sorted({g for _,g,fit,_ in rows if fit})
    assert not set(groups)&{g for _,g,fit,_ in rows if not fit}
    x,gt=[v.cuda() for v in data[2:]]
    steps=1000 if task=='water' else 1500
    for seed in ob.CFG['seeds']:
        rng=np.random.default_rng(seed)
        idx={(g,c):[i for i,(_,s,_,clear) in enumerate(rows) if s==g and clear==c] for g in groups for c in (False,True)}
        plan=np.array([[rng.choice(idx[rng.choice(groups),rng.random()<.35]) for _ in range(4)] for k in range(steps)])
        for mode in MODES:
            tag=f'{task}_{mode}_{seed}'
            report=DEST/(tag+'.json')
            if report.exists():continue
            feats=extract(seed,mode,data,prior)
            model=head(seed);opt=torch.optim.AdamW(model.parameters(),lr=.001,fused=True)
            sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,steps,eta_min=.00008)
            for ids in torch.tensor(plan,device='cuda'):
                opt.zero_grad(set_to_none=True)
                pred=predict(feats[ids],x[ids].float(),model)
                target=gt[ids].float()
                loss=F.l1_loss(pred,target)+.15*sum(F.l1_loss(pred.diff(dim=d),target.diff(dim=d)) for d in (2,3))
                loss.backward();opt.step();sched.step()
            weights=DEST/(tag+'.pt');torch.save(model.state_dict(),weights)
            model.load_state_dict(torch.load(weights,weights_only=True,map_location='cuda'));model.eval()
            results=[]
            with torch.no_grad():
                for i,(name,g,train,clear) in enumerate(rows):
                    if train:continue
                    image=x[i:i+1].float();target=gt[i:i+1].float()
                    pred=predict(feats[i:i+1],image,model)
                    results.append(dict(name=name,group=g,clear=clear,input=measure(image,target),prediction=measure(pred,target)))
                    if seed==601 and (name.startswith('S08_') or name.startswith('S19_') or name in ('test_cup_00_2','test_step_00_2','test_sphere_00_2')):
                        ob.save(DEST/f'{mode}_{name}.npz',src=image[0].cpu().numpy(),pred=pred[0].cpu().numpy(),target=target[0].cpu().numpy())
            report.write_text(json.dumps(dict(steps=steps,task=task,mode=mode,seed=seed,weights=ob.exp.digest(weights),schedule=ob.p.digest(plan.tobytes()),scores=results),indent=2,allow_nan=False))
            print(tag,len(results),flush=True)
            del feats


if __name__=='__main__':
    ob.init();DEST.mkdir(exist_ok=True)
    net=ob.backbone()
    for t in ('water','fog'):run(t,net)
