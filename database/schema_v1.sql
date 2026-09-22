PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    applied_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS project_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- ============================================================
-- IMPORT PROVENANCE
-- ============================================================

CREATE TABLE IF NOT EXISTS import_batches (
    batch_id TEXT PRIMARY KEY,

    batch_type TEXT NOT NULL CHECK (
        batch_type IN (
            'HISTORICAL_RESULTS',
            'PREMATCH_HAR',
            'RESULTS_HAR',
            'RESULTS_JSON',
            'MANUAL_VERIFIED_RESULT'
        )
    ),

    source_filename TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,

    source_captured_at_utc TEXT,

    imported_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    status TEXT NOT NULL CHECK (
        status IN ('STARTED','COMPLETED','FAILED')
    ),

    rows_seen INTEGER NOT NULL DEFAULT 0 CHECK (rows_seen >= 0),
    rows_accepted INTEGER NOT NULL DEFAULT 0 CHECK (rows_accepted >= 0),
    rows_rejected INTEGER NOT NULL DEFAULT 0 CHECK (rows_rejected >= 0),

    parser_version TEXT NOT NULL,
    notes TEXT,

    UNIQUE(batch_type, file_sha256)
);

-- ============================================================
-- VIRTUAL LEAGUE POPULATION
-- ============================================================

CREATE TABLE IF NOT EXISTS virtual_leagues (
    league_key TEXT PRIMARY KEY,
    league_name TEXT NOT NULL,

    approved INTEGER NOT NULL DEFAULT 0
        CHECK (approved IN (0,1)),

    enabled INTEGER NOT NULL DEFAULT 1
        CHECK (enabled IN (0,1)),

    first_seen_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    last_seen_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    CHECK (league_key LIKE 'sv:category:%')
);

-- ============================================================
-- TEAMS
-- ============================================================

CREATE TABLE IF NOT EXISTS teams (
    team_key TEXT PRIMARY KEY,

    league_key TEXT NOT NULL
        REFERENCES virtual_leagues(league_key),

    source_team_id TEXT,
    display_name TEXT NOT NULL,

    created_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    UNIQUE(league_key, display_name)
);

-- ============================================================
-- FIXTURES
-- ============================================================

CREATE TABLE IF NOT EXISTS fixtures (
    event_id TEXT PRIMARY KEY,

    league_key TEXT NOT NULL
        REFERENCES virtual_leagues(league_key),

    round_key TEXT,
    round_sequence INTEGER,

    kickoff_utc TEXT NOT NULL,

    home_team_key TEXT NOT NULL
        REFERENCES teams(team_key),

    away_team_key TEXT NOT NULL
        REFERENCES teams(team_key),

    origin TEXT NOT NULL CHECK (
        origin IN (
            'HISTORICAL_RESULT_ONLY',
            'PROSPECTIVE_PREMATCH'
        )
    ),

    first_seen_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    CHECK (home_team_key <> away_team_key),

    CHECK (
        round_sequence IS NULL OR round_sequence >= 0
    )
);

CREATE INDEX IF NOT EXISTS idx_fixtures_league_kickoff
ON fixtures(league_key, kickoff_utc);

CREATE INDEX IF NOT EXISTS idx_fixtures_round
ON fixtures(league_key, round_key, kickoff_utc);

-- ============================================================
-- RESULT OBSERVATIONS
-- append-only raw result records
-- ============================================================

CREATE TABLE IF NOT EXISTS result_observations (
    result_observation_id TEXT PRIMARY KEY,

    event_id TEXT NOT NULL
        REFERENCES fixtures(event_id),

    source_batch_id TEXT NOT NULL
        REFERENCES import_batches(batch_id),

    observed_at_utc TEXT NOT NULL,

    home_goals INTEGER NOT NULL
        CHECK (home_goals >= 0),

    away_goals INTEGER NOT NULL
        CHECK (away_goals >= 0),

    payload_sha256 TEXT NOT NULL,
    raw_result_json TEXT NOT NULL,

    created_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    UNIQUE(event_id, payload_sha256)
);

CREATE INDEX IF NOT EXISTS idx_result_obs_event
ON result_observations(event_id, observed_at_utc);

-- ============================================================
-- VERIFIED RESULT
-- one canonical verified result per event
-- ============================================================

