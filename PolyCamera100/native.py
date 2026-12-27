"""Local reader for Speos 261 XMP 10.3 maps from this experiment only.
No reference data, scene model or lamp table is used to detect image spots.
"""
import csv
from pathlib import Path
import re
import struct
import zlib
import numpy as np


def check(ok, msg):
    if not ok:
        raise ValueError(str(msg))


class Xmp:
    def __init__(self, path):
        self.data = d = path.read_bytes()
        check(d.startswith(b'YYZOPTIS - newXMP file v') and
              abs(struct.unpack_from('<f', d, 24)[0]-10.3)<1e-5, path)
        a = 48
        self.blocks = {}
        while a < len(d):
            s, t = struct.unpack_from('<II', d, a)
            check(s > 4 and t <= 10240 and a+4+s <= len(d), (path,a,s,t))
            self.blocks[a] = (s, t)
            a += 4+s
        self.index = self.block(next(reversed(self.blocks)))
        self.comments = self.section('Comments')[8:-9].decode('utf-8', errors='replace')
        self.w,self.h = struct.unpack_from('<II',self.section('DMSensorGeometry'),32)

    def block(self, a):
        s,t = self.blocks[a]
        out = zlib.decompress(self.data[a+8:a+4+s])
        check(len(out)==t, a)
        return out

    def section(self, name):
        tag = name.encode('ascii')+b'\0'
        pos = self.index.index(tag)+len(tag)
        a, n = struct.unpack_from('<QI', self.index, pos)
        out = []
        for _ in range(n):
            out.append(self.block(a))
            a += self.blocks[a][0]+4
        return b''.join(out)

    def planes(self, spectral):
        # Only 3 spectral samples (540/550/560) or 4 Stokes layers here.
        name,head,n = ('spectral',76,3) if spectral else ('radiometric',36,4)
        data = self.section('SensorGeometryMap.'+name+'Map')
        if not spectral:
            layers = self.section('DMSensorLayerInfo')
            check([m.decode() for m in re.findall(rb'S[0-3](?=\0)',layers)]==
                  ['S0','S1','S2','S3'], 'Stokes layer order')
        size = self.w*self.h*4
        check(len(data) >= head+n*(size+32)-16, 'short map')
        for i in range(n):
            pos = head+i*(size+32)
            check(struct.unpack_from('<IIQ',data,pos)==(self.w,self.h,size),'plane layout')
            a = np.frombuffer(data, '<f4', self.w*self.h, pos+16).reshape(self.h,self.w)
            check(np.isfinite(a).all(),'nonfinite map')
            yield a


def report(folder, direct=False):
    text = (folder/('FrontCheck.html' if direct else 'OneDisk.html')).read_text(
        encoding='utf8',errors='replace')
    def find(key,default=''):
        m = re.search('>'+key+r'</th>\s*<td>([^<]+)',text,re.I)
        return m[1].replace(',','') if m else default
    errors = find('Total number of errors')
    check(errors, 'Missing error report '+str(folder))
    out = dict(errors=int(errors.split()[0]), error_pct=float(errors.split('(')[1].split('%')[0]))
    if direct:
        check(folder.name+'.ray' in text, 'wrong source '+str(folder))
        out.update(emitted=int(find('Number of emitted rays')),
                   flux_html_W=float(re.search(r'Flux: ([0-9.eE+-]+) W',text)[1]))
    else:
        equivalent = find('Equivalent CPU passes')
        out.update(passes=int(equivalent or re.search(r'Number of passes: (\d+)',text)[1]),
                   engine='GPU' if equivalent else 'CPU',
                   volume_errors=int(find('(?:Stopped by )?Volume body not closed','0').split()[0]),
                   impact_limit=int(find('Stopped by maximum number of impacts','0').split()[0]))
    return out


def detect(folder):
    xmp = Xmp(folder/'Radiance.xmp')
    w,h = xmp.w,xmp.h
    check((w,h) in [(1184,1184),(2448,2048)],(w,h))
    lo,image,hi = xmp.planes(True)
    check(not np.any(lo) and not np.any(hi) and image.min()>=0,folder)
    # Row 0 in the raw buffer is at the bottom of the sensor.
    image = image[::-1]
    y,x = np.nonzero(image)
    values = {(int(i),int(j)):float(image[j,i]) for i,j in zip(x,y)}
    remaining = set(values)
    candidates = []
    while remaining:
        group = []
        queue = [remaining.pop()]
        while queue:
            i,j = queue.pop()
            group.append((i,j,values[i,j]))
            for a in range(i-1,i+2):
                for b in range(j-1,j+2):
                    if (a,b) in remaining:
                        remaining.remove((a,b))
                        queue.append((a,b))
        a,b,c = np.asarray(group).T
        u,v = np.average([a,b],axis=1,weights=c)
        candidates.append(dict(u_px=u+(2448-w)/2, v_px=v+(2048-h)/2,
            pixels=len(c), peak=c.max(), signal=c.sum(), width=int(np.ptp(a)+1),
            height=int(np.ptp(b)+1),rms_px=np.sqrt(np.average((a-u)**2+(b-v)**2,weights=c))))
    candidates.sort(key=lambda row:-row['signal'])
    # Mark ambiguity conservatively even for very weak secondary peaks.
    info = dict(id=int(folder.name[3:]), **report(folder), candidates=len(candidates),
                n_pixels=len(values),status=['empty','unique','multiple'][min(2,len(candidates))])
    return info, candidates


