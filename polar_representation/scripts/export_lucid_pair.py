"""Replay fixed held-out examples against the paired backbone timing log (WSL)."""
import json

import numpy as np
import torch

from compare_lucid_backbones import CACHE, CFG, DEST, P, RESULTS, Mosaic, decode_polar, exp, model


@torch.inference_mode()
def export_examples():
    """Fixed first held-out instance per family, first paired seed; replay against the log."""
    rec = json.loads(RESULTS.read_text())
    torch.set_float32_matmul_precision('high')
    torch.set_num_threads(3)
    mosaic = Mosaic(CFG['raw_wh'][-1],CFG['output_wh'],True,'cuda')
    seed = CFG['seeds'][0]
    for key,folder in [('B0',P.MODEL),('B2',CACHE)]:
        assert exp.digest(folder/'pytorch_model.bin') == rec[key.lower()+'_sha256']
        run = next(r for r in rec['runs'] if r['key']==key and r['seed']==seed)
        path = (DEST if key=='B0' else CACHE)/f'2448_polar_{seed}.pt'
        assert exp.digest(path)==run['weights']
        net = model(key,seed).eval()
        net.load_state_dict(torch.load(path,map_location='cuda',weights_only=True))
        backbone = P.SegformerModel.from_pretrained(str(folder),local_files_only=True).cuda().eval()
        for name in ('test_step_00','test_sphere_00','test_cup_00'):
            with np.load(exp.DATA/(name+'.npz')) as z:
                raw = torch.tensor(z['raw2448'][1],device='cuda',dtype=torch.float32)
                truth = torch.tensor(z['normal'],device='cuda')
                mask = torch.tensor(z['mask'],device='cuda')
            j,qu = decode_polar(*mosaic(raw))
            j = j.half().float()
            prior = [x.half().float() for x in P.rgb_prior(backbone,j)]
            n = net(j,qu.half().float(),j.new_zeros((1,7)),prior)[2][0].permute(1,2,0)
            angle = (n*truth).sum(2).clamp(-1,1).acos().rad2deg()
            mae = angle[mask].mean().item()
            np.testing.assert_allclose(mae,run['test_metrics'][rec['test'].index(name)][0],atol=.04)
            np.savez_compressed(CACHE/f'{key}_{name}.npz',normal=n.cpu().numpy(),angle=angle.cpu().numpy())
            print(key,name,mae)


if __name__=='__main__':
    export_examples()
