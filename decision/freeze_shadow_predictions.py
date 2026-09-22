from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUT = ROOT / "reports" / "latest_shadow_predictions.json"

POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"


def canonical_json(obj):
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_text(text):
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def parse_iso(value):
    text = value

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    dt = datetime.fromisoformat(text)

    if dt.tzinfo is None:
        dt = dt.replace(
            tzinfo=timezone.utc
        )

    return dt.astimezone(
        timezone.utc
    )


def iso(dt):
    return (
        dt.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def main():
    now = datetime.now(
        timezone.utc
    )

    now_text = iso(now)

    con = sqlite3.connect(DB)

    try:
        con.execute(
            "PRAGMA foreign_keys=ON"
        )

        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        if (
            not project
            or project[0]
            != "VIRTUAL_FOOTBALL_AUTO"
        ):
            raise RuntimeError(
                "Wrong project database."
            )

        rows = con.execute(
            """
            SELECT
                f.event_id,
                f.league_key,
                f.kickoff_utc,
                th.display_name,
                ta.display_name,
                pf.freeze_id,
                pf.captured_at_utc

            FROM fixtures f

            JOIN teams th
              ON th.team_key=f.home_team_key

            JOIN teams ta
              ON ta.team_key=f.away_team_key

            JOIN prematch_freezes pf
              ON pf.event_id=f.event_id

            WHERE
                f.origin='PROSPECTIVE_PREMATCH'

                AND NOT EXISTS (
                    SELECT 1
                    FROM verified_results vr
                    WHERE vr.event_id=f.event_id
                )

                AND pf.captured_at_utc = (
                    SELECT MAX(p2.captured_at_utc)
                    FROM prematch_freezes p2
                    WHERE p2.event_id=f.event_id
                )

            ORDER BY
                f.kickoff_utc,
                f.event_id
            """
        ).fetchall()

        new_records = []
        existing_records = []
        too_late = []

        con.execute(
            "BEGIN IMMEDIATE"
        )

        for (
            event_id,
            league_key,
            kickoff_utc,
            home,
            away,
            freeze_id,
            captured_at_utc,
        ) in rows:

            kickoff = parse_iso(
                kickoff_utc
            )

            if now >= kickoff:
                too_late.append({
                    "event_id":
                        event_id,

                    "kickoff_utc":
                        kickoff_utc,

                    "home":
                        home,

                    "away":
                        away,
                })

                continue

            existing = con.execute(
                """
                SELECT
                    audit_id,
                    created_at_utc,
                    details_json

                FROM audit_log

                WHERE
                    component='decision.shadow'
                    AND event_id=?
                    AND code=?

                ORDER BY audit_id
                LIMIT 1
                """,
                (
                    event_id,
                    POLICY,
                ),
            ).fetchone()

            if existing:
                details = json.loads(
                    existing[2]
                )

                existing_records.append({
                    "audit_id":
                        existing[0],

                    "created_at_utc":
                        existing[1],

                    **details,
                })

                continue

            seal = con.execute(
                """
                SELECT
                    quote_count,
                    canonical_sha256

                FROM freeze_seals

                WHERE freeze_id=?
                """,
                (
                    freeze_id,
                ),
            ).fetchone()

            if not seal:
                raise RuntimeError(
                    f"Unsealed freeze: {freeze_id}"
                )

            if seal[0] != 23:
                raise RuntimeError(
                    f"Unexpected quote count "
                    f"{freeze_id}: {seal[0]}"
                )

            quote_rows = con.execute(
                """
                SELECT
                    market_code,
                    line_key,
                    outcome_code,
                    source_probability,
                    odds_decimal

                FROM market_quotes

                WHERE freeze_id=?
                """,
                (
                    freeze_id,
                ),
            ).fetchall()

            q = {
                (
                    market,
                    line,
                    outcome,
                ): (
                    float(prob),
                    float(odds),
                )
                for (
                    market,
                    line,
                    outcome,
                    prob,
                    odds,
                )
                in quote_rows
            }

            required = [
                ("1X2", "", "HOME"),
                ("1X2", "", "DRAW"),
                ("1X2", "", "AWAY"),
                ("TOTALS", "1.5", "OVER"),
                ("TOTALS", "2.5", "OVER"),
                ("TOTALS", "3.5", "OVER"),
            ]

            missing = [
                key
                for key in required
                if key not in q
            ]

            if missing:
                raise RuntimeError(
                    f"Missing required markets "
                    f"{event_id}: {missing}"
                )

            payload = {
                "policy":
                    POLICY,

                "event_id":
                    event_id,

                "league_key":
                    league_key,

                "kickoff_utc":
                    kickoff_utc,

                "home":
                    home,

                "away":
                    away,

                "freeze_id":
                    freeze_id,

                "freeze_captured_at_utc":
                    captured_at_utc,

                "prediction_created_at_utc":
                    now_text,

                "strict_pre_kickoff":
                    True,

                "probabilities": {
                    "1X2": {
                        "HOME":
                            q[
                                ("1X2", "", "HOME")
                            ][0],

                        "DRAW":
                            q[
                                ("1X2", "", "DRAW")
                            ][0],

                        "AWAY":
                            q[
                                ("1X2", "", "AWAY")
                            ][0],
                    },

                    "O1.5":
                        q[
                            ("TOTALS", "1.5", "OVER")
                        ][0],

                    "O2.5":
                        q[
                            ("TOTALS", "2.5", "OVER")
                        ][0],

                    "O3.5":
                        q[
                            ("TOTALS", "3.5", "OVER")
                        ][0],
                },

                "decision":
                    "PASS",

                "decision_reason":
                    "RESEARCH_ONLY_UNTIL_PROSPECTIVE_VALIDATION",
            }

            payload[
                "prediction_sha256"
            ] = sha256_text(
                canonical_json(
                    payload
                )
            )

            con.execute(
                """
                INSERT INTO audit_log
                (
                    severity,
                    component,
                    event_id,
                    code,
                    details_json
                )
                VALUES
                (
                    'INFO',
                    'decision.shadow',
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    event_id,
                    POLICY,
                    canonical_json(
                        payload
                    ),
                ),
            )

            audit_id = con.execute(
                "SELECT last_insert_rowid()"
            ).fetchone()[0]

            new_records.append({
                "audit_id":
                    audit_id,

                **payload,
            })

        con.commit()

        all_shadow = con.execute(
            """
            SELECT
                audit_id,
                created_at_utc,
                details_json

            FROM audit_log

            WHERE
                component='decision.shadow'
                AND code=?

            ORDER BY audit_id
            """,
            (
                POLICY,
            ),
        ).fetchall()

        report_rows = []

        for (
            audit_id,
            created_at_utc,
            details_json,
        ) in all_shadow:

            details = json.loads(
                details_json
            )

            report_rows.append({
                "audit_id":
                    audit_id,

                "audit_created_at_utc":
                    created_at_utc,

                **details,
            })

        report = {
            "policy":
                POLICY,

            "generated_at_utc":
                now_text,

            "new_strict_shadow_records":
                len(new_records),

            "already_shadowed":
                len(existing_records),

            "too_late_for_strict_shadow":
                len(too_late),

            "strict_shadow_predictions":
                report_rows,

            "too_late_events":
                too_late,
        }

        OUT.write_text(
            json.dumps(
                report,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        print("=" * 100)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "IMMUTABLE SHADOW FREEZE"
        )
        print("=" * 100)

        print(
            f"Unsettled prospective events : "
            f"{len(rows)}"
        )

        print(
            f"New strict shadows           : "
            f"{len(new_records)}"
        )

        print(
            f"Already shadowed             : "
            f"{len(existing_records)}"
        )

        print(
            f"Too late for strict shadow   : "
            f"{len(too_late)}"
        )

        print(
            f"Total immutable shadows      : "
            f"{len(report_rows)}"
        )

        print()
        print(
            "Decision policy              : "
            "PASS / RESEARCH_ONLY"
        )

        print(
            "Audit storage                : "
            "append-only audit_log"
        )

        print(
            f"Report                       : "
            f"{OUT}"
        )

        print(
            "STATUS                       : "
            "SHADOW_FREEZE_PASS"
        )

        print("=" * 100)

    except Exception:
        try:
            con.rollback()
        except Exception:
            pass

        raise

    finally:
        con.close()


if __name__ == "__main__":
    main()
