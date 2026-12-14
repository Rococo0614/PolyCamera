import unittest

import numpy as np
import torch

from polrep.measurement import analyzer_matrix, estimate_stokes_wls, stokes_covariance
from polrep.polar_input import PolarInputAdapter, camera_rays


def constant_stokes(values=(0.8, 0.24, -0.32), *, channels=1, size=(4, 6), dtype=torch.float64):
    return torch.tensor(values, dtype=dtype).view(1, 3, 1, 1, 1).expand(1, 3, channels, *size).clone()


def ideal_measurements(stokes):
    s0, s1, s2 = stokes.unbind(dim=1)
    return 0.5 * torch.stack((s0 + s1, s0 + s2, s0 - s1, s0 - s2), dim=1)


class PolarInputTests(unittest.TestCase):
    def test_mono_and_rgb_share_a_measurement_contract(self):
        adapter = PolarInputAdapter()
        mono = adapter.from_analyzers(ideal_measurements(constant_stokes()))
        rgb = adapter.from_analyzers(ideal_measurements(constant_stokes(channels=3)))
        self.assertEqual(mono.native_channels, 1)
        self.assertEqual(rgb.native_channels, 3)
        torch.testing.assert_close(mono.stokes, rgb.stokes)
        torch.testing.assert_close(mono.intensity, torch.full_like(mono.intensity, 0.4))
        torch.testing.assert_close(mono.degree, torch.full_like(mono.degree, 0.5))
        evidence = mono.evidence()
        self.assertEqual(evidence.polar.shape, (1, 12, 4, 6))
        self.assertEqual(evidence.availability.shape, (1, 9, 4, 6))
        self.assertEqual(evidence.context.shape, (1, 25, 4, 6))
        torch.testing.assert_close(evidence.polar[:, :3], torch.full((1, 3, 4, 6), 0.3, dtype=torch.float64))
        torch.testing.assert_close(evidence.polar[:, 3:6], torch.full((1, 3, 4, 6), -0.4, dtype=torch.float64))

    def test_calibrated_wls_matches_independent_numpy_solver(self):
        response = analyzer_matrix(gains=(0.93, 1.02, 0.98, 1.05), angle_offsets_deg=(1.0, -0.5, 0.2, -1.1))
        truth = np.array([0.7, 0.15, 0.2])
        noise = np.array([0.001, 0.002, 0.0015, 0.0025])
        offset = np.array([0.01, 0.02, 0.015, 0.005])
        values = truth @ response.T + offset
        measured = torch.tensor(values).reshape(1, 4, 1, 1, 1).expand(1, 4, 1, 4, 6)
        batch = PolarInputAdapter().from_analyzers(
            measured, response=torch.tensor(response), offsets=torch.tensor(offset), variance=torch.tensor(noise),
        )
        expected = estimate_stokes_wls(values, response, offset=offset, variance=noise)
        np.testing.assert_allclose(batch.stokes[0, :, 0, 0, 0].numpy(), expected, atol=1e-10)
        np.testing.assert_allclose(batch.covariance[0, 0, :, :, 0, 0].numpy(), stokes_covariance(response, noise), atol=1e-10)
        self.assertTrue(bool((batch.evidence().polar[:, 9:] > 0).all()))

    def test_reference_rotation_preserves_intensity_and_degree(self):
        measurements = ideal_measurements(constant_stokes())
        adapter = PolarInputAdapter()
        original = adapter.from_analyzers(measurements)
        rotated = adapter.from_analyzers(measurements, reference_rotation_deg=45.0)
        torch.testing.assert_close(rotated.stokes[:, 0], original.stokes[:, 0])
        torch.testing.assert_close(rotated.stokes[:, 1], original.stokes[:, 2])
        torch.testing.assert_close(rotated.stokes[:, 2], -original.stokes[:, 1])
        torch.testing.assert_close(rotated.degree, original.degree)
        torch.testing.assert_close(rotated.analyzers.project(rotated.stokes), measurements.repeat_interleave(3, dim=2))

    def test_shared_complete_solver_matches_pixelwise_wls_and_gradients(self):
        response = torch.tensor(analyzer_matrix(
            gains=(0.93, 1.02, 0.98, 1.05), angle_offsets_deg=(1.0, -0.5, 0.2, -1.1),
        ))
        values = ideal_measurements(constant_stokes(channels=3)).clone().requires_grad_()
        adapter = PolarInputAdapter()
        fast = adapter.from_analyzers(values, response=response, reference_rotation_deg=23.0)
        weighted = adapter.from_analyzers(
            values, response=response, reference_rotation_deg=23.0,
            variance=torch.ones(4, dtype=values.dtype),
        )
        torch.testing.assert_close(fast.stokes, weighted.stokes, atol=1e-10, rtol=1e-10)
        torch.testing.assert_close(fast.stokes_mask, weighted.stokes_mask)
        torch.testing.assert_close(fast.fit_residual, weighted.fit_residual, atol=1e-10, rtol=1e-10)
        fast_gradient = torch.autograd.grad(fast.stokes.square().sum(), values, retain_graph=True)[0]
        weighted_gradient = torch.autograd.grad(weighted.stokes.square().sum(), values)[0]
        torch.testing.assert_close(fast_gradient, weighted_gradient, atol=1e-10, rtol=1e-10)

    def test_multiscale_normalization_pools_stokes_not_qu(self):
        stokes = constant_stokes((0.0, 0.16, 0.0), size=(2, 2))
        stokes[:, 0, :, :, 0] = 0.2
        stokes[:, 0, :, :, 1] = 0.8
        evidence = PolarInputAdapter().from_stokes(stokes).evidence((1, 1))
        torch.testing.assert_close(evidence.polar[:, :3], torch.full((1, 3, 1, 1), 0.32, dtype=torch.float64))

    def test_missing_polarization_is_not_unpolarized_light(self):
        adapter = PolarInputAdapter()
        measured = adapter.from_stokes(constant_stokes((0.8, 0.0, 0.0)))
        missing = adapter.from_intensity(torch.full((1, 1, 4, 6), 0.4, dtype=torch.float64))
        torch.testing.assert_close(measured.appearance, missing.appearance)
        self.assertTrue(bool((measured.evidence().availability == 1).all()))
        self.assertTrue(bool((missing.evidence().support == 0).all()))
        self.assertIsNone(missing.covariance)

    def test_extrema_do_not_fabricate_an_orientation(self):
        minimum = torch.full((1, 1, 4, 6), 0.1)
        maximum = torch.full_like(minimum, 0.3)
        batch = PolarInputAdapter().from_extrema(minimum, maximum)
        evidence = batch.evidence()
        torch.testing.assert_close(batch.degree, torch.full_like(batch.degree, 0.5))
        self.assertTrue(bool((evidence.availability[:, :6] == 0).all()))
        self.assertTrue(bool((evidence.availability[:, 6:] == 1).all()))
        self.assertTrue(bool((evidence.polar[:, :6] == 0).all()))

    def test_rank_deficient_pixels_keep_only_identifiable_components(self):
        measurements = ideal_measurements(constant_stokes())
        measurements[:, 1, :, 0, 0] = float("nan")
        measurements[:, 3, :, 0, 0] = float("nan")
        measurements[:, :, :, 1, 1] = float("nan")
        batch = PolarInputAdapter().from_analyzers(measurements)
        self.assertTrue(bool(torch.isfinite(batch.stokes).all()))
        self.assertTrue(bool(torch.isfinite(batch.evidence().context).all()))
        torch.testing.assert_close(batch.stokes[0, :2, 0, 0, 0], torch.tensor([0.8, 0.24], dtype=torch.float64))
        self.assertEqual(float(batch.stokes_mask[0, 2, 0, 0, 0]), 0.0)
        self.assertEqual(float(batch.evidence().support[0, 0, 1, 1]), 0.0)

    def test_zero_polarization_has_finite_sensor_gradients(self):
        measurements = ideal_measurements(constant_stokes((0.8, 0.0, 0.0))).requires_grad_()
        batch = PolarInputAdapter().from_analyzers(measurements)
        evidence = batch.evidence((2, 3))
        (evidence.polar.sum() + evidence.context.sum()).backward()
        self.assertTrue(bool(torch.isfinite(measurements.grad).all()))

    def test_known_covariance_distinguishes_dark_signal(self):
        covariance = torch.eye(3).view(1, 1, 3, 3, 1, 1) * 1e-4
        adapter = PolarInputAdapter()
        bright = adapter.from_stokes(constant_stokes((0.8, 0.08, 0.04)), covariance=covariance)
        dark = adapter.from_stokes(constant_stokes((0.08, 0.008, 0.004)), covariance=covariance)
        self.assertGreater(float(dark.evidence().polar[:, 9:].mean()), float(bright.evidence().polar[:, 9:].mean()))

    def test_invalid_covariance_does_not_change_multiscale_evidence(self):
        stokes = constant_stokes(size=(2, 2))
        mask = torch.ones_like(stokes)
        mask[..., 1] = 0
        covariance = torch.eye(3, dtype=stokes.dtype).view(1, 1, 3, 3, 1, 1).expand(1, 1, 3, 3, 2, 2).clone() * 1e-4
        changed = covariance.clone()
        changed[..., 1] *= 1e8
        adapter = PolarInputAdapter()
        expected = adapter.from_stokes(stokes, stokes_mask=mask, covariance=covariance).evidence((1, 1))
        actual = adapter.from_stokes(stokes, stokes_mask=mask, covariance=changed).evidence((1, 1))
        torch.testing.assert_close(actual.polar, expected.polar)
        torch.testing.assert_close(actual.context, expected.context)

    @unittest.skipUnless(torch.cuda.is_available(), "CUDA is unavailable")
    def test_full_resolution_cuda_wls_handles_large_matrix_batches(self):
        truth = constant_stokes(size=(256, 256), channels=3, dtype=torch.float32).cuda()
        batch = PolarInputAdapter().from_analyzers(ideal_measurements(truth), variance=torch.full((4,), 2e-4, device="cuda"))
        torch.testing.assert_close(batch.stokes, truth, atol=1e-6, rtol=1e-5)
        self.assertTrue(bool(torch.isfinite(batch.covariance).all()))

    def test_camera_rays_use_measured_intrinsics(self):
        intrinsics = torch.tensor([[[10.0, 0.0, 2.0], [0.0, 10.0, 1.0], [0.0, 0.0, 1.0]]])
        rays = camera_rays(intrinsics, (3, 5))
        torch.testing.assert_close(rays[0, :, 1, 2], torch.tensor([0.0, 0.0, 1.0]))
        torch.testing.assert_close(rays.norm(dim=1), torch.ones(1, 3, 5))

    def test_invalid_calibration_is_rejected(self):
        adapter = PolarInputAdapter()
        values = ideal_measurements(constant_stokes())
        with self.assertRaises(ValueError):
            adapter.from_analyzers(values, variance=torch.tensor([0.1, -0.1, 0.1, 0.1]))
        with self.assertRaises(ValueError):
            adapter.from_analyzers(values, response=torch.ones(4, 3))
        with self.assertRaises(ValueError):
            adapter.from_stokes(constant_stokes(), covariance=-torch.eye(3).view(1, 1, 3, 3, 1, 1))
        with self.assertRaises(ValueError):
            adapter.from_analyzers(values, valid=torch.full((4,), 2.0))


if __name__ == "__main__":
    unittest.main()
