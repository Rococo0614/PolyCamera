"""Native single-frame surface study. Train in WSL, always keep the measured camera pose."""
from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

import run_controlled_surface as p
import run_lucid_sampling as exp
from audit_lucid_sampling import coincident
from compare_lucid_backbones import model as backbone_model, CACHE as B2, SHA as B2_SHA
from polrep.lucid_sampling import Mosaic, decode_polar, verify_layout


ROOT=p.ROOT
DATA=ROOT/'cache/dofp_oblique'
OUT=ROOT/'cache/oblique_models'
CFG=json.loads((ROOT/'polar_representation/configs/oblique_lucid.json').read_text())
PLAN=json.loads((DATA/'plan.json').read_text())
assert CFG==PLAN['config']
RECORDS=PLAN['records']
SPLIT={s:[i for i,o in enumerate(RECORDS) if o['split']==s] for s in ('fit','dev','test','demo')}
METRICS=['normal_deg','height_mm','mae_drop4_mm','acc11','acc22','iou','rise_mm','rim_mm','axial_mm','point_mm']
W,H=CFG['score_wh']
TERMS={'optical':('meas',),'phase':('phase',),'tangent':('geom',),
       'attn_physics':('meas','geom','phase'),'physics_only':('meas','geom','phase'),
       'qu_phys':('meas','geom'),'qu_full':('meas','geom','pair'),'qu_pair':('pair',)}
WEIGHTS={'meas':.1,'phase':.05,'geom':.05,'pair':.25}


def init():
    assert 'microsoft' in platform.release().lower() and torch.cuda.is_available()
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark=False
    torch.set_float32_matmul_precision('high')
    verify_layout('cuda')
    OUT.mkdir(exist_ok=True)
    assert [len(v) for v in SPLIT.values()]==[36,6,12,3]


def backbone(big=False):
    folder=B2 if big else p.MODEL
    assert exp.digest(folder/'pytorch_model.bin')==(B2_SHA if big else p.CFG['sha256'])
    net=p.SegformerModel.from_pretrained(str(folder),local_files_only=True).cuda().eval().requires_grad_(False)
    assert sum(x.numel() for x in net.parameters())==(24196288 if big else 3319392)
    return net


def make_net(arm,seed):
    if arm=='B2':return backbone_model('B2',seed)
    torch.manual_seed(seed)
    return p.SurfaceNet({'attn_off':'qu_add'}.get(arm,arm)).to('cuda',memory_format=torch.channels_last)


def geometry():
    yy,xx=torch.meshgrid(torch.arange(H,device='cuda'),torch.arange(W,device='cuda'),indexing='ij')
    focal=CFG['camera']['radius_mm']*W/CFG['camera']['width_mm']
    rays=torch.stack(((xx+.5-W/2)/focal,(H/2-yy-.5)/focal,-torch.ones_like(xx)))[None].float()
    vertical=torch.tensor(np.array(PLAN['axes'])[:,2],device='cuda',dtype=torch.float32)
    dz=(rays*vertical[None,:,None,None]).sum(1,keepdim=True)
    assert dz.max()<-.1
    return dict(rays=rays,dz=dz,up=vertical,cz=PLAN['camera_origin'][2])


def axial(h,geo):
    return (h-geo['cz'])/geo['dz']


def masked(x,weight):
    return (x*weight).sum()/weight.sum().clamp_min(1e-6)


