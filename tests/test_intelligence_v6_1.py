import unittest

from intelligence.v6_1_selective_tournament import (
    Config, eligible, gate, pick_batch, wilson_lower,
)


class V61Tests(unittest.TestCase):
    def test_policy_gate_rejects_unprofitable_accuracy(self):
        item = {"selections": 500, "accuracy": .80, "wilson95Lower": .75,
                "roi": -.01, "positiveOuterFolds": 4,
                "foldsAtLeast70Percent": 5}
        self.assertFalse(gate(item))

    def test_wilson_lower_is_below_observed_accuracy(self):
        self.assertLess(wilson_lower(80, 100), .80)

    def test_market_allowlist(self):
        config = Config("O15_ONLY", 1.20, 3.0, 10)
        yes = {"market": "TOTALS", "line": "1.5", "selection": "OVER", "odds": 1.3}
        no = {"market": "TOTALS", "line": "2.5", "selection": "OVER", "odds": 1.6}
        self.assertTrue(eligible(yes, config))
        self.assertFalse(eligible(no, config))

    def test_one_selection_per_event(self):
        config = Config("SAFER_TOTALS", 1.10, 3.0, 10)
        event = {"eventId": "e1", "league": "England", "homeTeam": "A",
                 "awayTeam": "B", "kickoffUTC": "2026-01-01T00:00:00Z",
                 "sourceBatchId": "b1", "candidates": [
                    {"market": "TOTALS", "line": "1.5", "selection": "OVER",
                     "odds": 1.3, "sourceProbability": .75, "won": True},
                    {"market": "TOTALS", "line": "3.5", "selection": "UNDER",
                     "odds": 1.4, "sourceProbability": .70, "won": True}]}
        self.assertEqual(len(pick_batch([event], config, 10)), 1)


if __name__ == "__main__":
    unittest.main()
