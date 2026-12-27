"""Conditional stress test. Retain original assignments, perturb normalized linear Stokes observations.
This is explicitly not an end-to-end rendered sensor or a training program.
"""
from rules08 import *
from report_tables import save
from second_pass import MORE
def compute(group,scenes):
    out=[];rng=np.random.default_rng(18261226)
    for s in scenes:
        a,_=raw_points(s)
        f=a[:,0].astype(int);uv0=a[:,1:3]
        lamp=LIGHTPOS[a[:,7].astype(int)]
        raw=a[:,4:6]
        c=-op.sight(uv0)@Z
        ref=np.loadtxt(BASE/'scores'/group/(s+'_anchors.csv'),delimiter=',',skiprows=1)[:,2]/c
        q={m:sample2(image_depth(s,m),uv0) for m in LIGHTS[:2]}
        eps=rng.normal(size=(20,len(f),2))
        for sigma in [0.,.001,.005]:
            for trial,noise in enumerate(eps[:20 if sigma else 1]):
                rho=np.linalg.norm(raw+sigma*noise,axis=1)
                d,P=op.invert(lamp,uv0,rho)
                z=d*c
                if not sigma:assert np.allclose(d,a[:,9],atol=1.e-7,rtol=1.e-7)
                valid=np.isfinite(z)&(z>250)&np.isfinite(ref)
                err=abs(d-ref)
                for m in LIGHTS[:2]:
                    q0=q[m];pred=np.full(len(z),np.nan)
                    for k in np.unique(f):
                        test=f==k;idx=valid&~test
                        if idx.sum()<5:continue
                        pred[test]=axial(q0[test],*calibration(q0[idx],z[idx]))
                    ok=(abs(z-pred)<=10)&valid
                    for label,sel in [('original',valid),('rgb10',ok)]:
                        out.append(dict(group=group,shape=s,mode=m,rule=label,sigma=sigma,trial=trial,
                         measured=len(a),unusable=int((~valid).sum()),retained=int(sel.sum()),
                         good=int(((err<=1)&sel).sum()),bad=int(((err>10)&sel).sum()),med=np.median(err[sel]) if sel.any() else np.nan,
                         p95=np.percentile(err[sel],95) if sel.any() else np.nan))
    save(BASE/'scores'/group/'stress.csv',out)
    for sigma in [0.,.001,.005]:
        for k in ['original','rgb10']:
            sub=[r for r in out if r['sigma']==sigma and r['rule']==k]
            print(group,sigma,k,'count good bad p95',np.round([sum(r[f] for r in sub)/(20 if sigma else 1) for f in ('retained','good','bad')]+[np.nanmean([r['p95'] for r in sub])],3))
if __name__=='__main__':
    for key in sys.argv[1:]:
        compute(key,dict(development=TRAINLESS,holdout=HOLD,confirmation=MORE)[key])
