import copy
import importlib.util
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch
import torch.nn.functional as F

from polrep.calibrated_simulation import (
    geometry_scene, linear_from_srgb, observe, scattering_scene, sensor_response, srgb_from_linear,
)
from polrep.physics_regularization import (
    analyzer_residual, formation_loss, formation_stokes, integrability_loss,
    measurement_diagnostics, measurement_loss, perspective_curl,
)
from polrep.pilot import MultiScaleRestorationHead
from polrep.polar_encoder import PhysicsGuidedPolarEncoder
from polrep.polar_input import PolarInputAdapter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_simulation_physics_ablation as simulation


TRANSFORMERS_AVAILABLE = importlib.util.find_spec("transformers") is not None


class SimulationPhysicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.config, cls.base = simulation.load_protocol(simulation.DEFAULT_CONFIG)
        cls.sensor = cls.config["sensor"]

    def observation(self, stokes, *, variance=None, mask=None, values=None):
        response = torch.from_numpy(sensor_response(self.sensor))
        if values is None:
            values = torch.einsum("cas,bschw->bachw", response, stokes)
        return PolarInputAdapter().from_analyzers(
            values, response=response,
            variance=torch.full_like(values, 1e-4) if variance is None else variance,
            valid=mask,
        )

    def test_code_hash_manifest_covers_import_closure(self):
        self.assertEqual(
            set(simulation.code_hashes()),
            {
                "runner", "package_init", "geometry", "measurement", "physics", "analytic_sfp",
                "synthetic_generator", "simulator", "losses", "encoder", "input", "set_frontend",
                "constraints", "audit_helpers", "restoration_head", "normal_head", "base_runner",
            },
        )

    def test_nonideal_calibration_recovers_signed_stokes(self):
        truth = torch.tensor([0.7, 0.14, -0.21]).view(1, 3, 1, 1, 1).expand(1, 3, 3, 6, 8)
        batch = self.observation(truth)
        torch.testing.assert_close(batch.stokes, truth, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close(batch.analyzers.project(truth), batch.analyzers.values)
        nominal = PolarInputAdapter().from_analyzers(batch.analyzers.values)
        self.assertGreater(float((nominal.stokes - truth).abs().max()), 0.005)
        self.assertTrue(bool((batch.stokes[:, 2] < 0).all()))

    def test_sensor_noise_has_the_declared_variance_and_measured_display(self):
        truth = np.broadcast_to(np.array([0.8, 0.16, -0.08], np.float32)[:, None, None, None],
                                (3, 3, 64, 64)).copy()
        fields = observe(truth, self.sensor, 123)
        repeated = observe(truth, self.sensor, 123)
        for key in fields:
            np.testing.assert_array_equal(fields[key], repeated[key])
        ideal = np.einsum("cas,schw->achw", sensor_response(self.sensor), truth)
        rms = float(np.sqrt(np.mean((fields["angles"] - ideal) ** 2 / fields["variance"])))
        self.assertAlmostEqual(rms, 1.0, delta=0.02)
        self.assertEqual(float(fields["valid"].min()), 1.0)
        estimated = np.einsum("csa,achw->schw", np.linalg.pinv(sensor_response(self.sensor)), fields["angles"])
        np.testing.assert_allclose(fields["estimated_s0"], estimated[0], atol=1e-7)
        self.assertGreater(float(np.abs(fields["estimated_s0"] - truth[0]).mean()), 0.001)

    def test_clipped_observations_are_missing_and_invalid_stokes_are_rejected(self):
        truth = np.zeros((3, 3, 8, 8), np.float32)
        truth[0] = 3
        fields = observe(truth, self.sensor, 7)
        self.assertEqual(float(fields["valid"].sum()), 0.0)
        self.assertTrue(np.all(fields["angles"] == 1))
        batch = self.observation(torch.from_numpy(truth)[None], values=torch.from_numpy(fields["angles"])[None],
                                 variance=torch.from_numpy(fields["variance"])[None],
                                 mask=torch.from_numpy(fields["valid"])[None])
        prediction = torch.zeros(1, 3, 3, 4, 4, requires_grad=True)
        loss = measurement_loss((prediction,), batch, noise_weighted=True)
        self.assertEqual(float(loss.detach()), 0.0)
        loss.backward()
        self.assertTrue(bool(torch.isfinite(prediction.grad).all()))
        truth[1] = 4
        with self.assertRaises(ValueError):
            observe(truth, self.sensor, 7)

    def test_variance_pooling_ignores_missing_high_variance_pixels(self):
        truth = torch.tensor([0.8, 0.08, -0.04]).view(1, 3, 1, 1, 1).expand(1, 3, 3, 4, 4)
        response = torch.from_numpy(sensor_response(self.sensor))
        measured = torch.einsum("cas,bschw->bachw", response, truth)
        mask, variance = torch.ones_like(measured), torch.full_like(measured, 1e-4)
        mask[..., 1::2] = 0
        variance[..., 1::2] = 999
        measured[..., 1::2] = 999
        batch = self.observation(truth, values=measured, variance=variance, mask=mask)
        prediction = truth[..., :2, :2].clone()
        prediction[:, 0] += 0.2
        expected = torch.einsum("cas,bschw->bachw", response, prediction - truth[..., :2, :2]) / 0.01
        for weighted in (False, True):
            residual, support = analyzer_residual(prediction, batch, noise_weighted=weighted)
            torch.testing.assert_close(residual, expected, atol=1e-5, rtol=1e-5)
            torch.testing.assert_close(support, torch.full_like(support, 0.5))

    def test_uniform_and_local_weighting_match_only_for_uniform_noise(self):
        truth = torch.tensor([0.8, 0.08, -0.04]).view(1, 3, 1, 1, 1).expand(1, 3, 3, 6, 8)
        batch = self.observation(truth)
        prediction = (truth + 0.02).clone().requires_grad_()
        uniform = measurement_loss((prediction,), batch, noise_weighted=False)
        local = measurement_loss((prediction[:, None],), batch, noise_weighted=True)
        torch.testing.assert_close(uniform, local)
        variance = batch.analyzers.variance.clone()
        variance[..., :4] *= 10
        variable = self.observation(truth, variance=variance)
        difference = (measurement_loss((prediction,), variable, noise_weighted=False)
                      - measurement_loss((prediction,), variable, noise_weighted=True)).detach()
        self.assertGreater(float(difference.abs()), 0.01)
        local.backward()
        self.assertTrue(bool(torch.isfinite(prediction.grad).all()))
        diagnostics = measurement_diagnostics((prediction[:, None],), batch, per_sample=True)
        self.assertEqual(tuple(diagnostics["probe_noise_normalized_rms"].shape), (1,))
        with self.assertRaises(ValueError):
            measurement_loss((prediction[:, None].expand(-1, 2, -1, -1, -1, -1),), batch, noise_weighted=True)

    def test_plane_is_planar_in_perspective_camera_coordinates(self):
        fields = geometry_scene(64, self.config["tasks"]["geometry"], self.sensor, 17, 18, "plane")
        normal, depth, intrinsic = fields["target"], fields["depth"], fields["intrinsics"]
        v, u = np.mgrid[:64, :64]
        rays = np.stack(((u - intrinsic[0, 2]) / intrinsic[0, 0],
                         (v - intrinsic[1, 2]) / intrinsic[1, 1], np.ones_like(u)))
        plane_offset = np.einsum("chw,chw->hw", normal, depth[None] * rays)
        self.assertLess(float(normal.reshape(3, -1).std(axis=1).max()), 2e-6)
        self.assertLess(float(plane_offset.std()), 2e-7)
        np.testing.assert_allclose(np.linalg.norm(normal, axis=0), 1, atol=2e-7)

    def test_all_surface_families_are_integrable_and_have_paired_observations(self):
        for family in self.config["tasks"]["geometry"]["families"]:
            with self.subTest(family=family):
                fields = geometry_scene(64, self.config["tasks"]["geometry"], self.sensor, 19, 20, family)
                changed_noise = geometry_scene(64, self.config["tasks"]["geometry"], self.sensor, 19, 21, family)
                np.testing.assert_array_equal(fields["target"], changed_noise["target"])
                self.assertFalse(np.array_equal(fields["angles"], changed_noise["angles"]))
                curl, support = perspective_curl(torch.from_numpy(fields["target"])[None],
                                                 torch.from_numpy(fields["intrinsics"])[None],
                                                 torch.from_numpy(fields["mask"])[None])
                self.assertLess(float(curl[support > 0].abs().mean()), 0.002)
                self.assertTrue(np.all(np.linalg.norm(fields["true_stokes"][1:], axis=0)
                                       <= fields["true_stokes"][0] + 1e-6))

    def test_perspective_curl_detects_nonintegrability_with_finite_gradients(self):
        height, width = 24, 32
        intrinsic = torch.tensor([[[100.0, 0, 15.5], [0, 150.0, 11.5], [0, 0, 1]]])
        v, u = torch.meshgrid(torch.arange(height), torch.arange(width), indexing="ij")
        x, y = (u - 15.5) / 100, (v - 11.5) / 150
        # g_x=y, g_y=0: d_y g_x - d_x g_y = 1, which cannot be a depth gradient.
        normal = F.normalize(torch.stack((y, torch.zeros_like(x), -(1 + x * y)))[None], dim=1)
        normal.requires_grad_()
        mask = torch.ones_like(normal[:, :1])
        curl, support = perspective_curl(normal, intrinsic, mask)
        torch.testing.assert_close(curl, torch.ones_like(curl), atol=2e-5, rtol=1e-5)
        reversed_curl, _ = perspective_curl(-normal, intrinsic, mask)
        torch.testing.assert_close(curl, reversed_curl)
        loss = integrability_loss(normal, intrinsic, mask)
        self.assertAlmostEqual(float(loss.detach()), 0.5, delta=1e-5)
        loss.backward()
        self.assertTrue(bool(torch.isfinite(normal.grad).all()))
        self.assertGreater(float(normal.grad.abs().sum()), 0)
        self.assertEqual(float(support.min()), 1.0)

    def test_integrability_masks_neighbours_and_bounds_grazing_predictions(self):
        fields = geometry_scene(32, self.config["tasks"]["geometry"], self.sensor, 23, 24, "quadratic")
        normal = torch.from_numpy(fields["target"])[None]
        intrinsic = torch.from_numpy(fields["intrinsics"])[None]
        mask = torch.from_numpy(fields["mask"])[None]
        mask[..., 10, 11] = 0
        altered = normal.clone()
        altered[..., 10, 11] = torch.tensor([1.0, 0, 0])
        torch.testing.assert_close(integrability_loss(normal, intrinsic, mask),
                                   integrability_loss(altered, intrinsic, mask))
        grazing = torch.zeros_like(normal)
        grazing[:, 0] = 1
        grazing.requires_grad_()
        integrability_loss(grazing, intrinsic, mask).backward()
        self.assertTrue(bool(torch.isfinite(grazing.grad).all()))

    def test_scattering_truth_closes_and_loss_reaches_final_clear_prediction(self):
        clear = np.full((16, 20, 3), 0.4, np.float32)
        fields = scattering_scene(clear, np.full((16, 20), 0.6, np.float32), self.sensor, 25, is_clean=False)
        tensors = {key: torch.from_numpy(value)[None] for key, value in fields.items()}
        truth = formation_stokes(tensors["target"], tensors["clean_qu"], tensors["transmission"], tensors["backscatter"])
        torch.testing.assert_close(truth, tensors["true_stokes"], atol=1e-7, rtol=1e-6)
        self.assertGreater(float(tensors["clean_qu"].abs().sum()), 0)
        batch = self.observation(truth)
        self.assertLess(float(formation_loss(tensors["target"], batch, tensors["clean_qu"],
                                             tensors["transmission"], tensors["backscatter"])), 1e-8)
        prediction = (tensors["target"] + 0.1).requires_grad_()
        loss = formation_loss(prediction, batch, tensors["clean_qu"], tensors["transmission"], tensors["backscatter"])
        self.assertGreater(float(loss.detach()), 0.5)
        loss.backward()
        self.assertTrue(bool(torch.isfinite(prediction.grad).all()))
        self.assertGreater(float(prediction.grad.abs().sum()), 0)
        clean = scattering_scene(clear, np.full((16, 20), 0.6, np.float32), self.sensor, 25, is_clean=True)
        np.testing.assert_array_equal(clean["transmission"], np.ones_like(clean["target"]))
        np.testing.assert_array_equal(clean["backscatter"], np.zeros_like(clean["backscatter"]))
        np.testing.assert_allclose(srgb_from_linear(linear_from_srgb(clear)), clear, atol=1e-7)

    @unittest.skipUnless(TRANSFORMERS_AVAILABLE, "transformers is unavailable")
    def test_component_labels_do_not_enter_inference(self):
        torch.manual_seed(26)
        encoder = PhysicsGuidedPolarEncoder.from_mit_b0(pretrained=False, capture_context_dim=8)
        head = MultiScaleRestorationHead(residual_scale=0.5)
        torch.nn.init.normal_(head.fuse[-1].weight, std=0.01)
        model = simulation.SimulationModel("dehaze", encoder, head, torch.from_numpy(sensor_response(self.sensor))).eval()
        fields = scattering_scene(np.full((64, 64, 3), 0.4, np.float32), np.full((64, 64), 0.6, np.float32),
                                  self.sensor, 27, is_clean=False)
        batch = {key: torch.from_numpy(value)[None] for key, value in fields.items()}
        altered = dict(batch)
        for key in ("target", "clean_qu", "transmission", "backscatter", "true_stokes"):
            altered[key] = torch.full_like(batch[key], float("nan"))
        with torch.inference_mode():
            first, second = model(batch), model(altered)
        torch.testing.assert_close(first, second, atol=0, rtol=0)
        self.assertTrue(bool(torch.isfinite(first).all()))
        self.assertGreater(float((first - batch["appearance"]).abs().max()), 0.001)

    def test_sampling_is_paired_and_development_is_independent_of_training_seed(self):
        fit, development = simulation.records_for_task("geometry", self.config, self.base)
        self.assertFalse({item.identifier for item in fit} & {item.identifier for item in development})
        seed = self.config["paired_seeds"][0]
        first = simulation.make_plan("geometry", fit, self.config, seed, self.config["training"])
        random.seed(999)
        np.random.seed(999)
        torch.manual_seed(999)
        repeated = simulation.make_plan("geometry", fit, self.config, seed, self.config["training"])
        self.assertEqual(first, repeated)
        self.assertEqual(len(first), 800 * 4)
        short = {**self.config["training"], "steps": 3}
        self.assertEqual(first[:12], simulation.make_plan("geometry", fit, self.config, seed, short))
        self.assertEqual(simulation.make_plan("geometry", development, self.config, seed, None),
                         simulation.make_plan("geometry", development, self.config, seed + 1, None))
        city_fit = [simulation.Record("train/a/a_000001_000001", "a"),
                    simulation.Record("train/b/b_000001_000001", "b")]
        city_plan = simulation.make_plan("dehaze", city_fit, self.config, seed, self.config["training"])
        self.assertAlmostEqual(sum(entry.is_clean for entry in city_plan) / len(city_plan), 0.35, delta=0.03)
        self.assertEqual(city_plan[:12], simulation.make_plan("dehaze", city_fit, self.config, seed, short))

    def test_selection_uses_instance_geometry_and_clear_preservation(self):
        self.assertEqual(simulation.selection("geometry", {"primary": {
            "instance_macro_mae": 7, "instance_macro_rmse": 9, "group_macro_mae": 20,
        }}, self.config), (-7, -9, True))
        for psnr, expected in ((29.999, False), (30, True), (35, True)):
            metrics = {"primary": {"group_macro_psnr": 25, "group_macro_ssim": 0.8},
                       "clean": {"group_macro_psnr": psnr}}
            self.assertEqual(simulation.selection("dehaze", metrics, self.config), (25, 0.8, expected))

    def test_protocol_rejects_partial_budget_and_unpaired_seeds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base_path = root / "base.json"
            base_path.write_text(json.dumps(self.base), encoding="utf-8")
            for change in ("schedule", "seeds", "weights"):
                config = copy.deepcopy(self.config)
                config["base_protocol"] = "base.json"
                config["base_protocol_sha256"] = simulation.sha256(base_path)
                if change == "schedule":
                    config["training"]["validation_steps"] = []
                elif change == "seeds":
                    config["paired_seeds"] = [1, 1, 2]
                else:
                    config["modes"]["task_only"]["measurement"] = 0.001
                path = root / "protocol.json"
                path.write_text(json.dumps(config), encoding="utf-8")
                with self.subTest(change=change), patch.object(simulation, "REPO_ROOT", root), self.assertRaises(ValueError):
                    simulation.load_protocol(path)


if __name__ == "__main__":
    unittest.main()
