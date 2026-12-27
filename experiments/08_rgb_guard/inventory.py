"""New experiments never write to the original reconstruction run."""
from pathlib import Path
import sys
BASE=Path(__file__).resolve().parent
OLD=BASE.parent/'07_reconstruction'
sys.path.insert(0,str(OLD))
TRAINLESS=['plate','sphere','cylinder','step','free','fish']
HOLD=['turnfish','tiltstep','tiltplate','turnedfree','egg','bunny','ring','ripple']
LIGHTS=['plain','grid','studio','tiles','shift']
names=dict(zip(TRAINLESS+HOLD,['平板','球体','圆柱','三级台阶','自由曲面','小鱼','转姿小鱼','倾斜台阶','倾斜平板','转姿自由面','偏轴椭球','小兔','圆环','波纹板']))
def root(obj):return OLD if obj in TRAINLESS else BASE
def from_rgb(obj,mode):
    s=mode in LIGHTS[:2]
    return (root(obj)/('rgb_speos' if s else 'passive'),root(obj)/('raw_speos' if s else 'raw'))
