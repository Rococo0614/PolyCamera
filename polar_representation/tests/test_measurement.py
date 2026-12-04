import unittest

import numpy as np

from polrep.measurement import (
    analyzer_matrix,
    estimate_stokes_wls,
    polarization_from_stokes,
    propagate_polarization_covariance,
    stokes_covariance,
)


class MeasurementTests(unittest.TestCase):
    def test_ideal_stokes_round_trip(self) -> None:
        matrix = analyzer_matrix()
        stokes = np.array([[0.8, 0.2, -0.1], [0.4, -0.05, 0.08]])
        measurement = stokes @ matrix.T
        np.testing.assert_allclose(estimate_stokes_wls(measurement, matrix), stokes, atol=1e-12)

    def test_nonuniform_response_round_trip(self) -> None:
        matrix = analyzer_matrix(
            gains=(0.93, 1.02, 0.98, 1.05), angle_offsets_deg=(1.0, -0.5, 0.2, -1.1)
        )
        stokes = np.array([0.7, 0.15, 0.2])
        recovered = estimate_stokes_wls(stokes @ matrix.T, matrix, variance=np.ones(4))
        np.testing.assert_allclose(recovered, stokes, atol=1e-12)

    def test_aolp_uncertainty_increases_at_low_dolp(self) -> None:
        matrix = analyzer_matrix()
        covariance = stokes_covariance(matrix, np.full(4, 1e-4))
        high = propagate_polarization_covariance(np.array([0.5, 0.2, 0.0]), covariance)
        low = propagate_polarization_covariance(np.array([0.5, 0.01, 0.0]), covariance)
        self.assertGreater(float(low["aolp_std_rad"]), float(high["aolp_std_rad"]))

    def test_polarization_metrics(self) -> None:
        metrics = polarization_from_stokes(np.array([1.0, 0.3, 0.4]))
        self.assertAlmostEqual(float(metrics["dolp"]), 0.5)


if __name__ == "__main__":
    unittest.main()