def physical(arm,pred,gt,qu,dirs,geo):
    """Auxiliary Stokes head, local incidence-plane candidates, tangent and paired supervision."""
    terms=TERMS.get(arm,())
    if not terms:return {}
    h,_,n,_,probe=pred
    target,_,mask,_=gt
    q,u,v,rho=qu.chunk(4,dim=1)
    valid=mask*v.amin(1,keepdim=True)
    result={}
    if 'meas' in terms:
        a=probe[:,1:]/(1+probe[:,1:].square().sum(1,keepdim=True)).sqrt()
        a,b=a.chunk(2,dim=1)
        expected=F.softplus(probe[:,:1])*torch.cat((1+a,1+b,1-a,1-b),1)
        observed=F.avg_pool2d(dirs.unflatten(1,(4,3)).mean(2),4)/128
        result['meas']=masked((expected.log1p()-observed.log1p()).abs().mean(1,keepdim=True),F.avg_pool2d(valid,4))
    if 'phase' in terms:
        # Only ordinary illumination. Sign-invariant double-angle comparison respects
        # the two orthogonal azimuth candidates; it does not determine zenith or depth.
        x,y,z=n.chunk(3,dim=1)
        x=x+z*geo['rays'][:,0:1];y=y+z*geo['rays'][:,1:2]
        dot=((x*x-y*y)*q+2*x*y*u)/((x*x+y*y).clamp_min(1e-5)*rho.clamp_min(1e-4))
        w=mask*v*(rho>.05)*rho.clamp(max=1)
        result['phase']=masked(1-dot.clamp(-1,1).square(),w)
    if 'geom' in terms:
        xyz=axial(h,geo)*geo['rays']
        orth=[]
        for dim in (2,3):
            m=xyz.shape[dim]-1
            t=F.normalize(xyz.diff(dim=dim),dim=1)
            keep=mask.narrow(dim,0,m)*mask.narrow(dim,1,m)*(target.diff(dim=dim).abs()<4)
            orth.append(masked((n.narrow(dim,0,m)*t).sum(1,keepdim=True).abs(),keep))
        result['geom']=sum(orth)*.5
    if 'pair' in terms:
        result['pair']=masked(1-(n[::2]*n[1::2]).sum(1,keepdim=True),valid[::2]*valid[1::2])
    return result


def loss(arm,pred,gt,qu,dirs,geo,normal_only=False):
    if normal_only:
        return p.masked(1-(pred[2]*gt[1]).sum(1,keepdim=True),gt[2]).mean()
    base=p.objective('qu_nohead' if arm=='qu_nohead' else 'qu_blind',pred,gt,None,None,None,p.CFG['loss'])
    return base+sum(WEIGHTS[k]*t for k,t in physical(arm,pred,gt,qu,dirs,geo).items())


def metrics(pred,gt,family,geo,normal_only=False,unsupervised_normal=False):
    h,logits,n,_,_=pred
    height,normal,mask,edge=gt
    a=torch.rad2deg((n*normal).sum(1,keepdim=True).clamp(-1,1).acos())
    def mean(v,weight=mask):return p.masked(v.float(),weight)
    zero=torch.full((len(h),),torch.nan,device=h.device)
    result=[mean(a),zero,zero,mean(a<11.25),mean(a<22.5),zero,zero,zero,zero,zero]
    if unsupervised_normal:result[0]=result[3]=result[4]=zero
    if not normal_only:
        err=(h-height).abs()
        result[1]=mean(err);result[2]=mean(err,mask*edge)
        fg=logits>0
        result[5]=(fg*mask).sum((1,2,3))/((fg+mask)>0).sum((1,2,3))
        if family=='step':
            top=(normal*geo['up'][None,:,None,None]).sum(1,keepdim=True)>.999
            level=(height*4/height.amax((2,3),keepdim=True)).round()
            masks=[top*mask*(level==k) for k in range(1,5)]
            rise=torch.stack([mean(h-height,m) for m in masks]).diff(dim=0).abs()
            has=torch.stack([m.sum((1,2,3))>0 for m in masks])
            both=has[1:]&has[:-1]
            result[6]=(rise*both).sum(0)/both.sum(0).clamp_min(1)
            result[6][~both.any(0)]=torch.nan
        if family=='cup':
            result[7]=mean(err,mask*(height>=height.amax((2,3),keepdim=True)-1.5))
        dz=err/geo['dz'].abs()
        result[8]=mean(dz);result[9]=mean(dz*geo['rays'].norm(dim=1,keepdim=True))
    return torch.stack(result,dim=1)


def save(path,**arrays):
    tmp=path.with_suffix('.tmp.npz')
    np.savez(tmp,**arrays);tmp.replace(path)


