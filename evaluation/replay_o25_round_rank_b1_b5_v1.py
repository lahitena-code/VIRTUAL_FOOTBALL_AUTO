from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

CSV_PATH = (
    ROOT /
    "features" /
    "odds_geometry_round_relative_v2.csv"
)

HYP_PATH = (
    ROOT /
    "reports" /
    "o25_round_rank_hypothesis_v1.json"
)

OUT = (
    ROOT /
    "reports" /
    "o25_round_rank_b1_b5_replay_v1.json"
)


EXPECTED_SHA = (
    "44bd341cdf5510ecd2d52913619111be25f13aba6aea2f0b16fa27a5f4ddbd43"
)


def canonical_json(x):
    return json.dumps(
        x,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def f(x):
    return float(x)


def i(x):
    return int(float(x))


def summarize(rows):
    if not rows:
        return {
            "n": 0,
            "wins": 0,
            "losses": 0,
            "strike": None,
            "mean_source_p": None,
            "gap": None,
            "avg_odds": None,
            "profit": 0.0,
            "roi": None,
        }

    n = len(rows)

    wins = sum(
        i(r["target_over_2_5"])
        for r in rows
    )

    strike = wins / n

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
        "strike": strike,
        "mean_source_p": mean_p,
        "gap": strike - mean_p,
        "avg_odds": avg_odds,
        "profit": profit,
        "roi": profit / n,
    }


# ------------------------------------------------------------
# Verify frozen hypothesis has not changed.
# ------------------------------------------------------------

hyp = json.loads(
    HYP_PATH.read_text(
        encoding="utf-8"
    )
)

stored_sha = hyp.get(
    "hypothesis_sha256"
)

if stored_sha != EXPECTED_SHA:
    raise RuntimeError(
        "Frozen hypothesis SHA mismatch.\n"
        f"Expected: {EXPECTED_SHA}\n"
        f"Stored  : {stored_sha}"
    )


base = {
    k: v
    for k, v in hyp.items()
    if k != "hypothesis_sha256"
}

recalc_sha = hashlib.sha256(
    canonical_json(base).encode("utf-8")
).hexdigest()

if recalc_sha != EXPECTED_SHA:
    raise RuntimeError(
        "Frozen hypothesis contents no longer match SHA."
    )


if (
    hyp["primary_hypothesis"]["condition"]
    != "rr_o25_rank_high == 2"
):
    raise RuntimeError(
        "Primary frozen hypothesis changed."
    )

if (
    hyp["negative_control_hypothesis"]["condition"]
    != "rr_o25_rank_high == 1"
):
    raise RuntimeError(
        "Negative-control hypothesis changed."
    )


# ------------------------------------------------------------
# Load prospective research replay only.
# ------------------------------------------------------------

with CSV_PATH.open(
    encoding="utf-8",
    newline="",
) as fh:
    rows = [
        r
        for r in csv.DictReader(fh)
        if (
            r["origin"] == "PROSPECTIVE_PREMATCH"
            and
            i(r["rr_round_relative_eligible"]) == 1
        )
    ]


if len(rows) != 237:
    raise RuntimeError(
        f"Expected 237 eligible B1-B5 rows, got {len(rows)}"
    )


BATCHES = [
    "v1.har",
    "v2.har",
    "v3.har",
    "v4.har",
    "v5.har",
]


unexpected = sorted(
    set(
        r["source_filename"]
        for r in rows
    )
    -
    set(BATCHES)
)

if unexpected:
    raise RuntimeError(
        f"Unexpected prospective files: {unexpected}"
    )


report = {
    "version":
        "O25_ROUND_RANK_B1_B5_REPLAY_V1",

    "hypothesis_sha256":
        EXPECTED_SHA,

    "eligible_prospective_rows":
        len(rows),

    "primary":
        "O2.5 OVER where rr_o25_rank_high == 2",

    "negative_control":
        "O2.5 OVER where rr_o25_rank_high == 1",

    "batches": {},

    "combined": {},
}


print("=" * 130)
print(
    "VIRTUAL_FOOTBALL_AUTO — "
    "O2.5 FROZEN ROUND-RANK B1-B5 RESEARCH REPLAY"
)
print("=" * 130)

print(
    f"Frozen hypothesis SHA : {EXPECTED_SHA}"
)

print(
    f"Eligible replay rows   : {len(rows)}"
)

print(
    "Rule changes           : NO"
)

print(
    "Threshold tuning       : NO"
)

print(
    "Pristine validation    : B6+"
)

print()

