"""Pinned, group-disjoint SfPUEL subset for the new K=1 architectures; no public test selection."""
import io
import json
import struct
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sfpuel_replay_subset import ROOT, DEST, EXAMPLES, NAMES, KEYS, Remote, request, size


if __name__=='__main__':
    base=struct.unpack_from('<Q',request(size-98,98),48)[0]
    directory=b''.join(request(i,min(2**20,size-i)) for i in range(base,size,2**20))
    split=json.loads((ROOT/'polar_representation/evidence/sfpuel_training_split_v1.json').read_text())
    spec={k:sorted(split[k])[:n] for k,n in [('fit',512),('development',64)]}
    spec['display']=NAMES
    assert set(NAMES)<=set(split['development']) and not set(NAMES)&set(spec['development'])
    assert not {i[:5] for i in spec['fit']}&{i[:5] for i in spec['development']+NAMES}
    ids=set(spec['fit']+spec['development'])
    with zipfile.ZipFile(Remote(directory,base)) as archive:
        infos=[r for r in archive.infolist() if Path(r.filename).stem in ids and Path(r.filename).parent.name in KEYS]
        assert len(infos)==len(ids)*len(KEYS)
        batches=[]
        for item in infos:
            if not batches or item.header_offset+item.compress_size-batches[-1][0].header_offset>8*2**20:
                batches.append([])
            batches[-1].append(item)
        def retrieve(items):
            start=items[0].header_offset
            payload=request(start,items[-1].header_offset+items[-1].compress_size+512-start)
            for r in items:
                at=r.header_offset-start
                assert payload[at:at+4]==b'PK\x03\x04'
                lengths=struct.unpack_from('<HH',payload,at+26)
                at+=30+sum(lengths)
                compressed=payload[at:at+r.compress_size]
                if r.compress_type==zipfile.ZIP_DEFLATED:
                    import zlib
                    data=zlib.decompress(compressed,-15)
                else:
                    assert r.compress_type==zipfile.ZIP_STORED
                    data=compressed
                assert len(data)==r.file_size and zipfile.crc32(data)==r.CRC
                assert data.startswith(b'\x89PNG')
                path=DEST/Path(r.filename).parent.name/Path(r.filename).name
                path.write_bytes(data)
            return len(items)
        print('ranges',len(batches),'size MiB',sum(b[-1].header_offset+b[-1].compress_size+512-b[0].header_offset for b in batches)/2**20,flush=True)
        with ThreadPoolExecutor(4) as pool:
            for i,n in enumerate(pool.map(retrieve,batches)):
                if i%8==0:print('batch',i+1,n,flush=True)
    (DEST/'subset.json').write_text(json.dumps(spec,indent=2))
    print('verified',len(infos),flush=True)
