"""Use the project-local PySpeos interpreter. Every solver session owns a new project."""
from inventory import *
import time
if __name__=='__main__':
    mode=sys.argv[1]
    plan=sys.argv[2:] or HOLD
    if mode=='direct':
        import direct
        direct.base=BASE
        for name in plan:
            d=BASE/'native'/name
            if (d/'done.json').exists() and all((d/'camera'/f.stem/'Entrance.xmp').exists() for f in (d/'input1').glob('*.ray')):continue
            direct.start=time.monotonic()
            direct.run(name)
    if mode=='spectral':
        import spectral
        spectral.base=BASE
        for light in ['plain','grid']:
            if not all((BASE/'spectral_cpu'/light/k/'Radiance.xmp').exists() for k in plan):
                spectral.solve(BASE/'spectral_cpu'/light,light=='grid',plan,False)
