from batch import *
import numpy as np
from decode11 import A,rawdir,target,loadrows
from estimate import C,L,support
meta=json.loads((ROOT/'example.json').read_text())
s=v='bunny2'
a=loadrows(rawdir(s,v)/'hypotheses.csv',17)
P=meta['px'];radius=np.linalg.norm(a[:,1:3]-P,axis=1)
seed=a[(a[:,16]==1)&(radius<=143)]
frame=meta['frame']-1
T=A.T*[1,1,-1]
def points(p):return (p-C)@T
ss=np.c_[seed[:,1:3],seed[:,7]+1,points(seed[:,10:13]),seed[:,13:16]@T]
lamps=points(L[frame])
assert np.allclose(lamps[:,2],250)
rows=loadrows(ROOT/'example_patch.csv',5)
meta.update(seed=ss.tolist(),lamps=lamps.tolist(),patch=rows.tolist())
text=(ROOT/'spot.template.html').read_text(encoding='utf8')
(ROOT/'spot.html').write_text(text.replace('@@DATA@@',json.dumps(meta,ensure_ascii=False)),encoding='utf8')
print('prepared',len(seed),'neighbor seeds')
