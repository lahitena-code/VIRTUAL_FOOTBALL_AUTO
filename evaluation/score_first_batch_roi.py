from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUT = ROOT / "reports" / "first_prospective_batch_roi.json"

POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"


def roi(profit, stakes):
    return profit / stakes if stakes else 0.0


def main():
    con = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    rows = con.execute(
        """
        SELECT
            a.event_id,
            a.details_json,
            vr.result_observation_id,
            ro.home_goals,
            ro.away_goals

        FROM audit_log a

        JOIN verified_results vr
          ON vr.event_id=a.event_id

        JOIN result_observations ro
          ON ro.result_observation_id=
             vr.result_observation_id

        WHERE
            a.component='decision.shadow'
            AND a.code=?

        ORDER BY
            json_extract(
                a.details_json,
                '$.kickoff_utc'
            ),
            a.event_id
        """,
        (POLICY,),
    ).fetchall()

    if len(rows) != 29:
        raise RuntimeError(
            f"Expected 29 strict settled shadows, got {len(rows)}"
        )

    stats = defaultdict(
        lambda: {
            "bets": 0,
            "wins": 0,
            "losses": 0,
            "profit": 0.0,
            "odds": [],
        }
    )

    selection_detail = []

    for (
        event_id,
        details_json,
        result_observation_id,
        hg,
        ag,
    ) in rows:

        d = json.loads(
            details_json
        )

        freeze_id = d[
            "freeze_id"
        ]

        quotes = con.execute(
            """
            SELECT
                market_code,
                line_key,
                outcome_code,
                odds_decimal,
                source_probability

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
            ): {
                "odds":
                    float(odds),

                "prob":
                    float(prob),
            }
            for (
                market,
                line,
                outcome,
                odds,
                prob,
            ) in quotes
        }

        total = hg + ag

        # ----------------------------------------------------
        # 1X2
        # ----------------------------------------------------

        p1 = d[
            "probabilities"
        ][
            "1X2"
        ]

        pick_1x2 = max(
            ("HOME", "DRAW", "AWAY"),
            key=lambda x:
                float(p1[x]),
        )

        odds_1x2 = q[
            (
                "1X2",
                "",
                pick_1x2,
            )
        ][
            "odds"
        ]

        if hg > ag:
            actual_1x2 = "HOME"
        elif hg == ag:
            actual_1x2 = "DRAW"
        else:
            actual_1x2 = "AWAY"

        selections = []

        selections.append({
            "market":
                "1X2",

            "pick":
                pick_1x2,

            "confidence":
                float(
                    p1[
                        pick_1x2
                    ]
                ),

            "odds":
                odds_1x2,

            "hit":
                pick_1x2
                == actual_1x2,
        })

        # ----------------------------------------------------
        # TOTALS 1.5 / 2.5 / 3.5
        # ----------------------------------------------------

        for label, line in (
            ("1.5", 1.5),
            ("2.5", 2.5),
            ("3.5", 3.5),
        ):

            p_over = float(
                d[
                    "probabilities"
                ][
                    f"O{label}"
                ]
            )

            if p_over >= 0.5:
                outcome = "OVER"
                pick = f"O{label}"
                confidence = p_over
                hit = total > line
            else:
                outcome = "UNDER"
                pick = f"U{label}"
                confidence = 1.0 - p_over
                hit = total < line

            odds = q[
                (
                    "TOTALS",
                    label,
                    outcome,
                )
            ][
                "odds"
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

        # Mechanical PRIMARY from Batch 1
        primary = max(
            selections,
            key=lambda x:
                x[
                    "confidence"
                ],
        )

        primary_copy = dict(
            primary
        )

        primary_copy[
            "market"
        ] = "PRIMARY"

        all_selections = (
            selections
            + [
                primary_copy
            ]
        )

        for s in all_selections:
            key = s[
                "market"
            ]

            st = stats[key]

            st[
                "bets"
            ] += 1

            st[
                "odds"
            ].append(
                s[
                    "odds"
                ]
            )

            if s[
                "hit"
            ]:
                st[
                    "wins"
                ] += 1

                st[
                    "profit"
                ] += (
                    s[
                        "odds"
                    ]
                    - 1.0
                )

            else:
                st[
                    "losses"
                ] += 1

                st[
                    "profit"
                ] -= 1.0

        selection_detail.append({
            "event_id":
                event_id,

            "kickoff_utc":
                d[
                    "kickoff_utc"
                ],

            "match":
                (
                    f"{d['home']}-"
                    f"{d['away']}"
                ),

            "score":
                f"{hg}-{ag}",

            "primary":
                primary,
        })

    con.close()

    report_stats = {}

    for key, st in stats.items():
        n = st[
            "bets"
        ]

        avg_odds = (
            sum(
                st[
                    "odds"
                ]
            )
            / n
        )

        strike = (
            st[
                "wins"
            ]
            / n
        )

        break_even = (
            sum(
                1.0 / o
                for o in st[
                    "odds"
                ]
            )
            / n
        )

        report_stats[
            key
        ] = {
            **{
                k: v
                for k, v
                in st.items()
                if k != "odds"
            },

            "strike_rate":
                strike,

            "average_odds":
                avg_odds,

            "average_break_even":
                break_even,

            "profit_units":
                st[
                    "profit"
                ],

            "roi":
                roi(
                    st[
                        "profit"
                    ],
                    n,
                ),
        }

    report = {
        "batch":
            "FIRST_STRICT_PROSPECTIVE_BATCH",

        "matches":
            len(rows),

        "unit_stake":
            1.0,

        "markets":
            report_stats,

        "primary_detail":
            selection_detail,
    }

    OUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 122)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH 1 ECONOMIC SCORECARD"
    )
    print("=" * 122)

    print(
        "Assumption: 1 unit flat stake "
        "on every listed selection"
    )

    print("-" * 122)

    print(
        f"{'MARKET':<12}"
        f"{'W-L':>10}"
        f"{'STRIKE':>10}"
        f"{'AVG ODDS':>12}"
        f"{'BREAK-EVEN':>13}"
        f"{'PROFIT':>11}"
        f"{'ROI':>10}"
    )

    print("-" * 122)

    for key in (
        "PRIMARY",
        "O/U1.5",
        "O/U2.5",
        "O/U3.5",
        "1X2",
    ):
        s = report_stats[
            key
        ]

        print(
            f"{key:<12}"
            f"{s['wins']:>4}-{s['losses']:<5}"
            f"{100*s['strike_rate']:>9.2f}%"
            f"{s['average_odds']:>12.3f}"
            f"{100*s['average_break_even']:>12.2f}%"
            f"{s['profit_units']:>+11.3f}"
            f"{100*s['roi']:>+9.2f}%"
        )

    print()
    print(
        "PRIMARY BET-BY-BET"
    )

    print("-" * 122)

    for x in selection_detail:
        p = x[
            "primary"
        ]

        print(
            f"{x['kickoff_utc']:<22} "
            f"{x['match']:<18} "
            f"{x['score']:<5} "
            f"{p['pick']:<6} "
            f"odds={p['odds']:<6.2f} "
            f"conf={p['confidence']:.3f} "
            f"{'WIN' if p['hit'] else 'LOSS'}"
        )

    print()
    print(
        f"Report       : {OUT}"
    )

    print(
        "SQLite       : READ ONLY"
    )

    print(
        "STATUS       : ROI_SCORECARD_PASS"
    )

    print("=" * 122)


if __name__ == "__main__":
    main()
