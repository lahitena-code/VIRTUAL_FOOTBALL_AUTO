from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"

COHORT = (
    ROOT /
    "reports" /
    "batch11_round_rank_frozen_cohort_v1.json"
)

OUT = (
    ROOT /
    "reports" /
    "batch11_round_rank_validation_score.json"
)

COHORT_CODE = "BATCH11_ROUND_RANK_COHORT_V1"
CONTINUATION_CODE = "O25_RANK2_PRISTINE_CONTINUATION_V1"


def canonical_json(x):
    return json.dumps(
        x,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_text(x):
    return hashlib.sha256(
        x.encode("utf-8")
    ).hexdigest()


def score(rows):
    n = len(rows)

    wins = sum(
        x["win"]
        for x in rows
    )

    losses = n - wins

    strike = wins / n

    mean_p = sum(
        x["source_probability"]
        for x in rows
    ) / n

    avg_odds = sum(
        x["odds"]
        for x in rows
    ) / n

    profit = sum(
        x["profit"]
        for x in rows
    )

    roi = profit / n

    gap = strike - mean_p

    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "strike_rate": strike,
        "mean_source_probability": mean_p,
        "actual_minus_source": gap,
        "avg_odds": avg_odds,
        "profit_units": profit,
        "roi": roi,
    }


cohort = json.loads(
    COHORT.read_text(
        encoding="utf-8"
    )
)

if cohort.get("cohort_code") != COHORT_CODE:
    raise RuntimeError(
        "Wrong B7 cohort code."
    )

if cohort.get("continuation_protocol") != CONTINUATION_CODE:
    raise RuntimeError(
        "Wrong continuation protocol."
    )

if cohort.get("results_queried") is not False:
    raise RuntimeError(
        "B7 cohort indicates results were queried."
    )

if cohort.get("rules_changed") is not False:
    raise RuntimeError(
        "B7 cohort indicates rule changes."
    )

if cohort.get("threshold_tuning") is not False:
    raise RuntimeError(
        "B7 cohort indicates threshold tuning."
    )


stored_sha = cohort.get(
    "cohort_sha256"
)

base = {
    k: v
    for k, v in cohort.items()
    if k != "cohort_sha256"
}

recalc_sha = sha256_text(
    canonical_json(
        base
    )
)

if stored_sha != recalc_sha:
    raise RuntimeError(
        "B7 cohort file SHA validation failed."
    )


events = cohort["events"]

if len(events) != 29:
    raise RuntimeError(
        f"Expected 47 strict B7 events, got {len(events)}"
    )


main_frozen = [
    x
    for x in events
    if x["main_rank2"]
]

control_frozen = [
    x
    for x in events
    if x["control_rank1"]
]

if len(main_frozen) != 3:
    raise RuntimeError(
        f"Expected 6 B10 MAIN selections, got {len(main_frozen)}"
    )

if len(control_frozen) != 3:
    raise RuntimeError(
        f"Expected 6 B10 CONTROL selections, got {len(control_frozen)}"
    )


con = sqlite3.connect(DB)

try:
    # Confirm audit copy of the frozen cohort matches the report.
    audit_rows = con.execute(
        """
        SELECT details_json
        FROM audit_log
        WHERE component='research.cohort'
          AND code=?
        """,
        (COHORT_CODE,),
    ).fetchall()

    if len(audit_rows) != 1:
        raise RuntimeError(
            f"Expected exactly one B7 cohort audit record, got {len(audit_rows)}"
        )

    audit_record = json.loads(
        audit_rows[0][0]
    )

    if audit_record.get("cohort_sha256") != stored_sha:
        raise RuntimeError(
            "B7 cohort audit SHA differs from report."
        )


    result_map = {}

    for x in events:

        event_id = x["event_id"]

        rows = con.execute(
            """
            SELECT
                ro.home_goals,
                ro.away_goals

            FROM verified_results vr

            JOIN result_observations ro
              ON ro.result_observation_id =
                 vr.result_observation_id

            WHERE vr.event_id=?
            """,
            (event_id,),
        ).fetchall()

        if len(rows) != 1:
            raise RuntimeError(
                f"Expected one verified result for {event_id}, "
                f"got {len(rows)}"
            )

        result_map[event_id] = (
            int(rows[0][0]),
            int(rows[0][1]),
        )

finally:
    con.close()


