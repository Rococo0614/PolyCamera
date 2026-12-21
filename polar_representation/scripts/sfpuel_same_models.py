"""Matched new-model training on original four-direction SfPUEL images, separate from native RAW."""
import argparse
import io
import json
from pathlib import Path
import random
import zipfile

import numpy as np
from PIL import Image
import torch
import torch.nn.functional as F
from torch.utils.data import Dataset,DataLoader

import run_oblique as ob
import run_sfpuel_attribution as original
from sfpuel_replay_subset import NAMES, DEST as SUB, KEYS, target, ROOT
from fetch_sfpuel_verified import meta


class Samples(Dataset):
    def __init__(self,ids,full,training=False):
        self.ids=ids;self.full=full;self.training=training;self.archive=None

    def load(self,folder,name):
        key=f'{folder}/{name}.png'
        if self.full:
            if self.archive is None:self.archive=zipfile.ZipFile(target)
            source=io.BytesIO(self.archive.read(key))
        else:source=SUB/key
        with Image.open(source) as im:
            return np.array(im.convert('L' if folder=='mask' else 'RGB'),dtype='uint8')

    def __len__(self):return len(self.ids)

    def __getitem__(self,i):
        if self.training:
            name,seed=self.ids[i];rng=random.Random(seed)
            top,left=rng.randint(0,256),rng.randint(0,256);size=256
        else:name=self.ids[i];top=left=0;size=512
        parts=[self.load(k,name)[top:top+size,left:left+size] for k in KEYS]
        array=np.concatenate([*parts[:-1],parts[-1][:,:,None]],axis=2)
        return torch.from_numpy(array).permute(2,0,1).contiguous()


def batch(raw):
    x=raw.cuda(non_blocking=True).float()/255
    target=F.normalize(2*x[:,12:15]-1,dim=1)
    mask=(x[:,15:]>0).float()
    j=x[:,:12].unflatten(1,(4,3)).mean(1)
    _,qu=ob.decode_polar(4095*x[:,:12],x[:,:12].amax(1,keepdim=True)<1.)
    return j,qu,x[:,:12],target,mask


def forward(net,arm,j,qu,raw,prior):
    side={'intensity':j.repeat(1,4,1,1),'raw4':raw,'neutral':torch.zeros_like(qu)}.get(arm,qu)
    return net(j,side,j.new_zeros(len(j),7),prior)[2]


@torch.no_grad()
def evaluate(nets,back,loader,ids,seed,dest):
    results={a:[] for a in nets}
    for raw in loader:
        j,qu,x,target,m=batch(raw)
        with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
            priors={k:ob.p.rgb_prior(model,j) for k,model in back.items()}
            for arm,net in nets.items():
                pred=forward(net.eval(),arm,j,qu,x,priors[arm=='B2'])
                angle=(pred*target).sum(1,keepdim=True).clamp(-1,1).acos().rad2deg()
                errors=ob.p.masked(angle,m).cpu().tolist()
                for i,value in enumerate(errors):
                    name=ids[len(results[arm])]
                    if name in NAMES and seed==601:
                        ob.save(dest/f'{arm}_{name}.npz',target=target[i].cpu().numpy(),n=pred[i].cpu().numpy(),
                                rgb=j[i].cpu().numpy(),mask=m[i,0].cpu().numpy(),mae=value)
                    results[arm].append(value)
    return results


def run(full,smoke):
    ob.init()
    if full:
        with target.open('rb') as f:
            import hashlib
            assert hashlib.file_digest(f,'sha256').hexdigest()==meta['archive_lfs_sha256']
        spec=json.loads((ROOT/'polar_representation/evidence/sfpuel_training_split_v1.json').read_text())
    else:spec=json.loads((SUB/'subset.json').read_text())
    dest=ROOT/'cache'/('oblique_sf_full' if full else 'oblique_sf_sub')
    dest.mkdir(exist_ok=True)
    test=spec['development']+([] if full else NAMES)
    if smoke:test=test[:4]+NAMES
    n=len(spec['development']);steps=2 if smoke else (3000 if full else 1000)
    bs=4
    back={big:ob.backbone(big) for big in (False,True)}
    arms=['neutral','intensity','raw4','polar','attn_off','B2']
    for seed in ob.CFG['seeds'][:1] if smoke else ob.CFG['seeds']:
        file=dest/f'run{seed}.json'
        if file.exists() and not smoke:continue
        # Do not train on the three previously displayed validation images.
        assert not {i[:5] for i in test}&{i[:5] for i in spec['fit']}
        plan=original.group_equal_plan(spec['fit'],steps=steps,batch_size=bs,seed=seed)
        loader=DataLoader(Samples(plan,full,True),batch_size=bs,num_workers=0 if smoke else 4,pin_memory=True)
        dev=DataLoader(Samples(test,full),batch_size=2,num_workers=0 if smoke else 3,pin_memory=True)
        nets={a:ob.make_net(a,seed) for a in arms}
        opts={a:torch.optim.AdamW(net.parameters(),lr=.001,weight_decay=1e-4,fused=True) for a,net in nets.items()}
        sched={a:torch.optim.lr_scheduler.CosineAnnealingLR(opt,steps,eta_min=.00008) for a,opt in opts.items()}
        for step,raw in enumerate(loader):
            j,qu,x,target_n,m=batch(raw)
            with torch.no_grad(),torch.autocast(device_type='cuda',dtype=torch.bfloat16):
                prior={k:ob.p.rgb_prior(model,j) for k,model in back.items()}
            for a,net in nets.items():
                opt=opts[a];opt.zero_grad(set_to_none=True)
                with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
                    pred=forward(net,a,j,qu,x,prior[a=='B2'])
                loss=ob.p.masked(1-(pred*target_n).sum(1,keepdim=True),m).mean()
                loss.backward();torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
                opt.step();sched[a].step()
            if step%100==0:print(seed,step,flush=True)
        weights={}
        if not smoke:
            for a,net in nets.items():
                path=dest/f'{a}_{seed}.pt';torch.save(net.state_dict(),path)
                net.load_state_dict(torch.load(path,map_location='cuda',weights_only=True));weights[a]=ob.exp.digest(path)
        scores=evaluate(nets,back,dev,test,seed if not smoke else 0,dest)
        result=dict(full=full,seed=seed,weights=weights,fit=len(spec['fit']),dev=n,steps=steps,batch=bs,ids=test,scores=scores)
        for a,v in scores.items():
            assert np.isfinite(v).all();print(a,round(float(np.mean(v[:n])),3),flush=True)
        if not smoke:file.write_text(json.dumps(result,allow_nan=False))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--full',action='store_true');cli.add_argument('--smoke',action='store_true')
    args=cli.parse_args();run(args.full,args.smoke)
