import unittest

import torch

from polrep.frozen_transfer import (
    freeze_module,
    nested_scene_fractions,
    state_dict_sha256,
)


class FrozenTransferTests(unittest.TestCase):
    def test_encoder_hash_is_stable_during_head_update(self) -> None:
        encoder = torch.nn.Linear(4, 4)
        head = torch.nn.Linear(4, 1)
        freeze_module(encoder)
        before = state_dict_sha256(encoder)
        optimizer = torch.optim.SGD(head.parameters(), lr=0.1)
        prediction = head(encoder(torch.ones(2, 4)))
        prediction.mean().backward()
        optimizer.step()
        self.assertEqual(before, state_dict_sha256(encoder))
        self.assertTrue(all(parameter.grad is None for parameter in encoder.parameters()))

    def test_scene_fractions_are_nested(self) -> None:
        result = nested_scene_fractions(
            [f"scene-{index}" for index in range(20)],
            (0.05, 0.1, 0.25, 1.0),
            seed=7,
        )
        sets = [set(value) for value in result.values()]
        self.assertTrue(all(left.issubset(right) for left, right in zip(sets, sets[1:])))


if __name__ == "__main__":
    unittest.main()
