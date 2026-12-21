"""Post-hoc K=1 vs K=4 control: four matched object draws per update, increased K4 frame cost."""
import json
import numpy as np
import torch
import oblique_matrix as mx
import run_oblique as ob


def run():
    ob.init()
    mx.OUT=ob.ROOT/'cache/oblique_object_control'
    mx.OUT.mkdir(exist_ok=True)
    codes=torch.tensor([ob.p.lamp_vector(*s) for s in mx.STATES],device='cuda')
    gt,geo=ob.ground()
    arms=('RGB_L','qu_L')
    steps=ob.CFG['steps']
    for seed in ob.CFG['seeds']:
        rng=np.random.default_rng(seed)
        obj=rng.choice(ob.SPLIT['fit'],size=(steps,4))
        axis=rng.integers(1,3,size=obj.shape);axis[:,:2]=0
        select=3*axis+rng.integers(0,3,size=obj.shape)
        all_frames=36*obj[:,:,None]+ob.p.group_indices().cpu().numpy()[select]
        one=np.take_along_axis(all_frames,rng.integers(4,size=(*obj.shape,1)),axis=2).squeeze(2)
        nets={(k,a):ob.make_net(a,seed) for k in (1,4) for a in arms}
        opt={key:torch.optim.AdamW(m.parameters(),lr=.002,weight_decay=1e-4,fused=True) for key,m in nets.items()}
        lr={key:torch.optim.lr_scheduler.CosineAnnealingLR(v,steps,eta_min=.00016) for key,v in opt.items()}
        for step,(ids,data) in enumerate(mx.prefetch(all_frames.reshape(steps,-1))):
            ix=torch.tensor([i*4+list(all_frames[step,i]).index(one[step,i]) for i in range(4)],device='cuda')
            small=[v[ix] for v in data]
            target=[v[ids[::4]//36] for v in gt]
            assert torch.equal(ids[ix]//36,ids[::4]//36)
            for (k,a),net in nets.items():
                key=(k,a);opt[key].zero_grad(set_to_none=True)
                with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
                    pred=mx.forward(a,net,small if k==1 else data,codes[(ids[ix] if k==1 else ids)%36],k)
                loss=ob.loss(a,pred,target,None,None,geo)
                loss.backward();torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
                opt[key].step();lr[key].step()
            if step%100==0:print(seed,step,flush=True)
        for k in (1,4):
            selected={a:nets[k,a].eval() for a in arms}
            for a,net in selected.items():
                w=mx.OUT/f'K{k}_{a}_{seed}.pt'
                torch.save(net.state_dict(),w)
                net.load_state_dict(torch.load(w,map_location='cuda',weights_only=True))
            mx.evaluate(selected,k,seed,codes,gt,geo,ob.p.digest(obj.tobytes()),False)
    print('matched-object runs complete',flush=True)


if __name__=='__main__':run()
