import json
import unittest

from intelligence.v4_core import (
    FULL_TOTAL_LINES,
    LadderValidationError,
    devig_two_way,
    expected_goals_from_buckets,
    goal_buckets_from_over_ladder,
    is_executable_odds_pair,
)
from intelligence.build_dataset_v4 import POLICY_PATH, load_policy, make_dataset


class V4FullLadderTests(unittest.TestCase):
    def setUp(self):
        self.over = {
            0.5: 0.90,
            1.5: 0.75,
            2.5: 0.55,
            3.5: 0.35,
            4.5: 0.20,
            5.5: 0.10,
            6.5: 0.05,
            7.5: 0.02,
            8.5: 0.01,
            9.5: 0.005,
        }

    def test_full_ladder_contract(self):
        self.assertEqual(FULL_TOTAL_LINES[0], 0.5)
        self.assertEqual(FULL_TOTAL_LINES[-1], 9.5)
        self.assertEqual(len(FULL_TOTAL_LINES), 10)

    def test_goal_buckets_are_coherent(self):
        buckets = goal_buckets_from_over_ladder(self.over)
        self.assertAlmostEqual(sum(buckets.values()), 1.0, places=12)
        self.assertTrue(all(value >= 0.0 for value in buckets.values()))
        self.assertAlmostEqual(buckets["0"], 0.10)
        self.assertAlmostEqual(buckets["1"], 0.15)
        self.assertAlmostEqual(buckets["2"], 0.20)
        self.assertAlmostEqual(buckets["10+"], 0.005)
        self.assertGreater(expected_goals_from_buckets(buckets), 0.0)

    def test_non_monotone_ladder_is_rejected(self):
        invalid = dict(self.over)
        invalid[3.5] = 0.60
        with self.assertRaises(LadderValidationError):
            goal_buckets_from_over_ladder(invalid)

    def test_missing_line_is_rejected(self):
        invalid = dict(self.over)
        del invalid[5.5]
        with self.assertRaises(LadderValidationError):
            goal_buckets_from_over_ladder(invalid)

    def test_two_way_devig(self):
        result = devig_two_way(1.92, 1.93)
        self.assertAlmostEqual(result["over"] + result["under"], 1.0)
        self.assertGreater(result["overround"], 0.0)

    def test_display_floor_is_not_executable(self):
        self.assertFalse(is_executable_odds_pair(25.0, 1.0))
        self.assertTrue(is_executable_odds_pair(7.79, 1.10))
        with self.assertRaises(LadderValidationError):
            devig_two_way(25.0, 1.0)

    def test_source_ladder_survives_extreme_price_placeholders(self):
        quotes = {}
        for line, probability in self.over.items():
            under_odds = 1.0 if line >= 8.5 else 2.0
            quotes[line] = {
                "OVER": {
                    "odds": 2.0,
                    "source_probability": probability,
                },
                "UNDER": {
                    "odds": under_odds,
                    "source_probability": 1.0 - probability,
                },
            }

        events = {
            "event-1": {
                "event_id": "event-1",
                "freeze_id": "freeze-1",
                "source_batch_id": "batch-1",
                "captured_at_utc": "2026-09-18T10:00:00Z",
                "kickoff_utc": "2026-09-18T10:10:00Z",
                "league_key": "GER",
                "league": "Germany",
                "home_team": "HOME",
                "away_team": "AWAY",
                "observed_at_utc": "2026-09-18T10:20:00Z",
                "verified_at_utc": "2026-09-18T10:20:00Z",
                "home_goals": 2,
                "away_goals": 1,
                "quotes": quotes,
            }
        }

        rows, audit = make_dataset(events)
        self.assertEqual(len(rows), 1)
        self.assertEqual(audit["acceptedSourceProbabilityLadderEvents"], 1)
        self.assertEqual(audit["fullyExecutableOddsLadderEvents"], 0)
        self.assertEqual(audit["coreExecutableOddsEvents"], 1)
        self.assertEqual(audit["nonExecutablePlaceholderQuotes"], 2)
        self.assertEqual(rows[0]["odds_pair_executable_8_5"], 0)
        self.assertIsNone(rows[0]["devig_over_8_5"])

    def test_development_policy_cannot_authorize_play(self):
        policy = load_policy()
        raw = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        self.assertEqual(policy, raw)
        self.assertEqual(policy["authorization"], "SHADOW_ONLY")
        self.assertEqual(policy["decisionAuthorization"], "PASS_ONLY")
        self.assertFalse(policy["automaticPromotion"])
        self.assertFalse(policy["selfImprovementContract"]["mayPlaceBets"])
        self.assertFalse(policy["selfImprovementContract"]["mayPromoteItself"])
        self.assertFalse(
            policy["developmentRules"]["decimalOddsEqualToOneAreExecutable"]
        )


if __name__ == "__main__":
    unittest.main()
