import unittest

import numpy as np

from polrep.color_dofp import (
    native_superpixel_stokes,
    reconstruct_angle_rgb_tent,
    sample_color_dofp,
    upsample_stokes,
)
from polrep.sfp import angle_rgb_from_stokes, stokes_from_angle_rgb


class ColorDofpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stokes = np.zeros((12, 16, 3, 3), dtype=np.float64)
        self.stokes[..., 0, :] = (0.4, 0.5, 0.6)
        self.stokes[..., 1, :] = (0.04, 0.05, 0.06)
        self.stokes[..., 2, :] = (-0.02, -0.025, -0.03)
        self.angles = angle_rgb_from_stokes(self.stokes)

    def test_native_superpixel_constant_round_trip(self) -> None:
        mosaic = sample_color_dofp(self.angles)
        recovered = upsample_stokes(native_superpixel_stokes(mosaic), mosaic.shape)
        np.testing.assert_allclose(recovered, self.stokes, atol=1e-12)

    def test_tent_reconstruction_constant_round_trip(self) -> None:
        mosaic = sample_color_dofp(self.angles)
        recovered = stokes_from_angle_rgb(reconstruct_angle_rgb_tent(mosaic))
        np.testing.assert_allclose(recovered, self.stokes, atol=1e-12)


if __name__ == "__main__":
    unittest.main()
