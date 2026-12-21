"""Measure uncached K=1 inference on the three recorded native-grid normal-only checkpoints."""
import json
import platform
import time
from pathlib import Path

import numpy as np
import torch

from audit_lucid_sampling import DEST, reload_net
from run_lucid_sampling import CFG, DATA, ROOT, digest, pilot
from polrep.lucid_sampling import Mosaic, decode_polar


@torch.inference_mode()
def main():
    assert 'microsoft' in platform.release().lower()
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark = False
    torch.set_float32_matmul_precision('high')
    assert digest(pilot.MODEL/'pytorch_model.bin') == pilot.CFG['sha256']
    backbone = pilot.SegformerModel.from_pretrained(str(pilot.MODEL),local_files_only=True).cuda().eval()
    mosaic = Mosaic(CFG['raw_wh'][-1], CFG['output_wh'], True, 'cuda')
    samples = []
    for obj in json.loads((DATA/'index.json').read_text())['records']:
        if obj['split'] != 'test':
            continue
        path = DATA/(obj['id']+'.npz')
        assert digest(path) == obj['sha256']
        with np.load(path) as z:
            raw = torch.tensor(z['raw2448'][1],device='cuda',dtype=torch.float32)
            normal = torch.tensor(z['normal'], device='cuda').permute(2,0,1)
            mask = torch.tensor(z['mask'],device='cuda')
        samples.append((obj['id'],raw,decode_polar(*mosaic(raw)),normal,mask))
    assert len(samples)==12
    timing = {'model':[], 'raw_and_model':[]}
    rows = []
    codes = torch.zeros(1,7,device='cuda')
    n_backbone = sum(p.numel() for p in backbone.parameters())
    for seed in CFG['seeds']:
        path = DEST/f'2448_polar_{seed}.pt'
        rec = json.loads(path.with_suffix('.json').read_text())
        assert digest(path) == rec['weights_sha256']
        net = reload_net(path)
        n_head = sum(p.numel() for p in net.parameters())
        assert n_head+n_backbone == 3525647

        def forward(sample, mode):
            rgb, qu = sample[2] if mode=='model' else decode_polar(*mosaic(sample[1]))
            rgb = rgb.half().float()
            features = [x.half().float() for x in pilot.rgb_prior(backbone, rgb)]
            return net(rgb,qu.half().float(),codes,features)[2][0]

        mae = []
        for sample in samples:
            name, _, _, truth, mask = sample
            n = forward(sample,'raw_and_model')
            torch.testing.assert_close(n,forward(sample,'model'),atol=1e-5,rtol=1e-5)
            angle = (n*truth).sum(0).clamp(-1,1).acos().rad2deg()[mask].mean().item()
            mae.append(angle)
        ref = [rec['scores'][s[0]][0] for s in samples]
        np.testing.assert_allclose(mae,ref,atol=.02,rtol=.001)
        for rnd in range(3):
            for mode in (list(timing) if (seed+rnd)%2 else list(reversed(timing))):
                for j in range(12):
                    forward(samples[j], mode)
                torch.cuda.synchronize()
                times = []
                for j in range(60):
                    sample = samples[j%12]
                    start = time.perf_counter_ns()
                    out = forward(sample, mode)
                    torch.cuda.synchronize()
                    times.append((time.perf_counter_ns()-start)/1e6)
                assert torch.isfinite(out).all()
                timing[mode].append(times)
        rows.append(dict(seed=seed,weights_sha256=digest(path),measured_deg=mae,recorded_deg=ref))
    result = dict(arm='normal_2448_polar',batch=1,backbone=n_backbone,network=n_head,
                  gpu=torch.cuda.get_device_name(),torch=torch.__version__,seed_records=rows,
                  test=[s[0] for s in samples],source_sha256=digest(Path(__file__)),
                  method='FP32 high matmul; pilot half-round trips; CUDA sync host wall. 12 warmups and 60 calls per block. Model includes MiT-B0, no cached features. RAW starts with on-device float DN. No transfer, camera or depth.',
                  timing_ms=timing,summary={})
    for k,v in timing.items():
        medians = np.median(v,axis=1)
        result['summary'][k] = dict(mean_median=float(medians.mean()),sd=float(medians.std(ddof=1)),
                                    p95=float(np.percentile(v,95)))
    print(result['summary'],np.mean([r['measured_deg'] for r in rows]))
    path = ROOT/'demo/pre_unit/dofp_resolution/single_frame_timing.json'
    with path.open('x') as f:
        json.dump(result,f,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
