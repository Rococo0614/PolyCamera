import unittest

import numpy as np

from polrep.sfp import (
    analytic_normal_candidates,
    angle_rgb_from_stokes,
    diffuse_dolp,
    oracle_candidate_error_degrees,
    stokes_from_angle_rgb,
)


class AnalyticSfpTests(unittest.TestCase):
    def test_angle_stokes_round_trip(self) -> None:
        stokes = np.zeros((5, 7, 3, 3), dtype=np.float64)
        stokes[..., 0, :] = 0.6
        stokes[..., 1, :] = 0.1
        stokes[..., 2, :] = -0.05
        recovered = stokes_from_angle_rgb(angle_rgb_from_stokes(stokes))
        np.testing.assert_allclose(recovered, stokes, atol=1e-12)

    def test_diffuse_candidates_contain_synthesized_normal(self) -> None:
        theta = np.full((6, 8), np.deg2rad(35.0))
        phi = np.full((6, 8), np.deg2rad(20.0))
        normal = np.stack(
            (
                np.sin(theta) * np.cos(phi),
                np.sin(theta) * np.sin(phi),
                np.cos(theta),
            ),
            axis=-1,
        )
        candidates = analytic_normal_candidates(diffuse_dolp(theta), phi)
        error, _ = oracle_candidate_error_degrees(candidates, normal)
        self.assertLess(float(error.max()), 0.1)


if __name__ == "__main__":
    unittest.main()
