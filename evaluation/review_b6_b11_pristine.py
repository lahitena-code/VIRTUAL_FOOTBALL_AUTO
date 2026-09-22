from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports"

OUT = REPORT_DIR / "b6_b11_pristine_final_review_v1.json"

BATCHES = list(range(6, 12))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def wilson_ci(wins: int, n: int, z: float = 1.959963984540054):
    if n == 0:
        return (None, None)

    p = wins / n
    den = 1 + z * z / n

    center = (
        p + z * z / (2 * n)
    ) / den

    half = (
        z
        * math.sqrt(
            p * (1 - p) / n
            + z * z / (4 * n * n)
        )
        / den
    )

    return (
        max(0.0, center - half),
        min(1.0, center + half),
    )


def poisson_binomial_tail(probs, observed):
    """
    P(X >= observed) for independent Bernoulli variables
    with heterogeneous probabilities.

    Descriptive calibration diagnostic only.
    """
    n = len(probs)

    dist = [0.0] * (n + 1)
    dist[0] = 1.0

    for p in probs:
        nxt = [0.0] * (n + 1)

        for k in range(n + 1):
            if dist[k] == 0:
                continue

            nxt[k] += dist[k] * (1 - p)

            if k + 1 <= n:
                nxt[k + 1] += dist[k] * p

        dist = nxt

    return sum(dist[observed:])


def longest_streak(events, target_win: bool):
    best = 0
    current = 0

    for e in events:
        if bool(e["win"]) is target_win:
            current += 1
            best = max(best, current)
        else:
            current = 0

    return best


def max_drawdown(events):
    """
    Flat 1-unit cumulative-profit drawdown.
    """
    cumulative = 0.0
    peak = 0.0
    max_dd = 0.0

    path = []

    for e in events:
        cumulative += float(e["profit"])
        peak = max(peak, cumulative)

        dd = peak - cumulative
        max_dd = max(max_dd, dd)

        path.append({
            "batch": e["batch"],
            "event_id": e["event_id"],
            "league": e["league"],
            "kickoff_utc": e["kickoff_utc"],
            "profit": float(e["profit"]),
            "cumulative_profit": cumulative,
            "drawdown": dd,
        })

    return max_dd, path


def summarize(events):
    n = len(events)
    wins = sum(bool(e["win"]) for e in events)
    losses = n - wins

    profit = sum(
        float(e["profit"])
        for e in events
    )

    mean_p = (
        sum(
            float(e["source_probability"])
            for e in events
        ) / n
        if n
        else 0.0
    )

    avg_odds = (
        sum(
            float(e["odds"])
            for e in events
        ) / n
        if n
        else 0.0
    )

    strike = wins / n if n else 0.0
    roi = profit / n if n else 0.0

    ci_low, ci_high = wilson_ci(
        wins,
        n,
    )

    tail = poisson_binomial_tail(
        [
            float(e["source_probability"])
            for e in events
        ],
        wins,
    ) if n else None

    max_dd, path = max_drawdown(events)

    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "strike_rate": strike,
        "strike_rate_wilson_95_low": ci_low,
        "strike_rate_wilson_95_high": ci_high,
        "mean_source_probability": mean_p,
        "actual_minus_source": strike - mean_p,
        "avg_odds": avg_odds,
        "profit_units": profit,
        "roi": roi,
        "max_drawdown_units": max_dd,
        "longest_win_streak": longest_streak(
            events,
            True,
        ),
        "longest_loss_streak": longest_streak(
            events,
            False,
        ),
        "poisson_binomial_p_ge_observed_wins":
            tail,
        "cumulative_path":
            path,
    }


def exact_two_sided_sign_p(better, worse):
    """
    Exact two-sided sign-test p-value,
    ignoring ties.
    """
    n = better + worse

    if n == 0:
        return 1.0

    k = min(better, worse)

    lower = sum(
        math.comb(n, i)
        for i in range(k + 1)
    ) / (2 ** n)

    return min(1.0, 2 * lower)


