import json,sqlite3,unittest
import numpy as np
from intelligence.v5_stability_core import SHADOW_SCHEMA,MODEL_VERSION,POLICY_PATH,predict_rows,stable_selection
from tests.test_intelligence_v4_phase2 import sample_row
class V51Tests(unittest.TestCase):
 def rows(self,n):
  xs=[sample_row(i,f"batch-{i//20:02d}") for i in range(n)]
  for i,r in enumerate(xs):r["source_over_1_5"]=.65;r["observed_at_utc"]="2025-01-01T00:00:00Z";r["verified_at_utc"]="2025-01-01T00:00:00Z"
  return xs
 def test_policy_is_pass_only(self):
  p=json.loads(POLICY_PATH.read_text());self.assertEqual(p["phase2ProspectiveShadow"]["authorizedAction"],"PASS");self.assertFalse(p["phase2ProspectiveShadow"]["automaticPromotion"])
 def test_schema(self):
  c=sqlite3.connect(":memory:");c.executescript(SHADOW_SCHEMA.read_text());tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")};self.assertTrue({"v5_runs","v5_predictions","v5_settlement_audit"}<=tables)
 def test_insufficient_history_falls_back(self):self.assertEqual(stable_selection(self.rows(100))[0]["selected"],"SOURCE_FALLBACK")
 def test_fallback_equals_source(self):
  rows=self.rows(3);p=predict_rows(rows,None,{"selected":"SOURCE_FALLBACK","cap":0});self.assertTrue(np.allclose(p,.65))
if __name__=="__main__":unittest.main()
