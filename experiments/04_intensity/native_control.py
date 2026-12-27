"""Reuse experiment 03's measured peaks. Do not assume calibrated absolute radiance."""
import csv
from estimate import *
from score import truth
def run():
    rows=list(csv.DictReader((OLD/'native/thirty/decoded/observations.csv').open()))
    obs=np.array([[int(r['frame'])-1,*[float(r[k]) for k in ['u_px','v_px','I','q','t','pixels']]]
                  for r in rows if float(r['hits'])>=32 and .01<=float(r['rho'])<=1])
    hypotheses=candidates(obs)
    out=resolve(hypotheses,None,None)
    np.savetxt(D/'native_local.csv',out,delimiter=',',header='frame0,u,v,S0,q,t,pixels,lamp0,residual_deg,range_mm,X,Y,Z,nX,nY,nZ,angle_candidates',comments='')
    P,uv,*_=truth(L.reshape(-1,3))
    idx=out[:,7].astype(int)
    matched=norm(out[:,1:3]-uv[idx])<=2
    err=abs(norm(P[idx]-C)-out[:,9])
    stats=dict(observations=len(obs),kept=len(out),matches=matched.sum(),others=(~matched).sum(),within1=(matched&(err<=1)).sum())
    print(stats)
    write(D/'native_local_score.csv',[stats])
if __name__=='__main__':run()
