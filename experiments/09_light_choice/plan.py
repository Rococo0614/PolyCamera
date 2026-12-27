"""Small retrospective test. Reparse observations separately for every allowed exposure set.
Only the chosen pilot frames and the frozen image are used to decide the next pair.
"""
from pathlib import Path
import sys, csv, itertools
OUT=Path(__file__).resolve().parent
SRC=OUT.parent/'08_rgb_guard'
sys.path.insert(0,str(SRC))
from extension_rules import *
import measure
from scipy.ndimage import gaussian_filter
from report_tables import save
PILOT=(1,2,6,10)
OPTIONS=list(itertools.combinations([3,4,5,7,8,9],2))
FIXED=(4,8)
IMAGES=['plain','grid']
def decode(s,frames):
    # Before resolve(), each hypothesis is constructed independently for its own blob.
    with (SRC/'points'/s/'hypotheses.csv').open() as stream:
        next(stream)
        a=np.array([list(map(float,row)) for row in csv.reader(stream) if int(float(row[0]))+1 in frames])
    assert np.isin(a[:,0]+1,frames).all()
    b=measure.resolve(a,None,None)
    z=(b[:,10:13]-C)@(-Z)
    dup=(b[:,7,None]==b[None,:,7])&(np.linalg.norm(b[:,None,1:3]-b[None,:,1:3],axis=-1)<110)
    a=b[~(dup&(z[:,None]>z[None,:]+1)).any(1)]
    assert len(a)>=10,(s,frames,len(a))
    return Geometry(a,np.ones(len(a))) # no flux rule in any method
def gate(g,q=None):
    if q is not None:
        cross,med=g.blocked(sample2(q,g.p))
        ok=abs(g.z-cross)<=10
    else:
        ok=np.zeros(len(g.p),bool)
        for f in np.unique(g.frame):
            u=g.frame==f
            ok[u]=abs(g.z[u]-np.median(g.z[~u]))<=10
    if ok.mean()<.75:ok|=witnesses(g)>=3
    return ok
def to_screen(z,n):
    # Right/up/toward-camera coordinates. Surface-to-camera direction is -V.
    v=-normalize(V)
    light=2*np.sum(n*v,axis=2,keepdims=True)*n-v
    p=z[...,None]*V
    t=(z-250.)/np.maximum(1.e-6,light[...,2])
    return np.where(((light[...,2]>0)&(t>0))[...,None],(p+light*t[...,None])[...,:2],np.nan)
def feasible(xy):
    return (np.abs(xy[...,0])<120)&(np.abs(xy[...,1])<80)&(np.linalg.norm(xy,axis=-1)>32)
def rgb_geometry(g,q):
    a,b=calibration(sample2(q,g.p),g.z)
    z=gaussian_filter(axial(q,a,b),3.)
    y,x=np.gradient(V*z[...,None],axis=(0,1))
    n=normalize(np.cross(y,x))
    return z,n
def local_geometry(g,ok):
    if ok.sum()<3:ok=np.ones(len(ok),bool)
    z,_=project(g,ok)
    nearest=cKDTree(g.p[ok]).query(uv)[1]
    return z,g.n[ok][nearest]
def choose(z,n,spots):
    # 10 mm width accounts for uncertainty. Scores proxy target neighborhoods, not physical emitter area.
    xy=to_screen(z,n)
    valid=feasible(xy)
    screen=xy[valid]
    if len(screen)==0 or not len(spots):return FIXED,0,0.
    radius=cKDTree(spots).query(uv[valid])[0]
    weight=1-np.exp(-.5*(radius/80.)**2)
    pat=panel('fan',100,30)
    reward={}
    for k in set(sum(OPTIONS,())):
        d=cKDTree(pat[k-1]).query(screen)[0]
        reward[k]=np.exp(-.5*(d/10.)**2)
    scores=[(weight@(1-(1-reward[i])*(1-reward[j]))) for i,j in OPTIONS]
    return OPTIONS[int(np.argmax(scores))],len(screen),max(scores)
def main():
    summary=[];positions=[]
    for s in MORE:
        g=decode(s,PILOT)
        constant=gate(g)
        for m in IMAGES:
            q=image_depth(s,m)
            good=gate(g,q)
            choices=dict(geometry=(*local_geometry(g,constant),constant),
                         rgb=(*rgb_geometry(g,q),good),
                         combined=(*local_geometry(g,good),good))
            save_data={}
            for strategy,(z,n,ok) in choices.items():
                pair,num,value=choose(z,n,g.p[ok])
                summary.append(dict(shape=s,mode=m,strategy=strategy,pilot=len(g.p),kept=ok.sum(),a=pair[0],b=pair[1],targets=num,score=value))
                for k in pair:
                    for index,(x,y) in enumerate(panel('fan',100,30)[k-1]):
                        positions.append(dict(shape=s,mode=m,strategy=strategy,frame=k,lamp=(k-1)*30+index+1,x_mm=x,y_mm=y))
                save_data[strategy+'_z']=z
                save_data[strategy+'_n']=n
            np.savez_compressed(OUT/(s+'_'+m+'.npz'),**save_data)
    save(OUT/'choice.csv',summary);save(OUT/'panel.csv',positions)
if __name__=='__main__':main()
