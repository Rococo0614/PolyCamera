from poses10 import *
import direct,time
direct.base=ROOT
for s in sys.argv[1:] or PLAN:
    assert s in PLAN
    if s=='bunny2' or ready(s):continue
    print('VIEW',s,time.ctime(),flush=True)
    direct.start=time.monotonic()
    direct.run(s)
    assert ready(s),s
