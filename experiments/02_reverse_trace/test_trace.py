"""Small deterministic tests plus optional checks on a finished full run."""
import unittest, os
from evaluate import *

class TestTrace(unittest.TestCase):
    def test_centres(self):
        p,uv=forward(lamps())
        np.testing.assert_allclose(uv[54],[1424.184,805.499],atol=.0005)
        self.assertLess(uv[0,0],uv[19,0])
        np.testing.assert_allclose(project(p,4),(uv+.5)/4-.5)
        hit,f=sphere(*uv.T,1)
        np.testing.assert_allclose(f['Q'],lamps(),atol=1e-7)
        self.assertTrue(np.all(f['slant']>=f['axial']))

    def test_closed(self):
        for k in SHAPES:validate(*build(k,64))
    def test_disk_index(self):
        L=lamps()
        p,uv=forward(L)
        hit,f=sphere(*np.vstack((uv,np.round(uv),np.round(uv)+.45)).T,1)
        i,j,dist=disk_hits(f,L,1)
        actual=set(zip(i,j));brute=set()
        for m,x in enumerate(L):
            n=unit(x-O)
            t=dot(x-f['P'],n)/dot(f['l'],n)
            sel=(t>0)&(length(f['P']+t[:,None]*f['l']-x)<=1)
            brute.update((ii,m) for ii in np.flatnonzero(sel))
        self.assertEqual(actual,brute)
    def test_backing(self):
        s=Screen(60,0,200);far=Screen(60,0,290)
        z=s.axes[2][None];p=O[None]
        self.assertAlmostEqual(s.intersect(p,z,True)[0],200)
        self.assertTrue(np.isinf(s.intersect(p+(A+1)*X,z,True)[0]))
        self.assertTrue(np.isinf(s.intersect(p+300*z,-z,True)[0]))
        self.assertTrue(s.overlap(Screen(60,0,201)))
        self.assertFalse(s.overlap(far))
        f=dict(self_block=np.array([False]),d=-Z[None],P=p,l=z,slant=np.array([350]))
        why,dist,events=screen_eval(f,[far,s],True,False)
        self.assertEqual(events[0]['other_panel'],1)
        self.assertEqual(events[1]['new'],1)
        self.assertEqual(screen_eval(f,[far,s],False,False)[2][1]['repeat'],1)
        self.assertEqual(screen_eval(f,[Screen(0,0)],False,False)[0][0],3)
    def test_port(self):
        f=sphere_scene(4)
        hardware(f)
        c={k:w for k,w,t in shell_masks(f)}
        self.assertTrue((c['hole_opaque_20']==c['hole_source_20']).all())
        self.assertGreater((c['hole_source_60']==6).sum(),(c['hole_source_20']==6).sum())
        self.assertEqual((c['band']==0).sum(),6202)
        self.assertEqual(largest(f,c['band']!=0),len(f['v'])-6202)
    def test_polar(self):
        from scipy.optimize import brentq
        L=lamps()
        p,uv=forward(L)
        hit,f=sphere(*uv.T,1)
        sensitivity(f)
        std,both,ill,du,dp,lo,hi=local(f,f['tQ'],hit)
        np.testing.assert_allclose(lo,f['slant'],atol=1e-5)
        h=54
        def depth(t):
            x,y,rho=t
            v=directions(np.asarray(x),np.asarray(y))
            a=(L[h]-C)@v
            th=brentq(lambda i:fresnel(i)[1]-rho,0,np.deg2rad(BR))
            return a+length(np.cross(L[h]-C,v))/np.tan(2*th)
        z=np.r_[uv[h],f['dolp'][h]]
        grad=np.array([(depth(z+dk)-depth(z-dk))/2e-6 for dk in np.eye(3)*1e-6])
        self.assertAlmostEqual(np.linalg.norm(grad*[cfg['sigma_px'],cfg['sigma_px'],cfg['sigma_dolp']]),std[h],places=6)
        self.assertAlmostEqual(fresnel(np.deg2rad(BR))[1],1)
        self.assertAlmostEqual(fresnel(0)[1],0)
    @unittest.skipUnless('CHECK_RUN' in os.environ,'set CHECK_RUN to audit a complete run')
    def test_tables(self):
        out=Path(os.environ['CHECK_RUN'])
        rows=list(csv.DictReader((out/'summary.csv').read_text(encoding='utf-8-sig').splitlines()))
        for scale,dir in [('1','full'),('4','low')]:
            for shape in SHAPES:
                folder=out/dir/shape
                with np.load(folder/'coverage.npz') as covers,np.load(folder/'polar.npz') as pol,np.load(folder/'truth.npz') as gt,np.load(folder/'screen_xy.npz') as xy:
                    u=gt['u'];v=gt['v']
                    np.testing.assert_allclose(project(gt['P'],int(scale)),np.stack([u,v],1),atol=.0005)
                    np.testing.assert_allclose(length(gt['Q']-O),S,atol=.0001)
                    group=[r for r in rows if r['scale']==scale and r['shape']==shape]
                    self.assertEqual(len(covers.files),len(group))
                    for row in group:
                        k=row['layout'];w=covers[k]
                        self.assertEqual(len(u),len(w))
                        self.assertEqual(list(np.bincount(w,minlength=7)),[int(row[x]) for x in REASONS])
                        mask=np.unpackbits(pol[k+'_mask'],count=len(w)).astype(bool)
                        self.assertFalse((mask&(w!=0)).any())
                        self.assertEqual(int(mask.sum()),int(row['stable_unique_px']))
                        self.assertTrue(np.isfinite(pol[k+'_sigma']).all())
                        if k in ('retro_move','retro_fixed'):
                            z=np.zeros_like(w,bool)
                            for j in range(1,4):
                                key=f'{k}_{j}'
                                z[xy[key+'_index']]=True
                                self.assertTrue((abs(xy[key+'_xy_mm'])<=[A+.001,B+.001]).all())
                            np.testing.assert_array_equal(z,w==0)
                with np.load(folder/'axial.npz') as ax:
                    np.testing.assert_array_equal(ax['both'],ax['near']&ax['far'])
                    self.assertTrue((length(ax['far_mm']-ax['near_mm'])>=cfg['axial_offset']-.0001).all())
        self.assertGreaterEqual(len(list((out/'native').rglob('*.xmp'))),13)
if __name__=='__main__':unittest.main()