def ground():
    geo=geometry();truth=[]
    for o in RECORDS:
        with np.load(DATA/(o['id']+'_gt.npz')) as z:
            h,n,m=[torch.tensor(z[k],device='cuda',dtype=torch.float32) for k in ('height','normal','mask')]
            truth.append((h[None],n.permute(2,0,1),m[None]))
            depth=axial(h[None,None],geo)
            torch.testing.assert_close(depth[0,0][m.bool()],torch.tensor(z['depth'],device='cuda')[m.bool()],atol=.002,rtol=1e-5)
    h,n,m=[torch.stack(a) for a in zip(*truth)]
    edge=(F.max_pool2d(h,3,1,1)+F.max_pool2d(-h,3,1,1)>4).float()
    return (h,n,m,edge),geo


def field(o,pos=0,axis=0):
    path=DATA/f"{o['id']}_{pos}_{axis}.npz"
    sig=path.with_suffix('.sha256')
    if not sig.exists():raise FileNotFoundError(sig)
    assert exp.digest(path)==sig.read_text().strip(),path
    return np.load(path)


@torch.no_grad()
def pyramid(net,v):
    chunks=[p.rgb_prior(net,x.float()) for x in v.split(2)]
    return tuple(torch.cat(items).half() for items in zip(*chunks))


@torch.no_grad()
def fixed_sensors(wh,net,objects,gt):
    from polrep.lucid_sampling import decode_bayer
    b=Mosaic(wh,[W,H],False,'cuda');pola=Mosaic(wh,[W,H],True,'cuda')
    bank=[];diag=[];ideal=[]
    for o in objects:
        with field(o) as z:
            raw=np.concatenate((z['g1'],z['null'][None]),0) if wh==CFG['native_wh'] else z[f'raw{wh[0]}']
            rgb,cpfa,null=torch.tensor(raw,device='cuda',dtype=torch.float32)
            optical=torch.tensor(z['reference'],device='cuda').permute(2,3,0,1)
        rgb,grad=decode_bayer(*b(rgb))
        dirs,valid=pola(cpfa)
        j,qu=decode_polar(dirs,valid)
        j0,q0=decode_polar(*pola(null))
        bank.append([v.half() for v in (rgb,grad,j,qu,j0,q0,dirs)])
        s,x,y=optical
        coinc=(torch.cat((s+x,s+y,s-x,s-y))[None]*(.5*4095/.16)).round().clamp(0,4095)
        ideal.append(decode_polar(coinc,coinc.amax(1,keepdim=True)<4095))
        mask=gt[2][len(bank)-1].bool().expand(3,-1,-1)
        dark=s*4095/.16<12
        keep=mask&~dark&(qu[0,6:9]>0)&(q0[0,6:9]>0)
        diff=torch.hypot(qu[0,:3]-x/s.clamp_min(1e-8),qu[0,3:6]-y/s.clamp_min(1e-8))
        diag.append([float(dark[mask].float().mean()),float(keep.sum()/mask.sum()),float(q0[0,9:][keep].mean()),float(diff[keep].mean())])
    rgb,grad,j,qu,j0,q0,dirs=[torch.cat(v) for v in zip(*bank)]
    del bank,pola,b
    br,bp,bn=[pyramid(net,x) for x in (rgb,j,j0)]
    inputs={'rgb':(rgb,None,br),'rgb_grad':(rgb,grad,br),'intensity':(j,None,bp),'polar':(j,qu,bp),'null':(j0,q0,bn)}
    if wh==CFG['native_wh']:
        cj,cq=(torch.cat(v).half() for v in zip(*ideal));pc=pyramid(net,cj)
        masks=gt[2][:len(objects)].expand(-1,3,-1,-1).half()
        inputs.update(coincident_J=(cj,None,pc),coincident_qu=(cj,cq,pc),oracle_outline=(masks,None,pyramid(net,masks)),
                      neutral=(j,torch.zeros_like(qu),bp),bayer_J=(j0,None,bn),bayer_qu=(j0,q0,bn),bayer_native_qu=(rgb,grad,br),
                      qu_shuffled=(j,qu.roll(79,dims=3),bp),physics_only=(j,None,bp))
        for a in CFG['ablations']:inputs.setdefault(a,(j,qu,bp))
    return inputs,qu,dirs,np.array(diag)


