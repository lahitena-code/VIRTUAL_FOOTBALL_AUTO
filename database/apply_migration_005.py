from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"

SQL = r"""
PRAGMA foreign_keys = ON;

-- ============================================================
-- LEAKAGE-SAFE BEHAVIOUR FEATURE SNAPSHOTS
--
-- HISTORICAL_REPLAY:
-- features reconstructed from information that existed strictly
-- before the historical fixture kickoff.
--
-- PROSPECTIVE:
-- features calculated for a future captured fixture.
-- ============================================================

CREATE TABLE IF NOT EXISTS behavior_feature_snapshots (
    snapshot_id TEXT PRIMARY KEY,

    event_id TEXT NOT NULL
        REFERENCES fixtures(event_id),

    snapshot_mode TEXT NOT NULL
        CHECK (
            snapshot_mode IN (
                'HISTORICAL_REPLAY',
                'PROSPECTIVE'
            )
        ),

    feature_version TEXT NOT NULL,

    builder_version TEXT NOT NULL,

    as_of_utc TEXT NOT NULL,

    history_cutoff_rule TEXT NOT NULL
        CHECK (
            history_cutoff_rule =
            'STRICTLY_BEFORE_KICKOFF'
        ),

    history_fixture_count INTEGER NOT NULL
        CHECK (history_fixture_count >= 0),

    history_complete_round_count INTEGER NOT NULL
        CHECK (history_complete_round_count >= 0),

    max_history_kickoff_utc TEXT,

    max_complete_round_kickoff_utc TEXT,

    feature_json TEXT NOT NULL,

    feature_sha256 TEXT NOT NULL,

    created_at_utc TEXT NOT NULL
        DEFAULT (
            strftime(
                '%Y-%m-%dT%H:%M:%fZ',
                'now'
            )
        ),

    UNIQUE(
        event_id,
        feature_version
    ),

    CHECK (
        (
            history_fixture_count = 0
            AND max_history_kickoff_utc IS NULL
        )
        OR
        (
            history_fixture_count > 0
            AND max_history_kickoff_utc IS NOT NULL
        )
    ),

    CHECK (
        (
            history_complete_round_count = 0
            AND max_complete_round_kickoff_utc IS NULL
        )
        OR
        (
            history_complete_round_count > 0
            AND max_complete_round_kickoff_utc IS NOT NULL
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_behavior_features_event
ON behavior_feature_snapshots(
    event_id,
    feature_version
);

CREATE INDEX IF NOT EXISTS idx_behavior_features_asof
ON behavior_feature_snapshots(
    as_of_utc
);

-- ============================================================
-- SNAPSHOT TIME MUST EQUAL FIXTURE KICKOFF
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_behavior_feature_asof_identity
BEFORE INSERT ON behavior_feature_snapshots
BEGIN
    SELECT CASE
        WHEN NEW.as_of_utc <> (
            SELECT kickoff_utc
            FROM fixtures
            WHERE event_id = NEW.event_id
        )
        THEN RAISE(
            ABORT,
            'feature rejected: as_of must equal fixture kickoff'
        )
    END;
END;

-- ============================================================
-- HISTORICAL / PROSPECTIVE MODE MUST MATCH FIXTURE ORIGIN
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_behavior_feature_mode_origin
BEFORE INSERT ON behavior_feature_snapshots
BEGIN
    SELECT CASE
        WHEN NEW.snapshot_mode='HISTORICAL_REPLAY'
         AND NOT EXISTS (
            SELECT 1
            FROM fixtures
            WHERE event_id=NEW.event_id
              AND origin='HISTORICAL_RESULT_ONLY'
        )
        THEN RAISE(
            ABORT,
            'feature rejected: historical mode origin mismatch'
        )

        WHEN NEW.snapshot_mode='PROSPECTIVE'
         AND NOT EXISTS (
            SELECT 1
            FROM fixtures
            WHERE event_id=NEW.event_id
              AND origin='PROSPECTIVE_PREMATCH'
        )
        THEN RAISE(
            ABORT,
            'feature rejected: prospective mode origin mismatch'
        )
    END;
END;

-- ============================================================
-- ABSOLUTE TEMPORAL FIREWALL
--
-- Latest fixture used as history must be strictly before target.
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_behavior_feature_fixture_cutoff
BEFORE INSERT ON behavior_feature_snapshots
WHEN NEW.max_history_kickoff_utc IS NOT NULL
BEGIN
    SELECT CASE
        WHEN julianday(
            NEW.max_history_kickoff_utc
        ) >= julianday(
            NEW.as_of_utc
        )
        THEN RAISE(
            ABORT,
            'feature rejected: fixture history reaches target kickoff'
        )
    END;
END;

-- ============================================================
-- ROUND HISTORY FIREWALL
--
-- Same-round results or future rounds can never enter features.
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_behavior_feature_round_cutoff
BEFORE INSERT ON behavior_feature_snapshots
WHEN NEW.max_complete_round_kickoff_utc IS NOT NULL
BEGIN
    SELECT CASE
        WHEN julianday(
            NEW.max_complete_round_kickoff_utc
        ) >= julianday(
            NEW.as_of_utc
        )
        THEN RAISE(
            ABORT,
            'feature rejected: round history reaches target kickoff'
        )
    END;
END;

-- ============================================================
-- FEATURE SNAPSHOTS ARE IMMUTABLE
-- ============================================================

CREATE TRIGGER IF NOT EXISTS trg_behavior_feature_no_update
BEFORE UPDATE ON behavior_feature_snapshots
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable behavior feature snapshot: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_behavior_feature_no_delete
BEFORE DELETE ON behavior_feature_snapshots
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable behavior feature snapshot: DELETE forbidden'
    );
END;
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

        version_row = con.execute(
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
            version_row[0]
            if version_row
            else None
        )

        already = con.execute(
            """
            SELECT 1
            FROM schema_migrations
            WHERE version=5
            """
        ).fetchone()

        if already:
            print("Migration 005 already applied.")

        else:
            if current_version != "4":
                raise RuntimeError(
                    f"Expected schema version 4, "
                    f"got {current_version!r}"
                )

            con.executescript(SQL)

            con.execute(
                """
                INSERT INTO schema_migrations
                    (version, name)
                VALUES
                    (
                        5,
                        'LEAKAGE_SAFE_BEHAVIOUR_FEATURE_STORE'
                    )
                """
            )

            con.execute(
                """
                UPDATE project_meta
                SET value='5'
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

        table_exists = con.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type='table'
              AND name='behavior_feature_snapshots'
            """
        ).fetchone()

        required = {
            "trg_behavior_feature_asof_identity",
            "trg_behavior_feature_mode_origin",
            "trg_behavior_feature_fixture_cutoff",
            "trg_behavior_feature_round_cutoff",
            "trg_behavior_feature_no_update",
            "trg_behavior_feature_no_delete",
        }

        present = {
            row[0]
            for row in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='trigger'
                """
            )
        }

        missing = required - present

        version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()[0]

        feature_rows = con.execute(
            """
            SELECT COUNT(*)
            FROM behavior_feature_snapshots
            """
        ).fetchone()[0]

        print("=" * 82)
        print(
            "VIRTUAL_FOOTBALL_AUTO — MIGRATION 005"
        )
        print("=" * 82)

        print(
            f"Schema version        : {version}"
        )

        print(
            "Feature store         : "
            + (
                "VERIFIED"
                if table_exists
                else "MISSING"
            )
        )

        print(
            "Temporal firewall     : "
            + (
                "VERIFIED"
                if not missing
                else "FAILED"
            )
        )

        print(
            f"Feature rows          : {feature_rows}"
        )

        print(
            f"Integrity check       : {integrity}"
        )

        print(
            f"Foreign-key errors    : {len(fk)}"
        )

        if not table_exists:
            raise RuntimeError(
                "Feature store missing."
            )

        if missing:
            raise RuntimeError(
                f"Missing feature triggers: "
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

        print(
            "Snapshot immutability : VERIFIED"
        )

        print(
            "STATUS                : PASS"
        )

        print("=" * 82)

    finally:
        con.close()


if __name__ == "__main__":
    main()
