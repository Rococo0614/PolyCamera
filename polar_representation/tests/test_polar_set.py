from dataclasses import fields, replace
import importlib.util
import unittest

import torch

from polrep.frozen_transfer import freeze_module, state_dict_sha256
from polrep.pilot import MultiScaleRestorationHead
from polrep.polar_constraints import polarimetric_consistency_loss, polarimetric_set_consistency_loss
from polrep.polar_encoder import PhysicsGuidedPolarEncoder
from polrep.polar_input import PolarInputAdapter
from polrep.polar_set import (
    IlluminationMetadata,
    LightMetadataEncoder,
    PolarimetricFrameSet,
    SpatialIlluminationAggregator,
    light_directions_from_angles_deg,
)
from test_polar_encoder import CHANNELS, SmallPyramid, MultiScaleNormalHead


TRANSFORMERS_AVAILABLE = importlib.util.find_spec("transformers") is not None


class SplitPyramid(SmallPyramid):
    def embed_patches(self, image):
        return self.blocks[0][0](image)

    def forward_from_patches(self, patches):
        image = self.blocks[0][1](patches)
        outputs = [image]
        for block in self.blocks[1:]:
            image = block(image)
            outputs.append(image)
        return tuple(outputs)


def make_frames(count, *, batch_size=2, channels=1, size=(65, 97), intensity_only=False):
    adapter = PolarInputAdapter()
    ramp = torch.linspace(0, 0.1, size[1]).reshape(1, 1, 1, -1)
    frames = []
    for index in range(count):
        intensity = (torch.full((batch_size, channels, *size), 0.2 + 0.05 * index) + ramp)
        if intensity_only:
            frame = adapter.from_intensity(intensity)
        else:
            frame = adapter.from_stokes(torch.stack((2 * intensity, (0.2 - 0.04 * index) * intensity,
                                                    (-0.1 + 0.06 * index) * intensity), dim=1))
        frames.append(frame)
    return tuple(frames)


def make_lights(count, *, batch_size=2, lights=1):
    theta = (20 + 8 * torch.arange(count, dtype=torch.float32))[:, None].expand(count, lights)
    phi = 15 + 17 * torch.arange(count, dtype=torch.float32)[:, None] + 45 * torch.arange(lights)[None]
    directions = light_directions_from_angles_deg(theta, phi)[None].expand(batch_size, -1, -1, -1).clone()
    intensity = (0.4 + 0.2 * torch.arange(count, dtype=torch.float32)[:, None] +
                 0.1 * torch.arange(lights, dtype=torch.float32)[None])[None].expand(batch_size, -1, -1).clone()
    known = torch.ones(batch_size, count, lights, dtype=torch.bool)
    return IlluminationMetadata(known, directions, known, intensity, known, 0.28 * directions, known)


def select_lights(metadata, order, *, axis=1):
    return IlluminationMetadata(**{
        field.name: None if getattr(metadata, field.name) is None else getattr(metadata, field.name).index_select(axis, order)
        for field in fields(metadata)
    })


def analyzers(stokes):
    s0, s1, s2 = stokes.unbind(dim=1)
    return 0.5 * torch.stack((s0 + s1, s0 + s2, s0 - s1, s0 - s2), dim=1)


class PolarSetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_threads = torch.get_num_threads()
        torch.set_num_threads(1)

    @classmethod
    def tearDownClass(cls):
        torch.set_num_threads(cls.previous_threads)

    def make_encoder(self, **kwargs):
        return PhysicsGuidedPolarEncoder(SplitPyramid(), CHANNELS, fusion_width=16,
                                         set_attention_width=16, set_num_queries=3, **kwargs)

    def test_tensor_adapter_preserves_raw_observations_and_per_frame_noise(self):
        frames = make_frames(3, size=(4, 6))
        measured = torch.stack([analyzers(frame.stokes[:, :, :1]) for frame in frames], dim=1)
        variance = (1e-4 * torch.arange(1, 4)).reshape(1, 3, 1, 1, 1, 1)
        mask = torch.tensor([[1, 1, 1], [1, 0, 0]])
        batch = PolarInputAdapter().from_analyzer_set(measured, variance=variance, frame_mask=mask,
                                                     illumination=make_lights(3))
        self.assertEqual(batch.num_frames, 3)
        self.assertEqual(batch.batch_size, 2)
        for original, actual in zip(frames, batch.frames):
            torch.testing.assert_close(actual.stokes, original.stokes, atol=1e-6, rtol=1e-5)
            torch.testing.assert_close(actual.analyzers.project(actual.stokes), actual.analyzers.values, atol=1e-6, rtol=1e-5)
        torch.testing.assert_close(batch.frames[1].covariance, 2 * batch.frames[0].covariance)
        padded = batch.observed_frame(1)
        self.assertTrue(bool((padded.appearance[1] == 0).all()))
        self.assertTrue(bool((padded.stokes_mask[1] == 0).all()))
        self.assertTrue(bool((padded.analyzers.mask[1] == 0).all()))

    def test_empty_samples_and_incompatible_frame_axes_are_rejected(self):
        frames = make_frames(2, size=(4, 6))
        with self.assertRaises(ValueError):
            PolarimetricFrameSet(())
        with self.assertRaises(ValueError):
            PolarimetricFrameSet(frames, torch.tensor([[1, 0], [0, 0]]))
        with self.assertRaises(ValueError):
            PolarimetricFrameSet(frames, torch.full((2, 2), 0.5))
        with self.assertRaises(ValueError):
            PolarimetricFrameSet((frames[0], make_frames(1, size=(5, 6))[0]))
        with self.assertRaises(ValueError):
            PolarimetricFrameSet(frames, illumination=make_lights(3))
        with self.assertRaises(ValueError):
            PolarInputAdapter().from_analyzer_set(torch.zeros(2, 4, 1, 4, 6))

    def test_known_light_fields_require_explicit_valid_metadata(self):
        present = torch.ones(1, 2, 1, dtype=torch.bool)
        for directions in (torch.zeros(1, 2, 1, 3), torch.full((1, 2, 1, 3), float("nan"))):
            with self.assertRaises(ValueError):
                IlluminationMetadata(present, directions=directions, direction_known=present)
        with self.assertRaises(ValueError):
            IlluminationMetadata(present, directions=torch.ones(1, 2, 1, 3))
        with self.assertRaises(ValueError):
            IlluminationMetadata(present, intensity_known=present)
        with self.assertRaises(ValueError):
            IlluminationMetadata(present, intensities=-torch.ones(1, 2, 1), intensity_known=present)
        with self.assertRaises(ValueError):
            IlluminationMetadata(torch.full((1, 2, 1), 0.5))
        with self.assertRaises(ValueError):
            LightMetadataEncoder(8, position_scale=float("inf"))

    def test_device_dtype_conversion_keeps_capture_and_known_masks_boolean(self):
        batch = PolarimetricFrameSet(make_frames(2, size=(4, 6)), torch.tensor([[1, 1], [1, 0]]), make_lights(2))
        moved = batch.to(dtype=torch.float64)
        self.assertEqual(moved.frames[0].stokes.dtype, torch.float64)
        self.assertEqual(moved.illumination.positions.dtype, torch.float64)
        self.assertEqual(moved.frame_mask.dtype, torch.bool)
        self.assertEqual(moved.illumination.direction_known.dtype, torch.bool)
        self.assertEqual(moved.illumination.light_mask.dtype, torch.bool)

    def test_masked_nan_light_fields_match_the_unknown_condition(self):
        encoder = self.make_encoder().eval()
        frames = make_frames(3, size=(64, 64))
        present = torch.ones(2, 3, 1, dtype=torch.bool)
        unknown = torch.zeros_like(present)
        metadata = IlluminationMetadata(present, torch.full((2, 3, 1, 3), float("nan")), unknown,
                                        torch.full((2, 3, 1), float("nan")), unknown,
                                        torch.full((2, 3, 1, 3), float("nan")), unknown)
        with torch.no_grad():
            omitted = encoder.forward_with_physics(PolarimetricFrameSet(frames))
            masked = encoder.forward_with_physics(PolarimetricFrameSet(frames, illumination=metadata))
        for actual, expected in zip(masked.features, omitted.features):
            torch.testing.assert_close(actual, expected)
            self.assertTrue(bool(torch.isfinite(actual).all()))
        torch.testing.assert_close(masked.set_latent, omitted.set_latent)

    def test_light_lists_are_unordered_and_do_not_create_extra_frames(self):
        encoder = self.make_encoder().eval()
        frames = make_frames(2, size=(64, 64))
        lights = make_lights(2, lights=3)
        reordered = select_lights(lights, torch.tensor([2, 0, 1]), axis=2)
        with torch.no_grad():
            first = encoder.forward_with_physics(PolarimetricFrameSet(frames, illumination=lights))
            second = encoder.forward_with_physics(PolarimetricFrameSet(frames, illumination=reordered))
        self.assertEqual(first.physical_stokes[0].shape[1], 2)
        self.assertEqual(first.frame_weights.shape[1], 2)
        for actual, expected in zip(first.features, second.features):
            torch.testing.assert_close(actual, expected, atol=2e-6, rtol=1e-5)

    def test_direction_encoding_has_no_azimuth_seam_and_normalizes_vectors(self):
        light_encoder = LightMetadataEncoder(16).eval()
        theta = torch.tensor([[[35.0]]], dtype=torch.float64)
        known = torch.ones(1, 1, 1, dtype=torch.bool)
        reference = torch.zeros(1, 1, 8, 2, 3)
        direction = light_directions_from_angles_deg(theta, torch.zeros_like(theta))
        wrapped = light_directions_from_angles_deg(theta, torch.full_like(theta, 360))
        first = light_encoder(IlluminationMetadata(known, direction, known), 1, 1, reference)
        for values in (wrapped, 10 * direction):
            actual = light_encoder(IlluminationMetadata(known, values, known), 1, 1, reference)
            torch.testing.assert_close(actual, first, atol=2e-6, rtol=1e-5)

    def test_known_direction_strength_and_position_change_single_frame_latent(self):
        encoder = self.make_encoder().eval()
        frames = make_frames(1, size=(64, 64))
        metadata = make_lights(1)
        with torch.no_grad():
            original = encoder.forward_with_physics(PolarimetricFrameSet(frames, illumination=metadata))
            for modified in (replace(metadata, directions=metadata.directions.flip(-1)),
                             replace(metadata, intensities=3 * metadata.intensities),
                             replace(metadata, positions=metadata.positions + 0.1)):
                changed = encoder.forward_with_physics(PolarimetricFrameSet(frames, illumination=modified))
                self.assertGreater(float((changed.set_latent - original.set_latent).abs().max()), 1e-5)
                self.assertGreater(float((changed.physical_stokes[0] - original.physical_stokes[0]).abs().max()), 1e-6)

    def test_fixed_queries_preserve_spatial_locality_and_handle_empty_patches(self):
        torch.manual_seed(7)
        aggregator = SpatialIlluminationAggregator(8, 8, width=16, num_queries=3).eval()
        visual, polar = (torch.randn(1, 3, 8, 3, 5) for _ in range(2))
        context = torch.randn(1, 3, 25, 3, 5)
        support = torch.ones(1, 3, 1, 3, 5)
        present = torch.ones(1, 3, dtype=torch.bool)
        first = aggregator(visual, polar, context, support, support, present)
        changed_visual = visual.clone()
        changed_visual[0, 0, :, 1, 2] += 5
        second = aggregator(changed_visual, polar, context, support, support, present)
        self.assertEqual(tuple(first.latent.shape), (1, 48, 3, 5))
        other_pixels = torch.ones(3, 5, dtype=torch.bool)
        other_pixels[1, 2] = False
        torch.testing.assert_close(first.latent[:, :, other_pixels], second.latent[:, :, other_pixels])
        self.assertGreater(float((first.latent[:, :, 1, 2] - second.latent[:, :, 1, 2]).abs().max().detach()), 1e-5)
        empty = aggregator(visual, polar, context, torch.zeros_like(support), torch.zeros_like(support), present)
        for value in (empty.visual, empty.polar, empty.latent, empty.frame_latents, empty.frame_weights):
            self.assertTrue(bool((value == 0).all()))
        empty.latent.sum().backward()
        self.assertTrue(all(parameter.grad is None or bool(torch.isfinite(parameter.grad).all()) for parameter in aggregator.parameters()))

    def test_single_and_five_frame_sets_keep_existing_head_shapes(self):
        encoder = self.make_encoder().eval()
        for count, bands in ((1, 1), (5, 1), (5, 3)):
            batch = PolarimetricFrameSet(make_frames(count, channels=bands), illumination=make_lights(count))
            with torch.no_grad():
                output = encoder.forward_with_physics(batch)
                normal = MultiScaleNormalHead(CHANNELS, width=8)(output.features, batch.image_size)
                residual = MultiScaleRestorationHead(CHANNELS, width=8)(output.features, batch.image_size)
            self.assertEqual([tuple(feature.shape) for feature in output.features], [
                (2, 8, 17, 25), (2, 16, 9, 13), (2, 24, 5, 7), (2, 32, 3, 4),
            ])
            self.assertEqual(tuple(output.set_latent.shape), (2, 48, 17, 25))
            self.assertEqual(tuple(normal.shape), (2, 3, 65, 97))
            self.assertEqual(normal.shape, residual.shape)
            for stokes in output.physical_stokes:
                self.assertEqual(stokes.shape[:4], (2, count, 3, 3))
                self.assertTrue(bool((stokes[:, :, 0] + 1e-6 >= stokes[:, :, 1:].norm(dim=2)).all()))
            self.assertTrue(bool(torch.isfinite(output.physics_loss(batch))))

    def test_single_batch_and_singleton_set_use_the_same_frontend(self):
        encoder = self.make_encoder().eval()
        frame = make_frames(1, size=(64, 64))[0]
        with torch.no_grad():
            single = encoder.forward_with_physics(frame)
            singleton = encoder.forward_with_physics(PolarimetricFrameSet((frame,)))
        for feature, expected, stokes, expected_stokes in zip(single.features, singleton.features,
                                                             single.physical_stokes, singleton.physical_stokes):
            self.assertTrue(torch.equal(feature, expected))
            self.assertTrue(torch.equal(stokes, expected_stokes[:, 0]))

    def test_intensity_only_singleton_preserves_exact_visual_fallback(self):
        encoder = self.make_encoder().eval()
        frame = make_frames(1, size=(64, 64), intensity_only=True)[0]
        with torch.no_grad():
            for batch in (frame, PolarimetricFrameSet((frame,), illumination=make_lights(1))):
                output = encoder.forward_with_physics(batch)
                visual = encoder.backbone((frame.appearance - encoder.image_mean) / encoder.image_std)
                for actual, expected, gate in zip(output.features, visual, output.gates):
                    self.assertTrue(torch.equal(actual, expected))
                    self.assertTrue(bool((gate == 0).all()))
            multi = encoder.forward_with_physics(PolarimetricFrameSet(make_frames(3, size=(64, 64), intensity_only=True)))
            self.assertTrue(all(bool((gate == 0).all()) for gate in multi.gates))

    def test_display_availability_is_separate_from_missing_physical_measurements(self):
        encoder = self.make_encoder().eval()
        adapter = PolarInputAdapter()
        intensity = torch.full((2, 1, 64, 64), 0.3)
        absent = torch.zeros(2, 3, 1, 64, 64)
        displayed = adapter.from_stokes(absent, stokes_mask=torch.zeros_like(absent), appearance=intensity)
        missing = adapter.from_intensity(torch.full_like(intensity, float("nan")))
        with torch.no_grad():
            visual = encoder.backbone((displayed.appearance - encoder.image_mean) / encoder.image_std)
            output = encoder.forward_with_physics(displayed)
            for actual, expected in zip(output.features, visual):
                self.assertTrue(torch.equal(actual, expected))
            empty_pixels = encoder.forward_with_physics(PolarimetricFrameSet((missing,)))
        self.assertTrue(bool((displayed.appearance_support() == 1).all()))
        self.assertTrue(bool((missing.appearance_support() == 0).all()))
        self.assertTrue(bool((empty_pixels.set_latent == 0).all()))
        self.assertTrue(all(bool(torch.isfinite(feature).all()) for feature in empty_pixels.features))
        self.assertTrue(all(bool((gate == 0).all()) for gate in empty_pixels.gates))

    def test_missing_display_does_not_discard_available_polar_observations(self):
        encoder = self.make_encoder().eval()
        frame = make_frames(1, size=(64, 64))[0]
        physical_only = PolarInputAdapter().from_stokes(frame.stokes, appearance_mask=torch.zeros_like(frame.intensity))
        with torch.no_grad():
            output = encoder.forward_with_physics(PolarimetricFrameSet((physical_only,)))
        self.assertTrue(bool((physical_only.appearance_support() == 0).all()))
        self.assertTrue(bool((output.frame_weights == 1).all()))
        self.assertTrue(bool((output.set_latent != 0).any()))
        self.assertTrue(all(bool((gate > 0).all()) for gate in output.gates))
        self.assertTrue(all(bool(torch.isfinite(feature).all()) for feature in output.features))

    def test_frame_permutation_is_invariant_and_physical_predictions_are_equivariant(self):
        encoder = self.make_encoder().eval()
        frames = make_frames(3, size=(64, 64))
        mask = torch.tensor([[1, 1, 1], [1, 0, 1]])
        metadata = make_lights(3)
        batch = PolarimetricFrameSet(frames, mask, metadata)
        order = torch.tensor([2, 0, 1])
        permuted = PolarimetricFrameSet(tuple(frames[index] for index in order.tolist()), mask[:, order], select_lights(metadata, order))
        with torch.no_grad():
            first, second = (encoder.forward_with_physics(values) for values in (batch, permuted))
        for actual, expected in zip(first.features, second.features):
            torch.testing.assert_close(actual, expected, atol=2e-6, rtol=1e-5)
        for actual, expected in zip(first.gates, second.gates):
            torch.testing.assert_close(actual, expected, atol=2e-6, rtol=1e-5)
        for actual, expected in zip(first.physical_stokes, second.physical_stokes):
            torch.testing.assert_close(actual[:, order], expected, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close(first.frame_weights[:, order], second.frame_weights, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close(first.physics_loss(batch), second.physics_loss(permuted))

    def test_padding_does_not_change_mixed_length_features_or_dilute_physics(self):
        encoder = self.make_encoder().eval()
        frames = make_frames(2, size=(64, 64))
        metadata = make_lights(5)
        short = PolarimetricFrameSet(frames, torch.tensor([[1, 1], [1, 0]]), select_lights(metadata, torch.tensor([0, 1])))
        garbage = PolarInputAdapter().from_intensity(torch.full_like(frames[0].intensity, 1e4))
        padded = PolarimetricFrameSet((*frames, garbage, garbage, garbage),
                                     torch.tensor([[1, 1, 0, 0, 0], [1, 0, 0, 0, 0]]), metadata)
        with torch.no_grad():
            first, second = (encoder.forward_with_physics(values) for values in (short, padded))
        for actual, expected in zip(first.features, second.features):
            torch.testing.assert_close(actual, expected, atol=2e-6, rtol=1e-5)
        for actual, expected in zip(first.physical_stokes, second.physical_stokes):
            torch.testing.assert_close(actual, expected[:, :2], atol=2e-6, rtol=1e-5)
        torch.testing.assert_close(first.set_latent, second.set_latent, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close(first.physics_loss(short), second.physics_loss(padded))
        self.assertTrue(bool((second.frame_weights[:, 2:] == 0).all()))
        self.assertTrue(bool((second.frame_weights[1, 1:] == 0).all()))

    def test_each_illumination_has_its_own_reprojection_not_fused_stokes(self):
        adapter = PolarInputAdapter()
        truth = [torch.tensor(values).reshape(1, 3, 1, 1, 1).expand(1, 3, 1, 4, 6)
                 for values in ((0.8, 0.2, 0.0), (0.3, -0.05, 0.02))]
        frames = tuple(adapter.from_analyzers(analyzers(values), variance=torch.full((4,), 1e-4)) for values in truth)
        batch = PolarimetricFrameSet(frames)
        per_frame = torch.stack(truth, dim=1)
        self.assertLess(float(polarimetric_set_consistency_loss(per_frame, batch)), 1e-8)
        fused = per_frame.mean(dim=1, keepdim=True).expand_as(per_frame)
        self.assertGreater(float(polarimetric_set_consistency_loss(fused, batch)), 0.1)
        with self.assertRaises(ValueError):
            polarimetric_set_consistency_loss(fused[:, 0], batch)
        # A frame can keep a different calibrated analyzer response/reference.
        rotated = adapter.from_analyzers(analyzers(truth[1]), reference_rotation_deg=45)
        calibrated = PolarimetricFrameSet((frames[0], rotated))
        predictions = torch.stack((frames[0].stokes, rotated.stokes), dim=1)
        self.assertLess(float(polarimetric_set_consistency_loss(predictions, calibrated)), 1e-8)

    def test_physics_averages_samples_equally_and_has_zero_padded_gradients(self):
        frames = make_frames(2, size=(4, 6))
        batch = PolarimetricFrameSet(frames, torch.tensor([[1, 1], [1, 0]]))
        prediction = torch.stack([frame.stokes for frame in frames], dim=1).clone()
        prediction[:, 0] *= 1.1
        prediction[:, 1] *= 1.3
        prediction.requires_grad_()
        first = polarimetric_consistency_loss(prediction[:, 0], frames[0], reduction="none")
        second = polarimetric_consistency_loss(prediction[:, 1], frames[1], reduction="none")
        expected = (0.5 * (first[0] + second[0]) + first[1]) / 2
        loss = polarimetric_set_consistency_loss(prediction, batch)
        torch.testing.assert_close(loss, expected)
        loss.backward()
        self.assertTrue(bool(torch.isfinite(prediction.grad).all()))
        self.assertTrue(bool((prediction.grad[1, 1] == 0).all()))
        self.assertTrue(bool((prediction.grad[0, 1] != 0).any()))

    def test_source_gradients_and_complete_freezing_include_the_frontend(self):
        torch.manual_seed(11)
        encoder = self.make_encoder().train()
        frames = make_frames(3, size=(64, 64))
        known = torch.ones(2, 3, 1, dtype=torch.bool)
        lights = IlluminationMetadata(known, intensities=make_lights(3).intensities, intensity_known=known)
        batch = PolarimetricFrameSet(frames, illumination=lights)
        head = MultiScaleNormalHead(CHANNELS, width=8)
        optimizer = torch.optim.AdamW([parameter for parameter in [*encoder.parameters(), *head.parameters()]
                                      if parameter.requires_grad], lr=1e-3)
        before_backbone = state_dict_sha256(encoder.backbone)
        before_frontend = state_dict_sha256(encoder.set_frontend)
        output = encoder.forward_with_physics(batch)
        normal = head(output.features, batch.image_size)
        ((1 - normal[:, 2]).mean() + 0.01 * output.physics_loss(batch)).backward()
        for parameter in (encoder.set_frontend.queries, encoder.set_frontend.key.weight,
                          encoder.set_frontend.value.weight, encoder.set_frontend.light_encoder.unknown_light,
                          encoder.set_frontend.light_encoder.total_strength.weight,
                          encoder.fusions[0].frame_projection.weight):
            self.assertIsNotNone(parameter.grad)
            self.assertTrue(bool(torch.isfinite(parameter.grad).all()))
            self.assertTrue(bool((parameter.grad != 0).any()))
        self.assertTrue(all(parameter.grad is None for parameter in encoder.backbone.parameters()))
        optimizer.step()
        self.assertEqual(before_backbone, state_dict_sha256(encoder.backbone))
        self.assertNotEqual(before_frontend, state_dict_sha256(encoder.set_frontend))
        encoder.zero_grad(set_to_none=True)
        freeze_module(encoder)
        before = state_dict_sha256(encoder)
        target_head = MultiScaleRestorationHead(CHANNELS, width=8)
        target_optimizer = torch.optim.AdamW(target_head.parameters(), lr=1e-3)
        (target_head(encoder(batch), batch.image_size) - 0.1).square().mean().backward()
        target_optimizer.step()
        self.assertEqual(before, state_dict_sha256(encoder))
        self.assertTrue(all(parameter.grad is None for parameter in encoder.parameters()))
        self.assertTrue(all(not parameter.requires_grad for parameter in encoder.set_frontend.parameters()))

    @unittest.skipUnless(TRANSFORMERS_AVAILABLE, "transformers is unavailable")
    def test_mit_set_path_and_mixed_precision_keep_the_full_pyramid(self):
        device = "cuda" if torch.cuda.is_available() else "cpu"
        encoder = PhysicsGuidedPolarEncoder.from_mit_b0(pretrained=False, fusion_width=16,
                                                        set_attention_width=16, set_num_queries=2).to(device)
        batch = PolarimetricFrameSet(make_frames(3, batch_size=1, size=(64, 96)),
                                     illumination=make_lights(3, batch_size=1)).to(device)
        with torch.autocast(device, dtype=torch.bfloat16):
            output = encoder.forward_with_physics(batch)
            loss = output.physics_loss(batch) + sum(feature.square().mean() for feature in output.features)
        self.assertEqual([tuple(feature.shape) for feature in output.features], [
            (1, 32, 16, 24), (1, 64, 8, 12), (1, 160, 4, 6), (1, 256, 2, 3),
        ])
        if device == "cuda":
            loss.backward()
        self.assertTrue(bool(torch.isfinite(loss)))
        self.assertTrue(all(bool(torch.isfinite(stokes).all()) for stokes in output.physical_stokes))
        self.assertTrue(all(parameter.grad is None or bool(torch.isfinite(parameter.grad).all()) for parameter in encoder.parameters()))

    def test_generic_single_frame_backbones_need_an_explicit_split_for_sets(self):
        encoder = PhysicsGuidedPolarEncoder(SmallPyramid(), CHANNELS, fusion_width=16)
        with self.assertRaisesRegex(ValueError, "embed_patches/forward_from_patches"):
            encoder(PolarimetricFrameSet(make_frames(2, size=(64, 64))))


if __name__ == "__main__":
    unittest.main()
