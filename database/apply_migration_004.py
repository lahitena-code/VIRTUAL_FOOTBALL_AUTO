from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"

SQL = r"""
PRAGMA foreign_keys = ON;

-- ============================================================
-- CANONICAL VIRTUAL ROUND REGISTRY
-- ============================================================

CREATE TABLE IF NOT EXISTS virtual_rounds (
    round_key TEXT PRIMARY KEY,

    league_key TEXT NOT NULL
        REFERENCES virtual_leagues(league_key),

    kickoff_utc TEXT NOT NULL,

    observed_sequence INTEGER NOT NULL
        CHECK (observed_sequence >= 1),

    complete_sequence INTEGER
        CHECK (
            complete_sequence IS NULL
            OR complete_sequence >= 1
        ),

    expected_fixture_count INTEGER NOT NULL
        CHECK (expected_fixture_count >= 1),

    actual_fixture_count INTEGER NOT NULL
        CHECK (actual_fixture_count >= 1),

    expected_participant_count INTEGER NOT NULL
        CHECK (expected_participant_count >= 2),

    actual_participant_count INTEGER NOT NULL
        CHECK (actual_participant_count >= 2),

    round_status TEXT NOT NULL
        CHECK (
            round_status IN (
                'COMPLETE',
                'PARTIAL'
            )
        ),

    roster_signature TEXT NOT NULL,

    fixture_signature TEXT NOT NULL,

    created_at_utc TEXT NOT NULL
        DEFAULT (
            strftime(
                '%Y-%m-%dT%H:%M:%fZ',
                'now'
            )
        ),

    UNIQUE(
        league_key,
        kickoff_utc
    ),

    UNIQUE(
        league_key,
        observed_sequence
    ),

    UNIQUE(
        league_key,
        complete_sequence
    ),

    CHECK (
        (
            round_status='COMPLETE'
            AND actual_fixture_count =
                expected_fixture_count
            AND actual_participant_count =
                expected_participant_count
            AND complete_sequence IS NOT NULL
        )
        OR
        (
            round_status='PARTIAL'
            AND complete_sequence IS NULL
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_virtual_rounds_league_time
ON virtual_rounds(
    league_key,
    kickoff_utc
);

CREATE INDEX IF NOT EXISTS idx_virtual_rounds_status
ON virtual_rounds(
    league_key,
    round_status,
    kickoff_utc
);

-- ============================================================
-- ROUND REGISTRY IS IMMUTABLE AFTER CREATION
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_virtual_round_no_update
BEFORE UPDATE ON virtual_rounds
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable virtual round: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_virtual_round_no_delete
BEFORE DELETE ON virtual_rounds
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable virtual round: DELETE forbidden'
    );
END;

-- ============================================================
-- FIXTURE ROUND ASSIGNMENT MUST MATCH LEAGUE + KICKOFF
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_fixture_round_assignment_valid
BEFORE UPDATE OF round_key, round_sequence
ON fixtures
WHEN NEW.round_key IS NOT NULL
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM virtual_rounds vr
            WHERE vr.round_key = NEW.round_key
              AND vr.league_key = NEW.league_key
              AND vr.kickoff_utc = NEW.kickoff_utc
              AND vr.observed_sequence =
                  NEW.round_sequence
        )
        THEN RAISE(
            ABORT,
            'fixture round assignment rejected: round identity mismatch'
        )
    END;
END;

-- ============================================================
-- COMPLETE ROUNDS ONLY:
-- allowed source for future historical round-regime features
-- ============================================================

CREATE VIEW IF NOT EXISTS v_complete_historical_rounds AS
SELECT
    vr.round_key,
    vr.league_key,
    l.league_name,
    vr.kickoff_utc,
    vr.observed_sequence,
    vr.complete_sequence,
    vr.expected_fixture_count,
    vr.actual_fixture_count,
    vr.expected_participant_count,
    vr.actual_participant_count,
    vr.roster_signature,
    vr.fixture_signature

FROM virtual_rounds vr

JOIN virtual_leagues l
  ON l.league_key = vr.league_key

WHERE vr.round_status='COMPLETE';

-- ============================================================
-- PARTIAL ROUNDS:
-- retained for audit / team history but not round modelling
-- ============================================================

CREATE VIEW IF NOT EXISTS v_partial_historical_rounds AS
SELECT
    vr.round_key,
    vr.league_key,
    l.league_name,
    vr.kickoff_utc,
    vr.observed_sequence,
    vr.expected_fixture_count,
    vr.actual_fixture_count,
    vr.expected_participant_count,
    vr.actual_participant_count,
    vr.roster_signature,
    vr.fixture_signature

FROM virtual_rounds vr

JOIN virtual_leagues l
  ON l.league_key = vr.league_key

WHERE vr.round_status='PARTIAL';
"""