score_reports = {}
source_hashes = {}

main_events = []
control_events = []

batch_rows = []


for b in BATCHES:

    path = (
        REPORT_DIR
        / f"batch{b}_round_rank_validation_score.json"
    )

    if not path.exists():
        raise RuntimeError(
            f"Missing score report: {path}"
        )

    d = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    score_reports[b] = d
    source_hashes[f"batch{b}"] = sha256_file(path)

    if d["results_selected_after_outcome"] is not False:
        raise RuntimeError(
            f"BATCH{b}: results_selected_after_outcome not false"
        )

    rule_key = f"rules_changed_during_batch{b}"

    if d[rule_key] is not False:
        raise RuntimeError(
            f"BATCH{b}: rules changed"
        )

    threshold_key = (
        f"threshold_tuning_during_batch{b}"
    )

    if (
        threshold_key in d
        and d[threshold_key] is not False
    ):
        raise RuntimeError(
            f"BATCH{b}: threshold tuning occurred"
        )

    if d["sqlite_writes"] != 0:
        raise RuntimeError(
            f"BATCH{b}: scorer wrote SQLite"
        )

    if (
        d["main_test"]["name"]
        != "O2.5_OVER_ROUND_RANK_2"
    ):
        raise RuntimeError(
            f"BATCH{b}: wrong MAIN rule"
        )

    if (
        d["control"]["name"]
        != "O2.5_OVER_ROUND_RANK_1"
    ):
        raise RuntimeError(
            f"BATCH{b}: wrong CONTROL rule"
        )

    batch_main = []

    for e in d["main_test"]["events"]:
        x = dict(e)
        x["batch"] = b
        batch_main.append(x)
        main_events.append(x)

    batch_control = []

    for e in d["control"]["events"]:
        x = dict(e)
        x["batch"] = b
        batch_control.append(x)
        control_events.append(x)

    sm = summarize(batch_main)
    sc = summarize(batch_control)

    # Cross-check stored summaries against event-level
    # calculations.
    stored_m = d["main_test"]["summary"]
    stored_c = d["control"]["summary"]

    for calc, stored, label in [
        (sm, stored_m, "MAIN"),
        (sc, stored_c, "CONTROL"),
    ]:
        if calc["n"] != stored["n"]:
            raise RuntimeError(
                f"BATCH{b} {label}: n mismatch"
            )

        if calc["wins"] != stored["wins"]:
            raise RuntimeError(
                f"BATCH{b} {label}: wins mismatch"
            )

        if abs(
            calc["profit_units"]
            - stored["profit_units"]
        ) > 1e-8:
            raise RuntimeError(
                f"BATCH{b} {label}: profit mismatch"
            )

    batch_rows.append({
        "batch": b,
        "main": {
            k: sm[k]
            for k in [
                "n",
                "wins",
                "losses",
                "strike_rate",
                "profit_units",
                "roi",
                "avg_odds",
                "mean_source_probability",
            ]
        },
        "control": {
            k: sc[k]
            for k in [
                "n",
                "wins",
                "losses",
                "strike_rate",
                "profit_units",
                "roi",
                "avg_odds",
                "mean_source_probability",
            ]
        },
    })


# ------------------------------------------------------------
# Global integrity.
# ------------------------------------------------------------
if len(main_events) != 28:
    raise RuntimeError(
        f"Expected 28 pristine MAIN events, got {len(main_events)}"
    )

if len(control_events) != 28:
    raise RuntimeError(
        f"Expected 28 pristine CONTROL events, got {len(control_events)}"
    )

if len({
    e["event_id"]
    for e in main_events
}) != 28:
    raise RuntimeError(
        "MAIN event IDs are not unique."
    )

if len({
    e["event_id"]
    for e in control_events
}) != 28:
    raise RuntimeError(
        "CONTROL event IDs are not unique."
    )

