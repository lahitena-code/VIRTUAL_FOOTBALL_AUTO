from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime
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
    "o25_round_rank_stability_v2.json"
)


def dt(x):
    return datetime.fromisoformat(
        x.replace("Z", "+00:00")
    )


def f(x):
    return float(x)


def i(x):
    return int(float(x))


def summarize(rows):
    if not rows:
        return None

    n = len(rows)

    wins = sum(
        i(r["target_over_2_5"])
        for r in rows
    )

    actual = wins / n

    mean_p = sum(
        f(r["src_p_over_2_5"])
        for r in rows
    ) / n

    avg_odds = sum(
        f(r["odds_over_2_5"])
        for r in rows
    ) / n

    profit = sum(
        (
            f(r["odds_over_2_5"]) - 1.0
            if i(r["target_over_2_5"]) == 1
            else -1.0
        )
        for r in rows
    )

    return {
        "n": n,
        "wins": wins,
        "losses": n - wins,
        "strike": actual,
        "mean_source_p": mean_p,
        "gap": actual - mean_p,
        "avg_odds": avg_odds,
        "profit": profit,
        "roi": profit / n,
    }


with CSV_PATH.open(
    encoding="utf-8",
    newline="",
) as fh:
    rows = [
        r
        for r in csv.DictReader(fh)
        if (
            r["origin"] == "HISTORICAL_RESULT_ONLY"
            and
            i(r["rr_round_relative_eligible"]) == 1
        )
    ]


if len(rows) != 760:
    raise RuntimeError(
        f"Expected 760 eligible development rows, got {len(rows)}"
    )


# ------------------------------------------------------------
# Recover chronological development capture batches.
# ------------------------------------------------------------

batch_rows = defaultdict(list)
batch_first = {}

for r in rows:
    name = r["source_filename"]

    batch_rows[name].append(r)

    t = dt(r["captured_at_utc"])

    if (
        name not in batch_first
        or
        t < batch_first[name]
    ):
        batch_first[name] = t


batches = sorted(
    batch_rows,
    key=lambda x: batch_first[x]
)


if len(batches) != 14:
    raise RuntimeError(
        f"Expected 14 development batches, got {len(batches)}"
    )


early_batches = set(
    batches[:7]
)

late_batches = set(
    batches[7:]
)


early = [
    r
    for r in rows
    if r["source_filename"] in early_batches
]

late = [
    r
    for r in rows
    if r["source_filename"] in late_batches
]


print("=" * 126)
print(
    "VIRTUAL_FOOTBALL_AUTO — "
    "O2.5 ROUND-RANK TEMPORAL STABILITY V2"
)
print("=" * 126)

print(
    f"Eligible development rows : {len(rows)}"
)

print(
    f"Early period rows         : {len(early)}"
)

print(
    f"Late period rows          : {len(late)}"
)

print(
    "Prospective B1-B5 used    : NO"
)

print()

print(
    "RANK | EARLY N  STRIKE   GAP      ROI   "
    "|| LATE N  STRIKE   GAP      ROI   "
    "|| ALL N  STRIKE   GAP      ROI"
)

print("-" * 126)


report = {
    "version":
        "O25_ROUND_RANK_STABILITY_V2",

    "development_rows":
        len(rows),

    "early_batches":
        batches[:7],

    "late_batches":
        batches[7:],

    "prospective_b1_b5_used":
        False,

    "ranks": {},
}


for rank in range(1, 11):

    e = [
        r
        for r in early
        if i(r["rr_o25_rank_high"]) == rank
    ]

    l = [
        r
        for r in late
        if i(r["rr_o25_rank_high"]) == rank
    ]

    a = [
        r
        for r in rows
        if i(r["rr_o25_rank_high"]) == rank
    ]

    se = summarize(e)
    sl = summarize(l)
    sa = summarize(a)

    report["ranks"][str(rank)] = {
        "early": se,
        "late": sl,
        "all": sa,
    }

    def text(s):
        if s is None:
            return (
                "   0      -        -        -"
            )

        return (
            f"{s['n']:>4} "
            f"{s['strike']:>8.2%} "
            f"{s['gap']:>+8.2%} "
            f"{s['roi']:>+8.2%}"
        )

    print(
        f"{rank:>4} | "
        f"{text(se)} || "
        f"{text(sl)} || "
        f"{text(sa)}"
    )


# ------------------------------------------------------------
# Key hypotheses identified from aggregate development data.
# These remain descriptive; no production rule is created.
# ------------------------------------------------------------

print()
print("=" * 126)
print("KEY POSITION STABILITY")
print("=" * 126)

positions = {
    "TOP1":
        lambda r:
            i(r["rr_o25_rank_high"]) == 1,

    "RANK2":
        lambda r:
            i(r["rr_o25_rank_high"]) == 2,

    "TOP2":
        lambda r:
            i(r["rr_o25_rank_high"]) <= 2,

    "RANK5":
        lambda r:
            i(r["rr_o25_rank_high"]) == 5,

    "RANK8":
        lambda r:
            i(r["rr_o25_rank_high"]) == 8,
}


position_report = {}


for name, test in positions.items():

    e = [
        r for r in early
        if test(r)
    ]

    l = [
        r for r in late
        if test(r)
    ]

    a = [
        r for r in rows
        if test(r)
    ]

    se = summarize(e)
    sl = summarize(l)
    sa = summarize(a)

    stable_positive_gap = (
        se is not None
        and
        sl is not None
        and
        se["gap"] > 0
        and
        sl["gap"] > 0
    )

    stable_positive_roi = (
        se is not None
        and
        sl is not None
        and
        se["roi"] > 0
        and
        sl["roi"] > 0
    )

    stable_negative_gap = (
        se is not None
        and
        sl is not None
        and
        se["gap"] < 0
        and
        sl["gap"] < 0
    )

    position_report[name] = {
        "early": se,
        "late": sl,
        "all": sa,
        "stable_positive_gap":
            stable_positive_gap,

        "stable_positive_roi":
            stable_positive_roi,

        "stable_negative_gap":
            stable_negative_gap,
    }

    print()
    print(name)
    print("-" * 126)

    print(
        f"Early : N={se['n']:>3} "
        f"strike={se['strike']:.2%} "
        f"gap={se['gap']:+.2%} "
        f"ROI={se['roi']:+.2%}"
    )

    print(
        f"Late  : N={sl['n']:>3} "
        f"strike={sl['strike']:.2%} "
        f"gap={sl['gap']:+.2%} "
        f"ROI={sl['roi']:+.2%}"
    )

    print(
        f"All   : N={sa['n']:>3} "
        f"strike={sa['strike']:.2%} "
        f"gap={sa['gap']:+.2%} "
        f"ROI={sa['roi']:+.2%}"
    )

    print(
        "Positive gap both halves :",
        stable_positive_gap
    )

    print(
        "Positive ROI both halves :",
        stable_positive_roi
    )

    print(
        "Negative gap both halves :",
        stable_negative_gap
    )


report["key_positions"] = (
    position_report
)


OUT.write_text(
    json.dumps(
        report,
        indent=2,
        ensure_ascii=False,
    ),
    encoding="utf-8",
)


print()
print("=" * 126)
print(f"Report                   : {OUT}")
print("Prospective B1-B5 used   : NO")
print("SQLite writes            : 0")
print("Prediction rules changed : NO")
print(
    "STATUS                   : "
    "O25_ROUND_RANK_STABILITY_V2_PASS"
)
print("=" * 126)
