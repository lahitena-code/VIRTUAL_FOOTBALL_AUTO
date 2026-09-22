from __future__ import annotations

import json
import sqlite3
from pathlib import Path

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "database" / "virtual_football_auto.db"
SCHEMA_PATH = ROOT / "database" / "schema_v1.sql"
IDENTITY_PATH = ROOT / "PROJECT_IDENTITY.json"


def main():
    print("=" * 76)
    print("VIRTUAL_FOOTBALL_AUTO — DATABASE INITIALIZATION")
    print("=" * 76)

    # --------------------------------------------------------
    # PROJECT ISOLATION CHECK
    # --------------------------------------------------------

    if ROOT.name != EXPECTED_PROJECT:
        raise RuntimeError(
            f"WRONG PROJECT ROOT: {ROOT}\n"
            f"Expected directory name: {EXPECTED_PROJECT}"
        )

    if not IDENTITY_PATH.exists():
        raise RuntimeError(
            f"Missing project identity file: {IDENTITY_PATH}"
        )

    identity = json.loads(
        IDENTITY_PATH.read_text(encoding="utf-8")
    )

    actual_project = identity.get("project_id")

    if actual_project != EXPECTED_PROJECT:
        raise RuntimeError(
            "PROJECT IDENTITY FAILURE\n"
            f"Expected: {EXPECTED_PROJECT}\n"
            f"Found   : {actual_project}"
        )

    if not SCHEMA_PATH.exists():
        raise RuntimeError(
            f"Missing schema: {SCHEMA_PATH}"
        )

    print(f"Project root       : {ROOT}")
    print(f"Project identity   : {actual_project}")
    print(f"Schema             : {SCHEMA_PATH}")
    print(f"Database           : {DB_PATH}")

    # --------------------------------------------------------
    # OPEN DATABASE
    # --------------------------------------------------------

    con = sqlite3.connect(DB_PATH)

    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")
        con.execute("PRAGMA busy_timeout = 5000")

        schema = SCHEMA_PATH.read_text(
            encoding="utf-8"
        )

        # ----------------------------------------------------
        # APPLY FOUNDATION SCHEMA
        # ----------------------------------------------------

        con.executescript(schema)

        # ----------------------------------------------------
        # PROJECT IDENTITY STORED INSIDE DB
        # ----------------------------------------------------

        meta = {
            "project_id":
                "VIRTUAL_FOOTBALL_AUTO",

            "project_type":
                "VIRTUAL_FOOTBALL",

            "database_role":
                "STANDALONE_VIRTUAL_FOOTBALL_REGISTRY",

            "historical_odds_policy":
                "NEVER_RECONSTRUCT_OR_INVENT",

            "historical_result_policy":
                "RESULT_ONLY_BEHAVIOUR_LEARNING",

            "prematch_policy":
                "GENUINE_CAPTURE_BEFORE_KICKOFF",

            "similarity_policy":
                "GENUINE_FROZEN_PREMATCH_ODDS_ONLY",

            "future_leakage_policy":
                "FORBIDDEN",

            "schema_version":
                "1",
        }

        for key, value in meta.items():
            con.execute(
                """
                INSERT OR IGNORE INTO project_meta
                    (key, value)
                VALUES (?, ?)
                """,
                (key, value),
            )

        con.execute(
            """
            INSERT OR IGNORE INTO schema_migrations
                (version, name)
            VALUES
                (1, 'FOUNDATION_DATA_FIREWALL')
            """
        )

        con.commit()

        # ----------------------------------------------------
        # FOUNDATION AUDIT
        # ----------------------------------------------------

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk_errors = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        tables = con.execute(
            """
            SELECT COUNT(*)
            FROM sqlite_master
            WHERE type='table'
              AND name NOT LIKE 'sqlite_%'
            """
        ).fetchone()[0]

        views = con.execute(
            """
            SELECT COUNT(*)
            FROM sqlite_master
            WHERE type='view'
            """
        ).fetchone()[0]

        triggers = con.execute(
            """
            SELECT COUNT(*)
            FROM sqlite_master
            WHERE type='trigger'
            """
        ).fetchone()[0]

        print("-" * 76)
        print(f"Schema version     : 1")
        print(f"Tables             : {tables}")
        print(f"Views              : {views}")
        print(f"Triggers           : {triggers}")
        print(f"Integrity check    : {integrity}")
        print(f"Foreign-key errors : {len(fk_errors)}")
        print("-" * 76)

        if integrity != "ok":
            raise RuntimeError(
                f"SQLite integrity failure: {integrity}"
            )

        if fk_errors:
            raise RuntimeError(
                f"Foreign-key failures: {fk_errors}"
            )

        stored_project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        if not stored_project:
            raise RuntimeError(
                "Database project identity missing."
            )

        if stored_project[0] != EXPECTED_PROJECT:
            raise RuntimeError(
                "Database belongs to wrong project."
            )

        print("DATABASE IDENTITY  : VERIFIED")
        print("STATUS             : PASS")
        print("=" * 76)

    finally:
        con.close()


if __name__ == "__main__":
    main()