overlap = (
    {
        e["event_id"]
        for e in main_events
    }
    &
    {
        e["event_id"]
        for e in control_events
    }
)

if overlap:
    raise RuntimeError(
        f"MAIN/CONTROL event overlap: {sorted(overlap)}"
    )


# Chronological sequence within frozen horizon.
main_events.sort(
    key=lambda e: (
        e["batch"],
        e["kickoff_utc"],
        e["event_id"],
    )
)

control_events.sort(
    key=lambda e: (
        e["batch"],
        e["kickoff_utc"],
        e["event_id"],
    )
)


main_summary = summarize(main_events)
control_summary = summarize(control_events)


# ------------------------------------------------------------
# Batch stability.
# ------------------------------------------------------------
main_positive_batches = sum(
    row["main"]["profit_units"] > 0
    for row in batch_rows
)

control_positive_batches = sum(
    row["control"]["profit_units"] > 0
    for row in batch_rows
)


# ------------------------------------------------------------
# League splits — DESCRIPTIVE ONLY.
# ------------------------------------------------------------
league_main = defaultdict(list)
league_control = defaultdict(list)

for e in main_events:
    league_main[e["league"]].append(e)

for e in control_events:
    league_control[e["league"]].append(e)

league_names = sorted(
    set(league_main)
    | set(league_control)
)

league_splits = {}

for league in league_names:
    league_splits[league] = {
        "main": summarize(
            league_main[league]
        ),
        "control": summarize(
            league_control[league]
        ),
    }


# ------------------------------------------------------------
# Odds bands — DESCRIPTIVE ONLY.
# Not a new selection rule.
# ------------------------------------------------------------
def odds_band(odds):
    odds = float(odds)

    if odds < 1.60:
        return "<1.60"
    if odds < 1.80:
        return "1.60-1.79"
    if odds < 2.00:
        return "1.80-1.99"
    return ">=2.00"


odds_groups = defaultdict(list)

for e in main_events:
    odds_groups[
        odds_band(e["odds"])
    ].append(e)

odds_band_order = [
    "<1.60",
    "1.60-1.79",
    "1.80-1.99",
    ">=2.00",
]

odds_splits_main = {
    band: summarize(
        odds_groups.get(
            band,
            [],
        )
    )
    for band in odds_band_order
}


# ------------------------------------------------------------
# Same-round paired MAIN vs CONTROL comparison.
# ------------------------------------------------------------
main_by_round = {}
control_by_round = {}

for e in main_events:
    key = (
        e["batch"],
        e["league"],
        e["kickoff_utc"],
    )

    if key in main_by_round:
        raise RuntimeError(
            f"Duplicate MAIN round key: {key}"
        )

    main_by_round[key] = e

for e in control_events:
    key = (
        e["batch"],
        e["league"],
        e["kickoff_utc"],
    )

    if key in control_by_round:
        raise RuntimeError(
            f"Duplicate CONTROL round key: {key}"
        )

    control_by_round[key] = e

if set(main_by_round) != set(control_by_round):
    raise RuntimeError(
        "MAIN/CONTROL round sets do not match."
    )

paired = []
main_better = 0
control_better = 0
ties = 0

for key in sorted(main_by_round):

    m = main_by_round[key]
    c = control_by_round[key]

    diff = (
        float(m["profit"])
        - float(c["profit"])
    )

    if diff > 1e-12:
        main_better += 1
    elif diff < -1e-12:
        control_better += 1
    else:
        ties += 1

    paired.append({
        "batch": key[0],
        "league": key[1],
        "kickoff_utc": key[2],
        "main_event_id": m["event_id"],
        "control_event_id": c["event_id"],
        "main_profit": float(m["profit"]),
        "control_profit": float(c["profit"]),
        "profit_difference_main_minus_control":
            diff,
    })

