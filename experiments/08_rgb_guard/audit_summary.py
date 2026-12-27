"""Describe path attribution and paired decisions. Forensics alone may access truth."""
from report_tables import *
def summarize(group):
    from second_pass import MORE
    cases=dict(holdout=HOLD,development=TRAINLESS,confirmation=MORE)[group]
    pathlog=[];change=[]
    for s in cases:
        with (BASE/'forensics'/(s+'.csv')).open() as f: paths=list(csv.DictReader(f))
        code=np.array([a['classification'] for a in paths])
        ids=np.array([int(a['lamp']) for a in paths])
        paired=ids==np.array([int(a['replay_lamp']) for a in paths])
        ref=np.loadtxt(score/group/(s+'_anchors.csv'),delimiter=',',skiprows=1)
        bad=abs(ref[:,-1])>10
        good=abs(ref[:,-1])<=1
        tests={}
        for m in LIGHTS:
            a=np.genfromtxt(BASE/'predictions'/s/(m+'.csv'),delimiter=',',names=True)
            assert np.all(ids==a['lamp']) and np.allclose(np.c_[a['u'],a['v']],ref[:,:2])
            tests[m]=a['rgb10'].astype(bool)
            for kind in ['front','internal','transmit','unknown']:
                sel=code==kind
                for rule in ['original','median10','rgb10','hybrid']:
                    keep=sel&a[rule].astype(bool)
                    pathlog.append(dict(shape=s,mode=m,kind=kind,method=rule,raw=sel.sum(),kept=keep.sum(),
                       kept_correct_lamp=(keep&paired).sum(),rejected_bad=(sel&bad&~keep).sum(),
                       kept_bad=(keep&bad).sum(),kept_good=(keep&good).sum(),rejected_good=(sel&good&~keep).sum()))
        for a,b in [('plain','grid'),('studio','tiles'),('tiles','shift')]:
            change.append(dict(shape=s,pair=a+'-'+b,n=len(bad),changed=np.sum(tests[a]!=tests[b]),
                changed_good=np.sum((tests[a]!=tests[b])&good),changed_bad=np.sum((tests[a]!=tests[b])&bad),
                both_keep_good=np.sum(tests[a]&tests[b]&good),both_reject_bad=np.sum(~tests[a]&~tests[b]&bad)))
    save(score/group/'paths.csv',pathlog);save(score/group/'background.csv',change)
    for kind in ['front','internal','transmit','unknown']:
        rows=[q for q in pathlog if q['kind']==kind and q['method']=='rgb10' and q['mode'] in LIGHTS[:2]]
        print(kind, {k:int(sum(q[k] for q in rows)) for k in ['raw','kept','kept_correct_lamp','rejected_bad','kept_bad','kept_good','rejected_good']})
    totals=[q for q in change if q['pair']=='plain-grid']
    print({k:int(sum(q[k] for q in totals)) for k in ['n','changed','changed_good','changed_bad']})
if __name__=='__main__':
    for grp in sys.argv[1:]:summarize(grp)
