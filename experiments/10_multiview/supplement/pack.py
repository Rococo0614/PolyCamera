from extra import HERE
import numpy as np,csv,json,base64
g=np.load(HERE/'comparison.npz')
m=np.load(HERE/'combined.npz')
def encode(x):
    assert x.min()>-32768 and x.max()<32768
    return base64.b64encode(x.astype('<i2').tobytes()).decode()
sq=np.rint((g['n']+1)*15).astype('i')
n=sq[:,0]+32*sq[:,1]+1024*sq[:,2]
keys=np.sum(np.digitize(g['gap'],[1,3])*np.array([1,4,16,64])[:,None],axis=0)
gt=encode(np.c_[np.rint(g['p']*100),keys,n])
out=encode(np.c_[np.rint(m['patch']*100),np.maximum(0,m['pview']-11),np.digitize(g['vertex'],[1,3])])
rows=list(csv.DictReader((HERE/'metrics.csv').open(encoding='utf-8-sig')))
def get(stage,region):
    d=next(r for r in rows if int(r['stage'])==stage and r['region']==region)
    return [format(float(d['mean']),'.3f'),format(float(d['p95']),'.3f'),format(100*float(d['within1']),'.1f')]
metrics=[[get(i,s) for s in ['gt_to_output_whole','output_to_gt']] for i in range(12,16)]
txt=(HERE/'viewer.template.html').read_text(encoding='utf8')
txt=txt.replace('%%GT%%',gt).replace('%%OUT%%',out).replace('%%METRICS%%',json.dumps(metrics))
assert '%%' not in txt
(HERE/'viewer.html').write_text(txt,encoding='utf8')
