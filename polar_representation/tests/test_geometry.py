import unittest

import numpy as np

from polrep.geometry import (
    depth_metrics,
    depth_to_normals,
    integrate_central_ray_normals,
    integrate_orthographic_normals,
    integrate_perspective_normals,
    pinhole_rays,
)


class GeometryTests(unittest.TestCase):
    def test_orthographic_plane_recovery(self) -> None:
        height, width = 30, 40
        y, x = np.mgrid[:height, :width]
        depth = 0.03 * x - 0.02 * y + 1.5
        normal = np.broadcast_to(
            np.array([-0.03, 0.02, 1.0]) / np.linalg.norm([-0.03, 0.02, 1.0]),
            (height, width, 3),
        )
        mask = np.ones((height, width), dtype=bool)
        recovered = integrate_orthographic_normals(normal, mask, anchors={(0, 0): depth[0, 0]})
        self.assertLess(depth_metrics(recovered, depth, mask)["rmse"], 1e-6)

    def test_perspective_depth_recovery(self) -> None:
        height, width = 32, 40
        y, x = np.mgrid[:height, :width]
        depth = np.exp(0.002 * x - 0.001 * y) * 0.8
        intrinsics = np.array([[80.0, 0.0, 19.5], [0.0, 82.0, 15.5], [0.0, 0.0, 1.0]])
        normal = depth_to_normals(depth, intrinsics)
        mask = np.ones((height, width), dtype=bool)
        recovered = integrate_perspective_normals(
            normal, mask, intrinsics, depth_anchors={(0, 0): depth[0, 0]}
        )
        self.assertLess(depth_metrics(recovered, depth, mask)["rmse"], 5e-4)

    def test_central_ray_plane_recovery(self) -> None:
        height, width = 24, 30
        intrinsics = np.array(
            [[80.0, 0.0, 14.5], [0.0, 80.0, 11.5], [0.0, 0.0, 1.0]]
        )
        y, x = np.mgrid[:height, :width]
        depth = 0.8 + 0.0008 * x - 0.0005 * y
        normal = depth_to_normals(depth, intrinsics)
        mask = np.ones((height, width), dtype=bool)
        anchor = {
            (height // 2, width // 2): float(depth[height // 2, width // 2])
        }
        reconstructed = integrate_central_ray_normals(
            normal,
            mask,
            pinhole_rays(mask.shape, intrinsics),
            depth_anchors=anchor,
        )
        self.assertLess(depth_metrics(reconstructed, depth, mask)["rmse"], 1e-4)


if __name__ == "__main__":
    unittest.main()
