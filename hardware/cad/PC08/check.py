from model import *
from collections import Counter
import numpy as np
def stats(item):return {'parts':count(item),'bounds':np.round(boxof(item),5).tolist(),'mass_volume':round(vol(item),3)}
def overlap(b,c):
    return all(min(b[i+3],c[i+3])-max(b[i],c[i])>1.e-5 for i in range(3))
def inter(z):
    bb={k:boxof(i) for k,i in z.items()};rows=[]
    for i,j in itertools.combinations(z,2):
        if not overlap(bb[i],bb[j]):continue
        g=BRepAlgoAPI_Common(z[i],z[j]);g.Build()
        assert g.IsDone(),(i,j)
        v=vol(g.Shape());rows.append((i,j,round(v,6)))
    return rows
def check():
    f,h=build(False,False);_,h2=build(True,False)
    report={'vendor':stats(f['Zaber']),'views':{},'parts':{}}
    for p in sorted(parts.glob('*.step')):
        b=read(p);r=stats(b);r['valid']=BRepCheck_Analyzer(b).IsValid()
        assert r['valid'] and r['parts']==1,p
        assert not ezdxf.readfile(draw/(p.stem+'.dxf')).audit().errors
        report['parts'][p.stem]=r
    for a in angles:
        mount=assemble(f,h,a);b=read(HERE/f'PC08_{a:02d}.step')
        assert count(b)==count(combine(mount.values()))
        assert abs(vol(b)-sum(vol(v)for v in mount.values()))<0.1
        hit=inter(mount)
        ph=mount['B04_64']
        z0=block(-30,-20,62,60,40,80)
        # Conservative clearance to the entire 120 x 80 cylindrical sample envelope.
        sample=cyl(0,0,62,60,80)
        clearance=BRepExtrema_DistShapeShape(ph,sample).Value()
        tbl=BRepExtrema_DistShapeShape(ph,f['A04']).Value()
        v=assemble(f,h2,a)
        hits=inter({k:i for k,i in v.items() if k.startswith('B04') or k.startswith('B05') or k in f or k.startswith('B01')})
        issue=[row for row in hit+hits if abs(row[-1])>0.0001]
        print(a,len(hit),issue,clearance,tbl,flush=True)
        c,s=rot(a);u=np.linspace(-pi,pi,18000);y=np.sin(u)*60;x=np.cos(u)*60
        limit=max(np.max(250*np.hypot(x,y*s+t*c)/(350+y*c-t*s))for t in [-40,40])
        # pilot lamp population of the 120 mm aperture version
        report['views'][a]={'reimport':stats(b),'commonVolumes':hit,'interferences':issue,'panel_sample_min_mm':round(clearance,4),'panel_table_min_mm':round(tbl,4),'aperture_required_diam_pin_mm':round(2*limit,3),'axis_YZ_mm':yz(a,350,0),'panel_YZ_mm':yz(a,100,0)}
    for d in (64,120):
        with open(f'panel{d}.csv',encoding='utf-8-sig')as fi:ls=list(csv.DictReader(fi))
        report['LED_'+str(d)]=dict(Counter(i['frame'] for i in ls))
    Path('check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print([s['aperture_required_diam_pin_mm']for s in report['views'].values()])
    assert not any(s['interferences'] for s in report['views'].values())
if __name__=='__main__':check()
