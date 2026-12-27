"""Replay only after decoding, using the original 08 forensic tests. No feedback to anchors or patches."""
from poses10 import *
import numpy as np
import csv,collections
import audit_path as ap
from acquire10 import make
ap.BASE=ROOT
ap.root=lambda s:ROOT
ap.sample=make
def check():
    view=np.load(ROOT/'clouds'/'merged.npz')['view']
    signed=np.load(ROOT/'scores'/'audit.npz')['ae']
    out=[]
    for i,s in enumerate(PLAN):
        if not i:
            assert not np.any((abs(signed[view==i])>10)&np.load(ROOT/'points'/s/'optical.npz')['ok'])
            continue
        d=np.load(ROOT/'points'/s/'optical.npz')
        a=d['a']
        folder=ROOT/'predictions'/s;folder.mkdir(parents=True,exist_ok=True)
        np.savetxt(folder/'studio.csv',np.c_[a[:,1:3],a[:,0]+1,a[:,7]+1],delimiter=',',header='u,v,frame,lamp',comments='')
        ap.label_set(s)
        rows=list(csv.DictReader((ROOT/'forensics'/(s+'.csv')).open()))
        e=signed[view==i]
        for j in np.flatnonzero(d['ok']&(abs(e)>10)):
            out.append(dict(azimuth=i*30,error=e[j],votes=d['support'][j],**rows[j]))
    with (ROOT/'scores'/'outliers.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=out[0]);w.writeheader();w.writerows(out)
    print(collections.Counter((r['azimuth'],r['classification']) for r in out))
if __name__=='__main__':check()
