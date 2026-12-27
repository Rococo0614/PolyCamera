"""Native multi-emitter inverse simulation. Each frame is a single mesh of coplanar disks."""
from design import *
import targeted as t, image_scan as im
from pc_session import new_project
from types import SimpleNamespace
def sheet(pos,diameter,count=96):
    a=np.arange(count)*(2*np.pi/count)
    rim=.5*diameter*(np.cos(a[:,None])*X-np.sin(a[:,None])*Y)
    points=np.vstack([np.zeros(3),rim])
    xyz=(pos[:,None,:]+points).reshape(-1,3)
    tri=np.array([(0,j+1,(j+1)%count+1) for j in range(count)])
    tri=(tri[None,:,:]+np.arange(len(pos))[:,None,None]*(count+1)).reshape(-1,3)
    assert np.max(abs((xyz-pos[0])@Z))<1e-9
    return xyz,tri,np.tile(-Z,(len(xyz),1))
def settings():
    return SimpleNamespace(version='261',launch=True,attach=False,port=None,rpc=None,timeout=10,
        levels=8,crop=True,diameter=1.,passes=1024,no_layers=False,fast_poll=True,command='run')
def run(folder,h=100,n=20,kind='fan',passes=1024):
    folder.mkdir(exist_ok=False,parents=True)
    frames=layout(folder,kind,h,n)
    args=settings()
    args.passes=passes
    (folder/'settings.json').write_text(json.dumps(dict(h=h,n=n,kind=kind,diameter=1,hole_radius=32,
        method='active emitting disks only, coplanar, normal -Zc, 1W total, inverse GPU, 549/550/551 nm 0/1/0',
        normal=(-Z).tolist(),C=C.tolist(),sensor=im.ORIENTATION,crop=[632,432],passes=passes,levels=8),indent=2))
    fs=[];spots=[]
    with new_project(args) as (server,proj):
        t.build_sphere(proj,args.levels)
        im.disk=sheet
        face,sim=im.features(proj,world(frames[0],h),args)
        proj.commit()
        for f,xy in enumerate(frames,1):
            if f>1:
                im.position_disk(face,world(xy,h),args.diameter)
                face.commit()
            sub=folder/f'LED{f:03}'
            sub.mkdir()
            im.save_maps(server,sim,sub,True)
            info,peaks=native.detect(sub)
            print(info,flush=True)
            fs.append(dict(frame=f,n_lamps=len(xy),**info))
            for j,peak in enumerate(peaks,1):
                spots.append(dict(frame=f,peak_id=j,**peak))
            write(folder/'frames.csv',fs)
            write(folder/'candidates.csv',spots)
if __name__=='__main__':
    run(Path(sys.argv[1]).resolve(),int(sys.argv[2]),int(sys.argv[3]),sys.argv[4],int(sys.argv[5]))