print(
    "BATCH   TEST       N    W    L    STRIKE    "
    "MEAN P      GAP    AVG ODDS    PROFIT       ROI"
)

print("-" * 130)


combined_rank2 = []
combined_rank1 = []


for batch in BATCHES:

    part = [
        r
        for r in rows
        if r["source_filename"] == batch
    ]

    rank2 = [
        r
        for r in part
        if i(r["rr_o25_rank_high"]) == 2
    ]

    rank1 = [
        r
        for r in part
        if i(r["rr_o25_rank_high"]) == 1
    ]

    combined_rank2.extend(
        rank2
    )

    combined_rank1.extend(
        rank1
    )

    s2 = summarize(
        rank2
    )

    s1 = summarize(
        rank1
    )

    report["batches"][batch] = {
        "eligible_rows":
            len(part),

        "rank2_primary":
            s2,

        "rank1_negative_control":
            s1,
    }

    for label, s in [
        ("RANK2", s2),
        ("RANK1", s1),
    ]:

        if s["n"] == 0:
            print(
                f"{batch:<7} "
                f"{label:<8} "
                "0"
            )
            continue

        print(
            f"{batch:<7} "
            f"{label:<8} "
            f"{s['n']:>3} "
            f"{s['wins']:>4} "
            f"{s['losses']:>4} "
            f"{s['strike']:>9.2%} "
            f"{s['mean_source_p']:>9.2%} "
            f"{s['gap']:>+8.2%} "
            f"{s['avg_odds']:>10.3f} "
            f"{s['profit']:>+9.3f}u "
            f"{s['roi']:>+9.2%}"
        )


combined_2 = summarize(
    combined_rank2
)

combined_1 = summarize(
    combined_rank1
)


report["combined"] = {
    "rank2_primary":
        combined_2,

    "rank1_negative_control":
        combined_1,
}


print()
print("=" * 130)
print("COMBINED B1-B5")
print("=" * 130)

for label, s in [
    ("RANK2 PRIMARY", combined_2),
    ("RANK1 CONTROL", combined_1),
]:
    print(
        f"{label:<18} "
        f"N={s['n']:>3} "
        f"W={s['wins']:>3} "
        f"L={s['losses']:>3} "
        f"strike={s['strike']:.2%} "
        f"meanP={s['mean_source_p']:.2%} "
        f"gap={s['gap']:+.2%} "
        f"odds={s['avg_odds']:.3f} "
        f"profit={s['profit']:+.3f}u "
        f"ROI={s['roi']:+.2%}"
    )


# ------------------------------------------------------------
# Batch-direction stability
# ------------------------------------------------------------

rank2_positive_roi_batches = 0
rank2_positive_gap_batches = 0

rank1_negative_roi_batches = 0
rank1_negative_gap_batches = 0


for batch in BATCHES:

    r = report["batches"][batch]

    s2 = r["rank2_primary"]
    s1 = r["rank1_negative_control"]

    if (
        s2["roi"] is not None
        and
        s2["roi"] > 0
    ):
        rank2_positive_roi_batches += 1

    if (
        s2["gap"] is not None
        and
        s2["gap"] > 0
    ):
        rank2_positive_gap_batches += 1

    if (
        s1["roi"] is not None
        and
        s1["roi"] < 0
    ):
        rank1_negative_roi_batches += 1

    if (
        s1["gap"] is not None
        and
        s1["gap"] < 0
    ):
        rank1_negative_gap_batches += 1


report["stability"] = {
    "rank2_positive_roi_batches":
        rank2_positive_roi_batches,

    "rank2_positive_gap_batches":
        rank2_positive_gap_batches,

    "rank1_negative_roi_batches":
        rank1_negative_roi_batches,

    "rank1_negative_gap_batches":
        rank1_negative_gap_batches,
}


print()
print("BATCH STABILITY")
print("-" * 130)

print(
    "Rank2 positive ROI batches : "
    f"{rank2_positive_roi_batches}/5"
)

print(
    "Rank2 positive gap batches : "
    f"{rank2_positive_gap_batches}/5"
)

print(
    "Rank1 negative ROI batches : "
    f"{rank1_negative_roi_batches}/5"
)

print(
    "Rank1 negative gap batches : "
    f"{rank1_negative_gap_batches}/5"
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
print(f"Report                 : {OUT}")
print("SQLite writes          : 0")
print("Prediction rules       : UNCHANGED")
print("STATUS                 : O25_ROUND_RANK_B1_B5_REPLAY_PASS")
print("=" * 130)
