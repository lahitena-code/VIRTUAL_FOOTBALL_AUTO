from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUT = ROOT / "reports" / "batch2_prospective_scorecard.json"

POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"
SOURCE_FILE = "v2.har"


def clip(p):
    return min(max(float(p), 1e-12), 1.0 - 1e-12)


def binary_ll(p, y):
    p = clip(p)
    return -(
        y * math.log(p)
        + (1 - y) * math.log(1 - p)
    )


def main():
    con = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    rows = con.execute(
        """
        SELECT
            a.audit_id,
            a.event_id,
            a.details_json,
            ro.home_goals,
            ro.away_goals

        FROM audit_log a

        JOIN prematch_freezes pf
          ON pf.freeze_id=
             json_extract(
                 a.details_json,
                 '$.freeze_id'
             )

        JOIN import_batches ib
          ON ib.batch_id=pf.source_batch_id

        JOIN verified_results vr
          ON vr.event_id=a.event_id

        JOIN result_observations ro
          ON ro.result_observation_id=
             vr.result_observation_id

        WHERE
            a.component='decision.shadow'
            AND a.code=?
            AND ib.source_filename=?

        ORDER BY
            json_extract(
                a.details_json,
                '$.kickoff_utc'
            ),
            a.event_id
        """,
        (
            POLICY,
            SOURCE_FILE,
        ),
    ).fetchall()

    if len(rows) != 50:
        raise RuntimeError(
            f"Expected 50 settled Batch-2 shadows, got {len(rows)}"
        )

    markets = {
        x: {
            "wins": 0,
            "losses": 0,
            "profit": 0.0,
            "odds": [],
        }
        for x in (
            "PRIMARY",
            "O/U1.5",
            "O/U2.5",
            "O/U3.5",
            "1X2",
        )
    }

    ll = defaultdict(list)
    brier = defaultdict(list)

    rounds = defaultdict(
        lambda: {
            "n": 0,
            "PRIMARY": 0,
            "O/U1.5": 0,
            "O/U2.5": 0,
            "O/U3.5": 0,
            "1X2": 0,
        }
    )

    details = []

    for (
        audit_id,
        event_id,
        raw,
        hg,
        ag,
    ) in rows:

        d = json.loads(raw)

        freeze_id = d["freeze_id"]
        p = d["probabilities"]
        p1 = p["1X2"]

        quote_rows = con.execute(
            """
            SELECT
                market_code,
                line_key,
                outcome_code,
                odds_decimal

            FROM market_quotes

            WHERE freeze_id=?
            """,
            (freeze_id,),
        ).fetchall()

        q = {
            (
                market,
                line,
                outcome,
            ): float(odds)

            for (
                market,
                line,
                outcome,
                odds,
            ) in quote_rows
        }

        total = int(hg) + int(ag)

        # ====================================================
        # 1X2
        # ====================================================

        labels = [
            "HOME",
            "DRAW",
            "AWAY",
        ]

        probs = [
            float(p1["HOME"]),
            float(p1["DRAW"]),
            float(p1["AWAY"]),
        ]

        pred_index = max(
            range(3),
            key=lambda i: probs[i],
        )

        pred_1x2 = labels[pred_index]

        if hg > ag:
            actual_index = 0
        elif hg == ag:
            actual_index = 1
        else:
            actual_index = 2

        actual_1x2 = labels[
            actual_index
        ]

        hit_1x2 = (
            pred_1x2 == actual_1x2
        )

        odds_1x2 = q[
            (
                "1X2",
                "",
                pred_1x2,
            )
        ]

        ll["1X2"].append(
            -math.log(
                clip(
                    probs[actual_index]
                )
            )
        )

        yvec = [0.0, 0.0, 0.0]
        yvec[actual_index] = 1.0

        brier["1X2"].append(
            sum(
                (
                    probs[i]
                    - yvec[i]
                ) ** 2
                for i in range(3)
            )
        )

        selections = [
            {
                "market":
                    "1X2",

                "pick":
                    pred_1x2,

                "confidence":
                    probs[pred_index],

                "odds":
                    odds_1x2,

                "hit":
                    hit_1x2,
            }
        ]

        # ====================================================
        # TOTALS
        # ====================================================

        for label, line in (
            ("1.5", 1.5),
            ("2.5", 2.5),
            ("3.5", 3.5),
        ):

            key = f"O{label}"

            over_p = float(
                p[key]
            )

            actual_over = int(
                total > line
            )

            ll[key].append(
                binary_ll(
                    over_p,
                    actual_over,
                )
            )

            brier[key].append(
                (
                    over_p
                    - actual_over
                ) ** 2
            )

            if over_p >= 0.5:
                outcome = "OVER"
                pick = key
                confidence = over_p
                hit = bool(
                    actual_over
                )
            else:
                outcome = "UNDER"
                pick = (
                    "U"
                    + label
                )
                confidence = (
                    1.0 - over_p
                )
                hit = not bool(
                    actual_over
                )

            odds = q[
                (
                    "TOTALS",
                    label,
                    outcome,
                )
            ]

            selections.append({
                "market":
                    f"O/U{label}",

                "pick":
                    pick,

                "confidence":
                    confidence,

                "odds":
                    odds,

                "hit":
                    bool(hit),
            })

        # ====================================================
        # MECHANICAL PRIMARY — SAME RULE FROZEN BEFORE RESULTS
        # ====================================================

        primary = max(
            selections,
            key=lambda x:
                x["confidence"],
        )

        all_rows = list(
            selections
        )

        all_rows.append({
            **primary,
            "market":
                "PRIMARY",
        })

        kickoff = d[
            "kickoff_utc"
        ]

        rounds[
            kickoff
        ]["n"] += 1

        for s in all_rows:
            name = s[
                "market"
            ]

            m = markets[
                name
            ]

            m[
                "odds"
            ].append(
                s[
                    "odds"
                ]
            )

            if s["hit"]:
                m[
                    "wins"
                ] += 1

                m[
                    "profit"
                ] += (
                    s[
                        "odds"
                    ]
                    - 1.0
                )

                rounds[
                    kickoff
                ][
                    name
                ] += 1

            else:
                m[
                    "losses"
                ] += 1

                m[
                    "profit"
                ] -= 1.0

        details.append({
            "event_id":
                event_id,

            "kickoff":
                kickoff,

            "match":
                (
                    f"{d['home']}-"
                    f"{d['away']}"
                ),

            "score":
                f"{hg}-{ag}",

            "primary":
                primary["pick"],

            "primary_odds":
                primary["odds"],

            "primary_conf":
                primary["confidence"],

            "primary_hit":
                primary["hit"],
        })

    con.close()

    summary = {}

    for name, m in markets.items():
        n = (
            m["wins"]
            + m["losses"]
        )

        summary[
            name
        ] = {
            "wins":
                m["wins"],

            "losses":
                m["losses"],

            "strike":
                m["wins"] / n,

            "average_odds":
                sum(
                    m["odds"]
                ) / n,

            "profit_units":
                m["profit"],

            "roi":
                m["profit"] / n,
        }

    probability = {
        key: {
            "logloss":
                sum(ll[key])
                / len(ll[key]),

            "brier":
                sum(brier[key])
                / len(
                    brier[key]
                ),
        }
        for key in (
            "1X2",
            "O1.5",
            "O2.5",
            "O3.5",
        )
    }

    report = {
        "batch":
            "BATCH_2",

        "strict_settled":
            len(rows),

        "markets":
            summary,

        "probability_quality":
            probability,

        "rounds":
            dict(
                sorted(
                    rounds.items()
                )
            ),

        "matches":
            details,
    }

    OUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 126)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH 2 OFFICIAL PROSPECTIVE SCORECARD"
    )
    print("=" * 126)

    print(
        f"Strict settled predictions : "
        f"{len(rows)}"
    )

    print()
    print("MARKET PERFORMANCE")
    print("-" * 126)

    print(
        f"{'MARKET':<12}"
        f"{'W-L':>10}"
        f"{'STRIKE':>11}"
        f"{'AVG ODDS':>12}"
        f"{'PROFIT':>12}"
        f"{'ROI':>11}"
    )

    print("-" * 126)

    for name in (
        "PRIMARY",
        "O/U1.5",
        "O/U2.5",
        "O/U3.5",
        "1X2",
    ):

        s = summary[
            name
        ]

        print(
            f"{name:<12}"
            f"{s['wins']:>4}-"
            f"{s['losses']:<5}"
            f"{100*s['strike']:>10.2f}%"
            f"{s['average_odds']:>12.3f}"
            f"{s['profit_units']:>+12.3f}"
            f"{100*s['roi']:>+10.2f}%"
        )

    print()
    print("PROBABILITY QUALITY")
    print("-" * 126)

    for name in (
        "1X2",
        "O1.5",
        "O2.5",
        "O3.5",
    ):

        p = probability[
            name
        ]

        print(
            f"{name:<6} "
            f"LL={p['logloss']:.4f} "
            f"Brier={p['brier']:.4f}"
        )

    print()
    print("ROUND PERFORMANCE")
    print("-" * 126)

    for kickoff, r in sorted(
        rounds.items()
    ):

        print(
            f"{kickoff:<22} "
            f"n={r['n']:<2} "
            f"P={r['PRIMARY']}/{r['n']} "
            f"O15={r['O/U1.5']}/{r['n']} "
            f"O25={r['O/U2.5']}/{r['n']} "
            f"O35={r['O/U3.5']}/{r['n']} "
            f"1X2={r['1X2']}/{r['n']}"
        )

    print()
    print("PRIMARY LOSSES")
    print("-" * 126)

    losses = [
        x
        for x in details
        if not x[
            "primary_hit"
        ]
    ]

    if not losses:
        print("None")

    else:
        for x in losses:
            print(
                f"{x['kickoff']:<22} "
                f"{x['match']:<20} "
                f"{x['score']:<5} "
                f"{x['primary']:<6} "
                f"odds={x['primary_odds']:.2f} "
                f"conf={x['primary_conf']:.3f}"
            )

    print()
    print(
        f"Report          : {OUT}"
    )

    print(
        "SQLite          : READ ONLY"
    )

    print(
        "Predictions     : UNCHANGED"
    )

    print(
        "STATUS          : BATCH2_SCORECARD_PASS"
    )

    print("=" * 126)


if __name__ == "__main__":
    main()
