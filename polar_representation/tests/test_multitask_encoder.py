import unittest

import torch

from polrep.multitask_encoder import (
    MultiScaleRestorationHead,
    MultiTaskEncoder,
    TaskConditioner,
    normalized_stokes_representation,
)


class MultiTaskEncoderTests(unittest.TestCase):
    def test_task_conditioner_is_identity_at_initialization(self) -> None:
        conditioner = TaskConditioner((4, 8), ("glass", "normal"))
        features = (torch.rand(2, 4, 8, 8), torch.rand(2, 8, 4, 4))
        output = conditioner(features, "glass")
        for before, after in zip(features, output):
            self.assertTrue(torch.equal(before, after))

    def test_unknown_variant_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            MultiTaskEncoder("unknown", pretrained_name="nvidia/mit-b0")

    def test_normalized_stokes_representation(self) -> None:
        i000 = torch.ones(3, 2, 2)
        i045 = torch.full((3, 2, 2), 0.5)
        i090 = torch.zeros(3, 2, 2)
        i135 = torch.full((3, 2, 2), 0.5)
        representation = normalized_stokes_representation(
            torch.stack((i000, i045, i090, i135))
        )
        self.assertEqual(tuple(representation.shape), (12, 2, 2))
        self.assertTrue(torch.equal(representation[:3], torch.ones(3, 2, 2)))
        self.assertTrue(torch.equal(representation[3:6], torch.zeros(3, 2, 2)))
        self.assertTrue(torch.equal(representation[6:9], torch.ones(3, 2, 2)))
        self.assertTrue(torch.equal(representation[9:], torch.zeros(3, 2, 2)))

    def test_restoration_head_starts_as_identity(self) -> None:
        head = MultiScaleRestorationHead((4, 8), width=3)
        features = (torch.rand(1, 4, 8, 8), torch.rand(1, 8, 4, 4))
        intensity = torch.rand(1, 3, 16, 16)
        output = head(features, intensity, (16, 16))
        self.assertTrue(torch.equal(output, intensity))


if __name__ == "__main__":
    unittest.main()
