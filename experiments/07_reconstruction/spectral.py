"""Independent full-field native RGB test. No precalculated highlights or aiming."""
from pathlib import Path
import sys
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent/'03_coaxial'))
import render as r
from design import X,Y,Z,C,np,native
from image_scan import FOCAL,ORIENTATION,PITCH,save_maps
O=C-350*Z
def lamp(project,name,rects,z,color,sign):
    from ansys.speos.core.source import SourceSurface
    b=project.root_part.create_body(name=name+'body').commit()
    f=b.create_face(name='Light')
    p=[];t=[];area=0
    for x,y,w,h in rects:
        area+=w*h*1e-6
        n=len(p)
        t.extend([[n,n+1,n+2],[n,n+2,n+3]])
        p.extend([O+(x+i*w/2)*X+(y+j*h*sign)*Y+z*Z for i,j in [(-1,-.5),(1,-.5),(1,.5),(-1,.5)]])
    f.vertices=np.ravel(p).tolist();f.facets=np.ravel(t).tolist()
    f.normals=np.tile(sign*Z,(len(p),1)).ravel().tolist()
    f.commit()
    a=project.create_optical_property(name=name+'black')
    a.set_volume_opaque();a.set_surface_mirror().reflectance=0.
    a.geometries=[b];a.commit()
    s=project.create_source(name=name,feature_type=SourceSurface)
    s.set_exitance_constant().geometries=[(f,False)]
    vals=[color[0],*color,color[-1]]
    s.flux.set_radiant().value=float(np.trapezoid(vals,dx=80.)*area*np.pi)
    band=s.spectrum.set_sampled()
    band.wavelengths=[380.,460.,540.,620.,700.]
    band.values=list(map(float,vals))
    a=s.intensity.set_cos();a.n=1;a.total_angle=180.
    s.commit()
    return s
def scene(project,grid):
    from ansys.speos.core.sensor import SensorRadiance
    from ansys.speos.core.simulation import SimulationInverse
    lights=[]
    if grid:
        for i,c in enumerate([[.23,.21,.16],[.54,.46,.40]]):
            rects=[(x*14,y*14,14.,14.) for x in range(-12,13) for y in range(-12,13) if (x+y)%2==i]
            lights.append(lamp(project,'Wall'+str(i),rects,-140,c,1))
    else:lights.append(lamp(project,'Wall',[(0.,0.,350.,350.)],-140,[.385,.335,.28],1))
    lights.extend([lamp(project,'Left',[(-95.,35.,53.,175.)],98.,[2.7,2.3,1.9],-1),
        lamp(project,'Right',[(118.,0.,31.,168.)],98.,[1.3,1.6,2.1],-1),
        lamp(project,'Upper',[(0.,128.,130.,32.)],98.,[1.4,1.4,1.4],-1)])
    frame=project.create_sensor(name='Radiance',feature_type=SensorRadiance)
    frame.axis_system=ORIENTATION;frame.focal=FOCAL;frame.observer_point=C.tolist()
    frame.set_layer_type_none()
    wave=frame.set_type_spectral().set_wavelengths_range()
    wave.start,wave.end,wave.sampling=460.,620.,3
    d=frame.set_dimensions()
    d.x_start=d.y_start=-592*PITCH;d.x_end=d.y_end=592*PITCH
    d.x_sampling=d.y_sampling=592
    sim=project.create_simulation(name='OneDisk',feature_type=SimulationInverse)
    sim.sensor_paths=[frame];sim.source_paths=lights
    sim.dispersion=False;sim.splitting=True;sim.max_impact=12
    sim.geom_distance_tolerance=.0001
    sim.stop_condition_duration=None;sim.stop_condition_passes_number=256
    return sim
def solve(folder,grid,objects,gpu=True):
    with r.new_project(r.settings()) as (server,proj):
        root=proj.create_root_part().commit()
        b=root.create_body(name='Solid').commit()
        f=b.create_face(name='FrontBack')
        for i,name in enumerate(objects):
            d=folder/name
            d.mkdir(parents=True,exist_ok=True)
            p=np.load(base/'native'/('plate' if name=='empty' else name)/'part.npz')
            offset=110. if not gpu or folder.parent.name=='spectral_retry' else 1000.
            v=p['v']+(offset*X if name=='empty' else 0.)
            f.vertices=v.ravel().tolist();f.facets=p['t'].ravel().tolist()
            f.normals=p['n'].ravel().tolist();f.commit()
            if not i:
                mat=proj.create_optical_property(name='PMMA149')
                mat.set_surface_opticalpolished()
                vol=mat.set_volume_optic()
                vol.index=1.49;vol.absorption=0.;vol.constringence=None
                mat.geometries=[b];mat.commit()
                sim=scene(proj,grid)
                if not gpu:sim.stop_condition_passes_number=64
                proj.commit()
            if (d/'Radiance.xmp').is_file():continue
            save_maps(server,sim,d,gpu)
            m=native.Xmp(d/'Radiance.xmp')
            a=np.stack(list(m.planes(True)))
            print(name,native.report(d,False),a.shape,np.percentile(a,[0,50,99,100],axis=(1,2)),flush=True)
if __name__=='__main__':
    if sys.argv[1:]==['retry']:
        for key in ['plain','grid']:
            solve(base/'spectral_retry'/key,key=='grid',['fish','empty'] if key=='plain' else ['empty'])
    elif sys.argv[1:]==['cpu']:
        for key in ['plain','grid']:solve(base/'spectral_cpu'/key,key=='grid',['fish','empty','plate','sphere','cylinder','step','free'],False)
    else:
        for key in sys.argv[1:] or ['plain','grid']:
            solve(base/'spectral'/key,key=='grid',['empty','plate','sphere','cylinder','step','free','fish'])
