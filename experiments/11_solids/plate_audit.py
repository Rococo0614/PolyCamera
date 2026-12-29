"""Independent post-score check of geometric footprint overlap, no correction to any high spot."""
from collect11 import *
from scipy import ndimage
from measure import native
from extension_rules import F
from estimate import L
def audit():
    s='plate';v=list(PLAN)[0]
    r=ROOT/'results'/s
    body=np.load(initial(s)/'part.npz')
    xyz=(body['v']-C)@A.T*[1,1,-1]
    front=xyz[:,2].min();h=np.ptp(xyz[:,2]);hw=np.ptp(xyz[:,:2],axis=0)/2
    assert np.allclose([front,h,*hw],[346,8,39,34])
    rows=[a for a in load(r/'anchors.csv') if int(a['view'])==0]
    out=[];pts=[]
    for f in range(1,11):
        keep=[a for a in rows if int(a['frame'])==f]
        if not keep:continue
        p=folder(s,v);name='LED%03d'%f
        m=native.Xmp(p/'camera'/name/'Entrance.xmp')
        d=np.stack(list(m.planes(False))).astype(float)
        ratio=d[0]*json.loads((p/'input1'/(name+'.json')).read_text())['unique_samples']*1.e-6
        labels,n=ndimage.label((ratio>.007)&(ratio<.155),structure=np.ones((3,3)))
        y,x=np.where(labels>0)
        idx=labels[y,x];I=d[0,y,x];uv=np.c_[x+632,y+432]
        cent=np.array([np.bincount(idx,I*c)[1:]/np.bincount(idx,I)[1:] for c in uv.T]).T
        for a in keep:
            lm=int(a['lamp']);pos=(L.reshape(-1,3)[lm-1]-C)@A.T
            center=np.array([float(a[k]) for k in ('u','v')])
            index=np.argmin(norm(cent-center));assert norm(cent-center)[index]<1.e-7
            k=idx==index+1
            u=uv[k]
            slope=(u-op.A0)*[1,-1]/F
            glass=slope/np.sqrt(1.49**2+(1.49**2-1)*np.sum(slope**2,axis=1,keepdims=True))
            fp=(2*front+pos[2])*slope
            rp=fp+2*h*glass
            observe=(abs(front*slope)<=hw+1.e-8).all(1)
            back=observe&(abs(front*slope+2*h*glass)<=hw+1.e-8).all(1)
            gf=observe&(norm(fp-pos[:2])<=.5)
            gr=back&(norm(rp-pos[:2])<=.5)
            kind='both' if gf.any() and gr.any() else 'front' if gf.any() else 'back' if gr.any() else 'other'
            out.append(dict(frame=f,lamp=lm,count=len(u),front_only_pixels=(gf&~gr).sum(),rear_only_pixels=(gr&~gf).sum(),
                ambiguous_pixels=(gf&gr).sum(),neither_pixels=(~gf&~gr).sum(),kind=kind,u=a['u'],v=a['v'],dolp=a['dolp'],signed_error=float(a['range_error_mm'])))
            if lm==9:
                for j,(px,py) in enumerate(u):
                    pts.append(dict(u=px,v=py,stokes_I=I[k][j],front=gf[j],rear=gr[j],front_offset_mm=norm(fp-pos[:2])[j],rear_offset_mm=norm(rp-pos[:2])[j]))
    save(ROOT/'plate_audit.csv',out);save(ROOT/'plate_pixels.csv',pts)
    for name in sorted(set(a['kind'] for a in out)):
        e=[r['signed_error'] for r in out if r['kind']==name]
        print(name,len(e),np.percentile(e,[0,50,100]),sum(abs(np.array(e))<=1))
    print(out[0])
if __name__=='__main__':audit()
