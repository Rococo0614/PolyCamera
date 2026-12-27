"""One disk emitter at a time. Inverse Monte Carlo, spectral radiance, no Stokes layers."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "speos"))
from targeted import O, X, Y, Z, C, R, WL, build_sphere, unit

# Keep the virtual frame in air, ahead of the nearest point on the sphere.
FOCAL = 175.0
CENTER = C - FOCAL * Z
PITCH = 180.0 / 2448.0 * FOCAL / 350.0
ORIENTATION = np.r_[CENTER, X, Y, Z].tolist()


def disk(position, diameter, count=96):
    normal = unit(O - position)
    u = unit(np.cross(normal, np.eye(3)[np.argmin(abs(normal))]))
    v = np.cross(normal, u)
    angles = (2.0 * np.pi / count * np.arange(count))[:, None]
    rim = position + 0.5 * diameter * (np.cos(angles) * u + np.sin(angles) * v)
    verts = np.vstack([position, rim])
    tris = np.array([(0, j + 1, (j + 1) % count + 1) for j in range(count)])
    return verts, tris, np.tile(normal, (count+1, 1))


def position_disk(face, position, diameter):
    xyz, triangles, normals = disk(position, diameter)
    face.vertices = xyz.ravel().tolist()
    face.facets = triangles.ravel().tolist()
    face.normals = normals.ravel().tolist()


def features(project, initial, args):
    from ansys.speos.core.sensor import SensorRadiance
    from ansys.speos.core.source import SourceSurface
    from ansys.speos.core.simulation import SimulationInverse

    support = project.root_part.create_body(name="Emitter").commit()
    face = support.create_face(name="Disk")
    position_disk(face, initial, args.diameter)
    face.commit()
    black = project.create_optical_property(name="Absorber")
    black.set_volume_opaque()
    black.set_surface_mirror().reflectance = 0.
    black.geometries = [support]
    source = project.create_source(name="LED", feature_type=SourceSurface)
    source.set_exitance_constant().geometries = [(face, False)]
    source.flux.set_radiant().value = 1.
    # Speos 261 rejects the monochromatic source type in an inverse solve.
    band = source.spectrum.set_sampled()
    band.wavelengths = [WL-1, WL, WL+1]
    band.values = [0., 1., 0.]
    cos = source.intensity.set_cos()
    cos.n = 1
    cos.total_angle = 180.
    # PySpeos 0.10.0 Project.commit skips SourceSurface.commit's intensity GUID setup.
    source.commit()

    frame = project.create_sensor(name="Radiance", feature_type=SensorRadiance)
    frame.axis_system = ORIENTATION
    frame.focal = FOCAL
    frame.observer_point = C.tolist()
    frame.set_layer_type_none()
    wave = frame.set_type_spectral().set_wavelengths_range()
    wave.start, wave.end, wave.sampling = 540., 560., 3
    width, height = (1184,1184) if args.crop else (2448,2048)
    d = frame.set_dimensions()
    d.x_start, d.x_end, d.x_sampling = -width*PITCH/2, width*PITCH/2, width
    d.y_start, d.y_end, d.y_sampling = -height*PITCH/2, height*PITCH/2, height

    sim = project.create_simulation(name="OneDisk", feature_type=SimulationInverse)
    sim.sensor_paths = [frame]
    sim.source_paths = [source]
    sim.dispersion = False
    sim.splitting = True
    sim.max_impact = 12
    sim.geom_distance_tolerance = 0.0001
    sim.stop_condition_duration = None
    sim.stop_condition_passes_number = args.passes
    return face, sim


def save_maps(server, sim, destination, gpu=False):
    from ansys.speos.core.generic.file_transfer import FileTransfer
    from ansys.speos.core.kernel.job import ProtoJob
    from pc_session import native_job
    results = native_job(server, sim, gpu=True) if gpu else sim.compute_CPU()
    state = sim.job_link.get_state().state
    if state != ProtoJob.State.FINISHED:
        raise RuntimeError(f"Speos job did not finish, state = {state}. See Speos log.")
    for result in results:
        if result.HasField("path"):
            path = Path(result.path)
            if path.is_file():
                shutil.copy2(path, destination / path.name)
        elif result.HasField("upload_response"):
            FileTransfer(server.client).download_file(
                file_uri=result.upload_response.info.uri, download_location=destination)
    maps = [p for p in destination.rglob("*") if p.suffix.lower()==".xmp" and p.stat().st_size]
    if not maps:
        raise RuntimeError(f"No non-empty XMP result for {destination.name}. Inspect the server log.")
    print(destination.name, *[f.name for f in maps], flush=True)


def run(args, lights):
    from pc_session import new_project
    with new_project(args) as (server,project):
        build_sphere(project, args.levels)
        face, sim = features(project, lights[args.first], args)
        project.commit()
        out = HERE / "results" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        out.mkdir(parents=True, exist_ok=False)
        print("Writing to", out, flush=True)
        shutil.copy2(args.lights, out / "lamp_positions.csv")
        (out / "settings.json").write_text(json.dumps(
            dict(first=args.first, last=args.last, ids=args.ids, diameter_mm=args.diameter,
                 passes=args.passes, levels=args.levels, crop=args.crop,
                 frame=ORIENTATION, observer=C.tolist(), pitch_mm=PITCH,
                 wavelength_nm=WL, sampled_nm=[WL-1,WL,WL+1], spectrum=[0,1,0],
                 engine="GPU" if args.gpu else "CPU",export=args.export), indent=2), encoding="utf-8")
        for number in args.ids or range(args.first, args.last + 1):
            sub = out / f"LED{number:03d}"
            sub.mkdir()
            if number != args.first:
                position_disk(face, lights[number], args.diameter)
                face.commit()
            if args.export:
                sim.export(sub)
                if not (sub / "OneDisk.speos").is_file():
                    raise RuntimeError(f"Export failed: {sub}")
            else:
                save_maps(server, sim, sub, args.gpu)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lights", type=Path, default=HERE.parent / "arc100.csv")
    p.add_argument("--first", type=int, default=55)
    p.add_argument("--last", type=int, help="last id (inclusive). Defaults to --first")
    p.add_argument("--ids",type=int,nargs='+',help="Specific independent exposures, overrides first/last")
    p.add_argument("--diameter", type=float, default=1., help="disk diameter in mm")
    p.add_argument("--levels", type=int, choices=range(1,10), default=7)
    p.add_argument("--passes", type=int, default=16)
    p.add_argument("--gpu", action="store_true", help="Use native Speos GPU for the inverse solve")
    p.add_argument("--version", help="SpeosRPC release, e.g. 261")
    p.add_argument("--rpc-path", "--rpc", help="local SpeosRPC executable or folder")
    p.add_argument("--crop", action="store_true", help="central 1184x1184 at the same pixel pitch")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--export", action="store_true", help="export .speos instead of computing")
    mode.add_argument("--check", action="store_true", help="geometry validation only, no server")
    from pc_session import arguments
    arguments(p)
    args = p.parse_args()
    if args.ids:
        if len(set(args.ids))!=len(args.ids) or not all(1<=v<=100 for v in args.ids):
            p.error("Need distinct IDs between 1 and 100.")
        args.first,args.last=args.ids[0],args.ids[-1]
    if args.last is None:
        args.last = args.first
    if not 1 <= args.first <= args.last <= 100 or not 0 < args.diameter <= 10 or args.passes < 1:
        p.error("Expected 1 <= first <= last <= 100, 0 < diameter <= 10, passes > 0.")
    with args.lights.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    lights = {int(row["id"]): np.array([float(row[k+"_mm"]) for k in "xyz"]) for row in rows}
    if len(rows) != 100 or set(lights) != set(range(1,101)):
        p.error("Need 100 unique IDs, 1 through 100.")
    if not np.allclose(np.cross(X,Y),Z) or not np.allclose(CENTER + FOCAL*Z,C):
        raise ValueError("Invalid frame.")
    if 350.-FOCAL <= R or (R*FOCAL/np.sqrt(350.**2-R**2) >= 592*PITCH):
        raise ValueError("Frame intersects or crops sphere.")
    for point in lights.values():
        if not np.isfinite(point).all() or np.linalg.norm(point-O) <= R:
            raise ValueError("Invalid light position")
        v, t, n = disk(point, args.diameter)
        a, b, c = v[t].transpose(1,0,2)
        if not np.all(np.cross(b-a,c-a) @ n[0] > 0):
            raise ValueError("Inconsistent disk orientation")
    print(f"Validated 100 disk locations, focal={FOCAL:g} mm, frame center={CENTER}.")
    if not args.check:
        run(args, lights)


if __name__ == "__main__":
    main()
