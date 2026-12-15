from pathlib import Path
import importlib.util
import sys
import unittest

import torch
from torch import nn

from polrep.frozen_transfer import freeze_module, state_dict_sha256
from polrep.pilot import MultiScaleRestorationHead
from polrep.polar_encoder import PhysicsGuidedPolarEncoder
from polrep.polar_input import PolarInputAdapter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.run_sfpuel_attribution import MultiScaleNormalHead


CHANNELS = (8, 16, 24, 32)
TRANSFORMERS_AVAILABLE = importlib.util.find_spec("transformers") is not None


class SmallPyramid(nn.Module):
    def __init__(self):
        super().__init__()
        self.blocks = nn.ModuleList()
        previous = 3
        for index, channels in enumerate(CHANNELS):
            self.blocks.append(nn.Sequential(nn.Conv2d(previous, channels, 3, stride=4 if index == 0 else 2, padding=1), nn.GELU()))
            previous = channels

    def forward(self, image):
        outputs = []
        for block in self.blocks:
            image = block(image)
            outputs.append(image)
        return tuple(outputs)


def make_batch(*, channels=1, size=(65, 97), intensity_only=False):
    intensity = torch.full((2, channels, *size), 0.4)
    adapter = PolarInputAdapter()
    if intensity_only:
        return adapter.from_intensity(intensity)
    stokes = torch.stack((2 * intensity, 0.3 * intensity, -0.2 * intensity), dim=1)
    return adapter.from_stokes(stokes)


class PolarEncoderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_threads = torch.get_num_threads()
        torch.set_num_threads(1)

    @classmethod
    def tearDownClass(cls):
        torch.set_num_threads(cls.previous_threads)

    def make_encoder(self, **kwargs):
        return PhysicsGuidedPolarEncoder(SmallPyramid(), CHANNELS, fusion_width=16, **kwargs)

    def test_existing_heads_plug_into_the_same_odd_size_pyramid(self):
        encoder = self.make_encoder().eval()
        for bands in (1, 3):
            batch = make_batch(channels=bands)
            output = encoder.forward_with_physics(batch)
            self.assertEqual([tuple(feature.shape) for feature in output.features], [
                (2, 8, 17, 25), (2, 16, 9, 13), (2, 24, 5, 7), (2, 32, 3, 4),
            ])
            normal = MultiScaleNormalHead(CHANNELS, width=8)(output.features, (65, 97))
            residual = MultiScaleRestorationHead(CHANNELS, width=8)(output.features, (65, 97))
            self.assertEqual(tuple(normal.shape), (2, 3, 65, 97))
            self.assertEqual(tuple(residual.shape), (2, 3, 65, 97))
            torch.testing.assert_close(normal.norm(dim=1), torch.ones(2, 65, 97), atol=1e-5, rtol=1e-5)
            for stokes in output.physical_stokes:
                self.assertTrue(bool((stokes[:, 0] + 1e-6 >= stokes[:, 1:].norm(dim=1)).all()))

    def test_intensity_only_is_an_exact_visual_fallback(self):
        encoder = self.make_encoder().eval()
        batch = make_batch(intensity_only=True)
        expected = encoder.backbone((batch.appearance - encoder.image_mean) / encoder.image_std)
        output = encoder.forward_with_physics(batch)
        for actual, base, gate in zip(output.features, expected, output.gates):
            self.assertTrue(torch.equal(actual, base))
            self.assertTrue(torch.equal(gate, torch.zeros_like(gate)))
        unpolarized = PolarInputAdapter().from_stokes(torch.stack((2 * batch.intensity, torch.zeros_like(batch.intensity), torch.zeros_like(batch.intensity)), dim=1))
        self.assertTrue(all(bool((gate > 0).all()) for gate in encoder.forward_with_physics(unpolarized).gates))

    def test_joint_task_and_physics_gradients_preserve_the_frozen_backbone(self):
        encoder = self.make_encoder().train()
        batch = make_batch(size=(64, 64))
        before = state_dict_sha256(encoder.backbone)
        output = encoder.forward_with_physics(batch)
        head = MultiScaleNormalHead(CHANNELS, width=8)
        normal = head(output.features, (64, 64))
        loss = (1 - normal[:, 2]).mean() + 0.01 * output.physics_loss(batch)
        loss.backward()
        self.assertFalse(encoder.backbone.training)
        self.assertEqual(before, state_dict_sha256(encoder.backbone))
        self.assertTrue(all(parameter.grad is None for parameter in encoder.backbone.parameters()))
        for module in (encoder.adapter, encoder.fusions[0].physical_probe, encoder.fusions[0].gate, encoder.fusions[0].visual_to_polar, encoder.fusions[0].polar_to_visual):
            gradients = [parameter.grad for parameter in module.parameters() if parameter.grad is not None]
            self.assertTrue(gradients)
            self.assertTrue(all(bool(torch.isfinite(gradient).all()) for gradient in gradients))
            self.assertTrue(any(bool((gradient != 0).any()) for gradient in gradients))
        self.assertTrue(bool(torch.isfinite(encoder.injection_logits.grad).all()))

    def test_complete_freezing_allows_head_only_transfer(self):
        encoder = self.make_encoder()
        freeze_module(encoder)
        before = state_dict_sha256(encoder)
        head = MultiScaleNormalHead(CHANNELS, width=8)
        optimizer = torch.optim.AdamW(head.parameters(), lr=1e-3)
        prediction = head(encoder(make_batch(size=(64, 64))), (64, 64))
        (1 - prediction[:, 2]).mean().backward()
        optimizer.step()
        self.assertEqual(before, state_dict_sha256(encoder))
        self.assertTrue(all(parameter.grad is None for parameter in encoder.parameters()))

    def test_masked_metadata_cannot_inject_nan_or_change_features(self):
        encoder = self.make_encoder(capture_context_dim=2, num_tasks=3).eval()
        with torch.no_grad():
            for fusion in encoder.fusions:
                fusion.affine.weight.fill_(0.01)
        batch = make_batch(size=(64, 64))
        unknown = encoder(batch, task=torch.tensor([0, 2]), capture_context=torch.full((2, 2), float("nan")), capture_mask=torch.zeros(2, 2))
        omitted = encoder(batch, task=torch.tensor([0, 2]))
        for actual, expected in zip(unknown, omitted):
            self.assertTrue(bool(torch.isfinite(actual).all()))
            torch.testing.assert_close(actual, expected)
        with self.assertRaises(ValueError):
            encoder(batch, task=3)
        with self.assertRaises(ValueError):
            encoder(batch, task=0.5)

    def test_mixed_precision_physics_stays_finite(self):
        device = "cuda" if torch.cuda.is_available() else "cpu"
        encoder = self.make_encoder().to(device)
        batch = make_batch(size=(64, 64)).to(device)
        with torch.autocast(device, dtype=torch.bfloat16):
            output = encoder.forward_with_physics(batch)
            loss = output.physics_loss(batch) + sum(feature.square().mean() for feature in output.features)
        # Some CPU backends support bf16 inference but not convolution backward.
        if device == "cuda":
            loss.backward()
        self.assertTrue(bool(torch.isfinite(loss)))
        self.assertTrue(all(bool(torch.isfinite(value).all()) for value in output.physical_stokes))
        self.assertTrue(all(parameter.grad is None or bool(torch.isfinite(parameter.grad).all()) for parameter in encoder.parameters()))

    def test_fusion_controls_keep_the_feature_and_missing_input_contract(self):
        for mode in ("additive", "learned_gate", "physics_gate"):
            encoder = self.make_encoder(fusion_mode=mode).eval()
            batch = make_batch(size=(64, 64), intensity_only=True)
            output = encoder.forward_with_physics(batch)
            self.assertEqual(len(output.features), 4)
            self.assertTrue(all(bool((gate == 0).all()) for gate in output.gates))

    @unittest.skipUnless(TRANSFORMERS_AVAILABLE, "transformers is unavailable")
    def test_untrained_mit_factory_is_offline_and_head_compatible(self):
        encoder = PhysicsGuidedPolarEncoder.from_mit_b0(pretrained=False, fusion_width=16).eval()
        batch = make_batch(size=(64, 64))
        with torch.no_grad():
            features = encoder(batch)
        self.assertEqual([tuple(feature.shape) for feature in features], [
            (2, 32, 16, 16), (2, 64, 8, 8), (2, 160, 4, 4), (2, 256, 2, 2),
        ])
        head = MultiScaleNormalHead(encoder.feature_channels, width=8)
        self.assertEqual(tuple(head(features, (64, 64)).shape), (2, 3, 64, 64))


if __name__ == "__main__":
    unittest.main()