@torch.no_grad()
def evaluate(net,sensor,gt,geo,normal,tag,export):
    out={}
    for key in ('test','dev','demo'):
        rows=[]
        for i in SPLIT[key]:
            idx=torch.tensor([i],device='cuda');obj=RECORDS[i]['obj']
            pred=exp.predict(net,sensor,idx)
            vals=metrics(pred,[v[idx] for v in gt],obj,geo,normal)
            rows.append(vals[0].cpu().numpy())
            if export and (key=='demo' or key=='test' and RECORDS[i]['id'].endswith('_00')):
                data=dict(normal=pred[2][0].cpu().numpy())
                if not normal:data.update(height=pred[0][0,0].cpu().numpy(),fg=(pred[1][0,0]>0).cpu().numpy())
                save(OUT/f"{tag}_{RECORDS[i]['id']}.npz",**data)
        out[key]=np.stack(rows)
    return out


def fixed(smoke):
    init();gt,geo=ground();net=backbone()
    for wh in (CFG['scales'][-1:] if smoke else list(reversed(CFG['scales']))):
        full=wh==CFG['native_wh']
        sensors,qu,dirs,diag=fixed_sensors(wh,net,RECORDS[:3] if smoke else RECORDS,gt)
        if not smoke:save(OUT/f"quality_{wh[0]}.npz",sensor=diag)
        arms=[(arm,False) for arm in CFG['scaling']]
        if full:
            arms+=[(a,True) for a in CFG['scaling']+['coincident_J','coincident_qu','B2']]
            arms+=[(a,False) for a in CFG['ablations'] if a not in ('bayer_qu','bayer_native_qu')]
            sensors['B2']=(*sensors['polar'][:2],pyramid(backbone(True),sensors['polar'][0]))
        for seed in CFG['seeds'][:1] if smoke else CFG['seeds']:
            schedule=np.random.default_rng(seed).choice(SPLIT['fit'][:3] if smoke else SPLIT['fit'],size=(2 if smoke else CFG['steps'],CFG['batch']))
            batches=torch.from_numpy(schedule).cuda()
            for arm,normal in arms:
                tag=f"{wh[0]}_{'N' if normal else 'J'}_{arm}_{seed}"
                paths=(OUT/f'{tag}.pt',OUT/f'{tag}.npz')
                if not smoke and paths[1].exists():continue
                begin=time.monotonic();model=make_net(arm,seed)
                opt=torch.optim.AdamW(model.parameters(),lr=CFG['lr'],weight_decay=1e-4,fused=True)
                sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,len(batches),eta_min=CFG['lr']*.08)
                for ids in batches:
                    opt.zero_grad(set_to_none=True)
                    with torch.autocast(device_type='cuda',dtype=torch.bfloat16):pred=exp.predict(model,sensors[arm],ids)
                    l=loss(arm,pred,[v[ids] for v in gt],qu[ids].float(),dirs[ids].float(),geo,normal)
                    l.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),2,error_if_nonfinite=True)
                    opt.step();sched.step()
                if smoke:
                    print('smoke',tag,float(l.detach()),flush=True);continue
                torch.save(model.state_dict(),paths[0])
                model.load_state_dict(torch.load(paths[0],map_location='cuda',weights_only=True))
                result=evaluate(model.eval(),sensors[arm],gt,geo,normal,tag,seed==601)
                assert np.isfinite(result['test'][:,0]).all()
                save(paths[1],**result,metrics=METRICS,weights=exp.digest(paths[0]),schedule=p.digest(schedule.tobytes()))
                print(tag,round(time.monotonic()-begin,1),'s',result['test'][:,:2].mean(0),flush=True)
        del sensors,qu,dirs


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--smoke',action='store_true')
    fixed(cli.parse_args().smoke)
