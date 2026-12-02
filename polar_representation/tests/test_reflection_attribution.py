import tempfile
from pathlib import Path
import unittest

import numpy as np
from PIL import Image
import torch

from scripts.run_dirs_reflection_attribution import (
    Record,
    make_scene_balanced_plan,
    tensors_for_record,
)


class ReflectionAttributionTests(unittest.TestCase):
    def _image(self, root: Path, name: str, value: int) -> Path:
        path = root / name
        Image.fromarray(np.full((8, 8, 3), value, dtype=np.uint8)).save(path)
        return path

    def test_input_modes_keep_capacity_and_expected_channels(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            angles = tuple(
                self._image(root, f"i{index}.png", value)
                for index, value in enumerate((25, 50, 75, 100))
            )
            donor = tuple(
                self._image(root, f"d{index}.png", value)
                for index, value in enumerate((125, 150, 175, 200))
            )
            rgb = self._image(root, "rgb.png", 225)
            target = self._image(root, "target.png", 240)
            record = Record(
                subset="easy",
                scene="00",
                capture_id="0000",
                angles=angles,
                rgb=rgb,
                target_rgb=target,
                target_angles=angles,
                donor_angles=donor,
            )

            batches = {
                mode: tensors_for_record(
                    record, mode=mode, crop_size=8, transform_seed=None
                )
                for mode in (
                    "B0_rgb",
                    "B1_mean4",
                    "B2_raw4",
                    "B3_shuffle",
                    "B4_illegal",
                    "B5_one_pair",
                )
            }
            for batch in batches.values():
                self.assertEqual(tuple(batch["global"].shape), (3, 8, 8))
                self.assertEqual(tuple(batch["polar_l"].shape), (6, 8, 8))
                self.assertEqual(tuple(batch["polar_r"].shape), (6, 8, 8))

            self.assertTrue(torch.equal(batches["B0_rgb"]["polar_l"][:3], batches["B0_rgb"]["global"]))
            self.assertTrue(torch.equal(batches["B1_mean4"]["polar_l"][:3], batches["B1_mean4"]["global"]))
            self.assertTrue(torch.equal(batches["B2_raw4"]["polar_l"][:3], batches["B2_raw4"]["global"] * 0 + 25 / 255))
            self.assertTrue(torch.equal(batches["B2_raw4"]["polar_l"][3:], batches["B2_raw4"]["global"] * 0 + 75 / 255))
            self.assertTrue(torch.equal(batches["B5_one_pair"]["polar_l"], batches["B5_one_pair"]["polar_r"]))
            self.assertAlmostEqual(float(batches["B3_shuffle"]["polar_l"][:3].mean()), 125 / 255, places=6)

    def test_scene_balanced_plan_is_reproducible(self) -> None:
        dummy = Path("dummy.png")
        records = [
            Record("easy", scene, str(index), (dummy,) * 4, dummy, dummy, (dummy,) * 4)
            for index, scene in enumerate(("00", "00", "01"))
        ]
        first = make_scene_balanced_plan(records, steps=20, batch_size=1, seed=7)
        second = make_scene_balanced_plan(records, steps=20, batch_size=1, seed=7)
        third = make_scene_balanced_plan(records, steps=20, batch_size=1, seed=8)
        self.assertEqual(first, second)
        self.assertNotEqual(first, third)
        self.assertEqual(len(first), 20)


if __name__ == "__main__":
    unittest.main()
