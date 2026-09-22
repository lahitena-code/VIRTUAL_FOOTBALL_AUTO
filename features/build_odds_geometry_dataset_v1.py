from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"

OUT_CSV = ROOT / "features" / "odds_geometry_dataset_v1.csv"
OUT_META = ROOT / "reports" / "odds_geometry_dataset_v1_summary.json"

TOTAL_LINES = [
    0.5, 1.5, 2.5, 3.5, 4.5,
    5.5, 6.5, 7.5, 8.5, 9.5,
]


def iso_dt(x: str) -> datetime:
    return datetime.fromisoformat(
        x.replace("Z", "+00:00")
    )


def entropy(probs):
    value = 0.0
    for p in probs:
        if p > 0:
            value -= p * math.log(p)
    return value


def safe_prob(x, label):
    if x is None:
        raise RuntimeError(
            f"Missing source_probability for {label}"
        )

    x = float(x)

    if not (0.0 <= x <= 1.0):
        raise RuntimeError(
            f"Invalid probability {x} for {label}"
        )

    return x


def token(line: float) -> str:
    return str(line).replace(".", "_")


con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row

try:
    pairs = con.execute(
        """
        SELECT
            p.pair_id,
            p.freeze_id,

            pf.event_id,
            pf.captured_at_utc,

            f.kickoff_utc,
            f.league_key,
            vl.league_name,
            f.round_key,
            f.round_sequence,
            f.home_team_key,
            f.away_team_key,
            f.origin,

            ro.home_goals,
            ro.away_goals,

            ib.source_filename,
            ib.batch_type,

            CASE
                WHEN cs.freeze_id IS NOT NULL
                THEN 1
                ELSE 0
            END AS is_canonical

        FROM odds_result_pairs p

        JOIN prematch_freezes pf
          ON pf.freeze_id = p.freeze_id

        JOIN fixtures f
          ON f.event_id = pf.event_id

        JOIN virtual_leagues vl
          ON vl.league_key = f.league_key

        JOIN result_observations ro
          ON ro.result_observation_id =
             p.result_observation_id

        JOIN import_batches ib
          ON ib.batch_id =
             pf.source_batch_id

        LEFT JOIN canonical_similarity_freezes cs
          ON cs.event_id = pf.event_id
         AND cs.freeze_id = pf.freeze_id

        ORDER BY
            pf.captured_at_utc,
            p.pair_id
        """
    ).fetchall()

    quotes = con.execute(
        """
        SELECT
            mq.freeze_id,
            mq.market_code,
            mq.line_key,
            mq.line_value,
            mq.outcome_code,
            mq.odds_decimal,
            mq.raw_implied_prob,
            mq.source_probability

        FROM market_quotes mq

        JOIN odds_result_pairs p
          ON p.freeze_id = mq.freeze_id

        ORDER BY
            mq.freeze_id,
            mq.quote_id
        """
    ).fetchall()

finally:
    con.close()


quotes_by_freeze = defaultdict(list)

for q in quotes:
    quotes_by_freeze[q["freeze_id"]].append(
        dict(q)
    )


rows = []

quote_count_distribution = Counter()
league_distribution = Counter()
origin_distribution = Counter()

max_1x2_source_sum_error = 0.0
max_totals_source_sum_error = 0.0

monotonic_violations = 0


