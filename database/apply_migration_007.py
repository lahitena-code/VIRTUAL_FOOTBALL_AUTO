from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"


CREATE_NEW_TABLE = r"""
CREATE TABLE market_quotes_new (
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
        CHECK (
            odds_decimal >= 1.0
        ),

    raw_implied_prob REAL NOT NULL
        CHECK (
            raw_implied_prob > 0.0
            AND raw_implied_prob <= 1.0
        ),

    raw_market_id TEXT,

    raw_outcome_id TEXT,

    quote_payload_json TEXT,

    source_probability REAL
        CHECK (
            source_probability IS NULL
            OR (
                source_probability >= 0.0
                AND source_probability <= 1.0
            )
        ),

    UNIQUE(
        freeze_id,
        market_code,
        line_key,
        outcome_code
    )
);
"""


RECREATE_SQL = r"""
CREATE INDEX idx_market_quotes_lookup
ON market_quotes(
    market_code,
    line_key,
    outcome_code,
    odds_decimal
);


CREATE TRIGGER trg_quote_block_after_seal
BEFORE INSERT ON market_quotes
BEGIN
    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM freeze_seals s
            WHERE s.freeze_id =
                  NEW.freeze_id
        )
        THEN RAISE(
            ABORT,
            'sealed freeze: additional quotes forbidden'
        )
    END;
END;


CREATE TRIGGER trg_quote_no_delete
BEFORE DELETE ON market_quotes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable market quote: DELETE forbidden'
    );
END;


CREATE TRIGGER trg_quote_no_update
BEFORE UPDATE ON market_quotes
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable market quote: UPDATE forbidden'
    );
END;


CREATE TRIGGER trg_seal_quote_count
BEFORE INSERT ON freeze_seals
BEGIN
    SELECT CASE
        WHEN NEW.quote_count <> (
            SELECT COUNT(*)
            FROM market_quotes q
            WHERE q.freeze_id =
                  NEW.freeze_id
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
"""


