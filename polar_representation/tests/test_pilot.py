import unittest

import torch

from polrep.pilot import capacity_matched_representation, normalized_qu


class PilotRepresentationTests(unittest.TestCase):
    def setUp(self):
        self.angles = torch.rand(4, 3, 16, 20)
        self.intensity = self.angles.mean(dim=0)

    def test_all_controls_have_same_adapter_shape(self):
        donor = torch.rand_like(self.angles)
        for mode in (
            "C0_s0",
            "C1_repeat",
            "C2_noise",
            "C3_shuffle",
            "C4_cycle",
            "C4b_illegal",
            "C5_qu",
            "C6_raw4",
            "C7_dolp_cossin",
            "C8_qu_valid",
        ):
            result = capacity_matched_representation(
                mode,
                self.angles,
                self.intensity,
                donor_angles=donor if mode == "C3_shuffle" else None,
            )
            self.assertEqual(tuple(result.shape), (12, 16, 20))

    def test_cycle_is_valid_two_angle_rotation(self):
        q, u = normalized_qu(self.angles)
        cycled = capacity_matched_representation("C4_cycle", self.angles, self.intensity)
        torch.testing.assert_close(cycled[:3], u)
        torch.testing.assert_close(cycled[3:6], -q)

    def test_qu_valid_has_binary_valid_channels(self):
        result = capacity_matched_representation("C8_qu_valid", self.angles, self.intensity)
        valid = result[6:9]
        self.assertTrue(bool(((valid == 0) | (valid == 1)).all()))


if __name__ == "__main__":
    unittest.main()