for p in pairs:
    p = dict(p)

    freeze_id = p["freeze_id"]
    qs = quotes_by_freeze.get(
        freeze_id,
        [],
    )

    quote_count_distribution[len(qs)] += 1

    if len(qs) != 23:
        raise RuntimeError(
            f"{freeze_id}: expected 23 quotes, got {len(qs)}"
        )

    one_x_two = {}
    totals = defaultdict(dict)

    for q in qs:
        market = q["market_code"]
        outcome = q["outcome_code"]

        if market == "1X2":
            one_x_two[outcome] = q

        elif market == "TOTALS":
            if q["line_value"] is None:
                raise RuntimeError(
                    f"{freeze_id}: totals quote without line_value"
                )

            line = float(q["line_value"])
            totals[line][outcome] = q


    if set(one_x_two) != {
        "HOME",
        "DRAW",
        "AWAY",
    }:
        raise RuntimeError(
            f"{freeze_id}: invalid 1X2 shape {set(one_x_two)}"
        )


    if set(totals) != set(TOTAL_LINES):
        raise RuntimeError(
            f"{freeze_id}: invalid totals ladder "
            f"{sorted(totals)}"
        )


    for line in TOTAL_LINES:
        if set(totals[line]) != {
            "OVER",
            "UNDER",
        }:
            raise RuntimeError(
                f"{freeze_id}: invalid totals outcomes "
                f"at {line}"
            )


    # --------------------------------------------------------
    # Core metadata + result targets
    # --------------------------------------------------------

    hg = int(p["home_goals"])
    ag = int(p["away_goals"])
    tg = hg + ag

    capture_dt = iso_dt(
        p["captured_at_utc"]
    )
    kickoff_dt = iso_dt(
        p["kickoff_utc"]
    )

    lead_seconds = (
        kickoff_dt - capture_dt
    ).total_seconds()

    if lead_seconds <= 0:
        raise RuntimeError(
            f"{freeze_id}: capture not strictly prematch"
        )


    row = {
        "pair_id":
            p["pair_id"],

        "freeze_id":
            freeze_id,

        "event_id":
            p["event_id"],

        "is_canonical":
            int(p["is_canonical"]),

        "league_key":
            p["league_key"],

        "league_name":
            p["league_name"],

        "round_key":
            p["round_key"],

        "round_sequence":
            p["round_sequence"],

        "kickoff_utc":
            p["kickoff_utc"],

        "captured_at_utc":
            p["captured_at_utc"],

        "capture_lead_seconds":
            lead_seconds,

        "home_team":
            p["home_team_key"],

        "away_team":
            p["away_team_key"],

        "origin":
            p["origin"],

        "source_filename":
            p["source_filename"],

        "batch_type":
            p["batch_type"],

        "home_goals":
            hg,

        "away_goals":
            ag,

        "total_goals":
            tg,

        "target_home_win":
            int(hg > ag),

        "target_draw":
            int(hg == ag),

        "target_away_win":
            int(hg < ag),

        "target_over_1_5":
            int(tg > 1.5),

        "target_over_2_5":
            int(tg > 2.5),

        "target_over_3_5":
            int(tg > 3.5),
    }


    # --------------------------------------------------------
    # 1X2 odds geometry
    # --------------------------------------------------------

    src_1x2 = {}

    for side in (
        "HOME",
        "DRAW",
        "AWAY",
    ):
        q = one_x_two[side]

        odds = float(
            q["odds_decimal"]
        )

        src = safe_prob(
            q["source_probability"],
            f"{freeze_id} 1X2 {side}",
        )

        inv = 1.0 / odds

        src_1x2[side] = src

        row[
            f"odds_1x2_{side.lower()}"
        ] = odds

        row[
            f"src_p_1x2_{side.lower()}"
        ] = src

        row[
            f"raw_inv_1x2_{side.lower()}"
        ] = inv


    src_1x2_sum = sum(
        src_1x2.values()
    )

    max_1x2_source_sum_error = max(
        max_1x2_source_sum_error,
        abs(src_1x2_sum - 1.0),
    )

    inv_1x2 = {
        side:
            row[
                f"raw_inv_1x2_{side.lower()}"
            ]
        for side in src_1x2
    }

    inv_sum = sum(
        inv_1x2.values()
    )

    row["display_overround_1x2"] = (
        inv_sum - 1.0
    )

    for side in (
        "HOME",
        "DRAW",
        "AWAY",
    ):
        norm = (
            inv_1x2[side] /
            inv_sum
        )

        row[
            f"display_norm_p_1x2_{side.lower()}"
        ] = norm

        row[
            f"src_minus_display_p_1x2_{side.lower()}"
        ] = (
            src_1x2[side] -
            norm
        )


    sorted_sides = sorted(
        src_1x2.items(),
        key=lambda x: x[1],
        reverse=True,
    )

    row["fav_side"] = (
        sorted_sides[0][0]
    )

    row["fav_src_probability"] = (
        sorted_sides[0][1]
    )

    row["fav_margin_vs_second"] = (
        sorted_sides[0][1] -
        sorted_sides[1][1]
    )

    row["src_1x2_entropy"] = entropy(
        list(src_1x2.values())
    )

    row["src_home_minus_away"] = (
        src_1x2["HOME"] -
        src_1x2["AWAY"]
    )


    # --------------------------------------------------------
    # Full totals ladder geometry
    # --------------------------------------------------------

    p_over = {}

    for line in TOTAL_LINES:
        over = totals[line]["OVER"]
        under = totals[line]["UNDER"]

        over_odds = float(
            over["odds_decimal"]
        )

        under_odds = float(
            under["odds_decimal"]
        )

        over_src = safe_prob(
            over["source_probability"],
            f"{freeze_id} O{line}",
        )

        under_src = safe_prob(
            under["source_probability"],
            f"{freeze_id} U{line}",
        )

        source_sum = (
            over_src +
            under_src
        )

        max_totals_source_sum_error = max(
            max_totals_source_sum_error,
            abs(source_sum - 1.0),
        )

        inv_over = 1.0 / over_odds
        inv_under = 1.0 / under_odds

        inv_market_sum = (
            inv_over +
            inv_under
        )

        display_norm_over = (
            inv_over /
            inv_market_sum
        )

        t = token(line)

        row[
            f"odds_over_{t}"
        ] = over_odds

        row[
            f"odds_under_{t}"
        ] = under_odds

        row[
            f"src_p_over_{t}"
        ] = over_src

        row[
            f"src_p_under_{t}"
        ] = under_src

        row[
            f"display_norm_p_over_{t}"
        ] = display_norm_over

        row[
            f"src_minus_display_p_over_{t}"
        ] = (
            over_src -
            display_norm_over
        )

        row[
            f"display_overround_total_{t}"
        ] = (
            inv_market_sum -
            1.0
        )

        p_over[line] = over_src


    # Over probabilities must fall as line rises.
    for a, b in zip(
        TOTAL_LINES[:-1],
        TOTAL_LINES[1:],
    ):
        if p_over[b] > p_over[a] + 1e-12:
            monotonic_violations += 1


    # --------------------------------------------------------
    # Distribution implied by the entire totals curve
    #
    # For integer total goals:
    # P(G=0)  = 1 - P(O0.5)
    # P(G=1)  = P(O0.5) - P(O1.5)
    # ...
    # P(G>=10)= P(O9.5)
    # --------------------------------------------------------

    row["geom_p_exact_0"] = (
        1.0 -
        p_over[0.5]
    )

    for goals in range(1, 10):
        lower = goals - 0.5
        upper = goals + 0.5

        row[
            f"geom_p_exact_{goals}"
        ] = (
            p_over[lower] -
            p_over[upper]
        )

    row["geom_p_10_plus"] = (
        p_over[9.5]
    )


    row["geom_expected_goals_trunc10"] = sum(
        p_over[line]
        for line in TOTAL_LINES
    )

    row["geom_p_0_or_1_goals"] = (
        1.0 -
        p_over[1.5]
    )

    row["geom_p_exact_2_goals"] = (
        p_over[1.5] -
        p_over[2.5]
    )

    row["geom_p_3_plus_goals"] = (
        p_over[2.5]
    )


    # Key ladder gaps / slopes.
    for a, b in zip(
        TOTAL_LINES[:-1],
        TOTAL_LINES[1:],
    ):
        ta = token(a)
        tb = token(b)

        row[
            f"geom_drop_{ta}_to_{tb}"
        ] = (
            p_over[a] -
            p_over[b]
        )


    # Local curvature around the most useful thresholds.
    for center in (
        1.5,
        2.5,
        3.5,
        4.5,
        5.5,
        6.5,
        7.5,
        8.5,
    ):
        left = center - 1.0
        right = center + 1.0

        row[
            f"geom_curvature_{token(center)}"
        ] = (
            p_over[left]
            - 2.0 * p_over[center]
            + p_over[right]
        )


    # Direct features relevant to the pattern we just observed.
    row["geom_o15_minus_o25"] = (
        p_over[1.5] -
        p_over[2.5]
    )

    row["geom_o25_minus_o35"] = (
        p_over[2.5] -
        p_over[3.5]
    )

    row["geom_o15_o25_ratio"] = (
        p_over[2.5] /
        p_over[1.5]
        if p_over[1.5] > 0
        else None
    )

    row["geom_low_tail_vs_two_goal_mass"] = (
        row["geom_p_0_or_1_goals"]
        -
        row["geom_p_exact_2_goals"]
    )


    rows.append(row)

    league_distribution[
        p["league_name"]
    ] += 1

    origin_distribution[
        p["origin"]
    ] += 1


