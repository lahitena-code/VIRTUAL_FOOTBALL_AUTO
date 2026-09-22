PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS v5_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v5_runs(
 run_id INTEGER PRIMARY KEY AUTOINCREMENT,run_uuid TEXT NOT NULL UNIQUE,created_at_utc TEXT NOT NULL,
 information_cutoff_utc TEXT NOT NULL,source_batch_id TEXT NOT NULL,model_version TEXT NOT NULL,
 policy_sha256 TEXT NOT NULL,algorithm_sha256 TEXT NOT NULL,training_row_count INTEGER NOT NULL CHECK(training_row_count>=500),
 selection_mode TEXT NOT NULL CHECK(selection_mode IN ('SOURCE_FALLBACK','GLOBAL_CORRECTION')),
 selected_penalty REAL,correction_cap REAL NOT NULL CHECK(correction_cap>=0 AND correction_cap<=0.005),
 selection_audit_json TEXT NOT NULL,event_count INTEGER NOT NULL CHECK(event_count>=0),
 authorization TEXT NOT NULL CHECK(authorization='SHADOW_ONLY'),UNIQUE(source_batch_id,model_version));
CREATE TABLE IF NOT EXISTS v5_predictions(
 prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,run_id INTEGER NOT NULL REFERENCES v5_runs(run_id),
 prediction_uuid TEXT NOT NULL UNIQUE,created_at_utc TEXT NOT NULL,information_cutoff_utc TEXT NOT NULL,
 event_id TEXT NOT NULL,freeze_id TEXT NOT NULL,source_batch_id TEXT NOT NULL,model_version TEXT NOT NULL,
 league TEXT NOT NULL,kickoff_utc TEXT NOT NULL,home_team TEXT NOT NULL,away_team TEXT NOT NULL,
 selection_mode TEXT NOT NULL,source_o15 REAL NOT NULL CHECK(source_o15 BETWEEN 0 AND 1),
 model_o15 REAL NOT NULL CHECK(model_o15 BETWEEN 0 AND 1),correction REAL NOT NULL CHECK(correction BETWEEN -0.005000001 AND 0.005000001),
 over_odds REAL NOT NULL CHECK(over_odds>1),under_odds REAL NOT NULL CHECK(under_odds>1),
 result_known_at_prediction INTEGER NOT NULL CHECK(result_known_at_prediction=0),action TEXT NOT NULL CHECK(action='PASS'),
 settled INTEGER NOT NULL DEFAULT 0 CHECK(settled IN(0,1)),total_goals INTEGER,o15_correct INTEGER,
 model_log_loss REAL,source_log_loss REAL,model_brier REAL,source_brier REAL,settled_at_utc TEXT,
 UNIQUE(event_id,freeze_id,model_version));
CREATE TABLE IF NOT EXISTS v5_settlement_audit(audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
 prediction_id INTEGER NOT NULL UNIQUE REFERENCES v5_predictions(prediction_id),event_id TEXT NOT NULL,
 settled_at_utc TEXT NOT NULL,home_goals INTEGER NOT NULL,away_goals INTEGER NOT NULL,result_source TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_v5_predictions_settled ON v5_predictions(settled);
CREATE INDEX IF NOT EXISTS idx_v5_predictions_batch ON v5_predictions(source_batch_id);