CREATE TABLE IF NOT EXISTS verified_results (
    event_id TEXT PRIMARY KEY
        REFERENCES fixtures(event_id),

    result_observation_id TEXT NOT NULL UNIQUE
        REFERENCES result_observations(result_observation_id),

    verified_at_utc TEXT NOT NULL,

    verification_method TEXT NOT NULL,

    result_signature TEXT NOT NULL
);

-- ============================================================
-- IMMUTABLE PREMATCH FREEZE HEADER
-- ============================================================

CREATE TABLE IF NOT EXISTS prematch_freezes (
    freeze_id TEXT PRIMARY KEY,

    event_id TEXT NOT NULL
        REFERENCES fixtures(event_id),

    source_batch_id TEXT NOT NULL
        REFERENCES import_batches(batch_id),

    captured_at_utc TEXT NOT NULL,

    ingested_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    parser_version TEXT NOT NULL,

    snapshot_sha256 TEXT NOT NULL,

    raw_market_json TEXT NOT NULL,

    UNIQUE(event_id, snapshot_sha256),

    UNIQUE(event_id, captured_at_utc)
);

CREATE INDEX IF NOT EXISTS idx_freezes_event_capture
ON prematch_freezes(event_id, captured_at_utc);

-- ============================================================
-- NORMALIZED ODDS WITHIN FREEZE
-- ============================================================

CREATE TABLE IF NOT EXISTS market_quotes (
    quote_id INTEGER PRIMARY KEY AUTOINCREMENT,

    freeze_id TEXT NOT NULL
        REFERENCES prematch_freezes(freeze_id),

    market_code TEXT NOT NULL,

    market_name TEXT,

    line_key TEXT NOT NULL DEFAULT '',

    line_value REAL,

    outcome_code TEXT NOT NULL,

    outcome_name TEXT,

    odds_decimal REAL NOT NULL
        CHECK (odds_decimal > 1.0),

    raw_implied_prob REAL NOT NULL
        CHECK (
            raw_implied_prob > 0.0
            AND raw_implied_prob <= 1.0
        ),

    raw_market_id TEXT,

    raw_outcome_id TEXT,

    quote_payload_json TEXT,

    UNIQUE(
        freeze_id,
        market_code,
        line_key,
        outcome_code
    )
);

CREATE INDEX IF NOT EXISTS idx_market_quotes_lookup
ON market_quotes(
    market_code,
    line_key,
    outcome_code
);

-- ============================================================
-- FREEZE SEAL
-- once this exists, market snapshot is closed forever
-- ============================================================

CREATE TABLE IF NOT EXISTS freeze_seals (
    freeze_id TEXT PRIMARY KEY
        REFERENCES prematch_freezes(freeze_id),

    sealed_at_utc TEXT NOT NULL,

    quote_count INTEGER NOT NULL
        CHECK (quote_count >= 1),

    canonical_sha256 TEXT NOT NULL
);

-- ============================================================
-- EXPLICIT ODDS + RESULT ELIGIBILITY
-- Historical RESULT_ONLY matches cannot enter this table
-- without a genuine prematch freeze.
-- ============================================================

CREATE TABLE IF NOT EXISTS odds_result_pairs (
    pair_id TEXT PRIMARY KEY,

    freeze_id TEXT NOT NULL UNIQUE
        REFERENCES prematch_freezes(freeze_id),

    result_observation_id TEXT NOT NULL
        REFERENCES result_observations(result_observation_id),

    paired_at_utc TEXT NOT NULL,

    eligibility_reason TEXT NOT NULL
        DEFAULT 'GENUINE_FROZEN_ODDS_PLUS_LATER_VERIFIED_RESULT'
);

-- ============================================================
-- QUARANTINE
-- suspicious/unknown records go here instead of contaminating DB
-- ============================================================

CREATE TABLE IF NOT EXISTS quarantine_records (
    quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT,

    batch_id TEXT
        REFERENCES import_batches(batch_id),

    record_kind TEXT NOT NULL,

    reason_code TEXT NOT NULL,

    source_ref TEXT,

    payload_json TEXT NOT NULL,

    created_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- ============================================================
-- APPEND-ONLY AUDIT LOG
-- ============================================================

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,

    created_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    severity TEXT NOT NULL CHECK (
        severity IN ('INFO','WARN','ERROR','CRITICAL')
    ),

    component TEXT NOT NULL,

    event_id TEXT,

    code TEXT NOT NULL,

    details_json TEXT NOT NULL
);

