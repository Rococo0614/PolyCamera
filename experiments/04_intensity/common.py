from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'03_coaxial'
sys.path[:0]=[str(OLD),str(HERE.parent/'02_reverse_trace')]
from design import C,X,Y,Z,F,N,op,np,unit,write,panel,world
from scipy.spatial import cKDTree
from scipy import ndimage as ndi
def dot(a,b):return np.sum(a*b,axis=-1)
def norm(a):return np.linalg.norm(a,axis=-1)
def stretch(a):return a[...,None]
PAT=panel('fan',100,30)
L=world(PAT,100)
SHAPES=['sphere','plate','cylinder','step','free']
D=HERE/'run'
D.mkdir(exist_ok=True)
