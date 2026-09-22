import unittest

import numpy as np

from intelligence.lab_full_ladder_v4 import (
    add_context, fit_model, make_outer_folds, over_probabilities, predict,
)


def sample_row(number, batch, league="Germany"):
    probabilities = np.asarray([.03, .10, .18, .22, .18, .12, .07, .04, .025, .01, .005])
    row = {
        "event_id": f"event-{number}", "source_batch_id": batch,
        "kickoff_utc": f"2026-01-{1 + number // 24:02d}T{number % 24:02d}:00:00Z",
        "captured_at_utc": "2025-12-31T00:00:00Z",
        "observed_at_utc": "2026-02-01T00:00:00Z",
        "verified_at_utc": "2026-02-01T00:00:00Z",
        "league_key": league[:3].upper(), "league": league,
        "total_goals": number % 8,
        "source_expected_goals_capped": float(sum(i*p for i, p in enumerate(probabilities))),
    }
    for i, probability in enumerate(probabilities):
        row[f"source_p_total_{i if i < 10 else '10_plus'}"] = float(probability)
    return row


class V4Phase2Tests(unittest.TestCase):
    def test_distribution_produces_monotone_ladder(self):
        buckets = np.asarray([[.1, .1, .2, .2, .15, .1, .05, .04, .03, .02, .01]])
        over = over_probabilities(buckets)
        self.assertEqual(over.shape, (1, 10))
        self.assertTrue(np.all(np.diff(over[0]) <= 1e-12))

    def test_grouped_folds_have_no_batch_overlap(self):
        rows = [sample_row(i, f"batch-{i // 10:02d}") for i in range(100)]
        folds = make_outer_folds(rows, minimum_training_rows=40, requested_folds=3)
        self.assertTrue(folds)
        for train, test in folds:
            self.assertFalse({x["source_batch_id"] for x in train} &
                             {x["source_batch_id"] for x in test})

    def test_anchored_model_returns_coherent_probabilities(self):
        rows = [sample_row(i, f"batch-{i // 10:02d}") for i in range(80)]
        add_context(rows)
        probabilities = predict(rows[60:], fit_model(rows[:60], penalty=10.0))
        self.assertEqual(probabilities.shape, (20, 11))
        self.assertTrue(np.all(probabilities >= 0.0))
        self.assertTrue(np.allclose(probabilities.sum(axis=1), 1.0))


if __name__ == "__main__":
    unittest.main()
