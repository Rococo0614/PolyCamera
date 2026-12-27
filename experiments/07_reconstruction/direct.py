"""Run with .venv-speos261. Independent new projects. Completed XMP files are never overwritten."""
from pathlib import Path
import sys,time,json
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent/'06_freeform'))
import speos_stokes as ss
s=ss.s
def run(name):
    d=base/'native'/name
    while not (d/'done.json').is_file():
        if time.monotonic()-start>900:raise TimeoutError(name)
        time.sleep(1)
    ss.folder=d
    s.t.setup=s.setup
    s.t.build_sphere=ss.build
    cfg=s.settings()
    cfg.out=d/'camera'
    def jobs():
        for f in sorted((d/'input1').glob('*.ray')):
            i=int(f.stem[3:])
            if (cfg.out/f.stem/'Entrance.xmp').exists():continue
            nr=2*json.loads(f.with_suffix('.json').read_text())['directions']
            assert nr*52+28==f.stat().st_size
            print('Starting',name,i,nr,flush=True)
            yield i,f,nr
    s.t.solve(cfg,jobs())
if __name__=='__main__':
    start=time.monotonic()
    for name in sys.argv[1:] or ['plate','sphere','cylinder','step','free','fish']:run(name)
