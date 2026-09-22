PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS intelligence_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intelligence_predictions (
    prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_uuid TEXT NOT NULL UNIQUE,
    created_at_utc TEXT NOT NULL,
    event_id TEXT NOT NULL,
    freeze_id TEXT NOT NULL,
    source_batch_id TEXT NOT NULL,
    league TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    model_version TEXT NOT NULL,
    model_sha256 TEXT NOT NULL,
    result_known_at_prediction INTEGER NOT NULL CHECK(result_known_at_prediction=0),
    authorization TEXT NOT NULL CHECK(authorization='SHADOW_ONLY'),
    settled INTEGER NOT NULL DEFAULT 0 CHECK(settled IN (0,1)),
    actual_home_goals INTEGER,
    actual_away_goals INTEGER,
    settled_at_utc TEXT,
    UNIQUE(event_id, freeze_id, model_version)
);

CREATE TABLE IF NOT EXISTS intelligence_market_predictions (
    prediction_id INTEGER NOT NULL,
    market TEXT NOT NULL,
    model_role TEXT NOT NULL,
    outcome TEXT NOT NULL,
    probability REAL NOT NULL CHECK(probability>=0 AND probability<=1),
    comparison_probability REAL,
    edge_vs_comparison REAL,
    support INTEGER,
    tier TEXT,
    correct INTEGER CHECK(correct IN (0,1) OR correct IS NULL),
    log_loss REAL,
    brier REAL,
    PRIMARY KEY(prediction_id, market, model_role, outcome),
    FOREIGN KEY(prediction_id) REFERENCES intelligence_predictions(prediction_id)
);

CREATE TABLE IF NOT EXISTS intelligence_consensus (
    prediction_id INTEGER PRIMARY KEY,
    selected_direction TEXT,
    consensus_confidence REAL,
    historical_confidence REAL,
    bookmaker_confidence REAL,
    pair_support INTEGER,
    tier TEXT,
    selected_correct INTEGER CHECK(selected_correct IN (0,1) OR selected_correct IS NULL),
    FOREIGN KEY(prediction_id) REFERENCES intelligence_predictions(prediction_id)
);

CREATE TABLE IF NOT EXISTS intelligence_settlement_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    settled_at_utc TEXT NOT NULL,
    home_goals INTEGER NOT NULL,
    away_goals INTEGER NOT NULL,
    result_source TEXT NOT NULL,
    FOREIGN KEY(prediction_id) REFERENCES intelligence_predictions(prediction_id)
);
