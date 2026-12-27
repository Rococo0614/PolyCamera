"""Speos Direct, targeted first-surface check. Coordinates are mm in the world frame.
The only commands that need a local licensed SpeosRPC installation are run and export.
"""
import argparse
import csv
import math
from pathlib import Path
import shutil
import numpy as np

HERE = Path(__file__).resolve().parent
O = np.array([0., 0., 40.])
Z = np.array([.5, .5, math.sqrt(.5)])   # from sphere toward the entrance aperture
C = O + 350 * Z
X = np.array([-math.sqrt(.5), math.sqrt(.5), 0.])
Y = np.cross(Z, X)
R = 40.
WL = 550.
INDEX = 1.49
PUPIL_HALF = 1.
N_RAYS = 8192
CONE = 4e-5


def unit(a):
    return a / np.linalg.norm(a, axis=-1, keepdims=True)


def sphere_mesh(levels=7):
    """Subdivided octahedron with shared vertices and analytical outward normals."""
    if not 1 <= levels <= 9:
        raise ValueError("levels must be in [1,9]")
    v = np.array([[1,0,0],[0,1,0],[-1,0,0],[0,-1,0],[0,0,1],[0,0,-1]], float)
    tri = np.array([[i,(i+1)%4,4] for i in range(4)]+[[(i+1)%4,i,5] for i in range(4)])
    for _ in range(levels):
        a,b,c = tri.T
        pairs = tri[:,[0,1,1,2,2,0]].reshape(-1,2)
        keys = np.minimum(*pairs.T)*len(v) + np.maximum(*pairs.T)
        edges, idx = np.unique(keys,return_inverse=True)
        ab,bc,ca = idx.reshape(-1,3).T + len(v)
        v = np.vstack((v,unit(v[edges//len(v)] + v[edges%len(v)])))
        tri = np.vstack([np.stack(t, axis=1) for t in
                         [(a,ab,ca),(b,bc,ab),(c,ca,bc),(ab,bc,ca)]])
    return O+R*v, tri, v


def build_sphere(project, levels=7):
    """Commit a solid PMMA sphere on a new PySpeos project. Return its Body."""
    xyz, tri, normals = sphere_mesh(levels)
    root = project.create_root_part().commit()
    body = root.create_body(name="Sphere80").commit()
    face = body.create_face(name="Outer")
    face.vertices = xyz.ravel().tolist()
    face.facets = tri.ravel().tolist()
    face.normals = normals.ravel().tolist()
    face.commit()
    mat = project.create_optical_property(name="PMMA149")
    mat.set_surface_opticalpolished()
    vop = mat.set_volume_optic()
    vop.index = INDEX
    vop.absorption = 0.
    vop.constringence = None
    mat.geometries = [body]
    mat.commit()
    return body


def front(L):
    p = O + R*unit(Z + unit(L-O))
    for _ in range(100):
        q = O + R*unit(unit(C-p)+unit(L-p))
        if np.linalg.norm(q-p) < 1e-11:
            return q
        p=q
    raise ArithmeticError("Reflection point did not converge")


def directions(L, count, mode):
    if mode == "front":
        k = unit(front(L)-L)
        theta = CONE
    else:  # uniform in the entire solid angle subtended by the sphere, no targeting
        k = unit(O-L)
        theta = np.arcsin(R/np.linalg.norm(O-L))
    x = unit(np.cross(k,[0.,1.,0.] if abs(k[1]) < .9 else [1.,0.,0.]))
    y = np.cross(k,x)
    i = np.arange(count)
    h = (i+.5)/count*2*np.sin(theta/2)**2
    phi = i*(np.pi*(3.-np.sqrt(5.)))
    d = (1-h[:,None])*k + np.sqrt(h*(2-h))[:,None]*(np.cos(phi[:,None])*x + np.sin(phi[:,None])*y)
    return d


def write_source(path, L, count, mode):
    from ansys.speos.core.input_files.ray_file import Ray, RayFile
    # All positions and directions are GLOBAL. Source transform must stay identity.
    rays = [Ray(position=tuple(L),direction=tuple(d),wavelength=WL,energy=1.)
            for d in directions(L,count,mode)]
    RayFile(rays=rays,radiant_flux=1.,luminous_flux=679.6).save(path)


def validate(path,L,mode):
    from ansys.speos.core.input_files.ray_file import RayFile
    data = RayFile.load(path)
    rays = data.rays
    d = np.array([r.direction for r in rays])
    pos = np.array([r.position for r in rays])
    if not (len(d) and all(r.polarization is None and r.wavelength==WL and
                           r.energy==1. for r in rays) and data.radiant_flux==1.
            and np.max(abs(pos-L))<3e-5 and np.max(abs(d-directions(L,len(d),mode)))<1e-7):
        raise ValueError(f"Input mismatch {path}, verify CSV and cone mode")
    # Geometric input check only. No Speos or Fresnel radiometry in the following test.
    d=unit(d)
    b = np.sum((pos-O)*d,axis=1)
    delta = b*b - (np.sum((pos-O)**2,axis=1) - R*R)
    hit = delta>=0
    p = pos - (b+np.sqrt(delta.clip(0)))[:,None]*d
    n = unit(p-O)
    r = d-2*np.sum(d*n,axis=1,keepdims=True)*n
    with np.errstate(divide="ignore",invalid="ignore"):
        t = ((C-p)@Z)/(r@Z)
        off = (p+t[:,None]*r-C)@np.stack([X,Y]).T
    accepted = hit & (t>0) & (r@Z>0) & (np.max(np.abs(off),axis=1)<PUPIL_HALF)
    if mode=="front" and not accepted.all():
        raise ValueError(f"Launch direction outside entrance aperture {path}")
    return len(rays), int(hit.sum()), int(accepted.sum())


def setup(project,levels,layers=True,air_only=False):
    from ansys.speos.core.sensor import SensorIrradiance
    from ansys.speos.core.source import SourceRayFile
    from ansys.speos.core.simulation import SimulationDirect
    if not air_only:
        build_sphere(project,levels)
    det = project.create_sensor(name="Entrance",feature_type=SensorIrradiance)
    det.axis_system=np.r_[C,X,-Y,-Z].tolist()
    det.set_type_radiometric()
    det.set_illuminance_type_planar()
    det.integration_direction=(-Z).tolist()  # anti-rays direction in PySpeos
    dim=det.set_dimensions()
    dim.x_start=dim.y_start=-PUPIL_HALF
    dim.x_end=dim.y_end=PUPIL_HALF
    dim.x_sampling=dim.y_sampling=32
    if layers:
        det.set_layer_type_polarization()
    else:
        det.set_layer_type_none()
    det.set_ray_file_type_polarization()
    det.commit()
    source=project.create_source(name="OneLED",feature_type=SourceRayFile)
    source.axis_system=[0,0,0,1,0,0,0,1,0,0,0,1]
    source.set_flux_from_ray_file()
    source.set_spectrum_from_ray_file()
    sim=project.create_simulation(name="FrontCheck",feature_type=SimulationDirect)
    sim.dispersion=False
    sim.geom_distance_tolerance=.0001
    sim.max_impact=12
    sim.stop_condition_duration=None
    return source,det,sim


def solve(args, cases, place_detector=None):
    from pc_session import new_project, native_job
    from ansys.speos.core.generic.file_transfer import FileTransfer
    from ansys.speos.core.kernel.job import ProtoJob
    with new_project(args) as (server,project):
        source,det,sim=setup(project,args.levels,layers=not args.no_layers,
                             air_only=getattr(args,'air_only',False))
        for idx,path,count in cases:
            if place_detector is not None:
                place_detector(det,idx)
            out=(args.out/f"LED{idx:03}").resolve()
            out.mkdir(parents=True,exist_ok=False)  # don't mix runs
            source.ray_file_uri=path.resolve()
            source.commit()
            sim.sensor_paths=[det]
            sim.source_paths=[source]
            sim.stop_condition_rays_number=count
            sim.commit()
            if args.command=="export":
                sim.export(out)
                if not (out/"FrontCheck.speos").is_file():
                    raise RuntimeError(f"No .speos export for {idx}")
                continue
            results=native_job(server,sim) if getattr(args,"fast_poll",False) else sim.compute_CPU()
            if sim.job_link.get_state().state != ProtoJob.State.FINISHED:
                raise RuntimeError(f"Speos job failed for LED {idx}, inspect the server log.")
            if not results:
                raise RuntimeError(f"No Speos output for LED {idx}")
            for result in results:
                if result.HasField("path"):
                    fp=Path(result.path)
                    if fp.suffix.lower()==".xmp":
                        print("Job files:",fp.parent,[(f.name,f.stat().st_size) for f in fp.parent.iterdir()],flush=True)
                        for extra in fp.parent.glob("Entrance*"):
                            if extra.is_file() and extra.suffix.lower() != ".xmp":
                                shutil.copy2(extra,out/extra.name)
                    if fp.is_file():
                        shutil.copy2(fp,out/fp.name)
                elif result.HasField("upload_response"):
                    FileTransfer(server.client).download_file(
                        file_uri=result.upload_response.info.uri, download_location=out)
            if not any(f.suffix.lower()==".xmp" and f.stat().st_size>0 for f in out.iterdir()):
                raise RuntimeError(f"No XMP map for LED {idx}")
            print(idx,[f.name for f in out.iterdir()],flush=True)
            if not list(out.glob("*.ray")) and not list(out.glob("*.RAY")):
                print("WARNING: check whether a polarized .ray file was generated by the server.")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=["make","verify","run","export"])
    p.add_argument("--ids",type=int,nargs="+",help="default: all for make/verify, LED 55 for run/export")
    p.add_argument("--all",action="store_true",help="all LEDs including for run/export")
    p.add_argument("--lights",type=Path,default=HERE.parent/"arc100.csv")
    p.add_argument("--folder",type=Path,default=HERE/"rays")
    p.add_argument("--out",type=Path,default=HERE/"outputs")
    p.add_argument("--mode",choices=["front","wide"],default="front")
    p.add_argument("--count",type=int,default=N_RAYS,help="rays per LED for make only")
    p.add_argument("--levels",type=int,choices=range(1,10),default=7)
    p.add_argument("--no-layers",action="store_true",help="disable XMP Stokes layers, retain detector ray export")
    p.add_argument("--version",help="SpeosRPC release, e.g. 262")
    p.add_argument("--rpc",help="local SpeosRPC executable or directory")
    from pc_session import arguments
    arguments(p)
    args=p.parse_args()
    with args.lights.open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    ls={int(row["id"]):np.array([float(row[k+"_mm"]) for k in "xyz"]) for row in rows}
    if len(ls)!=len(rows) or args.count<1 or (args.all and args.ids):
        p.error("IDs must be unique, count positive, use --ids or --all")
    ids=args.ids or (list(ls) if args.all or args.command in ("make","verify") else [55])
    cases=[]
    checked=[]
    if args.command=="make":
        args.folder.mkdir(parents=True,exist_ok=True)
    for idx in ids:
        L=ls[idx]
        path=args.folder/f"LED{idx:03}.ray"
        if args.command=="make":
            if path.exists():
                raise FileExistsError(f"Select an empty --folder, {path} exists")
            write_source(path,L,args.count,args.mode)
        count,hit,keep=validate(path,L,args.mode)
        checked.append((idx,count,hit,keep))
        cases.append((idx,path,count))
    print("LEDs:",len(cases)," rays, sphere hits, ideal aperture hits (geometry only):",
          np.sum(checked,axis=0)[1:].tolist(),flush=True)
    if args.command=="make":
        with (args.folder/"input_checks.csv").open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f)
            w.writerow(["id","source_rays","analytic_sphere_hits","analytic_aperture_hits_assuming_reflection"])
            w.writerows(checked)
    if args.command in ("export","run"):
        solve(args,cases)


if __name__=="__main__":
    main()
