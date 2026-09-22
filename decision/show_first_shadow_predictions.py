from __future__ import annotations

import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUT = ROOT / "reports" / "first_batch_shadow_predictions.json"

POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"


def grade(conf):
    if conf >= 0.75:
        return "A"
    if conf >= 0.68:
        return "B"
    if conf >= 0.60:
        return "C"
    return "WATCH"


def main():
    con = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    rows = con.execute(
        """
        SELECT
            audit_id,
            created_at_utc,
            details_json
        FROM audit_log
        WHERE component='decision.shadow'
          AND code=?
        ORDER BY audit_id
        """,
        (POLICY,),
    ).fetchall()

    con.close()

    predictions = []

    for audit_id, created_at, details_json in rows:
        d = json.loads(details_json)

        p = d["probabilities"]

        p1 = p["1X2"]

        one_x_two = max(
            [
                ("HOME", p1["HOME"]),
                ("DRAW", p1["DRAW"]),
                ("AWAY", p1["AWAY"]),
            ],
            key=lambda x: x[1],
        )

        markets = [
            (
                "1X2 " + one_x_two[0],
                one_x_two[1],
            )
        ]

        for label in ("O1.5", "O2.5", "O3.5"):
            over_p = float(p[label])

            if over_p >= 0.5:
                pick = label
                conf = over_p
            else:
                pick = "U" + label[1:]
                conf = 1.0 - over_p

            markets.append(
                (
                    pick,
                    conf,
                )
            )

        primary = max(
            markets,
            key=lambda x: x[1],
        )

        predictions.append({
            "audit_id":
                audit_id,

            "created_at_utc":
                created_at,

            "event_id":
                d["event_id"],

            "league_key":
                d["league_key"],

            "kickoff_utc":
                d["kickoff_utc"],

            "home":
                d["home"],

            "away":
                d["away"],

            "p_home":
                p1["HOME"],

            "p_draw":
                p1["DRAW"],

            "p_away":
                p1["AWAY"],

            "p_over_1_5":
                p["O1.5"],

            "p_over_2_5":
                p["O2.5"],

            "p_over_3_5":
                p["O3.5"],

            "primary_shadow_pick":
                primary[0],

            "primary_confidence":
                primary[1],

            "grade":
                grade(
                    primary[1]
                ),

            "betting_decision":
                "PASS",

            "mode":
                "PROSPECTIVE_SHADOW_ONLY",
        })

    OUT.write_text(
        json.dumps(
            predictions,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 120)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "FIRST PROSPECTIVE SHADOW PREDICTIONS"
    )
    print("=" * 120)

    print(
        f"Valid pre-kickoff predictions : {len(predictions)}"
    )

    print(
        "Betting status                : PASS / RESEARCH ONLY"
    )

    print("-" * 120)

    print(
        f"{'KICKOFF':<22}"
        f"{'MATCH':<30}"
        f"{'1X2':<9}"
        f"{'O1.5':>8}"
        f"{'O2.5':>8}"
        f"{'O3.5':>8}"
        f"{'PRIMARY':>12}"
        f"{'CONF':>9}"
        f"{'GRADE':>8}"
    )

    print("-" * 120)

    for x in predictions:
        one_x_two = max(
            [
                ("H", x["p_home"]),
                ("D", x["p_draw"]),
                ("A", x["p_away"]),
            ],
            key=lambda z: z[1],
        )

        match = (
            f"{x['home']} - {x['away']}"
        )

        if len(match) > 28:
            match = match[:28]

        print(
            f"{x['kickoff_utc']:<22}"
            f"{match:<30}"
            f"{one_x_two[0] + ' ' + format(one_x_two[1], '.3f'):<9}"
            f"{x['p_over_1_5']:>8.3f}"
            f"{x['p_over_2_5']:>8.3f}"
            f"{x['p_over_3_5']:>8.3f}"
            f"{x['primary_shadow_pick']:>12}"
            f"{x['primary_confidence']:>9.3f}"
            f"{x['grade']:>8}"
        )

    print("-" * 120)

    print(
        f"Report                       : {OUT}"
    )

    print(
        "Results queried              : NO"
    )

    print(
        "SQLite writes                : 0"
    )

    print(
        "STATUS                       : PREDICTIONS_READY"
    )

    print("=" * 120)


if __name__ == "__main__":
    main()
