from __future__ import annotations

import csv
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

SRC = (
    ROOT /
    "features" /
    "odds_geometry_dataset_v1.csv"
)

OUT = (
    ROOT /
    "features" /
    "odds_geometry_round_relative_v2.csv"
)

META = (
    ROOT /
    "reports" /
    "odds_geometry_round_relative_v2_summary.json"
)


def f(x):
    return float(x)


def mean(xs):
    return sum(xs) / len(xs)


def pop_sd(xs):
    if len(xs) <= 1:
        return 0.0

    m = mean(xs)

    return math.sqrt(
        sum(
            (x - m) ** 2
            for x in xs
        ) / len(xs)
    )


def rank_desc(values, value):
    # Competition rank:
    # highest value = rank 1.
    return 1 + sum(
        x > value
        for x in values
    )


def rank_asc(values, value):
    # Lowest value = rank 1.
    # Useful for displayed odds: shortest odds = rank 1.
    return 1 + sum(
        x < value
        for x in values
    )


def strength_percentile_desc(
    values,
    value,
):
    n = len(values)

    if n <= 1:
        return None

    rank = rank_desc(
        values,
        value,
    )

    return (
        n - rank
    ) / (
        n - 1
    )


def shortness_percentile(
    values,
    value,
):
    n = len(values)

    if n <= 1:
        return None

    rank = rank_asc(
        values,
        value,
    )

    return (
        n - rank
    ) / (
        n - 1
    )


with SRC.open(
    encoding="utf-8",
    newline="",
) as fh:
    raw = list(
        csv.DictReader(fh)
    )


# Canonical only.
# One event = one row.
rows = [
    dict(r)
    for r in raw
    if int(r["is_canonical"]) == 1
]


if len(rows) != 1019:
    raise RuntimeError(
        f"Expected 1019 canonical rows, got {len(rows)}"
    )


# Development rows carry authoritative stored round_key values.
# Prospective B1-B5 rows do not. For those only, construct a
# deterministic prematch comparison-group identity from:
# source capture + league + kickoff.
#
# This does NOT overwrite or invent fixture.round_key.

for r in rows:
    if r["round_key"]:
        r["rr_group_key"] = r["round_key"]
        r["rr_group_method"] = "STORED_ROUND_KEY"
    else:
        r["rr_group_key"] = (
            "DERIVED::"
            + r["source_filename"]
            + "::"
            + r["league_key"]
            + "::"
            + r["kickoff_utc"]
        )

        r["rr_group_method"] = (
            "DERIVED_SOURCE_LEAGUE_KICKOFF"
        )


# ------------------------------------------------------------
# Use the authoritative stored round_key.
# League is included as an additional firewall.
# ------------------------------------------------------------

groups = defaultdict(list)

for r in rows:
    groups[
        (
            r["league_key"],
            r["rr_group_key"],
        )
    ].append(r)


group_size_distribution = Counter(
    len(v)
    for v in groups.values()
)


# ------------------------------------------------------------
# Metrics used only from genuine PREMATCH odds geometry.
# No result/target fields are used to calculate relative features.
# ------------------------------------------------------------

PROB_METRICS = {
    "o15":
        "src_p_over_1_5",

    "o25":
        "src_p_over_2_5",

    "o35":
        "src_p_over_3_5",

    "expected_goals":
        "geom_expected_goals_trunc10",

    "fav_strength":
        "fav_src_probability",

    "low_tail":
        "geom_p_0_or_1_goals",

    "exact_two":
        "geom_p_exact_2_goals",

    "three_plus":
        "geom_p_3_plus_goals",
}


ODDS_METRICS = {
    "o15":
        "odds_over_1_5",

    "o25":
        "odds_over_2_5",

    "o35":
        "odds_over_3_5",
}


