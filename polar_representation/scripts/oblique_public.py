"""Cross-domain check on the same three originally selected SfPUEL objects, without adaptation."""
import json
from pathlib import Path
import numpy as np
import torch
from torch.nn import functional as F

import run_oblique as ob
import run_sfpuel_attribution as original
from sfpuel_replay_subset import NAMES, DEST as DATA
from verify_oblique_inference import net_for


DEST=ob.ROOT/'cache/oblique_public'


@torch.inference_mode()
def run():
    ob.init();DEST.mkdir(exist_ok=True)
    assert len(json.loads((DATA/'verified.json').read_text()))==18
    split=json.loads((ob.ROOT/'polar_representation/evidence/sfpuel_training_split_v1.json').read_text())
    assert set(NAMES).issubset(split['development'])
    rows=[]
    for big in (False,True):
        backbone=ob.backbone(big)
        for name in NAMES:
            angles,normal,mask=original.load_sample(DATA,name)
            target=normal.cuda();fg=mask.cuda()
            # Keep native public PNG dimensions. No claim to simulate micro-polarizer RAW.
            # PNG intensity uses the display-domain average, as in the source benchmark.
            j=angles.mean(0)[None].cuda()
            packed=(angles.cuda().reshape(1,12,512,512)*4095)
            _,qu=ob.decode_polar(packed,packed.amax(1,keepdim=True)<4095)
            pyramid=[x.half().float() for x in ob.p.rgb_prior(backbone,j)]
            for arm in (['B2'] if big else ['intensity','polar']):
                for seed in ob.CFG['seeds']:
                    net=net_for(f'2448_N_{arm}_{seed}',arm,seed)
                    side=j.repeat(1,4,1,1) if arm=='intensity' else qu
                    pred=net(j,side,j.new_zeros(1,7),pyramid)[2][0]
                    m=original.sample_metrics(pred,target,fg)
                    rows.append(dict(name=name,arm=arm,seed=seed,**m))
                    if seed==601:
                        ob.save(DEST/f'{name}_{arm}.npz',n=pred.cpu().numpy(),target=normal.numpy(),mask=mask.numpy(),j=j[0].cpu().numpy())
    (DEST/'scores.json').write_text(json.dumps(rows,indent=2,allow_nan=False))
    print([(arm,[round(float(np.mean([r['mean'] for r in rows if r['arm']==arm and r['name']==key])),3) for key in NAMES]) for arm in ('intensity','polar','B2')])


if __name__=='__main__':run()
