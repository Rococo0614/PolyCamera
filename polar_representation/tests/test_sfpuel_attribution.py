from pathlib import Path
import sys
import unittest

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_sfpuel_attribution import (
    MultiScaleNormalHead,
    group_equal_plan,
    representation,
)


class SfpuelAttributionTests(unittest.TestCase):
    def test_modes_keep_matched_twelve_channel_adapter(self) -> None:
        angles = torch.rand(4, 3, 16, 20)
        for mode in (
            "B0_s0",
            "B1_repeat",
            "B2_raw4",
            "B3_qu",
            "B4_qu_valid",
        ):
            intensity, polar = representation(mode, angles)
            self.assertEqual(tuple(intensity.shape), (3, 16, 20))
            self.assertEqual(tuple(polar.shape), (12, 16, 20))

    def test_normal_head_outputs_unit_vectors(self) -> None:
        head = MultiScaleNormalHead((4, 8), width=8)
        prediction = head(
            (torch.rand(2, 4, 16, 20), torch.rand(2, 8, 8, 10)),
            (64, 80),
        )
        self.assertEqual(tuple(prediction.shape), (2, 3, 64, 80))
        norm = torch.linalg.vector_norm(prediction, dim=1)
        self.assertTrue(torch.allclose(norm, torch.ones_like(norm), atol=1e-5))

    def test_group_equal_plan_is_reproducible(self) -> None:
        identifiers = ["00001_a_001", "00001_b_001", "00002_a_001"]
        first = group_equal_plan(identifiers, steps=3, batch_size=2, seed=9)
        second = group_equal_plan(identifiers, steps=3, batch_size=2, seed=9)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
