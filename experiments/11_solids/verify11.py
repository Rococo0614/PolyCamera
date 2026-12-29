"""Read the existing evidence. No edits to images, solutions or reconstructions."""
from collect11 import *
from verify10 import check_ply
from measure import native
import re
def digest(path):
    with path.open('rb') as fp:return hashlib.file_digest(fp,'sha256').hexdigest()
def check_case(s):
    d=ROOT/'results'/s
    jobs=load(d/'jobs.csv')
    assert len(jobs)==140 and len(set((r['view'],r['frame']) for r in jobs))==140
    log=[];manifest=json.loads((d/'locked.json').read_text())
    for j,(v,(az,el)) in enumerate(PLAN.items()):
        assert el==0 and az==30*j if j<12 else (az,el)==(0,(45,90)[j-12])
        loc=folder(s,v)
        assert complete(loc) and manifest[name(s,v)]==digest(target(s,v))
        for n in range(10):
            r=jobs[j*10+n];assert int(r['frame'])==n+1 and int(r['view'])==j
            assert r['scene']==loc.name and r['shape']==s
            key='LED%03d'%(n+1)
            cam=loc/'camera'/key
            inp=loc/'input1'
            shot=dict(shape=s,view=j,frame=n+1,status=r['status'],from_archive=int(s=='bunny2' or j==0),source=loc.relative_to(EX).as_posix())
            if r['status']=='no_launch':
                assert (inp/(key+'.empty')).is_file() and not (inp/(key+'.ray')).exists() and not (cam/'Entrance.xmp').exists()
                assert not (int(r['received']) or int(r['emitted']) or int(r['blobs']))
                log.append(dict(**shot,sha256='',kernel='',xmp_hits=0,ray_records=0,extra_records=0))
                continue
            assert r['status']=='solved'
            assert (inp/(key+'.ray')).stat().st_size>28
            assert (cam/'FrontCheck.html').stat().st_size>0
            data=cam/'Entrance.xmp';rad=(cam/'Entrance.ray').stat().st_size
            assert data.stat().st_size>0 and rad>=28 and (rad-28)%52==0
            hits=int(r['received'])
            assert bool(hits)==(float(r['flux_W'])>0) and int(r['emitted'])>0
            m=native.Xmp(data)
            assert (m.w,m.h)==(1184,1184) and 'Speos Direct' in m.comments
            assert int(re.search(r'Number of integrated rays:\s*(\d+)',m.comments)[1])==hits
            kernel=re.search(r'Kernel:\s*([\d.]+)',m.comments)[1]
            nrec=(rad-28)//52
            log.append(dict(**shot,sha256=digest(data),kernel=kernel,xmp_hits=hits,ray_records=nrec,extra_records=nrec-hits))
    raw=np.load(d/'raw.npz');ae=np.load(d/'slant.npz');win=np.load(d/'winners.npz')
    assert len(load(d/'anchors.csv'))==len(raw['xyz'])==len(ae['accepted'])
    assert len(raw['patch'])==len(ae['supported_grid'])==len(win['index'])
    assert np.array_equal(raw['view'][win['index']],raw['pview'])
    assert np.allclose(np.bincount(win['index'],minlength=len(raw['xyz'])),win['uses'])
    for file,pts,idx in [('surface.ply','patch','pview'),('anchors.ply','xyz','view')]:
        assert digest(d/file)==manifest[file]
        check_ply(d/file,raw[pts],raw[idx],faces=raw['tri'] if pts=='patch' else None)
    gap=np.load(d/'evaluation.npz')['gaps']
    assert (gap[1:]<=gap[:-1]).all()
    save(d/'checks.csv',log)
    print('Verified',s,len(raw['xyz']),len(raw['patch']),len(raw['tri']),flush=True)
def summarize():
    log=[r for s in ORDER for r in load(ROOT/'results'/s/'checks.csv')]
    assert len(log)==2800 and len({(r['shape'],r['view'],r['frame']) for r in log})==len(log)
    save(ROOT/'evidence.csv',log)
    offset=np.array([int(r['extra_records']) for r in log])
    data=dict(planned=len(log),kernel=dict(Counter(r['kernel'] for r in log if r['kernel'])),empty=sum(r['status']=='no_launch' for r in log),
        zero=sum(r['status']=='solved' and r['xmp_hits']=='0' for r in log),nonzero=sum(int(r['xmp_hits'])>0 for r in log),
        views=len(PLAN),parts=len(OBJECTS),checked_ply=2*len(OBJECTS),xmp_integrated=sum(int(r['xmp_hits']) for r in log),
        ray_records=sum(int(r['ray_records']) for r in log),files_different=int((offset!=0).sum()),extra_records=int(offset.sum()),max_discrepancy=int(abs(offset).max()))
    (ROOT/'verification.json').write_text(json.dumps(data,indent=2))
    print(data)
if __name__=='__main__':
    while True:
        todo=[s for s in OBJECTS if not (ROOT/'results'/s/'checks.csv').exists()]
        if not todo:break
        worked=False
        for s in todo:
            if ready(s):check_case(s);worked=True
        if not worked:time.sleep(12)
    summarize()
