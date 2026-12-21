"""Nominal IMX250MYR color/polarization sampling for the matched-grid diagnostic."""
from __future__ import annotations

import math

import torch
import torch.nn.functional as F


class Mosaic:
    """Register the samples by normalized convolution before forming differences."""

    def __init__(self, wh, out_wh, polar, device):
        w, h = wh
        self.out = tuple(reversed(out_wh))
        self.pool = 4 if w == 4*out_wh[0] else 2
        self.k = 5 if polar else 2
        bayer = torch.tensor([[0, 1], [1, 2]], device=device)
        if polar:
            angle = torch.tensor([[2, 1], [3, 0]], device=device)  # indices in 0,45,90,135
            color = bayer.repeat_interleave(2, 0).repeat_interleave(2, 1)
            labels = (color + 3*angle.repeat(2, 2)).repeat(h//4, w//4)
        else:
            labels = bayer.repeat(h//2, w//2)
        self.mask = torch.stack([labels == c for c in range(12 if polar else 3)])[None].float()
        t = self.k - torch.arange(1-self.k, self.k, device=device).abs().float()
        self.kernel = torch.outer(t, t)[None, None].repeat(self.mask.size(1), 1, 1, 1)
        self.norm = self.filter(self.mask)
        assert self.norm.min() > 0

    def filter(self, value):
        return F.conv2d(F.pad(value, (self.k-1,)*4, mode='reflect'), self.kernel, groups=value.shape[1])

    def __call__(self, raw):
        raw = raw[None, None].float()
        image = F.avg_pool2d(self.filter(raw*self.mask)/self.norm, self.pool)
        valid = F.max_pool2d(raw, self.pool+2*(self.k-1), self.pool, self.k-1) < 4095
        if image.shape[-2:] != self.out:
            image = F.interpolate(image, self.out, mode='bilinear', align_corners=False)
            valid = F.interpolate(valid.float(), self.out, mode='nearest') > .5
        return image, valid


def tone(v):
    return torch.asinh(v/8) / math.asinh(4095/8)


def features(x, y, valid):
    return torch.cat((x * valid, y * valid, valid.float(), torch.hypot(x, y) * valid), dim=1)


def decode_polar(dirs, unclipped):
    d0, d45, d90, d135 = dirs.chunk(4, dim=1)
    s0 = (d0 + d45 + d90 + d135)*.5
    q, u = (d0 - d90)/s0.clamp_min(1), (d45 - d135)/s0.clamp_min(1)
    valid = unclipped & (s0 >= 12) & (q.square() + u.square() <= 1.1**2)
    return tone(s0), features(q, u, valid)


def decode_bayer(rgb, unclipped):
    # Same number of spatial side channels as polarization, from this Bayer frame alone.
    p = F.pad(rgb, (1, 1, 1, 1), mode='reflect')
    left, right = p[..., 1:-1, :-2], p[..., 1:-1, 2:]
    down, up = p[..., 2:, 1:-1], p[..., :-2, 1:-1]
    dx = (right-left)/(right+left).clamp_min(1)
    dy = (up-down)/(up+down).clamp_min(1)
    return tone(rgb), features(dx, dy, unclipped & (rgb >= 12))


def verify_layout(device):
    # Constant R/G/B radiances with distinct, signed Q and U; independently encoded tile.
    p = Mosaic((32, 32), (16, 16), True, device)
    tile = torch.tensor([[80, 70, 240, 220], [130, 120, 180, 160],
                         [240, 220, 360, 320], [180, 160, 280, 240]], device=device)
    j, side = decode_polar(*p(tile.repeat(8, 8)))
    expected = torch.tensor([200., 400., 600.], device=device)
    torch.testing.assert_close(j, tone(expected)[None, :, None, None].expand_as(j))
    expected = torch.tensor([.2, -.2, -.2, -.3, .1, 1/15], device=device)
    torch.testing.assert_close(side[:, :6], expected[None, :, None, None].expand_as(side[:, :6]))
    _, flat = decode_polar(*p(torch.full((32, 32), 100., device=device)))
    assert flat[:, 9:].abs().max() < 1e-6
