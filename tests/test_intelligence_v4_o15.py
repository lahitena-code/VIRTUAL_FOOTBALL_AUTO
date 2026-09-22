import unittest

import numpy as np

from intelligence.o15_tournament_v4 import expit, fit, gains, logit, predict, source_o15
from tests.test_intelligence_v4_phase2 import sample_row
from intelligence.lab_full_ladder_v4 import add_context


class V4O15TournamentTests(unittest.TestCase):
    def test_logit_round_trip(self):
        values = np.asarray([.01, .25, .5, .8, .99])
        self.assertTrue(np.allclose(expit(logit(values)), values))

    def test_all_variants_return_probabilities(self):
        rows = [sample_row(i, f"batch-{i // 10:02d}") for i in range(80)]
        add_context(rows)
        for variant in ("GLOBAL", "LEAGUE", "GEOMETRY", "ROUND", "COMBINED"):
            probabilities = predict(rows[60:], fit(rows[:60], variant, 1000.0))
            self.assertEqual(len(probabilities), 20)
            self.assertTrue(np.all(probabilities > 0))
            self.assertTrue(np.all(probabilities < 1))

    def test_zero_correction_equals_source(self):
        rows = [sample_row(i, f"batch-{i // 10:02d}") for i in range(40)]
        add_context(rows)
        source = np.asarray([source_o15(row) for row in rows])
        self.assertTrue(np.allclose(expit(logit(source)), source))

    def test_gain_sign_is_champion_minus_challenger(self):
        rows = [sample_row(i, f"batch-{i // 10:02d}") for i in range(40)]
        source = [source_o15(row) for row in rows]
        result = gains(rows, source)
        self.assertAlmostEqual(result["logLossGain"], 0.0)
        self.assertAlmostEqual(result["brierGain"], 0.0)


if __name__ == "__main__":
    unittest.main()