for (
    league_key,
    rr_group_key,
), group in groups.items():

    n = len(group)

    completeish = int(
        n >= 9
    )

    # Shared round-regime statistics.
    probability_stats = {}

    for short, col in PROB_METRICS.items():

        values = [
            f(r[col])
            for r in group
        ]

        m = mean(values)
        med = statistics.median(
            values
        )
        sd = pop_sd(
            values
        )

        probability_stats[short] = {
            "values":
                values,

            "mean":
                m,

            "median":
                med,

            "sd":
                sd,

            "min":
                min(values),

            "max":
                max(values),
        }


    odds_stats = {}

    for short, col in ODDS_METRICS.items():

        values = [
            f(r[col])
            for r in group
        ]

        odds_stats[short] = {
            "values":
                values,

            "mean":
                mean(values),

            "median":
                statistics.median(
                    values
                ),

            "sd":
                pop_sd(values),

            "min":
                min(values),

            "max":
                max(values),
        }


    for r in group:

        r["rr_round_size"] = n

        r[
            "rr_round_relative_eligible"
        ] = completeish

        # ----------------------------------------------------
        # Round regime + event position inside the round
        # ----------------------------------------------------

        for short, col in PROB_METRICS.items():

            value = f(
                r[col]
            )

            st = probability_stats[
                short
            ]

            sd = st["sd"]

            r[
                f"rr_{short}_round_mean"
            ] = st["mean"]

            r[
                f"rr_{short}_round_median"
            ] = st["median"]

            r[
                f"rr_{short}_round_sd"
            ] = sd

            r[
                f"rr_{short}_round_range"
            ] = (
                st["max"]
                -
                st["min"]
            )

            r[
                f"rr_{short}_delta_mean"
            ] = (
                value
                -
                st["mean"]
            )

            r[
                f"rr_{short}_delta_median"
            ] = (
                value
                -
                st["median"]
            )

            r[
                f"rr_{short}_zscore"
            ] = (
                (
                    value
                    -
                    st["mean"]
                )
                /
                sd
                if sd > 0
                else 0.0
            )

            r[
                f"rr_{short}_rank_high"
            ] = rank_desc(
                st["values"],
                value,
            )

            r[
                f"rr_{short}_strength_percentile"
            ] = (
                strength_percentile_desc(
                    st["values"],
                    value,
                )
            )


        # ----------------------------------------------------
        # Displayed odds position.
        # Shortest price = rank 1.
        # ----------------------------------------------------

        for short, col in ODDS_METRICS.items():

            value = f(
                r[col]
            )

            st = odds_stats[
                short
            ]

            r[
                f"rr_{short}_odds_round_median"
            ] = st["median"]

            r[
                f"rr_{short}_odds_delta_median"
            ] = (
                value
                -
                st["median"]
            )

            r[
                f"rr_{short}_short_odds_rank"
            ] = rank_asc(
                st["values"],
                value,
            )

            r[
                f"rr_{short}_shortness_percentile"
            ] = (
                shortness_percentile(
                    st["values"],
                    value,
                )
            )


        # ----------------------------------------------------
        # Explicit extreme flags.
        #
        # These let us directly test:
        # "Does the absolute shortest/highest-probability line
        # actually perform better?"
        # ----------------------------------------------------

        r["rr_o15_top1_prob"] = int(
            r["rr_o15_rank_high"] == 1
        )

        r["rr_o15_top2_prob"] = int(
            r["rr_o15_rank_high"] <= 2
        )

        r["rr_o25_top1_prob"] = int(
            r["rr_o25_rank_high"] == 1
        )

        r["rr_o25_top2_prob"] = int(
            r["rr_o25_rank_high"] <= 2
        )

        r["rr_o35_top1_prob"] = int(
            r["rr_o35_rank_high"] == 1
        )

        r["rr_o35_top2_prob"] = int(
            r["rr_o35_rank_high"] <= 2
        )

        r["rr_o15_shortest_odds"] = int(
            r[
                "rr_o15_short_odds_rank"
            ] == 1
        )

        r["rr_o25_shortest_odds"] = int(
            r[
                "rr_o25_short_odds_rank"
            ] == 1
        )

        r["rr_o35_shortest_odds"] = int(
            r[
                "rr_o35_short_odds_rank"
            ] == 1
        )


# ------------------------------------------------------------
# Stable sort.
# ------------------------------------------------------------

rows.sort(
    key=lambda r: (
        r["captured_at_utc"],
        r["league_key"],
        r["rr_group_key"],
        r["event_id"],
    )
)


fieldnames = list(
    rows[0].keys()
)

