from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

CSV_PATH = (
    ROOT /
    "features" /
    "odds_geometry_round_relative_v2.csv"
)

OUT = (
    ROOT /
    "reports" /
    "round_relative_signal_v2.json"
)


def f(x):
    return float(x)


def i(x):
    return int(float(x))


def summarize(
    rows,
    p_col,
    odds_col,
    target_col,
):
    n = len(rows)

    wins = sum(
        i(r[target_col])
        for r in rows
    )

    losses = n - wins

    mean_p = sum(
        f(r[p_col])
        for r in rows
    ) / n

    strike = wins / n

    avg_odds = sum(
        f(r[odds_col])
        for r in rows
    ) / n

    profit = sum(
        (
            f(r[odds_col]) - 1.0
            if i(r[target_col]) == 1
            else -1.0
        )
        for r in rows
    )

    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "strike_rate": strike,
        "mean_source_probability": mean_p,
        "actual_minus_source": strike - mean_p,
        "avg_odds": avg_odds,
        "profit_units": profit,
        "roi": profit / n,
    }


with CSV_PATH.open(
    encoding="utf-8",
    newline="",
) as fh:
    all_rows = list(
        csv.DictReader(fh)
    )


dev = [
    r
    for r in all_rows
    if (
        r["origin"] == "HISTORICAL_RESULT_ONLY"
        and
        i(r["rr_round_relative_eligible"]) == 1
    )
]


if len(dev) != 760:
    raise RuntimeError(
        f"Expected 760 development eligible rows, got {len(dev)}"
    )


MARKETS = {
    "O1.5": {
        "rank":
            "rr_o15_rank_high",

        "short_rank":
            "rr_o15_short_odds_rank",

        "p":
            "src_p_over_1_5",

        "odds":
            "odds_over_1_5",

        "target":
            "target_over_1_5",
    },

    "O2.5": {
        "rank":
            "rr_o25_rank_high",

        "short_rank":
            "rr_o25_short_odds_rank",

        "p":
            "src_p_over_2_5",

        "odds":
            "odds_over_2_5",

        "target":
            "target_over_2_5",
    },

    "O3.5": {
        "rank":
            "rr_o35_rank_high",

        "short_rank":
            "rr_o35_short_odds_rank",

        "p":
            "src_p_over_3_5",

        "odds":
            "odds_over_3_5",

        "target":
            "target_over_3_5",
    },
}


report = {
    "version":
        "ROUND_RELATIVE_SIGNAL_V2",

    "development_rows":
        len(dev),

    "prospective_b1_b5_used":
        False,

    "markets": {},
}


print("=" * 122)
print(
    "VIRTUAL_FOOTBALL_AUTO — "
    "ROUND-RELATIVE SIGNAL ANALYSIS V2"
)
print("=" * 122)

print(
    f"Development eligible rows : {len(dev)}"
)

print(
    "Prospective B1-B5 used    : NO"
)

print()


for market, cfg in MARKETS.items():

    print("=" * 122)
    print(
        f"{market} — SOURCE-PROBABILITY RANK WITHIN ROUND"
    )
    print("=" * 122)

    print(
        "RANK     N      W      L     STRIKE    "
        "MEAN P       GAP     AVG ODDS      PROFIT        ROI"
    )

    print("-" * 122)

    rank_results = {}

    observed_ranks = sorted({
        i(r[cfg["rank"]])
        for r in dev
    })

    for rank in observed_ranks:

        part = [
            r
            for r in dev
            if i(r[cfg["rank"]]) == rank
        ]

        s = summarize(
            part,
            cfg["p"],
            cfg["odds"],
            cfg["target"],
        )

        rank_results[str(rank)] = s

        print(
            f"{rank:>4} "
            f"{s['n']:>6} "
            f"{s['wins']:>6} "
            f"{s['losses']:>6} "
            f"{s['strike_rate']:>9.2%} "
            f"{s['mean_source_probability']:>9.2%} "
            f"{s['actual_minus_source']:>+9.2%} "
            f"{s['avg_odds']:>10.3f} "
            f"{s['profit_units']:>+10.3f}u "
            f"{s['roi']:>+9.2%}"
        )


    print()
    print(
        f"{market} — SHORTEST DISPLAYED-ODDS RANK"
    )
    print("-" * 122)

    print(
        "RANK     N      W      L     STRIKE    "
        "MEAN P       GAP     AVG ODDS      PROFIT        ROI"
    )

    short_results = {}

    observed_short_ranks = sorted({
        i(r[cfg["short_rank"]])
        for r in dev
    })

    for rank in observed_short_ranks:

        part = [
            r
            for r in dev
            if i(r[cfg["short_rank"]]) == rank
        ]

        s = summarize(
            part,
            cfg["p"],
            cfg["odds"],
            cfg["target"],
        )

        short_results[str(rank)] = s

        print(
            f"{rank:>4} "
            f"{s['n']:>6} "
            f"{s['wins']:>6} "
            f"{s['losses']:>6} "
            f"{s['strike_rate']:>9.2%} "
            f"{s['mean_source_probability']:>9.2%} "
            f"{s['actual_minus_source']:>+9.2%} "
            f"{s['avg_odds']:>10.3f} "
            f"{s['profit_units']:>+10.3f}u "
            f"{s['roi']:>+9.2%}"
        )


    # --------------------------------------------------------
    # Simple rank buckets:
    # TOP1, TOP2, MIDDLE, BOTTOM2.
    # These are descriptive only, not betting rules.
    # --------------------------------------------------------

    buckets = {
        "TOP1": lambda rank, size: rank == 1,
        "TOP2": lambda rank, size: rank <= 2,
        "MIDDLE": lambda rank, size: 3 <= rank <= size - 2,
        "BOTTOM2": lambda rank, size: rank >= size - 1,
    }

    bucket_results = {}

    print()
    print(
        f"{market} — ROUND POSITION BUCKETS"
    )
    print("-" * 122)

    print(
        "BUCKET        N      W      L     STRIKE    "
        "MEAN P       GAP     AVG ODDS      PROFIT        ROI"
    )

    for name, predicate in buckets.items():

        part = [
            r
            for r in dev
            if predicate(
                i(r[cfg["rank"]]),
                i(r["rr_round_size"]),
            )
        ]

        if not part:
            continue

        s = summarize(
            part,
            cfg["p"],
            cfg["odds"],
            cfg["target"],
        )

        bucket_results[name] = s

        print(
            f"{name:<10} "
            f"{s['n']:>6} "
            f"{s['wins']:>6} "
            f"{s['losses']:>6} "
            f"{s['strike_rate']:>9.2%} "
            f"{s['mean_source_probability']:>9.2%} "
            f"{s['actual_minus_source']:>+9.2%} "
            f"{s['avg_odds']:>10.3f} "
            f"{s['profit_units']:>+10.3f}u "
            f"{s['roi']:>+9.2%}"
        )


    report["markets"][market] = {
        "probability_rank":
            rank_results,

        "displayed_odds_rank":
            short_results,

        "position_buckets":
            bucket_results,
    }

    print()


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
    f"Report                    : {OUT}"
)
print(
    "Prospective B1-B5 used    : NO"
)
print(
    "SQLite writes             : 0"
)
print(
    "Prediction rules changed  : NO"
)
print(
    "STATUS                    : "
    "ROUND_RELATIVE_SIGNAL_V2_PASS"
)
print("=" * 122)
