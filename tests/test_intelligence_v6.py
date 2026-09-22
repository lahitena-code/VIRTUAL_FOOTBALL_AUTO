import sqlite3
import unittest

import numpy as np

from intelligence.v6_multimarket_tournament import (
    OUTCOMES,
    batch_bootstrap,
    load_1x2,
    load_policy,
    normalize_outcome,
    predict_multiclass,
    softmax,
    temporal_train,
)


class V6Tests(unittest.TestCase):
    def test_outcome_normalization(self):
        self.assertEqual(normalize_outcome("1"), "HOME")
        self.assertEqual(normalize_outcome("Draw"), "DRAW")
        self.assertEqual(normalize_outcome("2"), "AWAY")
        self.assertIsNone(normalize_outcome("UNKNOWN"))

    def test_softmax_is_coherent(self):
        probabilities = softmax(np.asarray([[1.0, 2.0, 3.0], [-5.0, 0.0, 5.0]]))
        self.assertTrue(np.all(probabilities > 0))
        self.assertTrue(np.allclose(probabilities.sum(axis=1), 1.0))

    def test_multiclass_zero_correction_equals_source(self):
        row = {"source_1x2": [.5, .3, .2]}
        model = {"variant": "GLOBAL", "beta": np.zeros((3, 1)),
                 "scaler": {"mean": [], "scale": []}}
        prediction = predict_multiclass([row], model, .01)[0]
        self.assertTrue(np.allclose(prediction, row["source_1x2"]))

    def test_1x2_loader_normalizes_complete_market(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE canonical_similarity_freezes(event_id TEXT,freeze_id TEXT);
            CREATE TABLE market_quotes(freeze_id TEXT,market_code TEXT,outcome_name TEXT,
              outcome_code TEXT,odds_decimal REAL,source_probability REAL,raw_implied_prob REAL);
            INSERT INTO canonical_similarity_freezes VALUES('E','F');
            INSERT INTO market_quotes VALUES
              ('F','1X2','Home','1',2.0,.50,.50),
              ('F','1X2','Draw','X',4.0,.25,.25),
              ('F','1X2','Away','2',4.0,.25,.25);
        """)
        result = load_1x2(connection)
        self.assertEqual(set(result["E"]["probabilities"]), set(OUTCOMES))
        self.assertAlmostEqual(sum(result["E"]["probabilities"].values()), 1.0)

    def test_bootstrap_resamples_batches(self):
        records = [
            {"batch": "A", "sourceLL": 1.0, "modelLL": .9,
             "sourceBR": .6, "modelBR": .5},
            {"batch": "B", "sourceLL": 1.1, "modelLL": 1.0,
             "sourceBR": .7, "modelBR": .6},
        ]
        result = batch_bootstrap(records, 20, seed=7)
        self.assertEqual(result["unit"], "SOURCE_BATCH")
        self.assertGreater(result["logLossGain95CI"][0], 0)

    def test_policy_is_read_only_pass_only(self):
        policy = load_policy()
        self.assertEqual(policy["lifecycle"], "RESEARCH_ONLY")
        self.assertEqual(policy["decisionAuthorization"], "PASS_ONLY")
        self.assertEqual(policy["mainDatabaseAccess"], "READ_ONLY")
        self.assertFalse(policy["automaticPromotion"])
        self.assertFalse(policy["automaticStaking"])

    def test_temporal_training_excludes_unavailable_result(self):
        early = {"captured_at_utc": "2026-09-19T10:00:00Z",
                 "kickoff_utc": "2026-09-19T10:10:00Z",
                 "observed_at_utc": "2026-09-19T10:20:00Z",
                 "verified_at_utc": "2026-09-19T10:21:00Z"}
        late_result = {"captured_at_utc": "2026-09-19T09:00:00Z",
                       "kickoff_utc": "2026-09-19T09:10:00Z",
                       "observed_at_utc": "2026-09-19T12:00:00Z",
                       "verified_at_utc": "2026-09-19T12:01:00Z"}
        test = [{"captured_at_utc": "2026-09-19T11:00:00Z"}]
        training, _ = temporal_train([early, late_result], test)
        self.assertEqual(training, [early])


if __name__ == "__main__":
    unittest.main()
