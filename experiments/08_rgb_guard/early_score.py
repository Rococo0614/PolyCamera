from score08 import *
from second_pass import setup
from edge_scenes import attach,POSES,EDGE
if __name__=='__main__':
    setup();attach();rows=[]
    for s in ['plate','tiltplate','step','tiltstep','jump2',*POSES]:
        body=original(s) if s in TRAINLESS else sample(s)
        t=np.load(EDGE/'pred'/s/'reference.npy')
        for m in ['plain','grid']:
            a=dict(np.load(EDGE/'early'/s/(m+'.npz')))
            r=a['edge'];pt=a['used'];H=a['offsets']
            z,_=ref(body,pt[:,1:3])
            err=abs(z/(op.sight(pt[:,1:3])@(-Z))-pt[:,9])
            h1=h2=expected=np.nan
            if s=='step' or (s in poses and poses[s][0]=='step'):
                _,scale,ang,pos=poses.get(s,('step',[1,1,1],[0,0,0],[0,0,0]))
                axis=Rotation.from_euler('xyz',ang,degrees=True).as_matrix()[:,2]@axes
                expected=8*scale[2]
                d=(C-O-np.array(pos)@axes)@axis;f=(V@axes)@axis
                h1,h2=np.diff([np.median((d+f*r)[abs(d+f*t-j*expected)<.01]) for j in range(3)])
            info=stats(r-t)
            rows.append(dict(shape=s,mode=m,method='early',**info,step=expected,jump1=h1,jump2=h2,
                             groups=len(H),kept=len(pt),good=int(sum(err<=1)),bad=int(sum(err>10))))
            print(s,m,len(H),len(pt),int(sum(err<=1)),round(info['p95'],2),round(info['within1'],2),round(h1,2),round(h2,2))
    save(EDGE/'early.csv',rows)
