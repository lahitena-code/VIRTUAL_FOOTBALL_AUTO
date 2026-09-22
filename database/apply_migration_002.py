from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
MIGRATION = ROOT / "database" / "schema_v2_origin_firewall.sql"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"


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

        if not project or project[0] != EXPECTED_PROJECT:
            raise RuntimeError(
                "Wrong or missing database project identity."
            )

        already = con.execute(
            """
            SELECT 1
            FROM schema_migrations
            WHERE version=2
            """
        ).fetchone()

        if already:
            print("Migration 002 already applied.")
        else:
            sql = MIGRATION.read_text(encoding="utf-8")

            con.executescript(sql)

            con.execute(
                """
                INSERT INTO schema_migrations
                    (version, name)
                VALUES
                    (2, 'HISTORICAL_PROSPECTIVE_ORIGIN_FIREWALL')
                """
            )

            con.execute(
                """
                UPDATE project_meta
                SET value='2'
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

        trigger_count = con.execute(
            """
            SELECT COUNT(*)
            FROM sqlite_master
            WHERE type='trigger'
            """
        ).fetchone()[0]

        version = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()[0]

        print("=" * 76)
        print("VIRTUAL_FOOTBALL_AUTO — MIGRATION 002")
        print("=" * 76)
        print(f"Schema version     : {version}")
        print(f"Triggers           : {trigger_count}")
        print(f"Integrity check    : {integrity}")
        print(f"Foreign-key errors : {len(fk)}")

        required = {
            "trg_freeze_requires_prospective_origin",
            "trg_pair_requires_prospective_origin",
            "trg_fixture_identity_no_update",
        }

        present = {
            r[0]
            for r in con.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='trigger'
                """
            )
        }

        missing = required - present

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: {integrity}"
            )

        if fk:
            raise RuntimeError(
                f"Foreign-key errors: {fk}"
            )

        if missing:
            raise RuntimeError(
                f"Missing firewall triggers: {sorted(missing)}"
            )

        print("Origin firewall     : VERIFIED")
        print("STATUS              : PASS")
        print("=" * 76)

    finally:
        con.close()


if __name__ == "__main__":
    main()
