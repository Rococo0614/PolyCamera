import unittest

import numpy as np

from polrep.dehaze_synthetic import adapter_input, synthesize_polarized_haze


class DehazeSyntheticTests(unittest.TestCase):
    def setUp(self) -> None:
        rng = np.random.default_rng(3)
        self.clear = rng.uniform(0, 1, (32, 48, 3)).astype(np.float32)
        self.segmentation = rng.integers(0, 34, (32, 48), dtype=np.uint8)
        self.transmittance = rng.uniform(0.1, 1.0, (32, 48)).astype(np.float32)

    def test_generation_is_deterministic_and_bounded(self) -> None:
        first = synthesize_polarized_haze(
            self.clear, self.segmentation, self.transmittance, seed=7
        )
        second = synthesize_polarized_haze(
            self.clear, self.segmentation, self.transmittance, seed=7
        )
        self.assertTrue(np.array_equal(first.analyzer_images, second.analyzer_images))
        self.assertEqual(first.analyzer_images.shape, (3, 32, 48, 3))
        self.assertEqual(first.intensity.shape, (32, 48, 3))
        self.assertGreaterEqual(float(first.analyzer_images.min()), 0.0)
        self.assertLessEqual(float(first.analyzer_images.max()), 1.0)

    def test_noiseless_three_angle_solution_recovers_intensity(self) -> None:
        sample = synthesize_polarized_haze(
            self.clear,
            self.segmentation,
            self.transmittance,
            seed=11,
            noise_fraction=0.0,
        )
        expected = sample.analyzer_images[0] + sample.analyzer_images[2]
        self.assertTrue(np.allclose(sample.intensity, expected, atol=1e-6))

    def test_capacity_matched_modes_have_twelve_channels(self) -> None:
        sample = synthesize_polarized_haze(
            self.clear, self.segmentation, self.transmittance, seed=13
        )
        b0 = adapter_input("B0_intensity", sample)
        b1 = adapter_input("B1_repeat3", sample)
        b2 = adapter_input("B2_synthetic_raw3", sample)
        self.assertEqual(b0.shape, (32, 48, 12))
        self.assertEqual(b1.shape, (32, 48, 12))
        self.assertEqual(b2.shape, (32, 48, 12))
        self.assertTrue(np.all(b0 == 0))
        self.assertTrue(np.allclose(b1[:, :, :3], sample.intensity / 2.0))
        self.assertFalse(np.allclose(b1, b2))


if __name__ == "__main__":
    unittest.main()
