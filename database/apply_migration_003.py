from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
SQL_PATH = ROOT / "database" / "schema_v3_result_provenance.sql"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"


def main():
    con = sqlite3.connect(DB)

    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA busy_timeout = 5000")

        # ----------------------------------------------------
        # PROJECT IDENTITY
        # ----------------------------------------------------

        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        if not project or project[0] != EXPECTED_PROJECT:
            raise RuntimeError(
                "Wrong or missing database project identity."
            )

        # ----------------------------------------------------
        # CURRENT SCHEMA VERSION
        # ----------------------------------------------------

        row = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()

        current_version = row[0] if row else None

        already = con.execute(
            """
            SELECT 1
            FROM schema_migrations
            WHERE version=3
            """
        ).fetchone()

        if already:
            print("Migration 003 already applied.")

        else:
            if current_version != "2":
                raise RuntimeError(
                    f"Expected schema version 2, "
                    f"got {current_version!r}"
                )

            if not SQL_PATH.exists():
                raise RuntimeError(
                    f"Missing migration SQL: {SQL_PATH}"
                )

            # ------------------------------------------------
            # APPLY MIGRATION
            # ------------------------------------------------

            con.executescript(
                SQL_PATH.read_text(encoding="utf-8")
            )

            con.execute(
                """
                INSERT INTO schema_migrations
                    (version, name)
                VALUES
                    (
                        3,
                        'RESULT_SOURCE_PROVENANCE'
                    )
                """
            )

            con.execute(
                """
                UPDATE project_meta
                SET value='3'
                WHERE key='schema_version'
                """
            )

            con.commit()

        # ----------------------------------------------------
        # VERIFY
        # ----------------------------------------------------

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk_errors = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        table_exists = con.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type='table'
              AND name='result_observation_sources'
            """
        ).fetchone()

        triggers = {
            r[0]
            for r in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='trigger'
                """
            )
        }

        required = {
            "trg_result_source_no_update",
            "trg_result_source_no_delete",
        }

        missing = required - triggers

        version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()[0]

        print("=" * 76)
        print("VIRTUAL_FOOTBALL_AUTO — MIGRATION 003")
        print("=" * 76)
        print(f"Schema version      : {version}")
        print(
            "Provenance table    : "
            + ("VERIFIED" if table_exists else "MISSING")
        )
        print(f"Integrity check     : {integrity}")
        print(f"Foreign-key errors  : {len(fk_errors)}")

        if not table_exists:
            raise RuntimeError(
                "result_observation_sources table missing"
            )

        if missing:
            raise RuntimeError(
                f"Missing provenance triggers: {sorted(missing)}"
            )

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: {integrity}"
            )

        if fk_errors:
            raise RuntimeError(
                f"Foreign-key failures: {fk_errors}"
            )

        print("Source immutability : VERIFIED")
        print("STATUS              : PASS")
        print("=" * 76)

    finally:
        con.close()


if __name__ == "__main__":
    main()
