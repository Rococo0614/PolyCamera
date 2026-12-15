import json
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from polrep.dehaze_synthetic import synthesize_polarized_haze
from polrep.polar_input import PolarInputAdapter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_shared_encoder_k1 as k1
import summarize_shared_encoder_k1 as summary


class SharedEncoderK1Tests(unittest.TestCase):
    def test_raw3_reprojects_without_inventing_a_fourth_analyzer(self):
        clear = np.full((12, 16, 3), 0.3, dtype=np.float32)
        sample = synthesize_polarized_haze(
            clear, np.full((12, 16), 23), np.full((12, 16), 0.5),
            seed=20261220, noise_fraction=0,
        )
        measured = torch.from_numpy(sample.analyzer_images).permute(0, 3, 1, 2)[None]
        display = torch.from_numpy(sample.intensity).permute(2, 0, 1)[None]
        observation = PolarInputAdapter().from_analyzers(
            measured, angles_deg=(0, 45, 90), appearance=display,
        )
        self.assertEqual(observation.analyzers.values.shape[1], 3)
        self.assertEqual(observation.native_channels, 3)
        torch.testing.assert_close(observation.analyzers.project(observation.stokes), measured,
                                   atol=1e-6, rtol=1e-6)
        torch.testing.assert_close(observation.appearance, measured[:, 0] + measured[:, 2])
        torch.testing.assert_close(observation.intensity, 0.5 * display, atol=1e-6, rtol=1e-6)

    def test_restoration_metrics_weight_groups_equally(self):
        rows = [
            {"group": group, "psnr": psnr, "ssim": ssim, "input_psnr": 5.0,
             "input_ssim": 0.2}
            for group, psnr, ssim in (("a", 10.0, 0.4), ("a", 10.0, 0.4), ("b", 40.0, 0.9))
        ]
        metrics = k1.summarize_restoration(rows)
        self.assertEqual(metrics["samples"], 3)
        self.assertEqual(metrics["groups"], 2)
        self.assertAlmostEqual(metrics["sample_macro_psnr"], 20.0)
        self.assertAlmostEqual(metrics["group_macro_psnr"], 25.0)
        self.assertAlmostEqual(metrics["group_macro_ssim"], 0.65)

    def test_umpd_checkpoint_requires_clean_preservation(self):
        spec = {"validation": {"clean_minimum_psnr": 30.0}}
        primary = {"group_macro_psnr": 40.0, "group_macro_ssim": 0.9}
        for clean_psnr, eligible in ((29.999, False), (30.0, True), (35.0, True)):
            with self.subTest(clean_psnr=clean_psnr):
                score, secondary, actual = k1.checkpoint_score(
                    "umpd", {"primary": primary, "clean": {"group_macro_psnr": clean_psnr}}, spec,
                )
                self.assertEqual((score, secondary), (40.0, 0.9))
                self.assertEqual(actual, eligible)
        self.assertFalse(k1.checkpoint_score("umpd", {"primary": primary, "clean": None}, spec)[2])

    def test_paired_sampling_is_independent_of_model_rng(self):
        training = {"steps": 11, "batch_size": 8, "clean_sampling_probability": 0.35}
        task_records = {
            "sfpuel": [k1.Record("00001_a", "00001"), k1.Record("00001_b", "00001"),
                       k1.Record("00002_a", "00002")],
            "cityscapes": [k1.Record("train/a/a_000001_000001", "a"),
                           k1.Record("train/a/a_000001_000002", "a"),
                           k1.Record("train/b/b_000001_000001", "b")],
            "umpd": [k1.Record("S01/clear", "S01", is_clean=True),
                     k1.Record("S01/a", "S01"), k1.Record("S01/b", "S01"),
                     k1.Record("S03/clear", "S03", is_clean=True), k1.Record("S03/a", "S03")],
        }
        for task, records in task_records.items():
            with self.subTest(task=task):
                random.seed(1)
                np.random.seed(1)
                torch.manual_seed(1)
                first = k1.training_plan(task, records, training, 20261202)
                random.seed(999)
                np.random.seed(999)
                torch.manual_seed(999)
                second = k1.training_plan(task, records, training, 20261202)
                self.assertEqual(first, second)
                self.assertEqual(len(first), 88)
                self.assertNotEqual(first, k1.training_plan(task, records, training, 20261203))

    def test_dataset_paths_reject_traversal_and_symlink_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            data.mkdir()
            self.assertEqual(k1.safe_child(data, "scene/sample.npz"), data / "scene/sample.npz")
            invalid = ["../sample.npz", "/sample.npz", "scene/../../sample.npz", "scene\\sample.npz"]
            try:
                (data / "escape").symlink_to(root, target_is_directory=True)
            except OSError:
                pass
            else:
                invalid.append("escape/sample.npz")
            for relative in invalid:
                with self.subTest(relative=relative), self.assertRaises(ValueError):
                    k1.safe_child(data, relative)

    def test_frozen_split_rejects_sample_and_group_overlap_before_image_io(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            split_path = root / "split.json"
            for development_id in ("00001_a", "00001_b"):
                with self.subTest(development_id=development_id):
                    split_path.write_text(json.dumps({"fit": ["00001_a"],
                                                      "development": [development_id]}), encoding="utf-8")
                    spec = {"split": "split.json", "split_sha256": k1.sha256(split_path),
                            "root": str(root), "fit_samples": 1, "development_samples": 1}
                    with patch.object(k1, "REPO_ROOT", root), self.assertRaises(ValueError):
                        k1.frozen_records("sfpuel", spec)

    def test_pair_audit_requires_the_same_visual_backbone(self):
        reference = {
            "seed": 1,
            "audit": {"initial_head_sha256": "head", "backbone_sha256": "backbone"},
            "training": {"plan_sha256": "plan"},
            "parameters": {"head": {"total": 10, "trainable": 10}},
        }
        paired = json.loads(json.dumps(reference))
        summary.verify_pair_identity(reference, paired)
        paired["audit"]["backbone_sha256"] = "different"
        with self.assertRaises(ValueError):
            summary.verify_pair_identity(reference, paired)

    def test_code_hash_manifest_covers_runtime_dependencies(self):
        self.assertEqual(
            set(k1.code_hashes()),
            {
                "runner", "package_init", "geometry", "measurement", "physics", "analytic_sfp",
                "synthetic_generator", "audit_helpers", "restoration_head", "encoder", "input",
                "set_frontend", "constraints", "normal_head",
            },
        )

    def test_repository_text_hash_is_line_ending_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lf, crlf = root / "lf.json", root / "crlf.json"
            lf.write_bytes(b'{\n  "value": 1\n}\n')
            crlf.write_bytes(b'{\r\n  "value": 1\r\n}\r\n')
            self.assertEqual(k1.text_sha256(lf), k1.text_sha256(crlf))


if __name__ == "__main__":
    unittest.main()
