import unittest

import numpy as np

from polrep.uncertainty import risk_coverage_summary


class UncertaintyTests(unittest.TestCase):
    def test_good_confidence_reduces_selective_risk(self) -> None:
        error = np.array([0.1, 0.2, 1.0, 2.0])
        confidence = -error
        result = risk_coverage_summary(error, confidence, coverages=(1.0, 0.5))
        self.assertLess(
            result["risk_at_coverage"]["0.50"],
            result["risk_at_coverage"]["1.00"],
        )
        self.assertGreater(result["spearman_confidence_negative_error"], 0.99)


if __name__ == "__main__":
    unittest.main()
