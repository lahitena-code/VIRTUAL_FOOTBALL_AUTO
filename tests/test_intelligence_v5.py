import unittest

import numpy as np

from intelligence.v5_champion_tournament import (
    design, gains, predict, select_model, source_o15,
)
from tests.test_intelligence_v4_phase2 import sample_row


class V5ChampionTournamentTests(unittest.TestCase):
    def rows(self, n=400):
        rows = [sample_row(i, f"batch-{i // 20:02d}",
                           ("England", "France", "Germany", "Italy", "Spain")[i % 5])
                for i in range(n)]
        for i, row in enumerate(rows):
            row["captured_at_utc"] = row["kickoff_utc"]
            row["observed_at_utc"] = "2025-12-30T00:00:00Z"
            row["verified_at_utc"] = "2025-12-30T00:00:00Z"
            row["source_over_1_5"] = .55 + .001*(i % 50)
        return rows

    def test_source_is_explicit_fallback(self):
        choice, audit = select_model(self.rows(100), "ADAPTIVE_SAFE")
        self.assertEqual(choice["selected"], "SOURCE")
        self.assertIn("SOURCE", audit["status"])

    def test_probability_correction_is_capped(self):
        rows = self.rows()
        model = {"variant": "GLOBAL", "penalty": 1.0,
                 "beta": np.asarray([10.0, 10.0]),
                 "scaler": design(rows, "GLOBAL")[1]}
        source = np.asarray([source_o15(row) for row in rows])
        probabilities = predict(rows, model, .01)
        self.assertTrue(np.all(np.abs(probabilities-source) <= .0100000001))

    def test_gain_sign_is_champion_minus_challenger(self):
        rows = self.rows(20)
        source = np.asarray([source_o15(row) for row in rows])
        result = gains(rows, source)
        self.assertAlmostEqual(result["logLossGain"], 0.0)
        self.assertAlmostEqual(result["brierGain"], 0.0)

    def test_policy_is_pass_only(self):
        import json
        from intelligence.v5_champion_tournament import POLICY_PATH
        policy = json.loads(POLICY_PATH.read_text())
        self.assertEqual(policy["decisionAuthorization"], "PASS_ONLY")
        self.assertFalse(policy["automaticPromotion"])


if __name__ == "__main__":
    unittest.main()
