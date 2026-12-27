"""Score exploratory straight boundaries. Keep four new subjects separate."""
from score08 import *
from edge_scenes import POSES,EDGE,attach
from second_pass import setup
from report_tables import avg,sub
def run(group,objects):
    rows=[];items={}
    for s in objects:
        for m in ['plain','grid']:
            p=EDGE/'pred'/s/(m+'.npz')
            items[p.relative_to(BASE).as_posix()]=sha(p)
    log=EDGE/(group+'_locked.json')
    if log.exists():assert items==json.loads(log.read_text())['hashes']
    else:log.write_text(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),hashes=items),indent=2))
    for s in objects:
        body=original(s) if s in TRAINLESS else sample(s)
        t,_=ref(body,uv)
        np.save(EDGE/'pred'/s/'reference.npy',t)
        for m in ['plain','grid']:
            a=dict(np.load(EDGE/'pred'/s/(m+'.npz')))
            z,_=ref(body,a['uv'])
            err=abs(z/(op.sight(a['uv'])@(-Z))-a['ranges'])
            mask=a['accepted']
            for k in ['baseline','flux','bisector','edge']:
                r=a[k]
                h1=h2=expected=np.nan
                if s=='step' or (s in poses and poses[s][0]=='step'):
                    _,scale,ang,pos=poses.get(s,('step',[1,1,1],[0,0,0],[0,0,0]))
                    axis=Rotation.from_euler('xyz',ang,degrees=True).as_matrix()[:,2]@axes
                    expected=8*scale[2]
                    d=(C-O-np.array(pos)@axes)@axis;f=(V@axes)@axis
                    h1,h2=np.diff([np.median((d+f*r)[abs(d+f*t-j*expected)<.01]) for j in range(3)])
                rows.append(dict(shape=s,mode=m,method=k,**stats(r-t),step=expected,
                    jump1=h1,jump2=h2,branch_groups=int(a['ngroups']),branch_lines=int(sum(row[-1]>0 for row in a['lines'])),
                    branch_raw=len(mask),branch_kept=int(mask.sum()),branch_good=int(sum((err<=1)&mask)),
                    branch_bad=int(sum((err>10)&mask)),branch_good_initial=int(sum(err<=1)),branch_bad_initial=int(sum(err>10))))
            print(s,m,'groups',int(a['ngroups']),'lines',rows[-1]['branch_lines'],'P95',[round(float(q['p95']),2) for q in rows[-4:]],
                'within 1mm',[round(float(q['within1'])*100,1) for q in rows[-4:]],'steps',round(h1,2),round(h2,2))
    save(EDGE/(group+'.csv'),rows)
    for k in ['baseline','flux','bisector','edge']:
        print(group,k,*[round(avg(sub(rows,method=k),f),3) for f in ['med','p95','within1']])
if __name__=='__main__':
    setup();attach()
    for g in sys.argv[1:] or ['seen','extra']:
        run(g,dict(seen=['plate','step','tiltplate','tiltstep','jump2'],extra=list(POSES))[g])
