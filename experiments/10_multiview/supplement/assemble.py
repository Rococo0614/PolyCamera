"""Combine calibrated scans by rigid motion alone. No scoring data or downloads."""
from extra import *
import numpy as np,csv
import merge10
def write(path,x,i,tri=None):
    header=['ply','format binary_little_endian 1.0','comment mm, lookup view in poses.csv',f'element vertex {len(x)}',
        'property float x','property float y','property float z','property uchar view']
    a=np.empty(len(x),dtype=[('p','<f4',3),('view','u1')])
    a['p']=x;a['view']=i
    if tri is not None:
        assert tri.min()>=0 and tri.max()<len(x) and (np.ptp(i[tri],axis=1)==0).all()
        header.extend([f'element face {len(tri)}','property list uchar int vertex_indices'])
        k=np.empty(len(tri),dtype=[('n','u1'),('t','<i4',3)])
        k['n']=3;k['t']=tri
    with path.open('wb') as f:
        f.write(('\n'.join(header+['end_header',''])).encode());a.tofile(f)
        if tri is not None:k.tofile(f)
def run():
    with np.load(B/'clouds'/'merged.npz') as d:
        pts=[d['patch']];ids=[d['pview']];tri=[d['tri']]
        anc=[d['xyz'][d['keep']]];aid=[d['view'][d['keep']]]
    off=len(pts[0])
    with (HERE/'poses.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('view,azimuth_deg,elevation_deg,r11,r12,r13,r21,r22,r23,r31,r32,r33'.split(','))
        for i,s in enumerate(poses.PLAN):
            w.writerow([i,*poses.PLAN[s],*poses.basis(s).ravel()])
    with (HERE/'jobs.csv').open('w',newline='') as f:
        w=csv.writer(f)
        for i,s in enumerate(NEW,12):
            folder=HERE/'points'/s
            d=np.load(folder/'optical.npz')
            p=d['patch'];a=d['xyz'][d['ok']]
            t=merge10.faces(d['conf'],d['depth'])
            pts.append(p);ids.append(np.full(len(p),i));tri.append(t+off)
            anc.append(a);aid.append(np.full(len(a),i))
            print(i,s,len(a),len(p),len(t))
            off+=len(p)
            jobs=list(csv.reader((folder/'jobs.csv').read_text().splitlines()))
            assert len(jobs)==11
            w.writerows(jobs if i==12 else jobs[1:])
    p,v,faces,x,y=map(np.concatenate,(pts,ids,tri,anc,aid))
    assert np.array_equal(np.flatnonzero(v<14),np.arange((v<14).sum()))
    write(HERE/'surface14.ply',p[v<14],v[v<14],faces[v[faces[:,0]]<14])
    write(HERE/'surface15.ply',p,v,faces)
    write(HERE/'anchors15.ply',x,y)
    np.savez_compressed(HERE/'combined.npz',patch=p,pview=v,tri=faces,xyz=x,view=y)
    print('merged',len(x),len(p),len(faces))
if __name__=='__main__':run()