def iso(dt: datetime) -> str:
    return (
        dt.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_iso(value: str) -> datetime:
    text = value

    if text.endswith("Z"):
        text = (
            text[:-1]
            + "+00:00"
        )

    dt = datetime.fromisoformat(
        text
    )

    if dt.tzinfo is None:
        dt = dt.replace(
            tzinfo=timezone.utc
        )

    return dt.astimezone(
        timezone.utc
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
            WHERE version=7
            """
        ).fetchone()

        if already:
            print(
                "Migration 007 already applied."
            )

        else:
            if (
                not version
                or version[0] != "6"
            ):
                raise RuntimeError(
                    "Expected schema version 6, "
                    f"got {version[0] if version else None!r}"
                )

            # ------------------------------------------------
            # This rebuild is intentionally permitted only
            # while the prematch corpus is still empty.
            # ------------------------------------------------

            counts = {}

            for table in (
                "prematch_freezes",
                "market_quotes",
                "freeze_seals",
                "odds_result_pairs",
                "canonical_similarity_freezes",
            ):
                counts[table] = con.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM {table}
                    """
                ).fetchone()[0]

            nonzero = {
                k: v
                for k, v in counts.items()
                if v != 0
            }

            if nonzero:
                raise RuntimeError(
                    "Migration 007 requires empty "
                    "prematch storage. Found: "
                    f"{nonzero}"
                )

            con.execute("BEGIN")

            # The seal trigger references market_quotes,
            # so remove it while rebuilding the table.

            con.execute(
                """
                DROP TRIGGER IF EXISTS
                trg_seal_quote_count
                """
            )

            con.execute(
                """
                DROP TRIGGER IF EXISTS
                trg_quote_block_after_seal
                """
            )

            con.execute(
                """
                DROP TRIGGER IF EXISTS
                trg_quote_no_delete
                """
            )

            con.execute(
                """
                DROP TRIGGER IF EXISTS
                trg_quote_no_update
                """
            )

            con.execute(
                """
                DROP INDEX IF EXISTS
                idx_market_quotes_lookup
                """
            )

            con.executescript(
                CREATE_NEW_TABLE
            )

            con.execute(
                """
                DROP TABLE market_quotes
                """
            )

            con.execute(
                """
                ALTER TABLE market_quotes_new
                RENAME TO market_quotes
                """
            )

            con.executescript(
                RECREATE_SQL
            )

            con.execute(
                """
                INSERT INTO schema_migrations
                    (version, name)
                VALUES
                    (
                        7,
                        'PRESERVE_SOURCE_ODDS_EQUAL_TO_ONE'
                    )
                """
            )

            con.execute(
                """
                UPDATE project_meta
                SET value='7'
                WHERE key='schema_version'
                """
            )

            con.commit()

        # ====================================================
        # SCHEMA VERIFICATION
        # ====================================================

        schema_version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()[0]

        columns = {
            row[1]: row
            for row in con.execute(
                """
                PRAGMA table_info(
                    market_quotes
                )
                """
            )
        }

        if (
            "source_probability"
            not in columns
        ):
            raise RuntimeError(
                "source_probability missing."
            )

        sql = con.execute(
            """
            SELECT sql
            FROM sqlite_master
            WHERE type='table'
              AND name='market_quotes'
            """
        ).fetchone()[0]

        normalized = (
            sql.replace(
                "\n",
                " "
            )
            .replace(
                "\t",
                " "
            )
        )

        if (
            "odds_decimal >= 1.0"
            not in normalized
        ):
            raise RuntimeError(
                "Odds >= 1.0 constraint "
                "not installed."
            )

        # ====================================================
        # TRANSACTIONAL ATTACK / ACCEPTANCE TEST
        #
        # Prove:
        #   genuine historical authorization can reach quote
        #   storage,
        #   odds 1.00 is accepted,
        #   odds below 1.00 is rejected.
        #
        # Everything is rolled back.
        # ====================================================

        fixture = con.execute(
            """
            SELECT
                f.event_id,
                f.league_key,
                f.home_team_key,
                f.away_team_key,
                f.kickoff_utc

            FROM fixtures f

            JOIN verified_results vr
              ON vr.event_id =
                 f.event_id

            WHERE f.origin =
                'HISTORICAL_RESULT_ONLY'

            ORDER BY
                f.kickoff_utc

            LIMIT 1
            """
        ).fetchone()

        if not fixture:
            raise RuntimeError(
                "No historical fixture for test."
            )

        (
            event_id,
            league_key,
            home_team_key,
            away_team_key,
            kickoff_text,
        ) = fixture

        kickoff = parse_iso(
            kickoff_text
        )

        request_started = (
            kickoff
            - timedelta(hours=2)
        )

        response_completed = (
            kickoff
            - timedelta(hours=1)
        )

        file_hash = "7" * 64
        snapshot_hash = "8" * 64
        raw_event_hash = "9" * 64

        accepted_one = False
        rejected_below_one = False

        con.execute(
            "SAVEPOINT mig007_test"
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
                    'MIG007_BATCH',
                    'PREMATCH_HAR',
                    'mig007_test.har',
                    ?,
                    ?,
                    'COMPLETED',
                    1,
                    1,
                    0,
                    'MIG007_TEST',
                    'transactional migration test'
                )
                """,
                (
                    file_hash,
                    iso(request_started),
                ),
            )

            con.execute(
                """
                INSERT INTO
                legacy_prematch_authorizations
                (
                    authorization_id,
                    event_id,
                    league_key,
                    home_team_key,
                    away_team_key,
                    source_filename,
                    source_file_sha256,
                    endpoint,
                    request_started_at_utc,
                    response_completed_at_utc,
                    kickoff_utc,
                    snapshot_sha256,
                    raw_event_sha256,
                    market_scope,
                    audit_version
                )
                VALUES
                (
                    'MIG007_AUTH',
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?,
                    'CORE_1X2_TOTALS',
                    'MIG007_TEST'
                )
                """,
                (
                    event_id,
                    league_key,
                    home_team_key,
                    away_team_key,
                    "mig007_test.har",
                    file_hash,
                    "/api/ke/factsCenter/pcEvents",
                    iso(request_started),
                    iso(response_completed),
                    iso(kickoff),
                    snapshot_hash,
                    raw_event_hash,
                ),
            )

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
                    'MIG007_FREEZE',
                    ?,
                    'MIG007_BATCH',
                    ?,
                    'MIG007_TEST',
                    ?,
                    '{}'
                )
                """,
                (
                    event_id,
                    iso(response_completed),
                    snapshot_hash,
                ),
            )

            con.execute(
                """
                INSERT INTO market_quotes
                (
                    freeze_id,
                    market_code,
                    market_name,
                    line_key,
                    line_value,
                    outcome_code,
                    outcome_name,
                    odds_decimal,
                    raw_implied_prob,
                    raw_market_id,
                    raw_outcome_id,
                    quote_payload_json,
                    source_probability
                )
                VALUES
                (
                    'MIG007_FREEZE',
                    'TOTALS',
                    'Over/Under',
                    '9.5',
                    9.5,
                    'UNDER',
                    'Under 9.5',
                    1.00,
                    1.00,
                    '18',
                    '13',
                    '{}',
                    0.999
                )
                """
            )

            accepted_one = True

            try:
                con.execute(
                    """
                    INSERT INTO market_quotes
                    (
                        freeze_id,
                        market_code,
                        market_name,
                        line_key,
                        line_value,
                        outcome_code,
                        outcome_name,
                        odds_decimal,
                        raw_implied_prob,
                        raw_market_id,
                        raw_outcome_id,
                        quote_payload_json,
                        source_probability
                    )
                    VALUES
                    (
                        'MIG007_FREEZE',
                        'TOTALS',
                        'Over/Under',
                        '10.5',
                        10.5,
                        'UNDER',
                        'Under 10.5',
                        0.99,
                        1.00,
                        '18',
                        '13',
                        '{}',
                        0.999
                    )
                    """
                )

            except sqlite3.IntegrityError:
                rejected_below_one = True

        finally:
            con.execute(
                "ROLLBACK TO mig007_test"
            )

            con.execute(
                "RELEASE mig007_test"
            )

        if not accepted_one:
            raise RuntimeError(
                "Odds 1.00 acceptance failed."
            )

        if not rejected_below_one:
            raise RuntimeError(
                "Odds below 1.00 was not rejected."
            )

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        quote_count = con.execute(
            """
            SELECT COUNT(*)
            FROM market_quotes
            """
        ).fetchone()[0]

        freeze_count = con.execute(
            """
            SELECT COUNT(*)
            FROM prematch_freezes
            """
        ).fetchone()[0]

        print("=" * 96)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "MIGRATION 007"
        )
        print("=" * 96)

        print(
            f"Schema version             : "
            f"{schema_version}"
        )

        print(
            "Source odds 1.00           : ACCEPTED"
        )

        print(
            "Source odds <1.00          : BLOCKED"
        )

        print(
            "SportyBet probability field: PRESERVED"
        )

        print(
            f"Prematch freezes           : "
            f"{freeze_count}"
        )

        print(
            f"Market quotes              : "
            f"{quote_count}"
        )

        print(
            f"Integrity check            : "
            f"{integrity}"
        )

        print(
            f"Foreign-key errors         : "
            f"{len(fk)}"
        )

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: "
                f"{integrity}"
            )

        if fk:
            raise RuntimeError(
                f"Foreign-key failures: {fk}"
            )

        if freeze_count != 0:
            raise RuntimeError(
                "Migration test leaked a freeze."
            )

        if quote_count != 0:
            raise RuntimeError(
                "Migration test leaked a quote."
            )

        print(
            "Transactional test writes : 0 persisted"
        )

        print(
            "STATUS                     : PASS"
        )

        print("=" * 96)

    finally:
        con.close()


if __name__ == "__main__":
    main()
