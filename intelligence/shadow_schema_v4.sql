PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS v4_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS v4_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_uuid TEXT NOT NULL UNIQUE,
    created_at_utc TEXT NOT NULL,
    information_cutoff_utc TEXT NOT NULL,
    source_batch_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    policy_sha256 TEXT NOT NULL,
    algorithm_sha256 TEXT NOT NULL,
    training_row_count INTEGER NOT NULL CHECK(training_row_count >= 500),
    selected_penalty REAL NOT NULL CHECK(selected_penalty IN (30.0,100.0,300.0,1000.0)),
    feature_variant TEXT NOT NULL CHECK(feature_variant='COMBINED'),
    scaler_json TEXT NOT NULL,
    coefficients_json TEXT NOT NULL,
    penalty_selection_json TEXT NOT NULL,
    event_count INTEGER NOT NULL CHECK(event_count >= 0),
    authorization TEXT NOT NULL CHECK(authorization='SHADOW_ONLY'),
    UNIQUE(source_batch_id,model_version)
);

CREATE TABLE IF NOT EXISTS v4_predictions (
    prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES v4_runs(run_id),
    prediction_uuid TEXT NOT NULL UNIQUE,
    created_at_utc TEXT NOT NULL,
    information_cutoff_utc TEXT NOT NULL,
    event_id TEXT NOT NULL,
    freeze_id TEXT NOT NULL,
    source_batch_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    league TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    source_o15 REAL NOT NULL CHECK(source_o15 BETWEEN 0 AND 1),
    model_o15 REAL NOT NULL CHECK(model_o15 BETWEEN 0 AND 1),
    over_odds REAL NOT NULL CHECK(over_odds > 1),
    under_odds REAL NOT NULL CHECK(under_odds > 1),
    candidate_outcome TEXT NOT NULL CHECK(candidate_outcome IN ('O1.5','U1.5')),
    candidate_probability REAL NOT NULL CHECK(candidate_probability BETWEEN 0 AND 1),
    candidate_odds REAL NOT NULL CHECK(candidate_odds > 1),
    candidate_ev REAL NOT NULL,
    candidate_rank INTEGER NOT NULL CHECK(candidate_rank >= 1),
    evidence_sha256 TEXT NOT NULL,
    result_known_at_prediction INTEGER NOT NULL CHECK(result_known_at_prediction=0),
    action TEXT NOT NULL CHECK(action='PASS'),
    settled INTEGER NOT NULL DEFAULT 0 CHECK(settled IN (0,1)),
    total_goals INTEGER,
    o15_correct INTEGER CHECK(o15_correct IN (0,1) OR o15_correct IS NULL),
    model_log_loss REAL,
    source_log_loss REAL,
    model_brier REAL,
    source_brier REAL,
    candidate_profit_at_1u REAL,
    settled_at_utc TEXT,
    UNIQUE(event_id,freeze_id,model_version)
);

CREATE TABLE IF NOT EXISTS v4_settlement_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id INTEGER NOT NULL UNIQUE REFERENCES v4_predictions(prediction_id),
    event_id TEXT NOT NULL,
    settled_at_utc TEXT NOT NULL,
    home_goals INTEGER NOT NULL,
    away_goals INTEGER NOT NULL,
    result_source TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_v4_predictions_settled ON v4_predictions(settled);
CREATE INDEX IF NOT EXISTS idx_v4_predictions_batch ON v4_predictions(source_batch_id);
CREATE INDEX IF NOT EXISTS idx_v4_predictions_league ON v4_predictions(league);
