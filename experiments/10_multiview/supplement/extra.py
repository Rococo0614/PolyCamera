"""Three single additional poses on the meridian of the first horizontal view."""
from pathlib import Path
import sys,time
HERE=Path(__file__).resolve().parent
B=HERE.parent
sys.path.insert(0,str(B))
import poses10 as poses
LEVEL=list(poses.PLAN)
NEW={f'v000_{e:+03}':(0,e) for e in (45,90,-45)}
poses.PLAN.update(NEW)
original_source=poses.source
def src(s):
    return HERE/'native'/s if s in NEW else original_source(s)
poses.source=src
def collect():
    import acquire10 as a
    a.m.BASE=HERE
    a.m.sample=a.make
    for s in NEW:
        if not (src(s)/'done.json').exists():a.m.active(s)
def solve():
    import direct
    direct.base=HERE
    for s in NEW:
        if poses.ready(s):continue
        print('VIEW',s,time.ctime(),flush=True)
        direct.start=time.monotonic()
        direct.run(s)
        assert poses.ready(s),s
def decode():
    import recover10 as r
    r.ROOT=r.measure.base=HERE
    for s in NEW:
        st=time.monotonic()
        while not poses.ready(s):
            if time.monotonic()-st>240:raise TimeoutError(s)
            time.sleep(2)
        r.decode(s)
if __name__=='__main__':
    {'emit':collect,'solve':solve,'decode':decode}[sys.argv[1]]()
