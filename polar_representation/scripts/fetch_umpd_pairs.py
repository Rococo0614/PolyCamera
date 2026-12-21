"""Retrieve only the published UMPD v1 fit/validation pairs. DOI:10.57760/sciencedb.019z3."""
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse,parse_qs,unquote
from urllib.request import urlopen,Request

import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
DEST=ROOT/'cache/umpd_pairs'
REF=ROOT/'polar_representation/evidence'
audit=json.loads((REF/'umpd_v1_audit.json').read_text())
split=json.loads((REF/'umpd_scene_split_v1.json').read_text())
eligible=[o for o in audit['main']['records'] if o['scene'] in split['fit']+split['validation'] and (o['uniform_primary_eligible'] or o['is_clear'])]
assert len(eligible)==94


def request(url):
    return urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0 PolyCamera academic dataset audit'}),timeout=65).read()


def fetch(row):
    key=row['relative_path'];ref=audit['image_decode']['rows'][key]
    path=DEST/(Path(key).stem+'.npy')
    if not path.exists():
        for i in range(4):
            try:
                im=np.asarray(Image.open(io.BytesIO(request(links[key]))))
                assert im.shape==(2048,2448) and str(im.dtype)==ref['dtype']
                assert abs(im.mean()-ref['mean'])<1e-5 and im.min()==ref['min'] and im.max()==ref['max']
                np.save(path,im,allow_pickle=False)
                break
            except Exception as ex:
                print('retry',key,type(ex).__name__,getattr(ex,'code',''),flush=True)
                if i==3:raise
                time.sleep(3*(i+1))
    return dict(id=path.stem,scene=row['scene'],clear=Path(row['clear_reference']).stem,
                split='fit' if row['scene'] in split['fit'] else 'validation',condition=row['condition'])


if __name__=='__main__':
    DEST.mkdir(exist_ok=True)
    endpoint='https://www.scidb.cn/api/gin-sdb-filetree/getAllUrl?dataSetId='+audit['source']['dataset_id']+'&type=dataset&version=V1&global=en'
    links={}
    for url in request(endpoint).decode().strip().splitlines():
        u=urlparse(url)
        if u.scheme=='https' and u.hostname=='download.scidb.cn':
            name=unquote(parse_qs(u.query)['path'][0]).removeprefix('/V1/UMPD/')
            links[name]=url
    assert all(o['relative_path'] in links for o in eligible)
    with ThreadPoolExecutor(3) as pool:
        records=[]
        for r in pool.map(fetch,eligible):
            records.append(r)
            print(len(records),r['id'],flush=True)
    (DEST/'pairs.json').write_text(json.dumps(records,indent=2))
