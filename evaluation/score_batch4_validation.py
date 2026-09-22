from __future__ import annotations

import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
COHORT = ROOT / "reports" / "batch4_frozen_cohort_v1.json"
OUT = ROOT / "reports" / "batch4_validation_score.json"

POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"
SOURCE_FILE = "v4.har"


def summary(name, rows):
    n = len(rows)
    wins = sum(int(x["hit"]) for x in rows)
    losses = n - wins

    profit = sum(
        (x["odds"] - 1.0) if x["hit"] else -1.0
        for x in rows
    )

    avg_odds = (
        sum(x["odds"] for x in rows) / n
        if n else 0.0
    )

    strike = wins / n if n else 0.0
    roi = profit / n if n else 0.0

    return {
        "name": name,
        "n": n,
        "wins": wins,
        "losses": losses,
        "strike_rate": strike,
        "average_odds": avg_odds,
        "profit_units": profit,
        "roi": roi,
    }


cohort = json.loads(
    COHORT.read_text(encoding="utf-8")
)

events = cohort["events"]

if len(events) != 51:
    raise RuntimeError(
        f"Expected frozen Batch4 cohort of 51, got {len(events)}"
    )

event_map = {
    str(x["event_id"]): x
    for x in events
}

if len(event_map) != 51:
    raise RuntimeError(
        "Frozen Batch4 cohort contains duplicate event IDs."
    )


con = sqlite3.connect(
    f"file:{DB}?mode=ro",
    uri=True,
)