paired_diff_total = sum(
    x[
        "profit_difference_main_minus_control"
    ]
    for x in paired
)

paired_summary = {
    "rounds": len(paired),
    "main_better_rounds": main_better,
    "control_better_rounds": control_better,
    "ties": ties,
    "total_profit_difference_main_minus_control":
        paired_diff_total,
    "mean_profit_difference_per_round":
        paired_diff_total / len(paired),
    "exact_two_sided_sign_test_p":
        exact_two_sided_sign_p(
            main_better,
            control_better,
        ),
}


# ------------------------------------------------------------
# Final review object.
# ------------------------------------------------------------
review = {
    "version":
        "B6_B11_PRISTINE_FINAL_REVIEW_V1",

    "scope": {
        "batches":
            BATCHES,

        "main_rule":
            "O2.5_OVER_ROUND_RANK_2",

        "control_rule":
            "O2.5_OVER_ROUND_RANK_1",

        "selection_policy_changed":
            False,

        "post_outcome_selection":
            False,

        "descriptive_subgroup_warning":
            (
                "League and odds-band splits are "
                "post-hoc descriptive diagnostics only "
                "and must not be treated as validated "
                "selection rules."
            ),
    },

    "source_report_sha256":
        source_hashes,

    "batch_results":
        batch_rows,

    "main":
        main_summary,

    "control":
        control_summary,

    "batch_stability": {
        "main_positive_batches":
            main_positive_batches,

        "main_negative_batches":
            len(BATCHES)
            - main_positive_batches,

        "control_positive_batches":
            control_positive_batches,

        "control_negative_batches":
            len(BATCHES)
            - control_positive_batches,
    },

    "paired_same_round_comparison":
        paired_summary,

    "league_splits_descriptive_only":
        league_splits,

    "main_odds_bands_descriptive_only":
        odds_splits_main,

    "sqlite_writes":
        0,
}


OUT.write_text(
    json.dumps(
        review,
        indent=2,
        ensure_ascii=False,
    ),
    encoding="utf-8",
)


# ------------------------------------------------------------
# Human-readable report.
# ------------------------------------------------------------
print("=" * 126)
print(
    "VIRTUAL_FOOTBALL_AUTO — "
    "B6-B11 PRISTINE FINAL SCIENTIFIC REVIEW"
)
print("=" * 126)

print(
    "Source batches             : B6, B7, B8, B9, B10, B11"
)
print(
    "Rule changes               : NO"
)
print(
    "Post-outcome selection     : NO"
)
print(
    "MAIN                       : O2.5 OVER ROUND RANK #2"
)
print(
    "CONTROL                    : O2.5 OVER ROUND RANK #1"
)

print("-" * 126)

print(
    f"{'TEST':<20}"
    f"{'N':>5}"
    f"{'W':>5}"
    f"{'L':>5}"
    f"{'STRIKE':>11}"
    f"{'MEAN P':>11}"
    f"{'GAP':>11}"
    f"{'AVG ODDS':>12}"
    f"{'PROFIT':>12}"
    f"{'ROI':>11}"
    f"{'MAX DD':>11}"
)

print("-" * 126)

for label, x in [
    ("RANK #2 MAIN", main_summary),
    ("RANK #1 CONTROL", control_summary),
]:
    print(
        f"{label:<20}"
        f"{x['n']:>5}"
        f"{x['wins']:>5}"
        f"{x['losses']:>5}"
        f"{x['strike_rate']:>10.2%} "
        f"{x['mean_source_probability']:>10.2%} "
        f"{x['actual_minus_source']:>+10.2%} "
        f"{x['avg_odds']:>11.3f} "
        f"{x['profit_units']:>+10.3f}u "
        f"{x['roi']:>+10.2%} "
        f"{x['max_drawdown_units']:>10.3f}u"
    )

print()
print("95% WILSON STRIKE-RATE INTERVAL")
print("-" * 126)

