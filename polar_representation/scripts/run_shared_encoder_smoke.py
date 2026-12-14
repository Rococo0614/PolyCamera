#!/usr/bin/env python3
"""Exercise the shared MiT encoder, physics and existing heads without downloads."""

from __future__ import annotations

import argparse
from dataclasses import fields
import json

import torch

from polrep.frozen_transfer import freeze_module, parameter_counts, state_dict_sha256
from polrep.pilot import MultiScaleRestorationHead
from polrep.polar_encoder import PhysicsGuidedPolarEncoder
from polrep.polar_input import PolarInputAdapter
from polrep.polar_set import IlluminationMetadata, PolarimetricFrameSet, light_directions_from_angles_deg
from run_sfpuel_attribution import MultiScaleNormalHead


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--size", type=int, choices=(64, 128, 256, 512), default=128)
    parser.add_argument("--frames", type=int, choices=(1, 3, 5), default=5,
                        help="Captured frames per set; each synthetic frame lists two lights")
    args = parser.parse_args()
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA is unavailable")
    torch.manual_seed(20261214)
    torch.set_num_threads(1)
    # Audit permutation invariance in strict FP32; source backward still uses
    # CUDA BF16 autocast below. This is not a fastest-kernel latency benchmark.
    torch.set_float32_matmul_precision("highest")
    if args.device == "cuda":
        torch.backends.cudnn.allow_tf32 = False
    device = torch.device(args.device)
    encoder = PhysicsGuidedPolarEncoder.from_mit_b0(pretrained=False, capture_context_dim=8).to(device)
    normal_head = MultiScaleNormalHead(encoder.feature_channels, width=64).to(device)
    restoration_head = MultiScaleRestorationHead(encoder.feature_channels, width=64).to(device)
    adapter = PolarInputAdapter()
    summary = {"kind": "synthetic structural smoke; randomly initialized backbone", "device": str(device),
               "size": args.size, "frames": args.frames, "permutation_audit": "strict FP32",
               "spectral_cases": [], "illumination_sets": []}
    covariance = torch.full((4,), 2e-4, device=device)
    cases = []
    for bands in (1, 3):
        s0 = 0.1 + 0.8 * torch.rand(1, bands, args.size, args.size, device=device)
        q, u = (0.6 * torch.rand_like(s0) - 0.3 for _ in range(2))
        s1, s2 = s0 * q, s0 * u
        angles = 0.5 * torch.stack((s0 + s1, s0 + s2, s0 - s1, s0 - s2), dim=1)
        batch = adapter.from_analyzers(angles, variance=covariance)
        cases.append(batch)
        encoder.eval()
        with torch.no_grad():
            output = encoder.forward_with_physics(batch)
            normal = normal_head(output.features, (args.size, args.size))
            residual = restoration_head(output.features, (args.size, args.size))
            assert normal.shape == residual.shape == (1, 3, args.size, args.size)
            assert torch.isfinite(normal).all() and torch.isfinite(residual).all()
            for physical in output.physical_stokes:
                assert bool((physical[:, 0] + 1e-6 >= physical[:, 1:].norm(dim=1)).all())
            summary["spectral_cases"].append({
                "measured_bands": bands,
                "pyramid": [list(feature.shape) for feature in output.features],
                "gate_mean": [float(gate.mean()) for gate in output.gates],
                "physics_loss": float(output.physics_loss(batch)),
                "normal_unit_norm_max_error": float((normal.norm(dim=1) - 1).abs().max()),
                "head_shapes": [list(normal.shape), list(residual.shape)],
            })

    known = torch.ones(1, args.frames, 2, dtype=torch.bool, device=device)
    theta = (20 + 8 * torch.arange(args.frames, device=device, dtype=torch.float32))[None, :, None].expand(-1, -1, 2)
    phi = (15 + 17 * torch.arange(args.frames, device=device, dtype=torch.float32))[None, :, None].expand(-1, -1, 2).clone()
    phi[:, :, 1] += 45
    directions = light_directions_from_angles_deg(theta, phi)
    strengths = (0.4 + 0.2 * torch.arange(args.frames, device=device, dtype=torch.float32))[None, :, None].expand(-1, -1, 2).clone()
    strengths[:, :, 1] *= 0.5
    direction_known = known.clone()
    direction_known[:, -1] = False
    directions[:, -1] = float("nan")
    lights = IlluminationMetadata(known, directions, direction_known, strengths, known,
                                 0.28 * directions, direction_known)
    set_cases = []
    for original in cases:
        frames = [original]
        for index in range(1, args.frames):
            source = original.stokes[:, :, :original.native_channels]
            rotation = source.new_tensor(index * torch.pi / 8)
            s0 = (1 + 0.1 * index) * source[:, 0]
            s1 = (1 + 0.1 * index) * (source[:, 1] * rotation.cos() + source[:, 2] * rotation.sin())
            s2 = (1 + 0.1 * index) * (-source[:, 1] * rotation.sin() + source[:, 2] * rotation.cos())
            measurements = 0.5 * torch.stack((s0 + s1, s0 + s2, s0 - s1, s0 - s2), dim=1)
            frames.append(adapter.from_analyzers(measurements, variance=covariance))
        batch = PolarimetricFrameSet(tuple(frames), illumination=lights)
        set_cases.append(batch)
        order = torch.arange(args.frames - 1, -1, -1, device=device)
        reordered_lights = IlluminationMetadata(**{
            field.name: None if getattr(lights, field.name) is None else getattr(lights, field.name).index_select(1, order)
            for field in fields(lights)
        })
        reordered = PolarimetricFrameSet(tuple(frames[index] for index in order.tolist()), illumination=reordered_lights)
        padded_lights = IlluminationMetadata(**{
            field.name: None if getattr(lights, field.name) is None else torch.cat((getattr(lights, field.name),
                                                                                 getattr(lights, field.name)[:, :1]), dim=1)
            for field in fields(lights)
        })
        padded = PolarimetricFrameSet((*frames, original),
                                     torch.cat((batch.frame_mask, torch.zeros(1, 1, device=device, dtype=torch.bool)), dim=1),
                                     padded_lights)
        with torch.no_grad():
            output = encoder.forward_with_physics(batch)
            permuted = encoder.forward_with_physics(reordered)
            masked = encoder.forward_with_physics(padded)
            for actual, permuted_feature, masked_feature in zip(output.features, permuted.features, masked.features):
                torch.testing.assert_close(actual, permuted_feature, atol=2e-5, rtol=1e-5)
                torch.testing.assert_close(actual, masked_feature, atol=2e-5, rtol=1e-5)
            for physical, permuted_physical in zip(output.physical_stokes, permuted.physical_stokes):
                assert physical.shape[:4] == (1, args.frames, 3, 3)
                assert bool((physical[:, :, 0] + 1e-6 >= physical[:, :, 1:].norm(dim=2)).all())
                torch.testing.assert_close(physical[:, order], permuted_physical, atol=2e-5, rtol=1e-5)
            torch.testing.assert_close(output.physics_loss(batch), masked.physics_loss(padded), atol=2e-6, rtol=1e-5)
            assert bool((masked.frame_weights[:, -1] == 0).all())
            normal = normal_head(output.features, batch.image_size)
            residual = restoration_head(output.features, batch.image_size)
            assert normal.shape == residual.shape == (1, 3, args.size, args.size)
            assert torch.isfinite(normal).all() and torch.isfinite(residual).all()
            summary["illumination_sets"].append({
                "measured_bands": original.native_channels,
                "captured_frames": batch.num_frames,
                "listed_lights_per_frame": lights.light_mask.shape[2],
                "fixed_latent": list(output.set_latent.shape),
                "pyramid": [list(feature.shape) for feature in output.features],
                "physical_stokes": [list(physical.shape) for physical in output.physical_stokes],
                "physics_loss": float(output.physics_loss(batch)),
                "frame_permutation_max_error": max(float((left - right).abs().max()) for left, right in zip(output.features, permuted.features)),
                "padding_max_error": max(float((left - right).abs().max()) for left, right in zip(output.features, masked.features)),
                "masked_capture_weight_zero": True,
            })

    before_backbone = state_dict_sha256(encoder.backbone)
    before_frontend = state_dict_sha256(encoder.set_frontend)
    encoder.train()
    optimizer = torch.optim.AdamW(
        [parameter for parameter in [*encoder.parameters(), *normal_head.parameters()] if parameter.requires_grad], lr=2e-4,
    )
    batch = set_cases[0]
    with torch.autocast(args.device, dtype=torch.bfloat16, enabled=args.device == "cuda"):
        output = encoder.forward_with_physics(batch)
        normal = normal_head(output.features, (args.size, args.size))
        loss = (1 - normal[:, 2]).mean() + 0.01 * output.physics_loss(batch)
    loss.backward()
    assert all(parameter.grad is None or bool(torch.isfinite(parameter.grad).all()) for parameter in encoder.parameters())
    assert all(parameter.grad is None for parameter in encoder.backbone.parameters())
    frontend_gradients = [parameter.grad for parameter in encoder.set_frontend.parameters() if parameter.grad is not None]
    assert frontend_gradients and any(bool((gradient != 0).any()) for gradient in frontend_gradients)
    optimizer.step()
    assert before_backbone == state_dict_sha256(encoder.backbone)
    assert before_frontend != state_dict_sha256(encoder.set_frontend)
    summary["source_update"] = {"loss": float(loss.detach()), "finite_gradients": True,
                                "set_frontend_updated": True, "visual_backbone_unchanged": True}

    encoder.zero_grad(set_to_none=True)
    freeze_module(encoder)
    before_encoder = state_dict_sha256(encoder)
    head_optimizer = torch.optim.AdamW(restoration_head.parameters(), lr=2e-4)
    residual = restoration_head(encoder(batch), (args.size, args.size))
    (residual - 0.1).square().mean().backward()
    head_optimizer.step()
    assert before_encoder == state_dict_sha256(encoder)
    assert all(parameter.grad is None for parameter in encoder.parameters())
    fallback = adapter.from_intensity(batch.frames[0].intensity[:, :1])
    with torch.no_grad():
        actual = encoder(fallback)
        visual = encoder.backbone((fallback.appearance - encoder.image_mean) / encoder.image_std)
        assert all(torch.equal(feature, base) for feature, base in zip(actual, visual))
        singleton = encoder(PolarimetricFrameSet((fallback,)))
        assert all(torch.equal(feature, base) for feature, base in zip(singleton, visual))
    summary["frozen_transfer"] = {"encoder_including_set_frontend_unchanged": True, "encoder_gradients_absent": True,
                                 "intensity_only_exact_fallback": True}
    summary["parameters"] = parameter_counts({"encoder": encoder, "encoder_set_frontend_subset": encoder.set_frontend,
                                              "normal_head": normal_head, "restoration_head": restoration_head})
    summary["status"] = "passed"
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
