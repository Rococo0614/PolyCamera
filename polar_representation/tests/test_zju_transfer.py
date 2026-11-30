import unittest

import torch

from scripts.run_zju_frozen_transfer import (
    SegmentationHead,
    resize_short_side,
    split_train_development,
)


class ZjuTransferTests(unittest.TestCase):
    def test_date_holdout_does_not_overlap_fit(self):
        records = [
            {"sample_id": "camera__20200608120000000_image0"},
            {"sample_id": "camera__20200609120000000_image0"},
            {"sample_id": "camera__20200609120100000_image0"},
        ]
        fit, development = split_train_development(records, "20200609")
        self.assertEqual([row["sample_id"] for row in fit], [records[0]["sample_id"]])
        self.assertEqual(
            [row["sample_id"] for row in development],
            [records[1]["sample_id"], records[2]["sample_id"]],
        )

    def test_resize_happens_before_representation_construction(self):
        angles = torch.rand(4, 3, 10, 20)
        label = torch.randint(0, 9, (10, 20))
        resized_angles, resized_label = resize_short_side(angles, label, 5)
        self.assertEqual(tuple(resized_angles.shape), (4, 3, 5, 10))
        self.assertEqual(tuple(resized_label.shape), (5, 10))
        self.assertEqual(resized_label.dtype, torch.int64)

    def test_matched_head_restores_requested_output_size(self):
        head = SegmentationHead((2, 4), classes=9, width=8)
        features = (torch.rand(1, 2, 8, 10), torch.rand(1, 4, 4, 5))
        logits = head(features, (32, 40))
        self.assertEqual(tuple(logits.shape), (1, 9, 32, 40))


if __name__ == "__main__":
    unittest.main()
