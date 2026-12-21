"""Obtain fixed SfPUEL example PNGs from pinned ZIP64 via bounded byte ranges + CRC32.

For a cross-domain probe only. Never write to the offline dataset or select weights by a sample.
"""
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import struct
import time
import zipfile

from fetch_sfpuel_verified import target, size, chunk, url, ROOT, web, json


DEST=ROOT/'cache/sfpuel_fixed'
EXAMPLES=json.loads((ROOT/'demo/pre_unit/images/opening_v3/selection_before_inference.json').read_text())['samples']['k1_sfpuel']
NAMES=[r['id'] for r in EXAMPLES]
KEYS=['pol000','pol045','pol090','pol135','normal','mask']


def request(start,count):
    if target.exists():
        with target.open('rb') as f:f.seek(start);return f.read(count)
    offset=start//chunk*chunk
    file=target.parent/f'{offset}.part'
    if file.exists() and file.stat().st_size==chunk and start+count<=offset+chunk:
        with file.open('rb') as f:f.seek(start-offset);return f.read(count)
    cached=DEST/f'{start}_{count}.range'
    if cached.exists() and cached.stat().st_size==count:return cached.read_bytes()
    for attempt in range(4):
        try:
            end=start+count-1
            with web.urlopen(web.Request(url,headers={'Range':f'bytes={start}-{end}'}),timeout=45) as response:
                if response.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}':raise ValueError('invalid range')
                data=response.read()
            if len(data)!=count:raise ValueError('incomplete range')
            cached.write_bytes(data)
            return data
        except Exception as ex:
            print('retry',start,count,type(ex).__name__,flush=True)
            if attempt==3:raise
            time.sleep(2**attempt)


class Remote(io.RawIOBase):
    def __init__(self,central,base):
        self.central=central;self.base=base;self.pos=0;self.begin=0;self.temp=b''
    def seek(self,offset,whence=0):
        self.pos=[0,self.pos,size][whence]+offset
        return self.pos
    def tell(self):return self.pos
    def seekable(self):return True
    def read(self,n=-1):
        start=self.pos;end=size if n<0 else min(size,start+n);self.pos=end
        if start>=self.base:return self.central[start-self.base:end-self.base]
        if self.begin<=start and end<=self.begin+len(self.temp):return self.temp[start-self.begin:end-self.begin]
        return request(start,end-start)


def retrieve():
    DEST.mkdir(exist_ok=True)
    last=request(size-98,98)
    assert last[:4]==b'PK\x06\x06'
    base=struct.unpack_from('<Q',last,48)[0]
    assert size-24*1024**2<base<size
    with ThreadPoolExecutor(4) as pool:
        central=b''.join(pool.map(lambda pos:request(pos,min(2**20,size-pos)),range(base,size,2**20)))
    with zipfile.ZipFile(Remote(central,base)) as archive:
        wanted={Path(k,n+'.png').as_posix() for k in KEYS for n in NAMES}
        items=[r for r in archive.infolist() if '/'.join(r.filename.split('/')[-2:]) in wanted]
    assert len(items)==18
    def get(item):
        raw=Remote(central,base)
        raw.begin=item.header_offset
        raw.temp=request(item.header_offset,item.compress_size+512)
        with zipfile.ZipFile(raw) as archive:
            data=archive.read(item.filename)
        assert data[:8]==b'\x89PNG\r\n\x1a\n'
        name='/'.join(item.filename.split('/')[-2:]);path=DEST/name
        path.parent.mkdir(exist_ok=True);path.write_bytes(data)
        print(name,flush=True)
    with ThreadPoolExecutor(3) as pool:list(pool.map(get,items))
    (DEST/'verified.json').write_text(json.dumps({r.filename:r.CRC for r in items},indent=2))


if __name__=='__main__':retrieve()
