"""Replay the original 16 frames/update schedule at the native oblique sampling grid."""
import numpy as np
import torch

import run_oblique as ob
import oblique_matrix as mx


def paired16(seed):
    return ob.p.batches(np.random.default_rng(seed),ob.SPLIT['fit'],36,ob.CFG['steps']).cpu().numpy()


def groups16(seed):
    rng=np.random.default_rng(seed)
    shape=(ob.CFG['steps'],4)
    obj=rng.choice(ob.SPLIT['fit'],size=shape)
    pattern=rng.integers(1,3,size=shape)
    pattern[:,:2]=0
    idx=3*pattern+rng.integers(0,3,size=shape)
    return (obj[:,:,None]*36+ob.p.group_indices().cpu().numpy()[idx]).reshape(shape[0],16)


if __name__=='__main__':
    ob.init()
    mx.OUT=ob.ROOT/'cache/oblique_budget16'
    mx.pairs=paired16
    mx.grouped=groups16
    mx.main(False)