for r in rows:
    if set(r) != set(fieldnames):
        raise RuntimeError(
            "Inconsistent V2 columns."
        )


OUT.parent.mkdir(
    parents=True,
    exist_ok=True,
)

with OUT.open(
    "w",
    newline="",
    encoding="utf-8",
) as fh:

    writer = csv.DictWriter(
        fh,
        fieldnames=fieldnames,
    )

    writer.writeheader()

    writer.writerows(
        rows
    )


development = [
    r
    for r in rows
    if r["origin"] ==
    "HISTORICAL_RESULT_ONLY"
]

prospective = [
    r
    for r in rows
    if r["origin"] ==
    "PROSPECTIVE_PREMATCH"
]


dev_eligible = [
    r
    for r in development
    if int(
        r[
            "rr_round_relative_eligible"
        ]
    ) == 1
]

pros_eligible = [
    r
    for r in prospective
    if int(
        r[
            "rr_round_relative_eligible"
        ]
    ) == 1
]


summary = {
    "version":
        "ODDS_GEOMETRY_ROUND_RELATIVE_V2",

    "source":
        "ODDS_GEOMETRY_DATASET_V1_CANONICAL_ONLY",

    "rows":
        len(rows),

    "development_rows":
        len(development),

    "prospective_rows":
        len(prospective),

    "round_groups":
        len(groups),

    "round_group_method_distribution":
        dict(
            sorted(
                Counter(
                    r["rr_group_method"]
                    for r in rows
                ).items()
            )
        ),

    "group_size_distribution":
        dict(
            sorted(
                group_size_distribution.items()
            )
        ),

    "round_relative_eligibility_rule":
        "ROUND_SIZE_GTE_9",

    "development_round_relative_eligible":
        len(dev_eligible),

    "prospective_round_relative_eligible":
        len(pros_eligible),

    "result_fields_used_to_create_features":
        False,

    "prediction_rules_changed":
        False,

    "output":
        str(OUT),
}


META.write_text(
    json.dumps(
        summary,
        indent=2,
        ensure_ascii=False,
    ),
    encoding="utf-8",
)


print("=" * 118)
print(
    "VIRTUAL_FOOTBALL_AUTO — "
    "ROUND-RELATIVE ODDS GEOMETRY V2"
)
print("=" * 118)

print(
    f"Canonical rows                 : {len(rows)}"
)

print(
    f"Development rows               : {len(development)}"
)

print(
    f"Prospective B1-B5 rows         : {len(prospective)}"
)

print(
    f"Round groups                   : {len(groups)}"
)

print(
    f"Group size distribution        : "
    f"{dict(sorted(group_size_distribution.items()))}"
)

print(
    "Round identity methods         : "
    f"{dict(Counter(r['rr_group_method'] for r in rows))}"
)

print(
    f"Development eligible N>=9      : {len(dev_eligible)}"
)

print(
    f"Prospective eligible N>=9      : {len(pros_eligible)}"
)

print()
print("SAMPLE ROUND-RELATIVE FEATURE CHECK")
print("-" * 118)

sample = next(
    r
    for r in rows
    if int(
        r[
            "rr_round_relative_eligible"
        ]
    ) == 1
)

for key in [
    "event_id",
    "league_name",
    "round_key",
    "rr_group_method",
    "rr_group_key",
    "rr_round_size",

    "src_p_over_2_5",
    "odds_over_2_5",

    "rr_o25_round_median",
    "rr_o25_delta_median",
    "rr_o25_zscore",

    "rr_o25_rank_high",
    "rr_o25_strength_percentile",

    "rr_o25_short_odds_rank",
    "rr_o25_shortness_percentile",

    "rr_o25_top1_prob",
    "rr_o25_top2_prob",
]:
    print(
        f"{key:<38}: {sample[key]}"
    )

print()
print(
    f"CSV                         : {OUT}"
)

print(
    f"Summary                     : {META}"
)

print(
    "Result fields used          : NO"
)

print(
    "SQLite writes               : 0"
)

print(
    "Prediction rules changed    : NO"
)

print(
    "STATUS                      : "
    "ROUND_RELATIVE_GEOMETRY_V2_PASS"
)

print("=" * 118)