def settle(x):

    hg, ag = result_map[
        x["event_id"]
    ]

    total = hg + ag

    win = int(
        total >= 3
    )

    odds = float(
        x["o25_odds_decimal"]
    )

    profit = (
        odds - 1.0
        if win
        else -1.0
    )

    return {
        "event_id":
            x["event_id"],

        "game_id":
            x["game_id"],

        "league":
            x["league_name"],

        "kickoff_utc":
            x["kickoff_utc"],

        "home":
            x["home"],

        "away":
            x["away"],

        "score":
            f"{hg}-{ag}",

        "total_goals":
            total,

        "source_probability":
            float(
                x["o25_source_probability"]
            ),

        "odds":
            odds,

        "round_rank":
            int(
                x["o25_round_rank"]
            ),

        "win":
            win,

        "profit":
            profit,
    }


main_rows = [
    settle(x)
    for x in main_frozen
]

control_rows = [
    settle(x)
    for x in control_frozen
]


main_score = score(
    main_rows
)

control_score = score(
    control_rows
)


report = {
    "version":
        "BATCH11_ROUND_RANK_VALIDATION_V1",

    "cohort_sha256":
        stored_sha,

    "strict_batch11_events":
        60,

    "results_selected_after_outcome":
        False,

    "rules_changed_during_batch11":
        False,

    "threshold_tuning_during_batch11":
        False,

    "main_test": {
        "name":
            "O2.5_OVER_ROUND_RANK_2",

        "summary":
            main_score,

        "events":
            main_rows,
    },

    "control": {
        "name":
            "O2.5_OVER_ROUND_RANK_1",

        "summary":
            control_score,

        "events":
            control_rows,
    },

    "sqlite_writes":
        0,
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
    "BATCH11 PRISTINE ROUND-RANK VALIDATION"
)

print("=" * 126)

print(
    f"Strict Batch11 events              : {len(events)}"
)

print(
    f"Frozen cohort SHA256              : {stored_sha}"
)

print(
    "Results selected after outcome   : NO"
)

print(
    "Rules changed during Batch11      : NO"
)

print(
    "Threshold tuning during Batch11   : NO"
)

print("-" * 126)

print(
    "TEST                    N    W    L    "
    "STRIKE    MEAN P      GAP    AVG ODDS     PROFIT        ROI"
)

print("-" * 126)

for label, s in [
    (
        "RANK #2 MAIN",
        main_score,
    ),
    (
        "RANK #1 CONTROL",
        control_score,
    ),
]:

    print(
        f"{label:<22} "
        f"{s['n']:>3} "
        f"{s['wins']:>4} "
        f"{s['losses']:>4} "
        f"{s['strike_rate']:>9.2%} "
        f"{s['mean_source_probability']:>9.2%} "
        f"{s['actual_minus_source']:>+8.2%} "
        f"{s['avg_odds']:>10.3f} "
        f"{s['profit_units']:>+10.3f}u "
        f"{s['roi']:>+9.2%}"
    )


print()
print(
    "MAIN TEST — O2.5 OVER ROUND RANK #2"
)

print("-" * 126)

for x in main_rows:

    result = (
        "WIN"
        if x["win"]
        else "LOSS"
    )

    print(
        f"{x['game_id']:<7} "
        f"{x['league']:<10} "
        f"{x['home']}-{x['away']:<12} "
        f"{x['score']:<5} "
        f"O2.5 "
        f"P={x['source_probability']:.3f} "
        f"odds={x['odds']:.2f} "
        f"{result:<4} "
        f"{x['profit']:+.2f}u"
    )


print()
print(
    "CONTROL — O2.5 OVER ROUND RANK #1"
)

print("-" * 126)

for x in control_rows:

    result = (
        "WIN"
        if x["win"]
        else "LOSS"
    )

    print(
        f"{x['game_id']:<7} "
        f"{x['league']:<10} "
        f"{x['home']}-{x['away']:<12} "
        f"{x['score']:<5} "
        f"O2.5 "
        f"P={x['source_probability']:.3f} "
        f"odds={x['odds']:.2f} "
        f"{result:<4} "
        f"{x['profit']:+.2f}u"
    )


print()
print(
    f"Report                         : {OUT}"
)

print(
    "SQLite writes                  : 0"
)

print(
    "STATUS                         : "
    "BATCH11_ROUND_RANK_VALIDATION_SCORED"
)

print("=" * 126)
