PRAGMA foreign_keys = ON;

-- ============================================================
-- HISTORICAL RESULT-ONLY FIXTURES CAN NEVER RECEIVE ODDS
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_freeze_requires_prospective_origin
BEFORE INSERT ON prematch_freezes
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM fixtures f
            WHERE f.event_id = NEW.event_id
              AND f.origin = 'PROSPECTIVE_PREMATCH'
        )
        THEN RAISE(
            ABORT,
            'freeze rejected: fixture is not prospective prematch'
        )
    END;
END;

-- ============================================================
-- DEFENCE IN DEPTH:
-- similarity pairs must originate from prospective fixtures
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_pair_requires_prospective_origin
BEFORE INSERT ON odds_result_pairs
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM prematch_freezes pf
            JOIN fixtures f
              ON f.event_id = pf.event_id
            WHERE pf.freeze_id = NEW.freeze_id
              AND f.origin = 'PROSPECTIVE_PREMATCH'
        )
        THEN RAISE(
            ABORT,
            'pair rejected: historical result-only fixture'
        )
    END;
END;

-- ============================================================
-- FIXTURE IDENTITY IS IMMUTABLE
--
-- round_key / round_sequence remain updateable because later
-- ingestion may enrich those fields.
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_fixture_identity_no_update
BEFORE UPDATE OF
    event_id,
    league_key,
    kickoff_utc,
    home_team_key,
    away_team_key,
    origin
ON fixtures
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable fixture identity: UPDATE forbidden'
    );
END;
