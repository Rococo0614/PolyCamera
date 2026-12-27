"""Calibrated, separable Gaussian-PSF correction for a single monochrome DoFP spot.
Input measured electrons on the ROI only. No sphere parameters, lamp or true centre.
"""
import numpy as np
from scipy.special import ndtr
def phase_fit(data,xy,sigma):
    # Use the two parity-class conditional centroids to estimate each translation.
    # This removes the unknown amplitude of each analyzer orientation.
    def estimate(profiles,axis):
        # profiles [trial,lamp,position], axis [lamp,position] in global pixels.
        half=(axis.shape[-1]-1)//2
        side=np.arange(-half,half+1)
        even=(axis[:,None,:]%2==np.arange(2)[None,:,None])
        flux=np.sum(profiles[...,None,:]*even,-1)
        signal=flux.sum(-1)
        obs=(profiles*side).sum(-1)/signal
        w=flux/signal[...,None]
        t=obs.copy()
        for _ in range(6):
            lo=(side-t[...,None]-.5)/sigma
            hi=lo+1/sigma
            v=ndtr(hi)-ndtr(lo)
            g=(np.exp(-.5*lo**2)-np.exp(-.5*hi**2))/(np.sqrt(2*np.pi)*sigma)
            mass=(v[...,None,:]*even).sum(-1)
            mp=(v[...,None,:]*even*side).sum(-1)/mass
            dp=((g[...,None,:]*even)*(side-mp[...,None])).sum(-1)/mass
            t+=(obs-(w*mp).sum(-1))/(w*dp).sum(-1)
        lo=(side-t[...,None]-.5)/sigma
        mass=((ndtr(lo+1/sigma)-ndtr(lo))[...,None,:]*even).sum(-1)
        return t+axis[:,half],mass
    u,cx=estimate(data.sum(axis=-2),xy[:,0,:,0])
    v,cy=estimate(data.sum(axis=-1),xy[:,:,0,1])
    orient=(xy[...,0]%2)+2*(xy[...,1]%2)
    I=np.stack([np.sum(data*(orient==m),axis=(-2,-1))/(cx[...,m%2]*cy[...,m//2])
                for m in (0,1,3,2)],axis=-1)
    rho=2*np.hypot(I[...,0]-I[...,2],I[...,1]-I[...,3])/I.sum(-1)
    return np.stack([u,v],axis=-1),rho