print(
    "MAIN    : "
    f"{main_summary['strike_rate_wilson_95_low']:.2%}"
    " to "
    f"{main_summary['strike_rate_wilson_95_high']:.2%}"
)

print(
    "CONTROL : "
    f"{control_summary['strike_rate_wilson_95_low']:.2%}"
    " to "
    f"{control_summary['strike_rate_wilson_95_high']:.2%}"
)

print()
print("BATCH-BY-BATCH")
print("-" * 126)

for row in batch_rows:
    m = row["main"]
    c = row["control"]

    print(
        f"B{row['batch']:<2} "
        f"MAIN {m['wins']}/{m['n']} "
        f"{m['profit_units']:+.3f}u "
        f"ROI {m['roi']:+.2%}"
        " | "
        f"CONTROL {c['wins']}/{c['n']} "
        f"{c['profit_units']:+.3f}u "
        f"ROI {c['roi']:+.2%}"
    )

print()
print("BATCH STABILITY")
print("-" * 126)

print(
    f"MAIN positive batches      : "
    f"{main_positive_batches}/{len(BATCHES)}"
)

print(
    f"CONTROL positive batches   : "
    f"{control_positive_batches}/{len(BATCHES)}"
)

print(
    f"MAIN longest win streak    : "
    f"{main_summary['longest_win_streak']}"
)

print(
    f"MAIN longest loss streak   : "
    f"{main_summary['longest_loss_streak']}"
)

print()
print("SAME-ROUND MAIN vs CONTROL")
print("-" * 126)

print(
    f"Paired rounds              : "
    f"{paired_summary['rounds']}"
)

print(
    f"MAIN better rounds         : "
    f"{paired_summary['main_better_rounds']}"
)

print(
    f"CONTROL better rounds      : "
    f"{paired_summary['control_better_rounds']}"
)

print(
    f"Tied rounds                : "
    f"{paired_summary['ties']}"
)

print(
    f"MAIN-control profit gap    : "
    f"{paired_summary['total_profit_difference_main_minus_control']:+.3f}u"
)

print(
    f"Mean paired gap / round    : "
    f"{paired_summary['mean_profit_difference_per_round']:+.3f}u"
)

print(
    f"Exact sign-test p-value    : "
    f"{paired_summary['exact_two_sided_sign_test_p']:.6f}"
)

print()
print(
    "CALIBRATION DIAGNOSTIC — "
    "P(X >= OBSERVED WINS | SOURCE PROBABILITIES)"
)
print("-" * 126)

print(
    f"MAIN                       : "
    f"{main_summary['poisson_binomial_p_ge_observed_wins']:.6f}"
)

print(
    f"CONTROL                    : "
    f"{control_summary['poisson_binomial_p_ge_observed_wins']:.6f}"
)

print()
print(
    "LEAGUE SPLITS — DESCRIPTIVE ONLY, "
    "NOT VALIDATED FILTERS"
)
print("-" * 126)

for league in league_names:
    m = league_splits[league]["main"]

    print(
        f"{league:<10} "
        f"N={m['n']:<2} "
        f"W={m['wins']:<2} "
        f"profit={m['profit_units']:+.3f}u "
        f"ROI={m['roi']:+.2%}"
    )

print()
print(
    "MAIN ODDS BANDS — DESCRIPTIVE ONLY, "
    "NOT VALIDATED FILTERS"
)
print("-" * 126)

for band in odds_band_order:
    x = odds_splits_main[band]

    print(
        f"{band:<12} "
        f"N={x['n']:<2} "
        f"W={x['wins']:<2} "
        f"profit={x['profit_units']:+.3f}u "
        f"ROI={x['roi']:+.2%}"
    )

print()
print("Report                     :", OUT)
print("SQLite writes              : 0")
print(
    "STATUS                     : "
    "B6_B11_PRISTINE_FINAL_REVIEW_COMPLETE"
)
print("=" * 126)