try:
    # --------------------------------------------------------
    # Pull exactly the 51 settled shadows belonging to v4.har
    # --------------------------------------------------------

    rows = con.execute(
        """
        SELECT
            a.event_id,
            a.details_json,
            ro.home_goals,
            ro.away_goals

        FROM audit_log a

        JOIN prematch_freezes pf
          ON pf.freeze_id =
             json_extract(
                 a.details_json,
                 '$.freeze_id'
             )

        JOIN import_batches ib
          ON ib.batch_id =
             pf.source_batch_id

        JOIN verified_results vr
          ON vr.event_id =
             a.event_id

        JOIN result_observations ro
          ON ro.result_observation_id =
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

    if len(rows) != 51:
        raise RuntimeError(
            f"Expected 51 settled Batch4 shadows, got {len(rows)}"
        )

    db_ids = {
        str(r[0])
        for r in rows
    }

    frozen_ids = set(event_map)

    if db_ids != frozen_ids:
        missing = frozen_ids - db_ids
        extra = db_ids - frozen_ids

        raise RuntimeError(
            f"Batch4 cohort mismatch. "
            f"missing={len(missing)} extra={len(extra)}"
        )

    main_rows = []
    control_rows = []
    research_rows = []
    all_details = []

    for event_id, raw, hg, ag in rows:

        event_id = str(event_id)
        frozen = event_map[event_id]

        shadow = json.loads(raw)
        freeze_id = shadow["freeze_id"]

        hg = int(hg)
        ag = int(ag)
        total = hg + ag

        # ----------------------------------------------------
        # Retrieve original frozen SportyBet odds
        # ----------------------------------------------------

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
                str(market),
                str(line),
                str(outcome),
            ): float(odds)

            for (
                market,
                line,
                outcome,
                odds,
            ) in quote_rows
        }

        if len(q) != 23:
            raise RuntimeError(
                f"{event_id}: expected 23 frozen quotes, got {len(q)}"
            )

        # ====================================================
        # MAIN TEST
        # Frozen before results:
        # only events where mechanical PRIMARY was O1.5
        # ====================================================

        if frozen["main_test_primary_o15"]:

            odds = q[
                (
                    "TOTALS",
                    "1.5",
                    "OVER",
                )
            ]

            hit = total > 1.5

            main_rows.append({
                "event_id": event_id,
                "game_id": frozen["game_id"],
                "home": frozen["home"],
                "away": frozen["away"],
                "score": f"{hg}-{ag}",
                "pick": "O1.5",
                "confidence":
                    float(
                        frozen[
                            "primary_confidence"
                        ]
                    ),
                "odds": odds,
                "hit": bool(hit),
            })

        # ====================================================
        # CONTROL
        # Frozen O/U1.5 direction for all 60
        # ====================================================

        control_pick = frozen[
            "control_o15_pick"
        ]

        if control_pick == "O1.5":
            outcome = "OVER"
            hit = total > 1.5

        elif control_pick == "U1.5":
            outcome = "UNDER"
            hit = total < 1.5

        else:
            raise RuntimeError(
                f"{event_id}: bad frozen control pick "
                f"{control_pick}"
            )

        control_odds = q[
            (
                "TOTALS",
                "1.5",
                outcome,
            )
        ]

        control_rows.append({
            "event_id": event_id,
            "game_id": frozen["game_id"],
            "home": frozen["home"],
            "away": frozen["away"],
            "score": f"{hg}-{ag}",
            "pick": control_pick,
            "confidence":
                float(
                    frozen[
                        "control_o15_probability"
                    ]
                ),
            "odds": control_odds,
            "hit": bool(hit),
        })

        # ====================================================
        # RESEARCH ONLY
        # Frozen O2.5 OVER subset
        # ====================================================

        if frozen["research_o25_over"]:

            odds = q[
                (
                    "TOTALS",
                    "2.5",
                    "OVER",
                )
            ]

            hit = total > 2.5

            research_rows.append({
                "event_id": event_id,
                "game_id": frozen["game_id"],
                "home": frozen["home"],
                "away": frozen["away"],
                "score": f"{hg}-{ag}",
                "pick": "O2.5",
                "confidence":
                    float(
                        frozen["p_over_2_5"]
                    ),
                "odds": odds,
                "hit": bool(hit),
            })

        all_details.append({
            "event_id": event_id,
            "game_id": frozen["game_id"],
            "home": frozen["home"],
            "away": frozen["away"],
            "score": f"{hg}-{ag}",
        })


    # --------------------------------------------------------
    # Frozen cohort size checks
    # --------------------------------------------------------

    if len(main_rows) != 25:
        raise RuntimeError(
            f"Expected 25 MAIN TEST selections, got {len(main_rows)}"
        )

    if len(control_rows) != 51:
        raise RuntimeError(
            f"Expected 51 CONTROL selections, got {len(control_rows)}"
        )

    if len(research_rows) != 19:
        raise RuntimeError(
            f"Expected 19 RESEARCH selections, got {len(research_rows)}"
        )


    main_summary = summary(
        "PRIMARY -> O1.5",
        main_rows,
    )

    control_summary = summary(
        "ALL O/U1.5 CONTROL",
        control_rows,
    )

    research_summary = summary(
        "O2.5 OVER RESEARCH",
        research_rows,
    )


    report = {
        "batch": 4,
        "source_file": SOURCE_FILE,
        "protocol": cohort["protocol_code"],
        "cohort_code": cohort["cohort_code"],
        "cohort_sha256":
            cohort["cohort_sha256"],

        "strict_events": 51,

        "main_test": main_summary,
        "control": control_summary,
        "research": research_summary,

        "main_test_losses": [
            x
            for x in main_rows
            if not x["hit"]
        ],

        "control_losses": [
            x
            for x in control_rows
            if not x["hit"]
        ],

        "research_losses": [
            x
            for x in research_rows
            if not x["hit"]
        ],

        "main_test_details": main_rows,
        "control_details": control_rows,
        "research_details": research_rows,
    }

    OUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


    # --------------------------------------------------------
    # Console report
    # --------------------------------------------------------

    print("=" * 118)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH 4 SECOND INDEPENDENT PROSPECTIVE VALIDATION"
    )
    print("=" * 118)

    print(
        f"Strict settled events     : {len(rows)}"
    )

    print(
        f"Frozen cohort SHA256      : "
        f"{cohort['cohort_sha256']}"
    )

    print(
        "Results selected after seeing outcome : NO"
    )

    print(
        "Rules changed during Batch4           : NO"
    )

    print("-" * 118)

    print(
        f"{'TEST':<28}"
        f"{'N':>5}"
        f"{'W':>6}"
        f"{'L':>6}"
        f"{'STRIKE':>11}"
        f"{'AVG ODDS':>12}"
        f"{'PROFIT':>12}"
        f"{'ROI':>11}"
    )

    print("-" * 118)

    for s in (
        main_summary,
        control_summary,
        research_summary,
    ):

        print(
            f"{s['name']:<28}"
            f"{s['n']:>5}"
            f"{s['wins']:>6}"
            f"{s['losses']:>6}"
            f"{s['strike_rate']*100:>10.2f}%"
            f"{s['average_odds']:>12.3f}"
            f"{s['profit_units']:>+11.3f}u"
            f"{s['roi']*100:>10.2f}%"
        )

    print("=" * 118)

    print()
    print(
        "MAIN TEST LOSSES — PRIMARY -> O1.5"
    )
    print("-" * 118)

    losses = report["main_test_losses"]

    if not losses:
        print("NONE")
    else:
        for x in losses:
            print(
                f"{x['game_id']:<7} "
                f"{x['home']}-{x['away']:<12} "
                f"{x['score']:<7} "
                f"{x['pick']:<6} "
                f"p={x['confidence']:.3f} "
                f"odds={x['odds']:.2f}"
            )

    print()
    print(
        "CONTROL LOSSES — ALL O/U1.5"
    )
    print("-" * 118)

    for x in report["control_losses"]:
        print(
            f"{x['game_id']:<7} "
            f"{x['home']}-{x['away']:<12} "
            f"{x['score']:<7} "
            f"{x['pick']:<6} "
            f"p={x['confidence']:.3f} "
            f"odds={x['odds']:.2f}"
        )

    print()
    print(
        "RESEARCH LOSSES — O2.5 OVER"
    )
    print("-" * 118)

    for x in report["research_losses"]:
        print(
            f"{x['game_id']:<7} "
            f"{x['home']}-{x['away']:<12} "
            f"{x['score']:<7} "
            f"O2.5   "
            f"p={x['confidence']:.3f} "
            f"odds={x['odds']:.2f}"
        )

    print()
    print(
        f"Report                     : {OUT}"
    )

    print(
        "SQLite writes              : 0"
    )

    print(
        "STATUS                     : BATCH4_VALIDATION_SCORED"
    )

    print("=" * 118)

finally:
    con.close()
