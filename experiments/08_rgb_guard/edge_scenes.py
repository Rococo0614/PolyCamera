"""Separate follow-up specifically for unknown-height flat facets. No edits to the first two runs."""
from inventory import *
EDGE=BASE/'edge_test'
POSES={'lowrise':('step',(.82,.87,.60),(2,-4,27),(-2,1,1)),
       'highrise':('step',(.83,.84,1.60),(3,4,-18),(0,0,2)),
       'rotated':('step',(.74,.79,1.10),(-5,-4,71),(0,-1,-3)),
       'flatcheck':('plate',(.77,.74,1.15),(-5,6,-21),(0,1,-4))}
def attach():
    import new_scenes as ns
    ns.poses.update(POSES)
    return ns
if __name__=='__main__':
    EDGE.mkdir(exist_ok=True)
    mode=sys.argv[1]
    if mode=='emit':
        ns=attach()
        import emit
        emit.BASE=BASE;emit.sample=ns.sample
        for s in POSES:
            if not (BASE/'native'/s/'done.json').exists():emit.active(s)
    elif mode=='decode':
        import second_pass as sp
        sp.EXT=EDGE;sp.MORE=list(POSES)
        sp.decode();sp.infer('decode')
