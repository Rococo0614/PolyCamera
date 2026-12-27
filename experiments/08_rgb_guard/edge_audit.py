"""Diagnostic, after choosing and scoring the edge rule. Never used by the selector."""
from score08 import *
from edge_rules import layers
from rules08 import Geometry,raw_points
from edge_scenes import POSES,EDGE,attach
from second_pass import setup
if __name__=='__main__':
    setup();attach()
    records=[]
    for s in ['step','tiltstep','jump2','lowrise','highrise','rotated']:
        body=original(s) if s=='step' else sample(s)
        _,scale,ang,pos=poses.get(s,('step',[1,1,1],[0,0,0],[0,0,0]))
        axis=Rotation.from_euler('xyz',ang,degrees=True).as_matrix()[:,2]@axes
        height=8*scale[2]
        origin=O+np.array(pos)@axes
        g=Geometry(*raw_points(s))
        final=np.load(EDGE/'pred'/s/'grid.npz')['accepted']
        info=[]
        for phase in ['blobs','hypotheses','selected','dedup','flux','branched']:
            if phase in ['blobs','hypotheses','selected']:
                data=np.loadtxt(root(s)/'points'/s/(phase+'.csv'),delimiter=',',skiprows=1,ndmin=2)
                if phase=='blobs':data=data[data[:,6]>=12]
            else:
                data=g.a[dict(dedup=np.ones(len(g.p),bool),flux=g.clean,branched=final)[phase]]
            xy=data[:,1:3]
            z=ref(body,xy)[0];ray=op.sight(xy)
            dist=z/(ray@(-Z))
            true=(C+dist[:,None]*ray-origin)@axis
            correct=(np.abs(data[:,9]-dist)<=1) if phase!='blobs' else np.zeros(len(data),bool)
            row=[]
            for i in range(3):
                same=abs(true-i*height)<.01
                good=same&correct
                row.append('%d/%d'%(good.sum(),same.sum()))
                records.append(dict(shape=s,stage=phase,level=i,mm=i*height,candidates=int(same.sum()),
                 good=int(good.sum()) if phase!='blobs' else '',good_exposures=len(np.unique(data[good,0])) if phase!='blobs' else ''))
            info.append(phase+' '+' '.join(row))
        print(s,*info,sep=' | ')
    save(EDGE/'layers.csv',records)
