"""Variance control. For each incident direction launch two incoherent,
equal-energy, opposite circular states. Their incident Stokes sum is (2,0,0,0).
Use the native Speos 2.2 ray layout observed in Entrance.ray on release 261.
"""
from pathlib import Path
import argparse
import csv
import numpy as np
import targeted as t
from pc_session import arguments


def prepare(path, number, lamp, random_state=False):
    source = t.HERE / 'rays' / path.name
    t.validate(source, lamp, 'front')
    data = np.fromfile(source, '<f4')
    rays = data[7:].reshape(-1, 8)
    axis = t.unit(np.cross(rays[:,3:6], [0.,1.,0.]))
    pair = np.empty((len(rays), 2, 13), dtype='<f4')
    pair[:, :, :8] = rays[:, None, :]
    pair[:, :, 8:11] = axis[:, None, :]
    pair[:, :, 11] = 1.
    pair[:, :, 12] = [0., 1.]
    data[1:6] = 2.2
    expected = data[:7].tobytes() + pair.tobytes()
    if random_state:
        # Matched count and directions, but no polarization columns.
        data[1:6] = 2.
        expected = data[:7].tobytes() + pair[:,:,:8].tobytes()
    if not path.exists():
        with path.open('xb') as file:
            file.write(expected)
    if path.read_bytes() != expected:
        raise ValueError(f'Existing paired source mismatch for LED {number}')
    return number, path, len(rays) * 2


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    arguments(p)
    p.add_argument('--version')
    p.add_argument('--rpc')
    p.add_argument('--levels', type=int, default=7)
    p.add_argument('--ids', nargs='+', type=int, default=range(1,101))
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--random-state', action='store_true',help='Native unpolarized input, matched ray count')
    p.set_defaults(command='run',no_layers=False,fast_poll=True)
    args = p.parse_args()
    folder = args.out.parent / ('matched_sources' if args.random_state else 'paired_sources')
    folder.mkdir(parents=True, exist_ok=True)
    with (t.HERE.parent/'arc100.csv').open(encoding='utf-8-sig') as f:
        lamps = {int(r['id']): np.array([float(r[k+'_mm']) for k in 'xyz'])
                 for r in csv.DictReader(f)}
    cases = [prepare(folder / f'LED{i:03}.ray', i, lamps[i],args.random_state) for i in args.ids]
    t.solve(args, cases)
