"""Main run. Never overwrites an existing run; all geometric products precede Speos."""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
from evaluate import *
import datetime,platform,subprocess,shutil,gc,sys,importlib.metadata
import argparse
def movement(groups,out):
    rows=[]
    seq=groups['retro_move']
    pairs=list(zip(seq,seq[1:]))
    pairs.append((seq[0],Screen(seq[0].b,seq[0].p,seq[0].r-cfg['axial_offset'])))
    for j,(a,b) in enumerate(pairs,1):
        n=int(max(abs(a.b-b.b),abs(a.p-b.p),abs(a.r-b.r)))
        for x in np.linspace(0,1,n+1):
            s=Screen(*((1-x)*np.array([a.b,a.p,a.r])+x*np.array([b.b,b.p,b.r])))
            rows.append(dict(segment=j,mode='normal' if j==len(pairs) else 'move',fraction=x,
                         collision=int(s.collide(cad()[1])),rejected='|'.join(access(s)),**s.record()))
    savecsv(out/'sweep.csv',rows)
def convergence(coarse,name,groups,out,levels=None):
    N0,N1=levels or cfg['mesh_segments']
    fine=mesh_scene(name,4,N1,out/'meshes')
    hardware(fine)
    def key(f):return f['v']*(W//4)+f['u']
    common,i,j=np.intersect1d(key(coarse),key(fine),return_indices=True)
    a=degcos(dot(coarse['n'][i],fine['n'][j]))
    row=dict(shape=name,reference='analytic' if name=='sphere' else str(N0),
             refined=N1,ref_px=len(coarse['u']),refined_px=len(fine['u']),common=len(common),
             median_deg=np.median(a),p95_deg=np.percentile(a,95),self_coarse=100*coarse['self_block'].mean(),
             self_fine=100*fine['self_block'].mean(),facet_invalid_fine=fine['facet_invalid'].sum())
    for k in ['retro_move','retro_fixed','bare_move']:
        z1,z2=[screen_eval(f,groups[k],'fixed' in k,'retro' in k)[0]==0 for f in [coarse,fine]]
        row[k+'_diff_pp']=100*(z2.mean()-z1.mean())
        row[k+'_changed_pct']=100*np.mean(z1[i]!=z2[j])
    return row

def run(out):
    print('Output',out,flush=True)
    for d in ['meshes','low','full','code']: (out/d).mkdir()
    for p in list(HERE.glob('*.py'))+[HERE/'config.json',HERE/'brief.md',HERE/'requirements.txt',HERE/'report_template.md']:
        shutil.copy2(p,out/'code'/p.name)
    shutil.copy2(PREV/'arc100.csv',out/'arc100.csv')
    regress(out);disk_sweep(out)
    n0,n1=cfg['mesh_segments']
    hardware_files=cad()[2]
    dump(out/'run.json',dict(time=datetime.datetime.now().isoformat(),python=sys.version,
          platform=platform.platform(),cad=hardware_files,origin_shift=O,configuration=cfg,
          dependencies={k:importlib.metadata.version(k) for k in ['numpy','scipy','matplotlib','embreex']}))
    fs=[]
    for k in SHAPES:
        f=sphere_scene(4) if k=='sphere' else mesh_scene(k,4,n0,out/'meshes')
        hardware(f);fs.append(f)
    plans=search(fs,out)
    groups=layouts(plans)
    print('plans',{k:[s.key for s in seq] for k,seq in groups.items()},flush=True)
    savecsv(out/'layouts.csv',info_rows(groups))
    movement(groups,out)
    summary=[];steps=[];reg=[];axials=[];conv=[]
    for f in fs:
        conv.append(convergence(f,f['name'],groups,out))
        if f['name']=='free':
            extra=mesh_scene('free',4,n1)
            hardware(extra)
            conv.append(convergence(extra,'free',groups,out,(n1,2*n1)))
            del extra
        evaluate(f,groups,out/'low',summary,steps,reg,axials)
    savecsv(out/'convergence.csv',conv)
    del fs,f
    for k in SHAPES:
        gc.collect()
        f=sphere_scene(1) if k=='sphere' else mesh_scene(k,1,n1)
        hardware(f)
        evaluate(f,groups,out/'full',summary,steps,reg,axials)
        del f
        for name,rows in [('summary',summary),('increments',steps),('regions',reg),('axial',axials)]:
            savecsv(out/(name+'.csv'),rows)
    scores=[]
    for key in dict.fromkeys(row['layout'] for row in summary):
        sel=[r for r in summary if r['scale']==1 and r['layout']==key]
        vals=[r['coverage'] for r in sel]
        worst=sel[np.argmin(vals)]
        scores.append(dict(layout=key,mean_pct=np.mean(vals),worst=worst['shape'],minimum_pct=min(vals),
                         score=score_gain(vals),**{r['shape']:r['coverage'] for r in sel}))
    savecsv(out/'ranking.csv',scores)
    print('Geometry passed',flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--optics',help='Reuse a saved optics directory with native/ and solver.log')
    p.add_argument('--geometry-only',action='store_true')
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    out=(args.out or HERE/'runs'/datetime.datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')).resolve()
    out.mkdir(exist_ok=False,parents=True)
    import contextlib
    class ConsoleLog:
        def write(self,text):
            sys.__stdout__.write(text)
            log.write(text)
        def flush(self):
            sys.__stdout__.flush()
            log.flush()
    with (out/'geometry.log').open('w',encoding='utf8') as log:
        with contextlib.redirect_stdout(ConsoleLog()):
            run(out)
    if args.geometry_only:return
    if args.optics:
        src=Path(args.optics).resolve()
        shutil.copytree(src/'native',out/'native')
        shutil.copy2(src/'solver.log',out/'solver.log')
        (out/'native_source.txt').write_text(src.name,encoding='utf8')
    else:
        py=ROOT/'.venv-speos261/Scripts/python.exe'
        with (out/'solver.log').open('w',encoding='utf8') as log:
            proc=subprocess.run([py,'-u',HERE/'verify_optics.py',out/'native'],stdout=log,stderr=subprocess.STDOUT)
        if proc.returncode:
            print('Check solver.log for a native job error',flush=True)
    subprocess.run([sys.executable,HERE/'publish.py',out],check=True)
    if (out/'native/spot_scores.csv').exists():
        with (out/'tests.log').open('w',encoding='utf8') as log:
            subprocess.run([sys.executable,'-m','unittest','-v','test_trace'],cwd=HERE,env=dict(os.environ,CHECK_RUN=str(out)),stdout=log,stderr=subprocess.STDOUT,check=True)
        print('Verified',out,flush=True)
if __name__=='__main__':main()
