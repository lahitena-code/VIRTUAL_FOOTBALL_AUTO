from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"


BASE_SQL = r"""
PRAGMA foreign_keys = ON;

-- ============================================================
-- AUDITED LEGACY PREMATCH AUTHORIZATION LEDGER
--
-- This table does NOT contain odds itself.
--
-- It authorizes one exact historical prematch snapshot only
-- after raw-HAR evidence has independently proved:
--
--   * exact historical event identity
--   * approved virtual league
--   * request/response completed before kickoff
--   * genuine raw HAR source
--   * genuine market payload
--
-- Historical fixtures remain blocked unless an exact row here
-- matches the attempted freeze.
-- ============================================================

CREATE TABLE IF NOT EXISTS legacy_prematch_authorizations (
    authorization_id TEXT PRIMARY KEY,

    event_id TEXT NOT NULL
        REFERENCES fixtures(event_id),

    league_key TEXT NOT NULL
        REFERENCES virtual_leagues(league_key),

    home_team_key TEXT NOT NULL
        REFERENCES teams(team_key),

    away_team_key TEXT NOT NULL
        REFERENCES teams(team_key),

    source_filename TEXT NOT NULL,

    source_file_sha256 TEXT NOT NULL
        CHECK (length(source_file_sha256) = 64),

    endpoint TEXT NOT NULL
        CHECK (
            endpoint IN (
                '/api/ke/factsCenter/pcEvents',
                '/api/ke/factsCenter/pcUpcomingEvents'
            )
        ),

    request_started_at_utc TEXT NOT NULL,

    response_completed_at_utc TEXT NOT NULL,

    kickoff_utc TEXT NOT NULL,

    snapshot_sha256 TEXT NOT NULL
        CHECK (length(snapshot_sha256) = 64),

    raw_event_sha256 TEXT NOT NULL
        CHECK (length(raw_event_sha256) = 64),

    market_scope TEXT NOT NULL
        CHECK (
            market_scope = 'CORE_1X2_TOTALS'
        ),

    audit_version TEXT NOT NULL,

    authorized_at_utc TEXT NOT NULL
        DEFAULT (
            strftime(
                '%Y-%m-%dT%H:%M:%fZ',
                'now'
            )
        ),

    UNIQUE (
        event_id,
        source_file_sha256,
        response_completed_at_utc,
        snapshot_sha256
    )
);

CREATE INDEX IF NOT EXISTS idx_legacy_auth_event
ON legacy_prematch_authorizations(
    event_id,
    response_completed_at_utc
);

CREATE INDEX IF NOT EXISTS idx_legacy_auth_source
ON legacy_prematch_authorizations(
    source_file_sha256
);


-- ============================================================
-- AUTHORIZATION IDENTITY / TEMPORAL FIREWALL
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_legacy_auth_identity
BEFORE INSERT ON legacy_prematch_authorizations
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM fixtures f

            JOIN verified_results vr
              ON vr.event_id = f.event_id

            JOIN virtual_leagues vl
              ON vl.league_key = f.league_key

            WHERE f.event_id = NEW.event_id

              AND f.origin =
                  'HISTORICAL_RESULT_ONLY'

              AND f.league_key =
                  NEW.league_key

              AND f.home_team_key =
                  NEW.home_team_key

              AND f.away_team_key =
                  NEW.away_team_key

              AND f.kickoff_utc =
                  NEW.kickoff_utc

              AND vl.approved = 1
              AND vl.enabled = 1
        )
        THEN RAISE(
            ABORT,
            'legacy authorization rejected: historical identity mismatch'
        )
    END;

    SELECT CASE
        WHEN julianday(
            NEW.request_started_at_utc
        ) IS NULL
        THEN RAISE(
            ABORT,
            'legacy authorization rejected: invalid request timestamp'
        )

        WHEN julianday(
            NEW.response_completed_at_utc
        ) IS NULL
        THEN RAISE(
            ABORT,
            'legacy authorization rejected: invalid response timestamp'
        )

        WHEN julianday(
            NEW.kickoff_utc
        ) IS NULL
        THEN RAISE(
            ABORT,
            'legacy authorization rejected: invalid kickoff timestamp'
        )

        WHEN julianday(
            NEW.response_completed_at_utc
        ) < julianday(
            NEW.request_started_at_utc
        )
        THEN RAISE(
            ABORT,
            'legacy authorization rejected: response precedes request'
        )

        WHEN julianday(
            NEW.response_completed_at_utc
        ) >= julianday(
            NEW.kickoff_utc
        )
        THEN RAISE(
            ABORT,
            'legacy authorization rejected: response not before kickoff'
        )
    END;
END;


CREATE TRIGGER IF NOT EXISTS trg_legacy_auth_no_update
BEFORE UPDATE ON legacy_prematch_authorizations
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable legacy prematch authorization: UPDATE forbidden'
    );
END;


CREATE TRIGGER IF NOT EXISTS trg_legacy_auth_no_delete
BEFORE DELETE ON legacy_prematch_authorizations
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable legacy prematch authorization: DELETE forbidden'
    );
END;


-- ============================================================
-- ONE CANONICAL SUPERVISED SNAPSHOT PER EVENT
--
-- All genuine freezes are retained.
-- Only one paired freeze per event may become the ordinary
-- similarity/evaluation representative.
-- ============================================================

CREATE TABLE IF NOT EXISTS canonical_similarity_freezes (
    event_id TEXT PRIMARY KEY
        REFERENCES fixtures(event_id),

    freeze_id TEXT NOT NULL UNIQUE
        REFERENCES prematch_freezes(freeze_id),

    selection_policy TEXT NOT NULL
        CHECK (
            selection_policy IN (
                'LATEST_RESPONSE_COMPLETE_BEFORE_KICKOFF',
                'LIVE_DESIGNATED_PREMATCH'
            )
        ),

    selected_at_utc TEXT NOT NULL
        DEFAULT (
            strftime(
                '%Y-%m-%dT%H:%M:%fZ',
                'now'
            )
        )
);


CREATE TRIGGER IF NOT EXISTS trg_canonical_similarity_valid
BEFORE INSERT ON canonical_similarity_freezes
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1

            FROM prematch_freezes pf

            JOIN freeze_seals fs
              ON fs.freeze_id =
                 pf.freeze_id

            JOIN odds_result_pairs op
              ON op.freeze_id =
                 pf.freeze_id

            WHERE pf.freeze_id =
                  NEW.freeze_id

              AND pf.event_id =
                  NEW.event_id
        )
        THEN RAISE(
            ABORT,
            'canonical similarity freeze rejected: sealed paired freeze required'
        )
    END;

    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM fixtures f
            WHERE f.event_id =
                  NEW.event_id
              AND f.origin =
                  'HISTORICAL_RESULT_ONLY'
        )
        AND NEW.selection_policy <>
            'LATEST_RESPONSE_COMPLETE_BEFORE_KICKOFF'
        THEN RAISE(
            ABORT,
            'canonical similarity freeze rejected: invalid historical policy'
        )

        WHEN EXISTS (
            SELECT 1
            FROM fixtures f
            WHERE f.event_id =
                  NEW.event_id
              AND f.origin =
                  'PROSPECTIVE_PREMATCH'
        )
        AND NEW.selection_policy <>
            'LIVE_DESIGNATED_PREMATCH'
        THEN RAISE(
            ABORT,
            'canonical similarity freeze rejected: invalid prospective policy'
        )
    END;

    -- For legacy historical evidence, the selected freeze must
    -- be the latest imported capture for that event.
    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM fixtures f
            WHERE f.event_id =
                  NEW.event_id
              AND f.origin =
                  'HISTORICAL_RESULT_ONLY'
        )
        AND EXISTS (
            SELECT 1

            FROM prematch_freezes chosen

            JOIN prematch_freezes later
              ON later.event_id =
                 chosen.event_id

            WHERE chosen.freeze_id =
                  NEW.freeze_id

              AND julianday(
                  later.captured_at_utc
              ) >
                  julianday(
                      chosen.captured_at_utc
                  )
        )
        THEN RAISE(
            ABORT,
            'canonical similarity freeze rejected: later historical capture exists'
        )
    END;
END;


CREATE TRIGGER IF NOT EXISTS trg_canonical_similarity_no_update
BEFORE UPDATE ON canonical_similarity_freezes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable canonical similarity selection: UPDATE forbidden'
    );
END;


CREATE TRIGGER IF NOT EXISTS trg_canonical_similarity_no_delete
BEFORE DELETE ON canonical_similarity_freezes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable canonical similarity selection: DELETE forbidden'
    );
END;
"""


