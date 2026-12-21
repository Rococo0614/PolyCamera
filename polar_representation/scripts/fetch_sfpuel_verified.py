"""Fetch the pinned, ungated synthetic SfPUEL training archive; verify before use."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import time
import urllib.request as web


ROOT=Path(__file__).resolve().parents[2]
meta=json.loads((ROOT/'polar_representation/evidence/sfpuel_training_release_metadata_v1.json').read_text())['dataset']
target=ROOT/'cache/sfpuel_source'/meta['archive']
url=f"https://huggingface.co/datasets/{meta['huggingface_dataset']}/resolve/{meta['repository_revision']}/{meta['archive']}"
size=meta['archive_bytes']
chunk=64*1024*1024


def fetch(start):
    end=min(size,start+chunk)-1
    dest=target.parent/f'{start}.part'
    if dest.exists() and dest.stat().st_size==end-start+1:
        return
    for trial in range(5):
        try:
            req=web.Request(url,headers={'Range':f'bytes={start}-{end}'})
            with web.urlopen(req,timeout=100) as r:
                if r.status!=206 or r.headers['Content-Range']!=f'bytes {start}-{end}/{size}':
                    raise ValueError('Unexpected range')
                with dest.open('wb') as f:
                    shutil.copyfileobj(r,f,1024*1024)
            if dest.stat().st_size!=end-start+1:
                raise ValueError('Incomplete range')
            return
        except Exception as ex:
            if trial==4:raise
            print('retry',start,trial,type(ex).__name__,flush=True)
            time.sleep(2**trial)


if __name__=='__main__':
    target.parent.mkdir(exist_ok=True)
    starts=list(range(0,size,chunk))
    if not target.exists():
        assert shutil.disk_usage(target.parent).free > size*2+10**10
        with ThreadPoolExecutor(5) as pool:
            for i,_ in enumerate(pool.map(fetch,starts)):
                if i%20==0:print('ranges',i+1,'/',len(starts),flush=True)
        tmp=target.with_suffix('.assembling')
        with tmp.open('wb') as f:
            for start in starts:
                with (target.parent/f'{start}.part').open('rb') as part:shutil.copyfileobj(part,f,1024*1024)
        with tmp.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==meta['archive_lfs_sha256']
        tmp.rename(target)
        for start in starts:(target.parent/f'{start}.part').unlink()
    with target.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==meta['archive_lfs_sha256']
    print('Verified',target,flush=True)
