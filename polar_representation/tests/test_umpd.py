import tempfile
from pathlib import Path
import unittest

import numpy as np
from PIL import Image

from scripts.audit_umpd import parse_main_record
from scripts.download_umpd import download_one
from scripts.prepare_umpd_cache import process


class UmpdTests(unittest.TestCase):
    def test_downloader_reuses_atomically_completed_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "complete.tiff"
            path.write_bytes(b"already complete")
            row = download_one("https://invalid.example/not-requested", path, 1)
            self.assertTrue(row["reused_existing"])
            self.assertEqual(row["bytes"], len(b"already complete"))

    def test_main_path_parser_keeps_condition_boundaries(self) -> None:
        root = Path("/dataset/UMPD")
        path = (
            root
            / "main_experiments"
            / "S19_MPol_electrode_D35cm"
            / "C06_NTU34p7_TargetRepositioned"
            / "S19_MPol_C06_NTU34p7_TargetRepositioned_DoFPraw.tiff"
        )
        row = parse_main_record(path, root)
        self.assertEqual(row["scene"], "S19")
        self.assertEqual(row["polarization_class"], "M")
        self.assertEqual(row["distance_cm"], 35)
        self.assertAlmostEqual(row["ntu"], 34.7)
        self.assertTrue(row["target_repositioned"])
        self.assertFalse(row["is_unmixed"])

    def test_cache_uses_audited_parity_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "dataset"
            cache = root / "cache"
            source = dataset / "main_experiments" / "scene" / "condition" / "raw.tiff"
            source.parent.mkdir(parents=True)
            raw = np.zeros((8, 8), dtype=np.uint8)
            raw[0::2, 0::2] = 90
            raw[0::2, 1::2] = 45
            raw[1::2, 0::2] = 135
            raw[1::2, 1::2] = 0
            Image.fromarray(raw).save(source)
            row = {
                "relative_path": str(source.relative_to(dataset)),
                "scene": "S01",
                "is_clear": False,
            }
            result = process(
                row,
                dataset_root=dataset,
                cache_root=cache,
                parity_mapping={"00": "090", "01": "045", "10": "135", "11": "000"},
            )
            with np.load(result["cache_path"]) as archive:
                angles = archive["angles"]
            self.assertEqual(tuple(angles.shape), (4, 4, 4))
            self.assertTrue(np.all(angles[0] == 0))
            self.assertTrue(np.all(angles[1] == 45))
            self.assertTrue(np.all(angles[2] == 90))
            self.assertTrue(np.all(angles[3] == 135))


if __name__ == "__main__":
    unittest.main()