if monotonic_violations:
    raise RuntimeError(
        f"Totals monotonic violations: {monotonic_violations}"
    )


if max_1x2_source_sum_error > 1e-4:
    raise RuntimeError(
        "1X2 source probabilities fail normalization: "
        f"{max_1x2_source_sum_error}"
    )


if max_totals_source_sum_error > 1e-4:
    raise RuntimeError(
        "Totals source probabilities fail normalization: "
        f"{max_totals_source_sum_error}"
    )


if not rows:
    raise RuntimeError(
        "No paired odds/result rows found."
    )


# Stable column order: first row defines keys because every
# validated row has exactly the same geometry.
fieldnames = list(
    rows[0].keys()
)

for r in rows:
    if set(r) != set(fieldnames):
        raise RuntimeError(
            "Dataset rows have inconsistent feature columns."
        )


OUT_CSV.parent.mkdir(
    parents=True,
    exist_ok=True,
)

OUT_META.parent.mkdir(
    parents=True,
    exist_ok=True,
)


with OUT_CSV.open(
    "w",
    newline="",
    encoding="utf-8",
) as f:
    writer = csv.DictWriter(
        f,
        fieldnames=fieldnames,
    )

    writer.writeheader()
    writer.writerows(rows)


event_ids = [
    r["event_id"]
    for r in rows
]

