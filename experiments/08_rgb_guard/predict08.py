"""Generate all predictions independently of the reference geometry."""
from rules08 import *
import csv
def run(name,lights):
    g=Geometry(*raw_points(name))
    folder=BASE/'predictions'/name
    folder.mkdir(parents=True,exist_ok=True)
    for light in lights:
        prediction,gates,val,masks=g.run(image_depth(name,light))
        if name in TRAINLESS:
            orig=np.load(OLD/'surfaces'/name/(light+'.npz'))
            for new,prev in [('global_rgb','da_scale'),('local','da_plus'),('tangent','tangent')]:
                assert np.max(np.abs(prediction[new]-orig[prev]))<1.e-7
        assert all(v.shape==(W,W) and np.isfinite(v).all() for v in prediction.values())
        np.savez_compressed(folder/(light+'.npz'),**prediction,**masks,dist=g.dist,flat=g.flat)
        arrays=dict(u=g.p[:,0],v=g.p[:,1],frame=g.frame+1,lamp=g.lamp+1,z=g.z,range_mm=g.a[:,9],
           normal_angle_deg=g.delta,observed_over_plane=g.ratio,plane_flag=np.full(len(g.p),int(g.flat)),
           **val,**{k:v.astype(int) for k,v in gates.items()})
        with (folder/(light+'.csv')).open('w',newline='') as f:
            w=csv.writer(f);w.writerow(list(arrays));w.writerows(zip(*arrays.values()))
        print(name,light,len(g.z),gates['rgb10'].sum(),flush=True)
if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument('group',choices=['old','new','all'])
    ap.add_argument('images',choices=['speos','passive','all'])
    args=ap.parse_args()
    lights={'speos':LIGHTS[:2],'passive':LIGHTS[2:],'all':LIGHTS}[args.images]
    for name in dict(old=TRAINLESS,new=HOLD,all=TRAINLESS+HOLD)[args.group]:run(name,lights)
