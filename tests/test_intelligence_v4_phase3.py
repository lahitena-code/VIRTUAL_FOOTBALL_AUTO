import json
import sqlite3
import unittest

from intelligence.build_dataset_v4 import POLICY_PATH
from intelligence.v4_shadow_core import (
    MODEL_VERSION, SHADOW_SCHEMA, load_phase3_policy, targets_to_rows,
)


def target():
    probabilities = [.97,.87,.69,.47,.29,.17,.10,.06,.03,.01]
    value = {
        "event_id":"event-1", "freeze_id":"freeze-1", "source_batch_id":"batch-1",
        "captured_at_utc":"2026-09-18T10:00:00Z", "kickoff_utc":"2026-09-18T10:05:00Z",
        "league_key":"GER", "league":"Germany", "home":"HOME", "away":"AWAY",
    }
    for index, probability in enumerate(probabilities):
        code = 5 + index*10
        value[f"p_o{code:02d}"] = probability
        value[f"p_u{code:02d}"] = 1-probability
        value[f"odds_o{code:02d}"] = 1.5 + index
        value[f"odds_u{code:02d}"] = 1.01 if index > 6 else 2.0
    return value


class V4Phase3Tests(unittest.TestCase):
    def test_phase3_policy_is_pass_only(self):
        policy=load_phase3_policy(); phase3=policy["developmentRules"]["phase3ProspectiveShadow"]
        self.assertEqual(phase3["modelVersion"],MODEL_VERSION)
        self.assertEqual(phase3["authorizedAction"],"PASS")
        self.assertFalse(phase3["automaticPromotion"])

    def test_shadow_schema_contract(self):
        connection=sqlite3.connect(":memory:")
        connection.executescript(SHADOW_SCHEMA.read_text(encoding="utf-8"))
        tables={row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"v4_runs","v4_predictions","v4_settlement_audit"}.issubset(tables))
        connection.close()

    def test_target_full_ladder_conversion(self):
        rows=targets_to_rows([target()])
        self.assertEqual(len(rows),1)
        self.assertAlmostEqual(rows[0]["source_over_1_5"],.87)
        total=sum(rows[0][f"source_p_total_{i}"] for i in range(10))
        total += rows[0]["source_p_total_10_plus"]
        self.assertAlmostEqual(total,1.0)

    def test_policy_json_remains_valid(self):
        self.assertIsInstance(json.loads(POLICY_PATH.read_text()),dict)


if __name__ == "__main__":
    unittest.main()
