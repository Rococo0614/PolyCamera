from pathlib import Path
import sys,time
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'07_reconstruction'))
import direct
direct.base=here
for scene in sorted((here/'native').iterdir()):
    if (scene/'done.json').exists() and any(not (scene/'camera'/f.stem/'Entrance.xmp').exists() for f in (scene/'input1').glob('*.ray')):
        direct.start=time.monotonic()
        direct.run(scene.name)