-- ============================================================
-- HARD FIREWALL:
-- freeze must belong to approved virtual league
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_freeze_requires_virtual_league
BEFORE INSERT ON prematch_freezes
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM fixtures f
            JOIN virtual_leagues l
              ON l.league_key = f.league_key
            WHERE f.event_id = NEW.event_id
              AND l.approved = 1
              AND l.enabled = 1
        )
        THEN RAISE(
            ABORT,
            'freeze rejected: league not approved virtual population'
        )
    END;
END;

-- ============================================================
-- HARD FIREWALL:
-- source must genuinely be PREMATCH_HAR
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_freeze_requires_prematch_batch
BEFORE INSERT ON prematch_freezes
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM import_batches b
            WHERE b.batch_id = NEW.source_batch_id
              AND b.batch_type = 'PREMATCH_HAR'
        )
        THEN RAISE(
            ABORT,
            'freeze rejected: source is not PREMATCH_HAR'
        )
    END;
END;

-- ============================================================
-- HARD FIREWALL:
-- captured time must precede kickoff
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_freeze_before_kickoff
BEFORE INSERT ON prematch_freezes
BEGIN
    SELECT CASE
        WHEN julianday(NEW.captured_at_utc) IS NULL
        THEN RAISE(
            ABORT,
            'freeze rejected: invalid captured timestamp'
        )

        WHEN julianday(
            (
                SELECT kickoff_utc
                FROM fixtures
                WHERE event_id = NEW.event_id
            )
        ) IS NULL
        THEN RAISE(
            ABORT,
            'freeze rejected: invalid kickoff timestamp'
        )

        WHEN julianday(NEW.captured_at_utc) >= julianday(
            (
                SELECT kickoff_utc
                FROM fixtures
                WHERE event_id = NEW.event_id
            )
        )
        THEN RAISE(
            ABORT,
            'freeze rejected: capture is not before kickoff'
        )
    END;
END;

-- ============================================================
-- HARD FIREWALL:
-- cannot create freeze after result already known
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_freeze_no_known_result
BEFORE INSERT ON prematch_freezes
BEGIN
    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM verified_results vr
            WHERE vr.event_id = NEW.event_id
        )
        THEN RAISE(
            ABORT,
            'freeze rejected: verified result already exists'
        )
    END;
END;

-- ============================================================
-- FREEZE IMMUTABILITY
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_freeze_no_update
BEFORE UPDATE ON prematch_freezes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable prematch freeze: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_freeze_no_delete
BEFORE DELETE ON prematch_freezes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable prematch freeze: DELETE forbidden'
    );
END;

-- ============================================================
-- MARKET QUOTE IMMUTABILITY
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_quote_block_after_seal
BEFORE INSERT ON market_quotes
BEGIN
    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM freeze_seals s
            WHERE s.freeze_id = NEW.freeze_id
        )
        THEN RAISE(
            ABORT,
            'sealed freeze: additional quotes forbidden'
        )
    END;
END;

CREATE TRIGGER IF NOT EXISTS trg_quote_no_update
BEFORE UPDATE ON market_quotes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable market quote: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_quote_no_delete
BEFORE DELETE ON market_quotes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable market quote: DELETE forbidden'
    );
END;

-- ============================================================
-- SEAL MUST MATCH ACTUAL QUOTES
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_seal_quote_count
BEFORE INSERT ON freeze_seals
BEGIN
    SELECT CASE
        WHEN NEW.quote_count <> (
            SELECT COUNT(*)
            FROM market_quotes q
            WHERE q.freeze_id = NEW.freeze_id
        )
        THEN RAISE(
            ABORT,
            'seal rejected: quote count mismatch'
        )

        WHEN NEW.quote_count < 1
        THEN RAISE(
            ABORT,
            'seal rejected: empty freeze'
        )
    END;
END;

CREATE TRIGGER IF NOT EXISTS trg_seal_no_update
BEFORE UPDATE ON freeze_seals
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable freeze seal: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_seal_no_delete
BEFORE DELETE ON freeze_seals
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable freeze seal: DELETE forbidden'
    );
END;

-- ============================================================
-- VERIFIED RESULT MUST MATCH ITS RESULT OBSERVATION
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_verify_result_identity
BEFORE INSERT ON verified_results
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM result_observations ro
            WHERE ro.result_observation_id =
                  NEW.result_observation_id
              AND ro.event_id = NEW.event_id
        )
        THEN RAISE(
            ABORT,
            'verification rejected: event/result identity mismatch'
        )
    END;
