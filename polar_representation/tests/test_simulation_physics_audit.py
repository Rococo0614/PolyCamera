import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import summarize_simulation_physics_ablation as summary


class SimulationPhysicsAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config, _ = summary.load_protocol(summary.DEFAULT_CONFIG)

    def fixture(self, root):
        config, training = self.config, dict(self.config["training"])
        seed = config["paired_seeds"][0]
        fit = [summary.Record("geometry/fit/000000", "plane")]
        development = [summary.Record("geometry/development/000000", "plane")]
        history = []
        for step, error in zip(training["validation_steps"], (5.0, 4.0, 3.0, 4.0)):
            rows = [{"sample_id": development[0].identifier, "group": "plane", "is_clean": False,
                     "mae": error, "rmse": error + 1, "curl_abs": 0.1,
                     "probe_noise_normalized_rms": 2.0}]
            history.append({"step": step, "development": {"primary": summary.summarize_rows(rows),
                                                          "clean": None, "data_sha256": "d" * 64}})
        checkpoint = root / "best.pt"
        checkpoint.write_bytes(b"checkpoint hash fixture")
        hashes, config_hash = {"runner": "b" * 64}, "c" * 64
        batch_hashes = ["a" * 64] * training["steps"]
        chosen = history[2]
        score, secondary, eligible = summary.selection("geometry", chosen["development"], config)
        result = {
            "task": "geometry", "mode": "task_only", "seed": seed,
            "kind": "paired calibrated-simulation training", "protocol": config["protocol"],
            "config_sha256": config_hash, "code_sha256": hashes,
            "training": {**training,
                         "plan_sha256": summary.plan_sha256(summary.make_plan("geometry", fit, config, seed, training)),
                         "batch_data_hashes": batch_hashes,
                         "observed_data_sha256": hashlib.sha256("".join(batch_hashes).encode()).hexdigest(),
                         "mean_loss_components": {"task": 0.1}},
            "weights": {**config["modes"]["task_only"], "task_specific_coefficient": config["tasks"]["geometry"]["integrability_weight"]},
            "data": {"fit_instances": 1, "development_instances": 1,
                     "development_ids": [record.identifier for record in development],
                     "development_plan_sha256": summary.plan_sha256(summary.make_plan("geometry", development, config, seed, None)),
                     "public_test_accessed": False, "calibrated_synthetic_observations": True},
            "audit": {"backbone_unchanged": True, "backbone_gradients_absent": True,
                      "finite_clipped_gradients": True, "frontend_nonzero_gradients": True,
                      "frontend_updated": True, "physical_probe_nonzero_gradients": [True] * 4,
                      "physical_probe_updated": [True] * 4},
            "history": history,
            "selected_checkpoint": {"step": chosen["step"], "score": score, "secondary": secondary,
                                    "eligible": eligible, "path": str(checkpoint), "sha256": summary.sha256(checkpoint),
                                    "development": summary.compact_metrics(chosen["development"])},
        }
        return result, fit, development, training, config_hash, hashes

    def test_full_audit_replays_selection_and_rejects_false_provenance(self):
        with tempfile.TemporaryDirectory(dir="/tmp/bluecode") as directory:
            root = Path(directory)
            result, fit, development, training, config_hash, hashes = self.fixture(root)
            path = root / "result.json"

            def audit(value):
                path.write_text(json.dumps(value), encoding="utf-8")
                return summary.audit_run(path, "geometry", "task_only", result["seed"], self.config,
                                         config_hash, hashes, fit, development, training)

            self.assertEqual(audit(result)["selected_checkpoint"]["step"], 600)
            for fault in ("partial_budget", "aggregate", "selection", "smoke", "checkpoint"):
                altered = copy.deepcopy(result)
                if fault == "partial_budget":
                    altered["training"]["batch_data_hashes"].pop()
                elif fault == "aggregate":
                    altered["history"][0]["development"]["primary"]["instance_macro_mae"] = 0
                elif fault == "selection":
                    altered["selected_checkpoint"]["step"] = 800
                elif fault == "smoke":
                    altered["kind"] = "execution smoke only"
                else:
                    altered["selected_checkpoint"]["sha256"] = "f" * 64
                with self.subTest(fault=fault), self.assertRaises(ValueError):
                    audit(altered)

    def test_pair_audit_checks_actual_observations_and_full_initialization(self):
        reference = {
            "seed": 1, "parameters": {"encoder": {"total": 100}, "head": {"total": 10}},
            "training": {"plan_sha256": "plan", "batch_data_hashes": ["actual"], "observed_data_sha256": "actual"},
            "data": {"development_plan_sha256": "development"},
            "audit": {"initial_model_sha256": "model", "initial_head_sha256": "head", "backbone_sha256": "backbone"},
            "history": [{"step": 800, "development": {"data_sha256": "development", "primary": {"group_macro_input_psnr": 10},
                                                       "clean": None}}],
        }
        runs = {mode: [copy.deepcopy(reference)] for mode in summary.MODES}
        summary.verify_pairs(runs)
        for fault in ("actual_data", "initialization", "development"):
            altered = copy.deepcopy(runs)
            other = altered[summary.MODES[-1]][0]
            if fault == "actual_data":
                other["training"]["batch_data_hashes"] = ["different"]
            elif fault == "initialization":
                other["audit"]["initial_model_sha256"] = "different"
            else:
                other["history"][0]["development"]["data_sha256"] = "different"
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                summary.verify_pairs(altered)

    def test_ineligible_diagnostics_cannot_be_counted_as_quality_wins(self):
        def result(mode, psnr, probe, formation):
            metrics = {"primary": {"group_macro_psnr": psnr, "group_macro_ssim": 0.8,
                                   "group_macro_probe_noise_normalized_rms": probe,
                                   "group_macro_formation_noise_normalized_rms": formation},
                       "clean": {"group_macro_psnr": 29.0, "group_macro_ssim": 0.9}}
            return {"mode": mode, "seed": 1,
                    "selected_checkpoint": {"eligible": False, "development": metrics},
                    "history": [{"development": metrics}]}

        paired = summary.paired_comparison("dehaze", [result("task_only", 20, 4, 3)],
                                           [result("measurement_noise_task", 21, 2, 4)], self.config)
        self.assertEqual(paired["eligible_pairs"], 0)
        self.assertEqual(paired["quality_improved_pairs"], 0)
        self.assertEqual(paired["probe_residual_reduced_pairs"], 1)
        self.assertEqual(paired["task_physical_residual_reduced_pairs"], 0)
        self.assertEqual(paired["all_pair_deltas_including_diagnostics"]["psnr"]["mean"], 1)
        self.assertIsNone(paired["eligible_quality_pair_deltas"]["psnr"])


if __name__ == "__main__":
    unittest.main()