def write_csv(path, rows):
    if rows:
        with path.open('w',encoding='utf-8',newline='') as f:
            writer = csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
            writer.writeheader()
            writer.writerows(rows)


def scan(folder,out):
    frames, spots = [], []
    for file in sorted(folder.glob('LED*/Radiance.xmp')):
        info, candidates = detect(file.parent)
        frames.append(info)
        for rank, row in enumerate(candidates,1):
            spots.append(dict(id=info['id'],rank=rank,**row))
    out.mkdir(exist_ok=True,parents=True)
    write_csv(out/'frames.csv',frames)
    write_csv(out/'candidates.csv',spots)
    for state in ('unique','empty','multiple'):
        ids = [r['id'] for r in frames if r['status']==state]
        print(state,len(ids), ids if state!='unique' else '')
    return frames,spots


def polar(folder,role):
    """Read native Stokes planes; use the ray file for checks and directions only."""
    m = Xmp(folder/'Entrance.xmp')
    check((m.w,m.h)==(32,32), folder)
    limits = struct.unpack_from('<4d',m.section('DMSensorGeometry'))
    h = .5 if role=='reverse' else 1.
    check(limits==(-h,h,-h,h), limits)
    maps = np.stack(list(m.planes(False))).astype(float)
    check(maps[0].min()>=0 and maps[0].max()>0,folder)
    check(np.all(np.linalg.norm(maps[1:],axis=0)<=maps[0]*(1+2e-6)), folder)
    meta = report(folder,True)
    area = ((2*h/32)/1000)**2
    flux = area*maps[0].sum()
    check(np.isclose(flux,meta['flux_html_W'],rtol=1e-5,atol=0),folder)
    y,x = np.mgrid[:32,:32]-15.5
    region = x*x+y*y<=16**2 if role=='reverse' else np.ones((32,32),bool)
    summed = maps[:,region].sum(1)*area
    check(summed[0]>0,folder)
    rho = np.hypot(summed[1],summed[2])/summed[0]
    data = np.fromfile(folder/'Entrance.ray','<f4')
    check(np.allclose(data[1:6],2.2),folder)
    rays = data[7:].reshape(-1,13).astype(float)
    nr = int(re.search(r'Number of integrated rays:\s*(\d+)',m.comments)[1])
    # Here the 2.2 ray header is systematically one ray below the map integral.
    # Keep the two flux figures separate and use XMP exclusively for Stokes.
    check(abs(data[0]-flux)<=1.01/meta['emitted'],folder)
    counts = np.frombuffer(m.section('SensorGeometryMap.pixelNumberMap'),'<i4',offset=32).reshape(32,32)
    check(counts.sum()==nr and abs(len(rays)-nr)<=max(1,.002*nr),folder)
    check(np.isfinite(rays).all() and np.all(rays[:,6]==550)
          and np.all(rays[:,7]>0),folder)
    k = rays[:,3:6]
    b = rays[:,8:11]
    check(np.allclose(np.linalg.norm(k,axis=1),1) and
          np.allclose(np.linalg.norm(b,axis=1),1) and
          np.max(np.abs((k*b).sum(1)))<1e-5, folder)
    result = dict(id=int(folder.name[3:]),**meta,rays=len(rays),map_count=nr,
                  region_count=counts[region].sum(),flux_W=flux,ray_header_W=data[0],
                  **{f'S{i}_W':s for i,s in enumerate(summed)},rho=rho,
                  circular_ratio=summed[3]/summed[0],active_bins=np.count_nonzero(maps[0]*region))
    if role=='front':
        from layout import X,Y,ZC,C,F
        # In release 261 binary ray origins precede the pupil. Intersect
        # the receiver plane only to verify the file, never to infer depth.
        pos = rays[:,:3]
        check(np.min(k@ZC)>.95,folder)
        hit = pos+k*((C-pos)@ZC/(k@ZC))[:,None]
        extent = np.max(np.abs((hit-C)@np.stack([X,Y]).T))
        check(extent<1.001,folder)
        uv = [1223.5,1023.5] + F*np.column_stack([-k@X,k@Y])/(k@ZC)[:,None]
        a,b = np.average(uv,axis=0,weights=rays[:,7])
        result.update(u_ray_px=a,v_ray_px=b,max_offset_mm=extent)
    return result


if __name__=='__main__':
    import sys
    scan(Path(sys.argv[1]),Path(sys.argv[2]))
