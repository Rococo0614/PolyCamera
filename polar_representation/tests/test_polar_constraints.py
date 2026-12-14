import math
import unittest

import numpy as np
import torch

from polrep.polar_constraints import (
    normal_polarization_candidates,
    normal_polarization_loss,
    polarimetric_consistency_loss,
    scattering_consistency_loss,
    scattering_forward,
    stokes_cone_penalty,
    stokes_from_latent,
)
from polrep.polar_input import PolarInputAdapter
from polrep.sfp import diffuse_dolp, specular_dolp


def measurements_from_stokes(stokes):
    s0, s1, s2 = stokes.unbind(dim=1)
    return 0.5 * torch.stack((s0 + s1, s0 + s2, s0 - s1, s0 - s2), dim=1)


class PolarConstraintTests(unittest.TestCase):
    def test_physical_bottleneck_has_finite_gradients_inside_the_cone(self):
        latent = torch.zeros(2, 9, 4, 6, requires_grad=True)
        stokes = stokes_from_latent(latent)
        self.assertEqual(tuple(stokes.shape), (2, 3, 3, 4, 6))
        self.assertTrue(bool((stokes[:, 0] >= stokes[:, 1:].norm(dim=1)).all()))
        (stokes.sum() + stokes_cone_penalty(stokes)).backward()
        self.assertTrue(bool(torch.isfinite(latent.grad).all()))
        extreme = stokes_from_latent(torch.randn(2, 9, 4, 6) * 100)
        self.assertTrue(bool((extreme[:, 0] + 1e-5 >= extreme[:, 1:].norm(dim=1)).all()))

    def test_reprojection_accepts_truth_and_detects_wrong_polarization(self):
        truth = torch.tensor([0.8, 0.24, -0.16]).view(1, 3, 1, 1, 1).expand(1, 3, 1, 4, 6)
        batch = PolarInputAdapter().from_analyzers(measurements_from_stokes(truth), variance=torch.full((4,), 1e-4))
        self.assertLess(float(polarimetric_consistency_loss(truth, batch)), 1e-8)
        wrong = truth.clone()
        wrong[:, 1:] *= -1
        self.assertGreater(float(polarimetric_consistency_loss(wrong, batch)), 0.5)
        wrong.requires_grad_()
        polarimetric_consistency_loss(wrong, batch).backward()
        self.assertTrue(bool(torch.isfinite(wrong.grad).all()))

    def test_missing_observations_have_zero_loss_and_finite_gradients(self):
        stokes = torch.zeros(1, 3, 1, 4, 6)
        batch = PolarInputAdapter().from_stokes(stokes, stokes_mask=torch.zeros_like(stokes))
        prediction = stokes_from_latent(torch.randn(1, 9, 4, 6, requires_grad=True))
        loss = polarimetric_consistency_loss(prediction, batch)
        self.assertEqual(float(loss.detach()), 0.0)
        loss.backward()

    def test_invalid_analyzer_variance_does_not_change_multiscale_loss(self):
        truth = torch.tensor([0.8, 0.24, -0.16]).view(1, 3, 1, 1, 1).expand(1, 3, 1, 2, 2)
        measurements = measurements_from_stokes(truth)
        valid = torch.ones_like(measurements)
        valid[..., 1] = 0
        variance = torch.full_like(measurements, 1e-4)
        changed = variance.clone()
        changed[..., 1] = 1e4
        adapter = PolarInputAdapter()
        expected = adapter.from_analyzers(measurements, variance=variance, valid=valid)
        actual = adapter.from_analyzers(measurements, variance=changed, valid=valid)
        prediction = truth[..., :1, :1].clone()
        prediction[:, 1:] *= -1
        torch.testing.assert_close(
            polarimetric_consistency_loss(prediction, actual),
            polarimetric_consistency_loss(prediction, expected),
        )

    def test_extrema_loss_uses_degree_without_an_azimuth(self):
        adapter = PolarInputAdapter()
        batch = adapter.from_extrema(torch.full((1, 1, 4, 6), 0.1), torch.full((1, 1, 4, 6), 0.3))
        first = torch.tensor([0.4, 0.2, 0.0]).view(1, 3, 1, 1, 1).expand(1, 3, 1, 4, 6)
        rotated = torch.tensor([0.4, 0.0, 0.2]).view(1, 3, 1, 1, 1).expand_as(first)
        self.assertLess(float(polarimetric_consistency_loss(first, batch)), 1e-8)
        torch.testing.assert_close(polarimetric_consistency_loss(first, batch), polarimetric_consistency_loss(rotated, batch))

    def test_fresnel_forward_matches_numpy_and_respects_perspective_rays(self):
        theta, phi, ray_tilt = math.radians(35), math.radians(20), math.radians(30)
        ray = torch.tensor([math.sin(ray_tilt), 0.0, math.cos(ray_tilt)])
        tangent_x = torch.tensor([math.cos(ray_tilt), 0.0, -math.sin(ray_tilt)])
        tangent_y = torch.tensor([0.0, 1.0, 0.0])
        normal = math.cos(theta) * ray + math.sin(theta) * (math.cos(phi) * tangent_x + math.sin(phi) * tangent_y)
        rays = ray.view(1, 3, 1, 1).expand(1, 3, 4, 6)
        normals = normal.view(1, 3, 1, 1).expand_as(rays)
        diffuse, specular = normal_polarization_candidates(normals, rays)
        direction = torch.tensor([math.cos(2 * phi), math.sin(2 * phi)]).view(1, 2, 1, 1)
        expected_d = float(diffuse_dolp(np.array(theta))) * direction.expand_as(diffuse)
        expected_s = -float(specular_dolp(np.array(theta))) * direction.expand_as(specular)
        torch.testing.assert_close(diffuse, expected_d, atol=1e-6, rtol=1e-5)
        torch.testing.assert_close(specular, expected_s, atol=1e-6, rtol=1e-5)
        s0 = torch.full((1, 1, 4, 6), 0.8)
        stokes = torch.stack((s0, s0 * diffuse[:, :1], s0 * diffuse[:, 1:]), dim=1)
        batch = PolarInputAdapter().from_stokes(stokes, view_rays=rays)
        self.assertLess(float(normal_polarization_loss(normals, batch, reflection="diffuse")), 1e-8)
        self.assertLess(float(normal_polarization_loss(-normals, batch)), 1e-8)
        self.assertGreater(float(normal_polarization_loss(normals, batch, reflection="specular")), 1e-3)

    def test_frontal_normal_does_not_create_an_aolp_gradient_singularity(self):
        normal = torch.tensor([0.0, 0.0, 1.0]).view(1, 3, 1, 1).expand(1, 3, 4, 6).clone().requires_grad_()
        diffuse, specular = normal_polarization_candidates(normal, normal.detach())
        (diffuse.sum() + specular.sum()).backward()
        self.assertTrue(bool(torch.isfinite(normal.grad).all()))

    def test_scattering_closure_keeps_object_polarization_and_separate_backscatter(self):
        clean = torch.tensor([0.8, 0.12, -0.08]).view(1, 3, 1, 1, 1).expand(1, 3, 1, 4, 6).clone()
        ambient = torch.tensor([0.2, 0.04, 0.03]).view(1, 3, 1, 1, 1).expand_as(clean)
        direct = torch.full((1, 1, 4, 6), 0.6)
        back = (1.0 - 0.25) * ambient
        truth = 0.6 * clean + 0.75 * ambient
        torch.testing.assert_close(scattering_forward(clean, direct, back), truth)
        batch = PolarInputAdapter().from_analyzers(measurements_from_stokes(truth))
        self.assertLess(float(scattering_consistency_loss(clean, direct, back, batch)), 1e-8)
        self.assertGreater(float(scattering_consistency_loss(clean, direct * 0.5, back, batch)), 1e-3)
        clean.requires_grad_()
        direct.requires_grad_()
        back = back.clone().requires_grad_()
        scattering_consistency_loss(clean, direct, back, batch).backward()
        for variable in (clean, direct, back):
            self.assertTrue(bool(torch.isfinite(variable.grad).all()))

    def test_invalid_physical_inputs_are_detected(self):
        stokes = torch.tensor([0.5, 0.2, 0.1]).view(1, 3, 1, 1, 1)
        with self.assertRaises(ValueError):
            scattering_forward(stokes, torch.full((1, 1, 1, 1), 1.2), stokes)
        batch = PolarInputAdapter().from_stokes(stokes)
        with self.assertRaises(ValueError):
            normal_polarization_loss(torch.ones(1, 3, 1, 1), batch)
        self.assertGreater(float(stokes_cone_penalty(-stokes)), 0.0)


if __name__ == "__main__":
    unittest.main()
