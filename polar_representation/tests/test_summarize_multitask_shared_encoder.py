import unittest

from scripts.summarize_multitask_shared_encoder import paired_difference, summary


class SummarizeMultitaskTests(unittest.TestCase):
    def test_summary_uses_population_standard_deviation(self) -> None:
        values = summary([1.0, 2.0, 3.0])
        self.assertEqual(values["mean"], 2.0)
        self.assertAlmostEqual(values["seed_population_std"], (2.0 / 3.0) ** 0.5)

    def test_paired_difference_respects_lower_is_better(self) -> None:
        candidate = [{"mae": 2.0}, {"mae": 4.0}, {"mae": 5.0}]
        control = [{"mae": 3.0}, {"mae": 3.0}, {"mae": 6.0}]
        result = paired_difference(
            candidate, control, "mae", lower_is_better=True
        )
        self.assertEqual(result["values"], [-1.0, 1.0, -1.0])
        self.assertEqual(result["improved_seeds"], 2)
        self.assertFalse(result["all_seeds_improved"])


if __name__ == "__main__":
    unittest.main()