TRIGGER_REPLACEMENT_SQL = r"""
-- ============================================================
-- REPLACE THE OLD ABSOLUTE HISTORICAL BLOCK
--
-- PROSPECTIVE:
--   remains normal live-prematch behaviour and is rejected if
--   a verified result already exists.
--
-- HISTORICAL_RESULT_ONLY:
--   allowed ONLY when exact audited authorization exists.
-- ============================================================

DROP TRIGGER IF EXISTS trg_freeze_no_known_result;
DROP TRIGGER IF EXISTS trg_freeze_requires_prospective_origin;


CREATE TRIGGER trg_freeze_origin_authorization
BEFORE INSERT ON prematch_freezes
BEGIN
    -- ----------------------------------------------
    -- HISTORICAL:
    -- exact audited HAR authorization required.
    -- ----------------------------------------------

    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM fixtures f
            WHERE f.event_id =
                  NEW.event_id
              AND f.origin =
                  'HISTORICAL_RESULT_ONLY'
        )

        AND NOT EXISTS (
            SELECT 1

            FROM legacy_prematch_authorizations la

            JOIN import_batches ib
              ON ib.batch_id =
                 NEW.source_batch_id

            WHERE la.event_id =
                  NEW.event_id

              AND la.source_file_sha256 =
                  ib.file_sha256

              AND la.response_completed_at_utc =
                  NEW.captured_at_utc

              AND la.snapshot_sha256 =
                  NEW.snapshot_sha256

              AND ib.batch_type =
                  'PREMATCH_HAR'
        )

        THEN RAISE(
            ABORT,
            'historical freeze rejected: exact audited legacy authorization required'
        )
    END;

    -- ----------------------------------------------
    -- PROSPECTIVE:
    -- result must still be unknown at freeze time.
    -- ----------------------------------------------

    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM fixtures f
            WHERE f.event_id =
                  NEW.event_id
              AND f.origin =
                  'PROSPECTIVE_PREMATCH'
        )

        AND EXISTS (
            SELECT 1
            FROM verified_results vr
            WHERE vr.event_id =
                  NEW.event_id
        )

        THEN RAISE(
            ABORT,
            'prospective freeze rejected: verified result already exists'
        )
    END;
END;


-- ============================================================
-- PAIR ORIGIN AUTHORIZATION
--
-- Existing verified-result and temporal-order triggers remain.
-- This trigger only controls which fixture origins may pair.
-- ============================================================

DROP TRIGGER IF EXISTS trg_pair_requires_prospective_origin;


CREATE TRIGGER trg_pair_origin_authorization
BEFORE INSERT ON odds_result_pairs
BEGIN
    -- Prospective fixtures are permitted by origin.
    -- Historical fixtures require the same exact authorization
    -- that allowed the freeze itself.

    SELECT CASE
        WHEN EXISTS (
            SELECT 1

            FROM prematch_freezes pf

            JOIN fixtures f
              ON f.event_id =
                 pf.event_id

            WHERE pf.freeze_id =
                  NEW.freeze_id

              AND f.origin =
                  'HISTORICAL_RESULT_ONLY'
        )

        AND NOT EXISTS (
            SELECT 1

            FROM prematch_freezes pf

            JOIN import_batches ib
              ON ib.batch_id =
                 pf.source_batch_id

            JOIN legacy_prematch_authorizations la
              ON la.event_id =
                 pf.event_id

             AND la.source_file_sha256 =
                 ib.file_sha256

             AND la.response_completed_at_utc =
                 pf.captured_at_utc

             AND la.snapshot_sha256 =
                 pf.snapshot_sha256

            WHERE pf.freeze_id =
                  NEW.freeze_id
        )

        THEN RAISE(
            ABORT,
            'historical odds-result pair rejected: audited legacy authorization required'
        )
    END;
END;
"""


