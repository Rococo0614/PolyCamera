"""Strict RGB-only inference. No renderer, mask, Stokes, labels or reconstruction imports."""
import cv2, torch, hashlib, json, sys
import numpy as np
from pathlib import Path
from torchvision.transforms import ToTensor
root=Path(__file__).resolve().parent
md=root/'models'
sys.path[:0]=[str(md/'DA'),str(md/'CG')]
torch.hub.set_dir(str(md/'torch/hub'))
def sha(path):
    with path.open('rb') as fh:return hashlib.file_digest(fh,'sha256').hexdigest()
def digest(model):
    h=hashlib.sha256()
    for key,val in model.state_dict().items():
        h.update(key.encode())
        h.update(val.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()
def load(label):
    if label=='da':
        from depth_anything_v2.dpt import DepthAnythingV2
        p=md/'depth_anything_v2_vits.pth'
        assert sha(p)=='715fade13be8f229f8a70cc02066f656f2423a59effd0579197bbf57860e1378'
        model=DepthAnythingV2(encoder='vits',features=64,out_channels=[48,96,192,384])
        state=torch.load(p,map_location='cpu',weights_only=True)
    else:
        from api.modeling.deeplab import DeepLab
        p=md/'cleargrasp-checkpoints/surface_normals/checkpoint_normals.pth'
        assert sha(p)=='290dc7f2e307ad935d9321f97c68682849aebc7d73baada1087f1122fc8c9a59'
        state=torch.load(p,map_location='cpu',weights_only=True)['model_state_dict']
        init=md/'torch/hub/checkpoints/drn_d_54-0e0534ff.pth'
        # The obsolete ImageNet URL returns HTTP 403. Resolve that I/O from the complete
        # released backbone. drn.py discards the two classifier entries before loading.
        # Then strictly load and verify ALL weights of the complete released network.
        from unittest.mock import patch
        from contextlib import nullcontext
        def local_read(url):
            assert url.endswith('/drn_d_54-0e0534ff.pth')
            return {**{k[9:]:v for k,v in state.items() if k.startswith('backbone.')},
                    'fc.weight':None,'fc.bias':None}
        io=nullcontext() if init.is_file() and sha(init).startswith('0e0534ff') else patch('torch.utils.model_zoo.load_url',local_read)
        with io:model=DeepLab(num_classes=3,backbone='drn',sync_bn=True,freeze_bn=False)
    print(label,model.load_state_dict(state,strict=True),flush=True)
    assert all(torch.equal(v,model.state_dict()[k]) for k,v in state.items())
    return model,p
def run(label,src='passive',out='raw'):
    model,p=load(label)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    model.to(device).eval()
    manifest=dict(label=label,inputs=[],weight=sha(p),torch=torch.__version__,device=device,before=digest(model))
    assert not any(layer.training for layer in model.modules())
    with torch.inference_mode():
        for path in sorted((root/src).glob('*/*.png')):
            bgr=cv2.imread(str(path))
            if label=='da':
                y=model.infer_image(bgr,518)
            else:
                rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)
                # Official nearest resizing to the supplied configuration's 256 x 256.
                x=ToTensor()(cv2.resize(rgb,(256,256),interpolation=cv2.INTER_NEAREST))
                y=torch.nn.functional.normalize(model(x[None].to(device)),p=2,dim=1)[0].permute(1,2,0).cpu().numpy()
                assert np.allclose(np.linalg.norm(y,axis=2),1,atol=1e-5)
            assert np.isfinite(y).all()
            d=root/out/path.parent.name
            d.mkdir(exist_ok=True,parents=True)
            dest=d/f'{path.stem}_{label}.npy'
            np.save(dest,y)
            manifest['inputs'].append(dict(png=str(path.relative_to(root)),rgb_sha256=sha(path),
                prediction=str(dest.relative_to(root)),prediction_sha256=sha(dest),shape=y.shape))
            print(path.parent.name,path.stem,label,y.shape,y.min(),y.max(),flush=True)
    manifest['after']=digest(model)
    assert manifest['before']==manifest['after'] and len(manifest['inputs'])>0
    (root/out/f'{label}.json').write_text(json.dumps(manifest,indent=2))
if __name__=='__main__':run(*sys.argv[1:])
