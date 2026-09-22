PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS v3_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS v3_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,

    run_uuid TEXT NOT NULL UNIQUE,

    created_at_utc TEXT NOT NULL,
    information_cutoff_utc TEXT NOT NULL,

    source_batch_id TEXT NOT NULL,

    model_version TEXT NOT NULL,
    model_sha256 TEXT NOT NULL,

    training_row_count INTEGER NOT NULL
        CHECK(training_row_count >= 250),

    feature_count INTEGER NOT NULL
        CHECK(feature_count = 25),

    o15_penalty REAL NOT NULL
        CHECK(o15_penalty = 1.0),

    scaler_mean_json TEXT NOT NULL,
    scaler_scale_json TEXT NOT NULL,
    coefficients_json TEXT NOT NULL,

    event_count INTEGER NOT NULL
        CHECK(event_count >= 0),

    authorization TEXT NOT NULL
        CHECK(authorization = 'SHADOW_ONLY'),

    UNIQUE(source_batch_id, model_version)
);

CREATE TABLE IF NOT EXISTS v3_predictions (
    prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,

    run_id INTEGER NOT NULL
        REFERENCES v3_runs(run_id),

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

    training_row_count INTEGER NOT NULL,

    result_known_at_prediction INTEGER NOT NULL
        CHECK(result_known_at_prediction = 0),

    authorization TEXT NOT NULL
        CHECK(authorization = 'SHADOW_ONLY'),

    ladder_fallback_used INTEGER NOT NULL DEFAULT 0
        CHECK(ladder_fallback_used IN (0,1)),

    settled INTEGER NOT NULL DEFAULT 0
        CHECK(settled IN (0,1)),

    actual_home_goals INTEGER,
    actual_away_goals INTEGER,
    settled_at_utc TEXT,

    UNIQUE(
        event_id,
        freeze_id,
        model_version
    )
);

CREATE TABLE IF NOT EXISTS v3_market_predictions (
    prediction_id INTEGER NOT NULL
        REFERENCES v3_predictions(prediction_id),

    market TEXT NOT NULL
        CHECK(market IN ('1.5','2.5','3.5')),

    outcome TEXT NOT NULL
        CHECK(outcome IN (
            'O1.5','U1.5',
            'O2.5','U2.5',
            'O3.5','U3.5'
        )),

    model_component TEXT NOT NULL
        CHECK(model_component IN (
            'ANCHORED_O15_L1',
            'SPORTYBET_NATIVE'
        )),

    probability REAL NOT NULL
        CHECK(probability >= 0 AND probability <= 1),

    bookmaker_probability REAL NOT NULL
        CHECK(
            bookmaker_probability >= 0
            AND bookmaker_probability <= 1
        ),

    odds_decimal REAL NOT NULL
        CHECK(odds_decimal > 1),

    expected_value REAL NOT NULL,

    correct INTEGER
        CHECK(correct IN (0,1) OR correct IS NULL),

    log_loss REAL,
    brier REAL,
    profit_at_1u REAL,

    PRIMARY KEY(
        prediction_id,
        market,
        outcome
    )
);

CREATE TABLE IF NOT EXISTS v3_decisions (
    prediction_id INTEGER PRIMARY KEY
        REFERENCES v3_predictions(prediction_id),

    action TEXT NOT NULL
        CHECK(action = 'PASS'),

    reason TEXT NOT NULL,

    candidate_market TEXT NOT NULL
        CHECK(candidate_market = '1.5'),

    candidate_outcome TEXT NOT NULL
        CHECK(candidate_outcome IN ('O1.5','U1.5')),

    candidate_probability REAL NOT NULL
        CHECK(
            candidate_probability >= 0
            AND candidate_probability <= 1
        ),

    candidate_odds REAL NOT NULL
        CHECK(candidate_odds > 1),

    candidate_expected_value REAL NOT NULL,

    candidate_ev_bin TEXT NOT NULL
        CHECK(candidate_ev_bin IN (
            'NEGATIVE',
            'ZERO_TO_ONE',
            'ONE_TO_TWO',
            'TWO_TO_THREE',
            'THREE_TO_FIVE',
            'FIVE_PLUS'
        )),

    candidate_batch_rank INTEGER NOT NULL
        CHECK(candidate_batch_rank >= 1),

    candidate_positive_ev INTEGER NOT NULL
        CHECK(candidate_positive_ev IN (0,1)),

    candidate_correct INTEGER
        CHECK(
            candidate_correct IN (0,1)
            OR candidate_correct IS NULL
        ),

    candidate_profit_at_1u REAL
);

CREATE TABLE IF NOT EXISTS v3_settlement_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,

    prediction_id INTEGER NOT NULL
        REFERENCES v3_predictions(prediction_id),

    event_id TEXT NOT NULL,

    settled_at_utc TEXT NOT NULL,

    home_goals INTEGER NOT NULL,
    away_goals INTEGER NOT NULL,

    result_source TEXT NOT NULL,

    UNIQUE(prediction_id)
);

CREATE INDEX IF NOT EXISTS idx_v3_predictions_event
ON v3_predictions(event_id);

CREATE INDEX IF NOT EXISTS idx_v3_predictions_settled
ON v3_predictions(settled);

CREATE INDEX IF NOT EXISTS idx_v3_runs_batch
ON v3_runs(source_batch_id);

CREATE INDEX IF NOT EXISTS idx_v3_decisions_ev_bin
ON v3_decisions(candidate_ev_bin);