def main():
    con = sqlite3.connect(DB)

    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA busy_timeout = 5000")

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
            or project[0] != EXPECTED_PROJECT
        ):
            raise RuntimeError(
                "Wrong database project identity."
            )

        current_version = (
            version[0]
            if version
            else None
        )

        already = con.execute(
            """
            SELECT 1
            FROM schema_migrations
            WHERE version=4
            """
        ).fetchone()

        if already:
            print(
                "Migration 004 already applied."
            )

        else:
            if current_version != "3":
                raise RuntimeError(
                    f"Expected schema version 3, "
                    f"got {current_version!r}"
                )

            con.executescript(SQL)

            con.execute(
                """
                INSERT INTO schema_migrations
                    (version, name)
                VALUES
                    (
                        4,
                        'CANONICAL_VIRTUAL_ROUNDS'
                    )
                """
            )

            con.execute(
                """
                UPDATE project_meta
                SET value='4'
                WHERE key='schema_version'
                """
            )

            con.commit()

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()[0]

        round_table = con.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type='table'
              AND name='virtual_rounds'
            """
        ).fetchone()

        complete_view = con.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type='view'
              AND name='v_complete_historical_rounds'
            """
        ).fetchone()

        partial_view = con.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type='view'
              AND name='v_partial_historical_rounds'
            """
        ).fetchone()

        triggers = {
            row[0]
            for row in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='trigger'
                """
            )
        }

        required_triggers = {
            "trg_virtual_round_no_update",
            "trg_virtual_round_no_delete",
            "trg_fixture_round_assignment_valid",
        }

        missing = (
            required_triggers
            - triggers
        )

        print("=" * 80)
        print(
            "VIRTUAL_FOOTBALL_AUTO — MIGRATION 004"
        )
        print("=" * 80)

        print(
            f"Schema version       : {version}"
        )

        print(
            "Round registry        : "
            + (
                "VERIFIED"
                if round_table
                else "MISSING"
            )
        )

        print(
            "Complete-round view   : "
            + (
                "VERIFIED"
                if complete_view
                else "MISSING"
            )
        )

        print(
            "Partial-round view    : "
            + (
                "VERIFIED"
                if partial_view
                else "MISSING"
            )
        )

        print(
            f"Integrity check      : {integrity}"
        )

        print(
            f"Foreign-key errors   : {len(fk)}"
        )

        if not round_table:
            raise RuntimeError(
                "virtual_rounds table missing"
            )

        if not complete_view:
            raise RuntimeError(
                "complete round view missing"
            )

        if not partial_view:
            raise RuntimeError(
                "partial round view missing"
            )

        if missing:
            raise RuntimeError(
                f"Missing triggers: "
                f"{sorted(missing)}"
            )

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: {integrity}"
            )

        if fk:
            raise RuntimeError(
                f"Foreign-key failures: {fk}"
            )

        rounds = con.execute(
            """
            SELECT COUNT(*)
            FROM virtual_rounds
            """
        ).fetchone()[0]

        assigned = con.execute(
            """
            SELECT COUNT(*)
            FROM fixtures
            WHERE round_key IS NOT NULL
            """
        ).fetchone()[0]

        print(
            f"Rounds currently     : {rounds}"
        )

        print(
            f"Fixtures assigned    : {assigned}"
        )

        print(
            "Round immutability   : VERIFIED"
        )

        print(
            "STATUS               : PASS"
        )

        print("=" * 80)

    finally:
        con.close()


if __name__ == "__main__":
    main()
