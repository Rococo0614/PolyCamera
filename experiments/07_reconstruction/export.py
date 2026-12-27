"""Write actual XYZ points in camera coordinates, millimetres. Depth is positive away from camera."""
from figures import *
import json,base64
cloud=base/'clouds'
def pack(z,mask):
    a=np.where(mask,z,0.)[1::3,1::3]
    assert np.min(a)>=0 and np.max(a)<655.35 and a.shape==(99,99)
    return to64(np.round(a*100).astype('<u2').tobytes())
def to64(b):return base64.b64encode(b).decode('ascii')
def jpg(a):
    if a.dtype!=np.uint8:a=(255*a[:,:,:3]).astype('uint8')
    thumb=cv2.resize(a,(200,200),interpolation=cv2.INTER_AREA)
    return to64(cv2.imencode('.jpg',thumb[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,92])[1].tobytes())
def metric(row):return '%.2f / %.2f mm'%(float(row['med']),float(row['p95']))
def write_ply(path,pts):
    assert np.isfinite(pts).all()
    with path.open('wb') as f:
        f.write(('ply\nformat binary_little_endian 1.0\ncomment mm. x right y down z away from camera\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\nend_header\n'%len(pts)).encode('ascii'))
        np.asarray(pts,'<f4').tofile(f)
    with path.open('rb') as f:
        while f.readline()!=b'end_header\n':pass
        assert np.allclose(np.fromfile(f,'<f4').reshape(-1,3),pts)
def build():
    D={'names':ch,'sets':{}}
    for s in names:
        d=cloud/s;d.mkdir(exist_ok=True,parents=True)
        ref=np.load(out/(s+'.npz'));z=ref['z'];valid=np.isfinite(z)
        p,dep,_,keep=points(s)
        pts=np.c_[(p[keep]-op.A0)/F,np.ones(keep.sum())]*dep[keep,None]
        write_ply(d/'points.ply',pts)
        R=np.stack([x,y,np.ones_like(x)],-1)
        write_ply(d/'reference.ply',R[valid]*z[valid,None])
        orig=np.loadtxt(base/'points'/s/'selected.csv',delimiter=',',skiprows=1)
        rec=dict(pts=np.round(pts,4).tolist(),lamps=len(np.unique(orig[keep,7])),true=pack(z,valid),
            min=int(np.floor(np.nanmin(z)))-2,max=int(np.ceil(np.nanmax(z)))+2,
            error=metric(next(a for a in table('anchors') if a['shape']==s and a['set']=='kept')))
        for m in ['plain','grid','studio','tiles']:
            g=np.load(base/'surfaces'/s/(m+'.npz'))
            mask=g['mask'];item=score[s,m];r=float(item['da_rho'])
            text='远近秩相关 '+('%.3f'%r if np.isfinite(r) else '不适用')+'，法向误差中位数 %.1f°'%float(item['normal_med'])
            v=dict(photo=jpg(rgb(s,m)),da=jpg(colored(g['da'])),cg=jpg(normimg(g['n'])),caption=text)
            for k in methods:
                a=g[k]
                write_ply(d/(m+'_'+k+'.ply'),R[mask]*a[mask,None])
                v[k]=dict(z=pack(a,mask),error=metric(others[s,m,k]))
            rec[m]=v
        D['sets'][s]=rec
        print(s,len(pts),rec['lamps'],rec['min'],rec['max'])
    tpl=(base/'viewer.template.html').read_text(encoding='utf-8')
    (base/'viewer.html').write_text(tpl.replace('__DATA__',json.dumps(D,ensure_ascii=False,separators=(',',':'))),encoding='utf-8')
if __name__=='__main__':build()