canonical_rows = [
    r
    for r in rows
    if r["is_canonical"] == 1
]

noncanonical_rows = [
    r
    for r in rows
    if r["is_canonical"] == 0
]


summary = {
    "dataset_version":
        "ODDS_GEOMETRY_DATASET_V1",

    "source":
        "GENUINE_PREMATCH_ODDS_RESULT_PAIRS_ONLY",

    "rows":
        len(rows),

    "distinct_event_ids":
        len(set(event_ids)),

    "canonical_rows":
        len(canonical_rows),

    "noncanonical_rows":
        len(noncanonical_rows),

    "columns":
        len(fieldnames),

    "quote_count_distribution":
        dict(
            sorted(
                quote_count_distribution.items()
            )
        ),

    "league_distribution":
        dict(
            sorted(
                league_distribution.items()
            )
        ),

    "origin_distribution":
        dict(
            sorted(
                origin_distribution.items()
            )
        ),

    "max_1x2_source_probability_sum_error":
        max_1x2_source_sum_error,

    "max_totals_source_probability_sum_error":
        max_totals_source_sum_error,

    "totals_monotonic_violations":
        monotonic_violations,

    "target_rates_canonical": {
        "over_1_5":
            sum(
                x["target_over_1_5"]
                for x in canonical_rows
            ) / len(canonical_rows),

        "over_2_5":
            sum(
                x["target_over_2_5"]
                for x in canonical_rows
            ) / len(canonical_rows),

        "over_3_5":
            sum(
                x["target_over_3_5"]
                for x in canonical_rows
            ) / len(canonical_rows),
    },

    "important_note":
        (
            "Multiple freezes may belong to the same event. "
            "Any modelling split must group by event_id. "
            "Canonical modelling should use is_canonical=1."
        ),

    "csv":
        str(OUT_CSV),
}


OUT_META.write_text(
    json.dumps(
        summary,
        indent=2,
        ensure_ascii=False,
    ),
    encoding="utf-8",
)


print("=" * 110)
print("VIRTUAL_FOOTBALL_AUTO — ODDS GEOMETRY DATASET V1")
print("=" * 110)

print(
    f"Genuine paired rows          : {len(rows)}"
)

print(
    f"Distinct eventIds            : {len(set(event_ids))}"
)

print(
    f"Canonical rows               : {len(canonical_rows)}"
)

print(
    f"Noncanonical rows            : {len(noncanonical_rows)}"
)

print(
    f"Dataset columns              : {len(fieldnames)}"
)

print(
    f"Quote shape distribution     : {dict(quote_count_distribution)}"
)

print(
    f"Totals monotonic violations  : {monotonic_violations}"
)

print(
    "Max 1X2 source sum error     : "
    f"{max_1x2_source_sum_error:.12f}"
)

print(
    "Max totals source sum error  : "
    f"{max_totals_source_sum_error:.12f}"
)

print()
print("LEAGUE DISTRIBUTION")
print("-" * 110)

for k, v in sorted(
    league_distribution.items()
):
    print(
        f"{k:<15}: {v}"
    )

print()
print("CANONICAL TARGET RATES")
print("-" * 110)

for market, rate in summary[
    "target_rates_canonical"
].items():
    print(
        f"{market:<15}: {rate:.4%}"
    )

print()
print(
    f"CSV                       : {OUT_CSV}"
)
print(
    f"Summary                   : {OUT_META}"
)

print("SQLite writes             : 0")
print("Prediction rules changed  : NO")
print("STATUS                    : ODDS_GEOMETRY_DATASET_V1_PASS")
print("=" * 110)
