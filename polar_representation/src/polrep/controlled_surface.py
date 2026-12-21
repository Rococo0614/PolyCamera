"""Single-frame RGB/polar encoders and auxiliary surface constraints for the controlled pilot."""
from __future__ import annotations

import math
import torch
from torch import nn
import torch.nn.functional as F

from .color_dofp import tiled_layout
from .pilot import IMAGENET_MEAN, IMAGENET_STD


def lamp_vector(az, tilt, beta, gain):
    """Direction toward emitter at the scene origin; axis relative to its local s direction."""
    a,t = math.radians(az),math.radians(tilt)
    p = float(beta is not None)
    b = 2*math.radians(beta or 0)
    return [math.cos(a)*math.sin(t), math.sin(a)*math.sin(t), math.cos(t),
            math.log2(gain),p,p*math.cos(b),p*math.sin(b)]


class Decode(nn.Module):
    """Demosaic each sensor separately. No sharing of pixels between camera types or frames."""
    def __init__(self, height, width):
        super().__init__()
        colors,angles = tiled_layout((height,width))
        bayer = torch.tensor([[0,1],[1,2]]).repeat(height//2,width//2)
        for tag,ids,k in [('rgb',bayer,2),('pol',torch.from_numpy(colors+3*angles),5)]:
            mask = F.one_hot(ids).permute(2,0,1).float()[None]
            t = k-torch.arange(1-k,k).abs().float()
            kernel = torch.outer(t,t)[None,None].repeat(mask.shape[1],1,1,1)
            self.register_buffer(tag+'_mask',mask)
            self.register_buffer(tag+'_kernel',kernel)
            self.register_buffer(tag+'_den',self.filter(mask,kernel))

    @staticmethod
    def filter(x,kernel):
        return F.conv2d(F.pad(x,[kernel.shape[-1]//2]*4,mode='reflect'),kernel,groups=x.shape[1])

    def interp(self,x,name):
        out = self.filter(x*getattr(self,name+'_mask'),getattr(self,name+'_kernel'))
        return F.avg_pool2d(out/getattr(self,name+'_den'),2)

    def forward(self,raw):
        rgb=self.interp(raw[:,0:1],'rgb')
        dirs=self.interp(raw[:,1:2],'pol')
        i0,i45,i90,i135=dirs.chunk(4,dim=1)
        s0=(i0+i45+i90+i135)*0.5
        q,u=(i0-i90)/s0.clamp_min(1),(i45-i135)/s0.clamp_min(1)
        clipped=F.max_pool2d(raw[:,1:2],10,2,4)>=4095
        valid=((s0>=12)&~clipped&(q.square()+u.square()<=1.1**2)).float()
        # J is rescaled to S0 for both RGB stems, correcting the ideal 1/2 throughput.
        def tone(v): return torch.asinh(v/8)/math.asinh(4095/8)
        qu=torch.cat([q*valid,u*valid,valid,torch.sqrt(q*q+u*u)*valid],dim=1)
        return tone(rgb),tone(s0),tone(2*dirs),qu,dirs.mean(1,keepdim=True),dirs


def rgb_prior(backbone,x):
    y=(x-x.new_tensor(IMAGENET_MEAN)[None,:,None,None])/x.new_tensor(IMAGENET_STD)[None,:,None,None]
    return backbone(y,output_hidden_states=True).hidden_states


def conv(a,b,stride=1):
    return nn.Sequential(nn.Conv2d(a,b,3,stride,1,bias=False),nn.GroupNorm(4,b),nn.SiLU())


class SurfaceNet(nn.Module):
    """Frozen MiT features with high-resolution visual skip and light-modulated polar residuals."""
    def __init__(self,arm):
        super().__init__()
        self.arm=arm
        self.proj=nn.ModuleList(nn.Conv2d(c,12,1) for c in (32,64,160,256))
        self.visual=nn.Sequential(conv(3,20,2),conv(20,24,2))
        self.polar=nn.Sequential(conv(12,20,2),conv(20,24,2))
        self.appearance=conv(72,40)
        self.difference=conv(24,40)
        self.light=nn.Sequential(nn.Linear(7,48),nn.SiLU(),nn.Linear(48,120))
        self.gate=nn.Conv2d(80,40,1)
        self.context=nn.Sequential(conv(40,48,2),conv(48,64,2),conv(64,64))
        self.fine=nn.Sequential(conv(104,48),conv(48,32))
        # Pixel shuffle predicts 16 subpixels per feature location. No reference mask at inference.
        self.out=nn.Sequential(nn.Conv2d(32,16*6,1),nn.PixelShuffle(4))
        self.probe=nn.Conv2d(32,3,1)
        if arm=='qu_stack':
            self.early=nn.Sequential(conv(15,32,2),conv(32,48,2))
            del self.visual,self.polar

    def forward(self,rgb,side,lights,features,frames=1):
        if self.arm in ('RGB','qu_blind'):
            lights=torch.zeros_like(lights)
        if self.arm=='qu_stack':
            v,p=self.early(torch.cat([rgb,side],1)).chunk(2,1)
        else:
            v,p=self.visual(rgb),self.polar(side)
        proj=[F.interpolate(conv1(f),size=v.shape[-2:],mode='bilinear',align_corners=False)
              for conv1,f in zip(self.proj,features,strict=True)]
        if self.arm=='qu_noprior':
            proj=[torch.zeros_like(f) for f in proj]
        v=self.appearance(torch.cat([v,*proj],1))
        p=self.difference(p)
        scale,bias,cond=self.light(lights)[:,:,None,None].chunk(3,dim=1)
        p=p*(1+scale.tanh())+bias
        gate=1.0 if self.arm=='qu_add' else self.gate(torch.cat([v,p],1)).sigmoid()
        z=v+cond+gate*p
        if frames>1:
            # Only for registered fixed-object capture sets. Never pool poses.
            z=z.unflatten(0,(-1,frames)).mean(dim=1)
        low=F.interpolate(self.context(z),size=v.shape[-2:],mode='bilinear',align_corners=False)
        fine=self.fine(torch.cat([z,low],1))
        y=self.out(fine).float()
        normal=F.normalize(y[:,2:5]+y.new_tensor([0,0,1])[None,:,None,None],dim=1,eps=1e-6)
        return 100*y[:,:1].sigmoid(),y[:,1:2],normal,y[:,5:6],self.probe(fine).float()


def region_mean(error,mask):
    return (error*mask).sum()/mask.sum().clamp_min(1)


def physics_terms(pred,mask,gt_height,angles,reliable,ray_grid):
    height,_,n,_,s=pred
    # Predict physically admissible linear Stokes and re-project at the four analyzers.
    qu=s[:,1:3]/(1+s[:,1:3].square().sum(1,keepdim=True)).sqrt()
    q,u=qu.chunk(2,1)
    projected=F.softplus(s[:,0:1])*torch.cat([1+q,1+u,1-q,1-u],1)
    target=F.avg_pool2d(angles.unflatten(1,(4,3)).mean(2),4)/128
    meas=region_mean((torch.log1p(projected)-torch.log1p(target)).abs().mean(1,keepdim=True),
                     F.avg_pool2d(mask*reliable,4))
    points=torch.cat([(390-height)*ray_grid,height],1)
    geom=height.new_zeros(())
    for axis in (2,3):
        tangent=F.normalize(points.diff(dim=axis),dim=1)
        stable=(gt_height.diff(dim=axis).abs()<4)*mask.narrow(axis,0,tangent.shape[axis])*mask.narrow(axis,1,tangent.shape[axis])
        geom=geom+region_mean((tangent*n.narrow(axis,0,tangent.shape[axis])).sum(1,keepdim=True).abs(),stable)
    return meas,geom/2


def objective(arm,pred,gt,angles,valid,rays,weights):
    h,fg,n,edge,_=pred
    height,normal,mask,boundary=gt
    loss=weights['height']*region_mean(((h-height)/100).abs(),mask)
    loss=loss+weights['mask']*F.binary_cross_entropy_with_logits(fg,mask)
    if arm!='qu_nohead':
        loss=loss+weights['normal']*region_mean(1-(normal*n).sum(1,keepdim=True),mask)
        loss=loss+weights['edge']*F.binary_cross_entropy_with_logits(edge,boundary,pos_weight=edge.new_tensor(5.0))
    if arm in ('qu_pair','qu_full'):
        support=valid*mask
        consistency=1-(n[::2]*n[1::2]).sum(1,keepdim=True)
        loss=loss+weights['pair']*region_mean(consistency,support[::2]*support[1::2])
    if arm in ('qu_phys','qu_full'):
        meas,geom=physics_terms(pred,mask,height,angles,valid,rays)
        loss=loss+weights['measurement']*meas+weights['tangent']*geom
    return loss
