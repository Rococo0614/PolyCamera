from pathlib import Path
import hashlib,json,csv
import numpy as np
import cv2
base=Path(__file__).resolve().parent
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
log={}
for net in ['da','cg']:
    hashes=set()
    for group,k in [('raw',18),('raw_speos',12)]:
        run=json.loads((base/group/(net+'.json')).read_text())
        assert len(run['inputs'])==k and run['before']==run['after']
        hashes.add(run['before'])
        for v in run['inputs']:
            assert sha(base/v['png'])==v['rgb_sha256'] and sha(base/v['prediction'])==v['prediction_sha256']
            assert np.isfinite(np.load(base/v['prediction'])).all()
        log[net+'_'+group]=k
    assert len(hashes)==1
    log[net+'_state']=hashes.pop()
files=list((base/'passive').glob('*/*_raw.npz'))
assert len(files)==18
for p in files:
    a=np.load(p)['analyzers']
    assert a.shape==(4,592,592,3)
    assert np.allclose(a[0]+a[2],a[1]+a[3],atol=2e-6)
    c=np.clip(a.sum(0)*.5,0.,1.)
    a8=np.round(255*np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)).astype(np.uint8)
    assert (a8==cv2.imread(str(p.with_name(p.name.replace('_raw.npz','.png'))))[:,:,::-1]).all()
log['verified_4angle']=len(files)
def rows(f):
    with (base/f).open(encoding='utf-8-sig') as g:return list(csv.DictReader(g))
direct=rows('points/log.csv');inverse=rows('rgb_speos/jobs.csv')
assert len(direct)==60 and len(inverse)==14 and all(a['engine']=='CPU' and int(a['passes'])==64 and a['valid']=='True' for a in inverse)
log['direct_solved']=sum(a['status']=='solved' for a in direct)
log['direct_nonzero']=sum(int(a['received'])>0 for a in direct)
log['inverse_cpu_valid']=len(inverse)
log['physical_candidates']=sum(int(a['selected']) for a in rows('scores/anchors.csv') if a['set']=='kept')
for key,num in [('rgb',30),('anchors',12),('depth',360),('stability',18),('step',5),('detail',30)]:
    assert len(rows('scores/'+key+'.csv'))==num
log['ply']=len(list((base/'clouds').glob('*/*.ply')))
assert log['ply']==156
for f in (base/'clouds').glob('*/*.ply'):
    with f.open('rb') as g:
        while line:=g.readline():
            if line.startswith(b'element vertex'):k=int(line.split()[-1])
            if line==b'end_header\n':break
        a=np.fromfile(g,'<f4').reshape(-1,3)
        assert k==len(a)>0 and np.isfinite(a).all() and (a[:,2]>0).all()
for sub,file in [('DA','tree.json'),('CG','cgtree.json')]:
    source=base/'models'/sub
    digests={i['path']:i['sha'] for i in json.loads((base/'models'/file).read_text())['tree']}
    for p in source.rglob('*.py'):
        b=p.read_bytes()
        assert digests[p.relative_to(source).as_posix()]==hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()
    log[sub+'_original_sources']=len(list(source.rglob('*.py')))
print(json.dumps(log,indent=2))
(base/'scores/verified.json').write_text(json.dumps(log,indent=2))
