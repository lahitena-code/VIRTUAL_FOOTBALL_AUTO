PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS v2_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS v2_predictions (
    prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_uuid TEXT NOT NULL UNIQUE,
    created_at_utc TEXT NOT NULL,
    information_cutoff_utc TEXT NOT NULL,
    event_id TEXT NOT NULL,
    freeze_id TEXT NOT NULL,
    source_batch_id TEXT NOT NULL,
    league TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    model_version TEXT NOT NULL,
    model_sha256 TEXT NOT NULL,
    evidence_state_sha256 TEXT NOT NULL,
    result_known_at_prediction INTEGER NOT NULL CHECK(result_known_at_prediction=0),
    authorization TEXT NOT NULL CHECK(authorization='SHADOW_ONLY'),
    settled INTEGER NOT NULL DEFAULT 0 CHECK(settled IN (0,1)),
    actual_home_goals INTEGER,
    actual_away_goals INTEGER,
    settled_at_utc TEXT,
    UNIQUE(event_id,freeze_id,model_version)
);

CREATE TABLE IF NOT EXISTS v2_market_predictions (
    prediction_id INTEGER NOT NULL,
    market TEXT NOT NULL,
    outcome TEXT NOT NULL,
    probability REAL NOT NULL CHECK(probability>=0 AND probability<=1),
    bookmaker_probability REAL,
    odds_decimal REAL,
    expected_value REAL,
    correct INTEGER CHECK(correct IN (0,1) OR correct IS NULL),
    log_loss REAL,
    brier REAL,
    PRIMARY KEY(prediction_id,market,outcome),
    FOREIGN KEY(prediction_id) REFERENCES v2_predictions(prediction_id)
);

CREATE TABLE IF NOT EXISTS v2_score_cells (
    prediction_id INTEGER NOT NULL,
    home_goals INTEGER NOT NULL,
    away_goals INTEGER NOT NULL,
    probability REAL NOT NULL CHECK(probability>=0 AND probability<=1),
    PRIMARY KEY(prediction_id,home_goals,away_goals),
    FOREIGN KEY(prediction_id) REFERENCES v2_predictions(prediction_id)
);

CREATE TABLE IF NOT EXISTS v2_regime (
    prediction_id INTEGER PRIMARY KEY,
    regime_state TEXT NOT NULL,
    regime_score REAL NOT NULL,
    js_divergence REAL NOT NULL,
    max_rate_shift REAL NOT NULL,
    mean_goal_shift REAL NOT NULL,
    recent_n INTEGER NOT NULL,
    reference_n INTEGER NOT NULL,
    FOREIGN KEY(prediction_id) REFERENCES v2_predictions(prediction_id)
);

CREATE TABLE IF NOT EXISTS v2_decisions (
    prediction_id INTEGER PRIMARY KEY,
    action TEXT NOT NULL CHECK(action IN ('PLAY','PASS')),
    selected_market TEXT,
    selection_source TEXT,
    selected_probability REAL,
    selected_lower_probability REAL,
    selected_odds REAL,
    selected_expected_value REAL,
    uncertainty_index REAL NOT NULL,
    uncertainty_margin REAL NOT NULL,
    pair_support INTEGER NOT NULL,
    max_book_model_disagreement REAL NOT NULL,
    selected_correct INTEGER CHECK(selected_correct IN (0,1) OR selected_correct IS NULL),
    FOREIGN KEY(prediction_id) REFERENCES v2_predictions(prediction_id)
);

CREATE TABLE IF NOT EXISTS v2_settlement_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    settled_at_utc TEXT NOT NULL,
    home_goals INTEGER NOT NULL,
    away_goals INTEGER NOT NULL,
    result_source TEXT NOT NULL,
    FOREIGN KEY(prediction_id) REFERENCES v2_predictions(prediction_id)
);
