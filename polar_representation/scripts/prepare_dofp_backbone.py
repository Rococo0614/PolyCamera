"""Obtain the pinned public ImageNet MiT-B0 base model in the project cache."""
from pathlib import Path
import hashlib
import json
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
cfg = json.loads((ROOT/'polar_representation/configs/controlled_dofp_pilot.json').read_text(encoding='utf8'))
folder = ROOT/'cache/dofp_mit_b0'
folder.mkdir(exist_ok=True)
for filename in ('config.json','pytorch_model.bin','README.md'):
    file = folder/filename
    url = f"https://huggingface.co/{cfg['backbone']}/resolve/{cfg['revision']}/{filename}"
    if file.exists():
        data = file.read_bytes()
    else:
        with urllib.request.urlopen(url,timeout=120) as response:
            data = response.read()
    if filename.endswith('.bin') and hashlib.sha256(data).hexdigest()!=cfg['sha256']:
        raise ValueError('Unexpected model hash')
    if not file.exists():
        file.write_bytes(data)
    print(filename,len(data),hashlib.sha256(data).hexdigest())