VIEW_SQL = r"""
-- ============================================================
-- ALL CAPTURES
--
-- Diagnostic / odds-movement / research population.
-- Multiple freezes from the same event are intentionally kept.
-- ============================================================

DROP VIEW IF EXISTS v_similarity_all_captures;

CREATE VIEW v_similarity_all_captures AS
SELECT
    p.pair_id,

    pf.freeze_id,
    pf.event_id,

    f.league_key,
    f.round_key,
    f.kickoff_utc,
    f.origin,

    CASE
        WHEN f.origin =
             'HISTORICAL_RESULT_ONLY'
        THEN 'LEGACY_AUDITED'

        ELSE 'PROSPECTIVE_LIVE'
    END AS evidence_class,

    pf.captured_at_utc,

    CASE
        WHEN cs.freeze_id IS NOT NULL
        THEN 1
        ELSE 0
    END AS is_canonical,

    ro.result_observation_id,

    ro.observed_at_utc
        AS result_observed_at_utc,

    ro.home_goals,
    ro.away_goals,

    (
        ro.home_goals
        + ro.away_goals
    ) AS total_goals,

    CASE
        WHEN ro.home_goals > 0
         AND ro.away_goals > 0
        THEN 1
        ELSE 0
    END AS btts_yes

FROM odds_result_pairs p

JOIN prematch_freezes pf
  ON pf.freeze_id =
     p.freeze_id

JOIN fixtures f
  ON f.event_id =
     pf.event_id

JOIN result_observations ro
  ON ro.result_observation_id =
     p.result_observation_id

LEFT JOIN canonical_similarity_freezes cs
  ON cs.freeze_id =
     pf.freeze_id;


-- ============================================================
-- CANONICAL SIMILARITY / ORDINARY EVALUATION POPULATION
--
-- Exactly one freeze per event.
-- ============================================================

DROP VIEW IF EXISTS v_similarity_eligible;

CREATE VIEW v_similarity_eligible AS
SELECT
    p.pair_id,

    pf.freeze_id,
    pf.event_id,

    f.league_key,
    f.round_key,
    f.kickoff_utc,
    f.origin,

    CASE
        WHEN f.origin =
             'HISTORICAL_RESULT_ONLY'
        THEN 'LEGACY_AUDITED'

        ELSE 'PROSPECTIVE_LIVE'
    END AS evidence_class,

    pf.captured_at_utc,

    cs.selection_policy,

    ro.result_observation_id,

    ro.observed_at_utc
        AS result_observed_at_utc,

    ro.home_goals,
    ro.away_goals,

    (
        ro.home_goals
        + ro.away_goals
    ) AS total_goals,

    CASE
        WHEN ro.home_goals > 0
         AND ro.away_goals > 0
        THEN 1
        ELSE 0
    END AS btts_yes

FROM canonical_similarity_freezes cs

JOIN prematch_freezes pf
  ON pf.freeze_id =
     cs.freeze_id

JOIN odds_result_pairs p
  ON p.freeze_id =
     pf.freeze_id

JOIN fixtures f
  ON f.event_id =
     pf.event_id

JOIN result_observations ro
  ON ro.result_observation_id =
     p.result_observation_id;
"""


