"""Read-only checks on data products. Save the verification report and joint decision CSVs."""
from score08 import sha
from second_pass import MORE,EXT
from edge_scenes import POSES,EDGE
from report_tables import *
import hashlib,json,cv2
def records(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def test():
    log={};files={}
    groups=dict(development=TRAINLESS,holdout=HOLD,confirmation=MORE)
    locks=[BASE/'pre_holdout.json',BASE/'pre_confirmation.json',EDGE/'before.json',
        EDGE/'seen_locked.json',EDGE/'extra_locked.json']+[score/k/'provenance.json' for k in groups]
    for lock in locks:
        hh=json.loads(lock.read_text())['hashes']
        for path,value in hh.items():
            absolute=(BASE.parent if lock.name=='provenance.json' else BASE)/path
            assert sha(absolute)==value,absolute
        files[str(lock.relative_to(BASE))]=len(hh)
    log['fixed']=files
    signature=set();weights=set();verified=0;four=0;native_rgb=0
    md=OLD/'models'
    digests={a['path']:a['sha'] for a in json.loads((md/'tree.json').read_text())['tree']}
    for p in (md/'DA').rglob('*.py'):
        b=p.read_bytes()
        assert digests[p.relative_to(md/'DA').as_posix()]==hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()
    for path,cases in [(OLD,TRAINLESS),(BASE,HOLD),(EXT,MORE),(EDGE,list(POSES))]:
        for dst in (['raw_speos'] if path==EDGE else ['raw_speos','raw']):
            manifest=json.loads((path/dst/'da.json').read_text())
            signature.update([manifest['before'],manifest['after']]);weights.add(manifest['weight'])
            assert len(manifest['inputs'])==len(cases)*(2 if dst=='raw_speos' else 3)
            for row in manifest['inputs']:
                src=path/row['png'];est=path/row['prediction']
                mode=src.stem;s=src.parent.name
                assert s in cases and mode in (LIGHTS[:2] if dst=='raw_speos' else LIGHTS[2:])
                a,b=from_rgb(s,mode)
                assert sha(src)==row['rgb_sha256']==sha(a/s/src.name)
                assert sha(est)==row['prediction_sha256']==sha(b/s/est.name)
                data=np.load(est)
                assert data.shape==(592,592) and np.isfinite(data).all()
                verified+=1
                if dst=='raw':
                    t=np.load(src.with_name(mode+'_raw.npz'))['analyzers']
                    assert t.shape==(4,592,592,3) and np.allclose(t[0]+t[2],t[1]+t[3],atol=2.e-6)
                    c=np.clip(t.sum(0)*.5,0.,1.)
                    reconstruction=np.round(255*np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)).astype('uint8')
                    assert np.array_equal(cv2.imread(str(src))[:,:,::-1],reconstruction)
                    four+=1
                else:native_rgb+=1
    assert len(signature)==len(weights)==1 and weights=={sha(md/'depth_anything_v2_vits.pth')}
    assert (verified,native_rgb,four)==(108,48,60)
    log.update(weight=weights.pop(),state=signature.pop(),inferences=verified,verified_ideal_analyzers=four,verified_speos_rgb=native_rgb)
    for category,keys,direct,inverse in [
        ('development',TRAINLESS,OLD/'points/log.csv',OLD/'rgb_speos/jobs.csv'),
        ('holdout',HOLD,BASE/'points/log.csv',BASE/'rgb_speos/jobs.csv'),
        ('confirmation',MORE,EXT/'direct.csv',EXT/'inverse.csv'),
        ('edge',list(POSES),EDGE/'direct.csv',EDGE/'inverse.csv')]:
        rows1=records(direct);rows2=[a for a in records(inverse) if a['object']!='empty']
        assert len(rows1)==10*len(keys) and len(rows2)==2*len(keys)
        for r in rows1:
            s=r['object'];d=root(s)/'native'/s
            lamp='LED%03d'%int(r['frame'])
            assert s in keys
            if r['status']=='solved':
                folder=d/'camera'/lamp
                assert (folder/'Entrance.xmp').stat().st_size>0 and (folder/'FrontCheck.html').stat().st_size>0
                if int(r['received']):assert (folder/'Entrance.ray').stat().st_size>0
            else:assert r['status']=='no_launch' and (d/'input1'/(lamp+'.empty')).exists()
        for r in rows2:
            s=r['object'];p=root(s)/'spectral_cpu'/r['mode']/s/'Radiance.xmp'
            assert p.stat().st_size>0 and int(r['passes'])==64 and r['engine']=='CPU'
        log[category]=dict(planned=len(rows1),direct=sum(r['status']=='solved' for r in rows1),
            nonzero=sum(int(r['received'])>0 for r in rows1),errors=sum(int(r['errors']) for r in rows1),
            emitted=sum(int(r['emitted']) for r in rows1),inverse=len(rows2),
            max_inverse_pct=max(float(r['error_pct']) for r in rows2))
    for typ,d,n in [('main',BASE/'clouds',320),('edges',EDGE/'clouds',81)]:
        clouds=list(d.glob('*/*.ply'));assert len(clouds)==n
        for p in clouds:
            with p.open('rb') as f:
                for line in iter(f.readline,b''):
                    if line.startswith(b'element vertex'):count=int(line.split()[-1])
                    if line==b'end_header\n':break
                q=np.fromfile(f,'<f4').reshape(-1,3)
                assert len(q)==count and count>0 and np.isfinite(q).all() and (q[:,2]>0).all(),p
        log['clouds_'+typ]=n
    for group,scenes in groups.items():
        metrics=rows(group,'second_depth')
        assert len(metrics)==len(scenes)*5*12*4
        all_results=[];diffs=[]
        for s in scenes:
            d=score/group
            t=np.load(d/(s+'.npz'))['z']
            orig=np.loadtxt(d/(s+'_anchors.csv'),delimiter=',',skiprows=1)
            first=None
            for m in LIGHTS:
                path=BASE/'predictions'/s
                p0=records(path/(m+'.csv'))
                g=dict(np.load(BASE/'stage2'/s/(m+'.npz')))
                predicted=dict(np.load(path/(m+'.npz')))
                assert len(p0)==len(g['accepted'])==len(orig)
                if s in TRAINLESS:
                    orig07=np.load(OLD/'surfaces'/s/(m+'.npz'))
                    for k,k0 in [('local','da_plus'),('tangent','tangent'),('global_rgb','da_scale')]:
                        assert np.max(abs(orig07[k0]-predicted[k]))<1.e-7
                for k in ['anchor_tangent','blend','blend_flux']:
                    e=abs(g[k]-t)
                    r=sub(metrics,shape=s,mode=m,method=k,zone='all')[0]
                    assert int(r['n'])==np.isfinite(t).sum()
                    assert np.allclose([r['med'],r['p95']],np.nanpercentile(e,[50,95]))
                assert np.array_equal(g['anchor_tangent'][g['confident']],g['blend'][g['confident']])
                if m not in LIGHTS[:2]:continue
                err=abs(orig[:,-1])
                if first is not None:
                    diff=first!=g['accepted']
                    diffs.append(dict(shape=s,n=len(diff),switched=int(diff.sum()),switched_good=int((diff&(err<=1)).sum()),switched_bad=int((diff&(err>10)).sum())))
                else:first=g['accepted']
                for i,u in enumerate(p0):
                    all_results.append(dict(shape=s,mode=m,**{k:u[k] for k in ['frame','lamp','u','v','z','range_mm','cross','median10','rgb10']},
                       rescued=int(g['recovered'][i]),kept=int(g['accepted'][i]),support_frames=g['supporters'][i],signed_range_error_scoring_only=orig[i,-1]))
        save(score/group/'decisions.csv',all_results)
        save(score/group/'paired_changes.csv',diffs)
        q=np.array([abs(i['signed_range_error_scoring_only']) for i in all_results])
        ok=np.array([bool(i['kept']) for i in all_results])
        log[group].update(decisions=len(q),kept=int(ok.sum()),initial_good=int((q<=1).sum()),initial_bad=int((q>10).sum()),
                kept_good=int(((q<=1)&ok).sum()),kept_bad=int(((q>10)&ok).sum()),switched=sum(int(i['switched']) for i in diffs),
                pooled_p95=float(np.percentile(q[ok],95)),pooled_med=float(np.median(q[ok])))
    (score/'verified.json').write_text(json.dumps(log,indent=2))
    print(json.dumps(log,indent=2))
if __name__=='__main__':test()
