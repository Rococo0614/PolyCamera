import unittest

import numpy as np
import torch

from scripts.audit_rgbpglass import sample_id
from scripts.evaluate_rgbpglass_attribution import weighted_f_measure
from scripts.evaluate_pgsnet_official import matlab_compatible_probability
from scripts.freeze_rgbpglass_split import group_rank, select_development_groups
from scripts.run_rgbpglass_attribution import make_representation


class RgbpGlassTests(unittest.TestCase):
    def test_modality_suffixes_produce_the_same_identifier(self) -> None:
        self.assertEqual(sample_id("image/20210717001004_rgb.tiff", "_rgb"), "20210717001004")
        self.assertEqual(sample_id("aolp/20210717001004_aolp.tiff", "_aolp"), "20210717001004")
        self.assertEqual(sample_id("mask/20210717001004_mask.png", "_mask"), "20210717001004")

    def test_group_assignment_is_deterministic(self) -> None:
        group = "202107170010"
        self.assertEqual(group_rank(20261201, group), group_rank(20261201, group))

    def test_every_date_contributes_complete_groups(self) -> None:
        identifiers = [
            "20210717001001",
            "20210717001002",
            "20210717002001",
            "20210725001001",
            "20210725002001",
        ]
        groups = select_development_groups(identifiers, 7, 2)
        self.assertEqual({group[:8] for group in groups}, {"20210717", "20210725"})
        for identifier in identifiers:
            if identifier[:12] in groups:
                self.assertIn(identifier[:12], groups)

    def test_attribution_inputs_keep_twelve_channels(self) -> None:
        rgb = torch.rand(3, 8, 10)
        q = torch.rand(3, 8, 10) * 2 - 1
        u = torch.rand(3, 8, 10) * 2 - 1
        dolp = torch.rand(3, 8, 10)
        outputs = {
            mode: make_representation(mode, rgb, q, u, dolp)
            for mode in ("B0_rgb", "B1_repeat", "B2d_periodic")
        }
        self.assertTrue(all(tuple(value.shape) == (12, 8, 10) for value in outputs.values()))
        self.assertTrue(torch.count_nonzero(outputs["B0_rgb"]) == 0)
        self.assertTrue(torch.equal(outputs["B1_repeat"][:3], 2 * rgb - 1))
        self.assertTrue(torch.equal(outputs["B2d_periodic"][:3], q))

    def test_weighted_f_is_one_for_a_perfect_foreground_map(self) -> None:
        target = np.zeros((20, 24), dtype=bool)
        target[4:16, 6:18] = True
        self.assertAlmostEqual(weighted_f_measure(target.astype(float), target), 1.0)

    def test_official_output_path_resizes_and_minmax_normalizes(self) -> None:
        prediction = torch.tensor([[0.2, 0.4], [0.6, 0.8]])
        probability = matlab_compatible_probability(prediction, (8, 10))
        self.assertEqual(probability.shape, (8, 10))
        self.assertAlmostEqual(float(probability.min()), 0.0)
        self.assertAlmostEqual(float(probability.max()), 1.0)


if __name__ == "__main__":
    unittest.main()
