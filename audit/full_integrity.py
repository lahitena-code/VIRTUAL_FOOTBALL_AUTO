from __future__ import annotations

import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUT = ROOT / "reports" / "full_integrity_report.json"


EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SCHEMA = "7"

EXPECTED_HISTORICAL_FIXTURES = 9052
EXPECTED_HISTORICAL_RESULTS = 9052
EXPECTED_HBV1 = 9052

EXPECTED_LEGACY_FREEZES = 789
EXPECTED_LEGACY_QUOTES = 18147
EXPECTED_LEGACY_SEALS = 789
EXPECTED_LEGACY_PAIRS = 789
EXPECTED_LEGACY_CANONICAL = 769


def scalar(c, sql, params=()):
    return c.execute(
        sql,
        params,
    ).fetchone()[0]


def main():
    c = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    try:
        meta = dict(
            c.execute(
                "SELECT key,value FROM project_meta"
            )
        )

        integrity = c.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk = c.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        total_counts = {
            t: scalar(
                c,
                f"SELECT COUNT(*) FROM {t}",
            )
            for t in (
                "fixtures",
                "verified_results",
                "behavior_feature_snapshots",
                "prematch_freezes",
                "market_quotes",
                "freeze_seals",
                "odds_result_pairs",
                "canonical_similarity_freezes",
            )
        }

        # ----------------------------------------------------
        # TEMPORAL / IMMUTABILITY STRUCTURE
        # ----------------------------------------------------

        bad_temporal = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM prematch_freezes pf
            JOIN fixtures f
              ON f.event_id=pf.event_id
            WHERE julianday(pf.captured_at_utc)
                  >= julianday(f.kickoff_utc)
            """,
        )

        unsealed = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM prematch_freezes pf
            LEFT JOIN freeze_seals s
              ON s.freeze_id=pf.freeze_id
            WHERE s.freeze_id IS NULL
            """,
        )

        canonical_dupes = scalar(
            c,
            """
            SELECT COUNT(*) - COUNT(DISTINCT event_id)
            FROM canonical_similarity_freezes
            """,
        )

        # ----------------------------------------------------
        # HISTORICAL CORPUS — MUST REMAIN IMMUTABLE
        # ----------------------------------------------------

        historical_fixtures = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM fixtures
            WHERE origin='HISTORICAL_RESULT_ONLY'
            """,
        )

        historical_results = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM verified_results vr
            JOIN fixtures f
              ON f.event_id=vr.event_id
            WHERE f.origin='HISTORICAL_RESULT_ONLY'
            """,
        )

        hbv1 = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM behavior_feature_snapshots
            WHERE snapshot_mode='HISTORICAL_REPLAY'
              AND feature_version='HBV1'
            """,
        )

        legacy_freezes = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM prematch_freezes
            WHERE freeze_id LIKE 'LEGACY_FREEZE_%'
            """,
        )

        legacy_quotes = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM market_quotes q
            JOIN prematch_freezes pf
              ON pf.freeze_id=q.freeze_id
            WHERE pf.freeze_id LIKE 'LEGACY_FREEZE_%'
            """,
        )

        legacy_seals = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM freeze_seals
            WHERE freeze_id LIKE 'LEGACY_FREEZE_%'
            """,
        )

        legacy_pairs = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM odds_result_pairs
            WHERE pair_id LIKE 'LEGACY_PAIR_%'
            """,
        )

        legacy_similarity = c.execute(
            """
            SELECT
                COUNT(*),
                COUNT(DISTINCT event_id)
            FROM v_similarity_eligible
            WHERE evidence_class='LEGACY_AUDITED'
            """
        ).fetchone()

        # ----------------------------------------------------
        # PROSPECTIVE CORPUS — ALLOWED TO GROW
        # ----------------------------------------------------

        prospective_fixtures = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM fixtures
            WHERE origin='PROSPECTIVE_PREMATCH'
            """,
        )

        prospective_freezes = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM prematch_freezes pf
            JOIN fixtures f
              ON f.event_id=pf.event_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            """,
        )

        prospective_frozen_events = scalar(
            c,
            """
            SELECT COUNT(DISTINCT pf.event_id)
            FROM prematch_freezes pf
            JOIN fixtures f
              ON f.event_id=pf.event_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            """,
        )

        prospective_quotes = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM market_quotes q
            JOIN prematch_freezes pf
              ON pf.freeze_id=q.freeze_id
            JOIN fixtures f
              ON f.event_id=pf.event_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            """,
        )

        prospective_seals = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM freeze_seals s
            JOIN prematch_freezes pf
              ON pf.freeze_id=s.freeze_id
            JOIN fixtures f
              ON f.event_id=pf.event_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            """,
        )

        prospective_results = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM verified_results vr
            JOIN fixtures f
              ON f.event_id=vr.event_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            """,
        )

        prospective_pairs = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM odds_result_pairs p
            JOIN prematch_freezes pf
              ON pf.freeze_id=p.freeze_id
            JOIN fixtures f
              ON f.event_id=pf.event_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            """,
        )

        bad_prospective_quote_counts = scalar(
            c,
            """
            SELECT COUNT(*)
            FROM (
                SELECT
                    pf.freeze_id,
                    COUNT(q.quote_id) AS n
                FROM prematch_freezes pf
                JOIN fixtures f
                  ON f.event_id=pf.event_id
                JOIN market_quotes q
                  ON q.freeze_id=pf.freeze_id
                WHERE f.origin='PROSPECTIVE_PREMATCH'
                GROUP BY pf.freeze_id
                HAVING n <> 23
            )
            """,
        )

        # ----------------------------------------------------
        # CHECKS
        # ----------------------------------------------------

        checks = {
            "project_id":
                meta.get("project_id")
                == EXPECTED_PROJECT,

            "schema_version":
                meta.get("schema_version")
                == EXPECTED_SCHEMA,

            "integrity":
                integrity == "ok",

            "foreign_keys":
                len(fk) == 0,

            "prematch_before_kickoff":
                bad_temporal == 0,

            "all_freezes_sealed":
                unsealed == 0,

            "canonical_unique":
                canonical_dupes == 0,

            "historical_fixtures_9052":
                historical_fixtures
                == EXPECTED_HISTORICAL_FIXTURES,

            "historical_results_9052":
                historical_results
                == EXPECTED_HISTORICAL_RESULTS,

            "HBV1_9052":
                hbv1 == EXPECTED_HBV1,

            "legacy_freezes_789":
                legacy_freezes
                == EXPECTED_LEGACY_FREEZES,

            "legacy_quotes_18147":
                legacy_quotes
                == EXPECTED_LEGACY_QUOTES,

            "legacy_seals_789":
                legacy_seals
                == EXPECTED_LEGACY_SEALS,

            "legacy_pairs_789":
                legacy_pairs
                == EXPECTED_LEGACY_PAIRS,

            "legacy_similarity_769":
                legacy_similarity
                == (
                    EXPECTED_LEGACY_CANONICAL,
                    EXPECTED_LEGACY_CANONICAL,
                ),

            "prospective_all_have_freeze":
                prospective_frozen_events
                == prospective_fixtures,

            "prospective_freezes_sealed":
                prospective_seals
                == prospective_freezes,

            "prospective_quote_shape":
                bad_prospective_quote_counts == 0,

            "prospective_results_not_exceed_fixtures":
                prospective_results
                <= prospective_fixtures,

            "prospective_pairs_not_exceed_freezes":
                prospective_pairs
                <= prospective_freezes,
        }

        status = (
            "PASS"
            if all(checks.values())
            else "FAIL"
        )

        report = {
            "status":
                status,

            "checks":
                checks,

            "total_counts":
                total_counts,

            "historical": {
                "fixtures":
                    historical_fixtures,

                "verified_results":
                    historical_results,

                "HBV1":
                    hbv1,

                "legacy_freezes":
                    legacy_freezes,

                "legacy_quotes":
                    legacy_quotes,

                "legacy_seals":
                    legacy_seals,

                "legacy_pairs":
                    legacy_pairs,

                "legacy_similarity_rows":
                    legacy_similarity[0],

                "legacy_similarity_events":
                    legacy_similarity[1],
            },

            "prospective": {
                "fixtures":
                    prospective_fixtures,

                "frozen_events":
                    prospective_frozen_events,

                "freezes":
                    prospective_freezes,

                "quotes":
                    prospective_quotes,

                "seals":
                    prospective_seals,

                "verified_results":
                    prospective_results,

                "pairs":
                    prospective_pairs,

                "bad_quote_shape":
                    bad_prospective_quote_counts,
            },

            "foreign_key_errors":
                len(fk),

            "bad_temporal":
                bad_temporal,

            "unsealed":
                unsealed,
        }

        OUT.write_text(
            json.dumps(
                report,
                indent=2,
            ),
            encoding="utf-8",
        )

        print("=" * 104)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "FULL INTEGRITY AUDIT"
        )
        print("=" * 104)

        for key, value in checks.items():
            print(
                f"{key:<42}: "
                f"{'PASS' if value else 'FAIL'}"
            )

        print("-" * 104)

        print("TOTAL COUNTS")
        print(total_counts)

        print()
        print("HISTORICAL / LEGACY IMMUTABLE CORPUS")
        print(
            {
                "fixtures":
                    historical_fixtures,

                "verified_results":
                    historical_results,

                "HBV1":
                    hbv1,

                "legacy_freezes":
                    legacy_freezes,

                "legacy_quotes":
                    legacy_quotes,

                "legacy_pairs":
                    legacy_pairs,

                "legacy_canonical":
                    legacy_similarity[0],
            }
        )

        print()
        print("PROSPECTIVE CORPUS")
        print(
            {
                "fixtures":
                    prospective_fixtures,

                "freezes":
                    prospective_freezes,

                "quotes":
                    prospective_quotes,

                "seals":
                    prospective_seals,

                "verified_results":
                    prospective_results,

                "pairs":
                    prospective_pairs,
            }
        )

        print()
        print(
            "STATUS:",
            status,
        )

        print(
            "Report:",
            OUT,
        )

        print("=" * 104)

        if status != "PASS":
            raise SystemExit(1)

    finally:
        c.close()


if __name__ == "__main__":
    main()
