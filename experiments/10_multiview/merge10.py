"""Fixed transformations only. Local faces are visualization connectivity; no cross-view welding."""
from poses10 import *
import numpy as np
import csv,hashlib,json
from shutil import copyfile
DIR=ROOT/'clouds'
DIR.mkdir(exist_ok=True)
def faces(c,z):
    ids=np.full(c.shape,-1,int)
    ids[c]=np.arange(c.sum())
    tl,tr,bl,br=[a.ravel() for a in [ids[:-1,:-1],ids[:-1,1:],ids[1:,:-1],ids[1:,1:]]]
    f=np.vstack([np.c_[tl,bl,tr],np.c_[br,tr,bl]])
    f=f[(f>=0).all(1)]
    return f[np.ptp(z[f],axis=1)<=1.]
def ply(file,points,view,tri=None,normals=None):
    fields=['x','y','z']+(['nx','ny','nz'] if normals is not None else [])
    typ=[(k,'<f4') for k in fields]+[('view','u1')]
    v=np.empty(len(points),dtype=typ)
    for k,val in zip(fields[:3],points.T):v[k]=val
    if normals is not None:
        for k,val in zip(fields[3:],normals.T):v[k]=val
    v['view']=view
    head=['ply','format binary_little_endian 1.0','comment millimetres; view index times 30 is azimuth in degrees',
        f'element vertex {len(points)}',*['property float '+k for k in fields],'property uchar view']
    if tri is not None:
        assert tri.min()>=0 and tri.max()<len(points)
        assert (np.ptp(view[tri],axis=1)==0).all()
        head.extend([f'element face {len(tri)}','property list uchar int vertex_indices'])
    with (DIR/file).open('wb') as f:
        f.write(('\n'.join(head+['end_header',''])).encode('ascii'));v.tofile(f)
        if tri is not None:
            a=np.empty(len(tri),dtype=[('n','u1'),('indices','<i4',3)])
            a['n']=3;a['indices']=tri;a.tofile(f)
def run():
    matrices=[];xyz=[];norm=[];keep=[];iv=[];patch=[];ip=[];tri=[];off=0;hashes={}
    copyfile(ROOT.parent/'07_reconstruction'/'panel.csv',ROOT/'panel.csv')
    with (ROOT/'anchors.csv').open('w',newline='') as fp,(ROOT/'jobs.csv').open('w',newline='') as out:
        w=csv.writer(fp);j=csv.writer(out)
        w.writerow('azimuth_deg,frame,lamp,u,v,range_mm,x,y,z,nx,ny,nz,keep,other_frame_votes'.split(','))
        for i,(s,(az,el)) in enumerate(PLAN.items()):
            path=ROOT/'points'/s
            log=(path/'jobs.csv').read_text().splitlines()
            assert len(log)==11
            j.writerows(csv.reader(log[1 if i else 0:]))
            matrices.append([i,az,el,*basis(s).ravel()])
            with (path/'optical.npz').open('rb') as f:hashes[s]=hashlib.file_digest(f,'sha256').hexdigest()
            with np.load(path/'optical.npz') as d:
                a,p,n,o,t,c,z=[d[k] for k in ['a','xyz','n','ok','patch','conf','depth']]
                xyz.append(p);norm.append(n);keep.append(o);iv.append(np.full(len(p),i))
                patch.append(t);ip.append(np.full(len(t),i))
                tri.append(faces(c,z)+off);off+=len(t)
                for b,r,h,k,v in zip(a,p,n,o,d['support']):w.writerow([az,int(b[0]+1),int(b[7]+1),*b[1:3],b[9],*r,*h,int(k),int(v)])
    np.savetxt(ROOT/'poses.csv',matrices,delimiter=',',header='view,azimuth,elevation,r11,r12,r13,r21,r22,r23,r31,r32,r33',comments='',fmt='%.15g')
    x,n,ok,i,t,j,f=map(np.concatenate,(xyz,norm,keep,iv,patch,ip,tri))
    ply('before.ply',x,i,normals=n)
    ply('anchors.ply',x[ok],i[ok],normals=n[ok])
    ply('surface.ply',t,j,f)
    np.savez_compressed(DIR/'merged.npz',xyz=x,n=n,keep=ok,view=i,patch=t,pview=j,tri=f)
    for file in DIR.glob('*.ply'):
        with file.open('rb') as fp:hashes[file.name]=hashlib.file_digest(fp,'sha256').hexdigest()
    (DIR/'manifest.json').write_text(json.dumps(hashes,indent=2))
    print('Candidates / retained / supported vertices / faces',len(x),ok.sum(),len(t),len(f))
if __name__=='__main__':run()