END;

-- ============================================================
-- RESULT IMMUTABILITY
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_result_obs_no_update
BEFORE UPDATE ON result_observations
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable result observation: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_result_obs_no_delete
BEFORE DELETE ON result_observations
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable result observation: DELETE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_verified_result_no_update
BEFORE UPDATE ON verified_results
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable verified result: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_verified_result_no_delete
BEFORE DELETE ON verified_results
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable verified result: DELETE forbidden'
    );
END;

-- ============================================================
-- SIMILARITY ELIGIBILITY FIREWALL
-- Must have:
-- sealed freeze
-- matching verified result
-- same event
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_pair_verified_match
BEFORE INSERT ON odds_result_pairs
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM prematch_freezes pf

            JOIN freeze_seals fs
              ON fs.freeze_id = pf.freeze_id

            JOIN result_observations ro
              ON ro.result_observation_id =
                 NEW.result_observation_id

            JOIN verified_results vr
              ON vr.event_id = pf.event_id
             AND vr.result_observation_id =
                 ro.result_observation_id

            WHERE pf.freeze_id = NEW.freeze_id
              AND ro.event_id = pf.event_id
        )
        THEN RAISE(
            ABORT,
            'pair rejected: sealed freeze + verified result required'
        )
    END;
END;

-- ============================================================
-- RESULT MUST HAVE BEEN OBSERVED AFTER FREEZE
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_pair_temporal_order
BEFORE INSERT ON odds_result_pairs
BEGIN
    SELECT CASE
        WHEN julianday(
            (
                SELECT observed_at_utc
                FROM result_observations
                WHERE result_observation_id =
                      NEW.result_observation_id
            )
        )
        <=
        julianday(
            (
                SELECT captured_at_utc
                FROM prematch_freezes
                WHERE freeze_id = NEW.freeze_id
            )
        )
        THEN RAISE(
            ABORT,
            'pair rejected: result not later than prematch freeze'
        )
    END;
END;

CREATE TRIGGER IF NOT EXISTS trg_pair_no_update
BEFORE UPDATE ON odds_result_pairs
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable odds-result pair: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_pair_no_delete
BEFORE DELETE ON odds_result_pairs
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable odds-result pair: DELETE forbidden'
    );
END;

-- ============================================================
-- AUDIT APPEND ONLY
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(
        ABORT,
        'append-only audit log: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(
        ABORT,
        'append-only audit log: DELETE forbidden'
    );
END;

-- ============================================================
-- RESULT-ONLY RESEARCH CORPUS
-- ============================================================

CREATE VIEW IF NOT EXISTS v_result_only_history AS
SELECT
    f.event_id,
    f.league_key,
    f.round_key,
    f.kickoff_utc,
    f.home_team_key,
    f.away_team_key,
    ro.home_goals,
    ro.away_goals,
    ro.observed_at_utc
FROM fixtures f
JOIN verified_results vr
  ON vr.event_id = f.event_id
JOIN result_observations ro
  ON ro.result_observation_id =
     vr.result_observation_id
WHERE NOT EXISTS (
    SELECT 1
    FROM prematch_freezes pf
    WHERE pf.event_id = f.event_id
);

-- ============================================================
-- ONLY DATA ALLOWED INTO FUTURE ODDS SIMILARITY ENGINE
-- ============================================================

CREATE VIEW IF NOT EXISTS v_similarity_eligible AS
SELECT
    p.pair_id,
    pf.freeze_id,
    pf.event_id,
    f.league_key,
    f.round_key,
    f.kickoff_utc,
    pf.captured_at_utc,

    ro.result_observation_id,
    ro.observed_at_utc AS result_observed_at_utc,

    ro.home_goals,
    ro.away_goals,

    (ro.home_goals + ro.away_goals)
        AS total_goals,

    CASE
        WHEN ro.home_goals > 0
         AND ro.away_goals > 0
        THEN 1
        ELSE 0
    END AS btts_yes

FROM odds_result_pairs p

JOIN prematch_freezes pf
  ON pf.freeze_id = p.freeze_id

JOIN fixtures f
  ON f.event_id = pf.event_id

JOIN result_observations ro
  ON ro.result_observation_id =
     p.result_observation_id;