def has_column(
    con: sqlite3.Connection,
    table: str,
    column: str,
) -> bool:
    rows = con.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()

    return any(
        row[1] == column
        for row in rows
    )


def main():
    con = sqlite3.connect(DB)

    try:
        con.execute(
            "PRAGMA foreign_keys = ON"
        )

        con.execute(
            "PRAGMA busy_timeout = 5000"
        )

        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()

        if (
            not project
            or project[0]
            != EXPECTED_PROJECT
        ):
            raise RuntimeError(
                "Wrong database project identity."
            )

        already = con.execute(
            """
            SELECT 1
            FROM schema_migrations
            WHERE version=6
            """
        ).fetchone()

        if already:
            print(
                "Migration 006 already applied."
            )

        else:
            if (
                not version
                or version[0] != "5"
            ):
                raise RuntimeError(
                    "Expected schema version 5, "
                    f"got {version[0] if version else None!r}"
                )

            # ------------------------------------------
            # Core tables / triggers.
            # ------------------------------------------

            con.executescript(
                BASE_SQL
            )

            # ------------------------------------------
            # Preserve SportyBet's supplied probability
            # separately from raw implied probability.
            #
            # raw_implied_prob remains our 1 / decimal_odds.
            # source_probability stores SportyBet's field.
            # ------------------------------------------

            if not has_column(
                con,
                "market_quotes",
                "source_probability",
            ):
                con.execute(
                    """
                    ALTER TABLE market_quotes
                    ADD COLUMN source_probability REAL
                    CHECK (
                        source_probability IS NULL
                        OR (
                            source_probability >= 0.0
                            AND source_probability <= 1.0
                        )
                    )
                    """
                )

            con.executescript(
                TRIGGER_REPLACEMENT_SQL
            )

            con.executescript(
                VIEW_SQL
            )

            con.execute(
                """
                INSERT INTO schema_migrations
                    (version, name)
                VALUES
                    (
                        6,
                        'AUDITED_LEGACY_PREMATCH_BRIDGE_AND_CANONICAL_SIMILARITY'
                    )
                """
            )

            con.execute(
                """
                UPDATE project_meta
                SET value='6'
                WHERE key='schema_version'
                """
            )

            con.commit()

        # ====================================================
        # VERIFICATION
        # ====================================================

        schema_version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()[0]

        table_names = {
            row[0]
            for row in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='table'
                """
            )
        }

        trigger_names = {
            row[0]
            for row in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='trigger'
                """
            )
        }

        view_names = {
            row[0]
            for row in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='view'
                """
            )
        }

        required_tables = {
            "legacy_prematch_authorizations",
            "canonical_similarity_freezes",
        }

        required_triggers = {
            "trg_legacy_auth_identity",
            "trg_legacy_auth_no_update",
            "trg_legacy_auth_no_delete",

            "trg_freeze_origin_authorization",
            "trg_pair_origin_authorization",

            "trg_canonical_similarity_valid",
            "trg_canonical_similarity_no_update",
            "trg_canonical_similarity_no_delete",
        }

        required_views = {
            "v_similarity_all_captures",
            "v_similarity_eligible",
        }

        missing_tables = (
            required_tables
            - table_names
        )

        missing_triggers = (
            required_triggers
            - trigger_names
        )

        missing_views = (
            required_views
            - view_names
        )

        if missing_tables:
            raise RuntimeError(
                f"Missing tables: "
                f"{sorted(missing_tables)}"
            )

        if missing_triggers:
            raise RuntimeError(
                f"Missing triggers: "
                f"{sorted(missing_triggers)}"
            )

        if missing_views:
            raise RuntimeError(
                f"Missing views: "
                f"{sorted(missing_views)}"
            )

        if not has_column(
            con,
            "market_quotes",
            "source_probability",
        ):
            raise RuntimeError(
                "source_probability column missing."
            )

        # Old broad historical blockers must be gone.
        forbidden_old = {
            "trg_freeze_no_known_result",
            "trg_freeze_requires_prospective_origin",
            "trg_pair_requires_prospective_origin",
        }

        still_present = (
            forbidden_old
            & trigger_names
        )

        if still_present:
            raise RuntimeError(
                f"Old incompatible triggers remain: "
                f"{sorted(still_present)}"
            )

        # ====================================================
        # ATTACK TEST:
        # an arbitrary historical result must STILL NOT accept
        # an invented prematch freeze.
        #
        # Everything occurs inside a SAVEPOINT and is rolled
        # back. No test rows persist.
        # ====================================================

        sample = con.execute(
            """
            SELECT
                f.event_id,
                f.kickoff_utc

            FROM fixtures f

            WHERE f.origin =
                'HISTORICAL_RESULT_ONLY'

            ORDER BY
                f.kickoff_utc

            LIMIT 1
            """
        ).fetchone()

        if not sample:
            raise RuntimeError(
                "No historical fixture available "
                "for firewall test."
            )

        event_id = sample[0]

        test_blocked = False

        con.execute(
            "SAVEPOINT migration006_attack"
        )

        try:
            con.execute(
                """
                INSERT INTO import_batches
                (
                    batch_id,
                    batch_type,
                    source_filename,
                    file_sha256,
                    source_captured_at_utc,
                    status,
                    rows_seen,
                    rows_accepted,
                    rows_rejected,
                    parser_version,
                    notes
                )
                VALUES
                (
                    'MIG006_ATTACK_BATCH',
                    'PREMATCH_HAR',
                    'invented.har',
                    ?,
                    NULL,
                    'COMPLETED',
                    0,
                    0,
                    0,
                    'MIG006_TEST',
                    'transactional firewall test'
                )
                """,
                (
                    "f" * 64,
                ),
            )

            kickoff = con.execute(
                """
                SELECT kickoff_utc
                FROM fixtures
                WHERE event_id=?
                """,
                (event_id,),
            ).fetchone()[0]

            captured = con.execute(
                """
                SELECT
                    strftime(
                        '%Y-%m-%dT%H:%M:%SZ',
                        datetime(?, '-1 day')
                    )
                """,
                (kickoff,),
            ).fetchone()[0]

            try:
                con.execute(
                    """
                    INSERT INTO prematch_freezes
                    (
                        freeze_id,
                        event_id,
                        source_batch_id,
                        captured_at_utc,
                        parser_version,
                        snapshot_sha256,
                        raw_market_json
                    )
                    VALUES
                    (
                        'MIG006_ATTACK_FREEZE',
                        ?,
                        'MIG006_ATTACK_BATCH',
                        ?,
                        'MIG006_TEST',
                        ?,
                        '{}'
                    )
                    """,
                    (
                        event_id,
                        captured,
                        "e" * 64,
                    ),
                )

            except sqlite3.IntegrityError as exc:
                message = str(exc)

                if (
                    "exact audited legacy authorization required"
                    in message
                ):
                    test_blocked = True
                else:
                    raise

        finally:
            con.execute(
                "ROLLBACK TO migration006_attack"
            )

            con.execute(
                "RELEASE migration006_attack"
            )

        if not test_blocked:
            raise RuntimeError(
                "Unauthorized historical freeze "
                "was not blocked."
            )

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        auth_count = con.execute(
            """
            SELECT COUNT(*)
            FROM legacy_prematch_authorizations
            """
        ).fetchone()[0]

        canonical_count = con.execute(
            """
            SELECT COUNT(*)
            FROM canonical_similarity_freezes
            """
        ).fetchone()[0]

        freeze_count = con.execute(
            """
            SELECT COUNT(*)
            FROM prematch_freezes
            """
        ).fetchone()[0]

        quote_count = con.execute(
            """
            SELECT COUNT(*)
            FROM market_quotes
            """
        ).fetchone()[0]

        pair_count = con.execute(
            """
            SELECT COUNT(*)
            FROM odds_result_pairs
            """
        ).fetchone()[0]

        all_similarity = con.execute(
            """
            SELECT COUNT(*)
            FROM v_similarity_all_captures
            """
        ).fetchone()[0]

        canonical_similarity = con.execute(
            """
            SELECT COUNT(*)
            FROM v_similarity_eligible
            """
        ).fetchone()[0]

        print("=" * 96)
        print(
            "VIRTUAL_FOOTBALL_AUTO — MIGRATION 006"
        )
        print("=" * 96)

        print(
            f"Schema version                  : "
            f"{schema_version}"
        )

        print(
            "Legacy authorization ledger     : VERIFIED"
        )

        print(
            "SportyBet probability storage   : VERIFIED"
        )

        print(
            "Historical authorization firewall: VERIFIED"
        )

        print(
            "Canonical selection layer       : VERIFIED"
        )

        print(
            "All-capture similarity view     : VERIFIED"
        )

        print(
            "Canonical similarity view       : VERIFIED"
        )

        print(
            f"Legacy authorizations           : "
            f"{auth_count}"
        )

        print(
            f"Canonical selections            : "
            f"{canonical_count}"
        )

        print(
            f"Prematch freezes                : "
            f"{freeze_count}"
        )

        print(
            f"Market quotes                   : "
            f"{quote_count}"
        )

        print(
            f"Odds-result pairs               : "
            f"{pair_count}"
        )

        print(
            f"Similarity all captures         : "
            f"{all_similarity}"
        )

        print(
            f"Similarity canonical            : "
            f"{canonical_similarity}"
        )

        print(
            "Unauthorized historical freeze  : BLOCKED"
        )

        print(
            f"Integrity check                 : "
            f"{integrity}"
        )

        print(
            f"Foreign-key errors              : "
            f"{len(fk)}"
        )

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: {integrity}"
            )

        if fk:
            raise RuntimeError(
                f"Foreign-key failures: {fk}"
            )

        print(
            "STATUS                          : PASS"
        )

        print("=" * 96)

    finally:
        con.close()


if __name__ == "__main__":
    main()
