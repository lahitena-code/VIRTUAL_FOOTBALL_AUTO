from __future__ import annotations

import csv
import json
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "features" / "odds_geometry_dataset_v1.csv"
OUT = ROOT / "reports" / "odds_geometry_calibration_v1.json"


def f(x):
    return float(x)


def binary(x):
    return int(float(x))


def brier(rows, p_col, y_col):
    return sum(
        (f(r[p_col]) - binary(r[y_col])) ** 2
        for r in rows
    ) / len(rows)


def logloss(rows, p_col, y_col):
    eps = 1e-12
    total = 0.0

    for r in rows:
        p = min(
            1.0 - eps,
            max(eps, f(r[p_col]))
        )
        y = binary(r[y_col])

        total += -(
            y * math.log(p)
            +
            (1-y) * math.log(1-p)
        )

    return total / len(rows)


def flat_roi(rows, odds_col, y_col):
    profit = 0.0

    for r in rows:
        odds = f(r[odds_col])
        y = binary(r[y_col])

        profit += (
            odds - 1.0
            if y == 1
            else -1.0
        )

    return profit, profit / len(rows)


def quantile_bins(
    rows,
    p_col,
    y_col,
    odds_col,
    bins=10,
):
    ordered = sorted(
        rows,
        key=lambda r: f(r[p_col])
    )

    out = []

    n = len(ordered)

    for i in range(bins):
        lo = i * n // bins
        hi = (i + 1) * n // bins

        part = ordered[lo:hi]

        if not part:
            continue

        mean_p = sum(
            f(r[p_col])
            for r in part
        ) / len(part)

        actual = sum(
            binary(r[y_col])
            for r in part
        ) / len(part)

        avg_odds = sum(
            f(r[odds_col])
            for r in part
        ) / len(part)

        profit, roi = flat_roi(
            part,
            odds_col,
            y_col,
        )

        out.append({
            "bin": i + 1,
            "n": len(part),
            "p_min": min(f(r[p_col]) for r in part),
            "p_max": max(f(r[p_col]) for r in part),
            "mean_source_p": mean_p,
            "actual_rate": actual,
            "actual_minus_source": actual - mean_p,
            "avg_odds": avg_odds,
            "profit_units": profit,
            "roi": roi,
        })

    return out


with CSV_PATH.open(
    encoding="utf-8",
    newline="",
) as fh:
    rows = list(
        csv.DictReader(fh)
    )


canonical = [
    r
    for r in rows
    if int(r["is_canonical"]) == 1
]


if len(canonical) != 1019:
    raise RuntimeError(
        f"Expected 1019 canonical rows, got {len(canonical)}"
    )


markets = {
    "O1.5": {
        "src":
            "src_p_over_1_5",

        "display":
            "display_norm_p_over_1_5",

        "target":
            "target_over_1_5",

        "odds":
            "odds_over_1_5",
    },

    "O2.5": {
        "src":
            "src_p_over_2_5",

        "display":
            "display_norm_p_over_2_5",

        "target":
            "target_over_2_5",

        "odds":
            "odds_over_2_5",
    },

    "O3.5": {
        "src":
            "src_p_over_3_5",

        "display":
            "display_norm_p_over_3_5",

        "target":
            "target_over_3_5",

        "odds":
            "odds_over_3_5",
    },
}


report = {
    "version":
        "ODDS_GEOMETRY_CALIBRATION_V1",

    "canonical_rows":
        len(canonical),

    "markets": {},
}


print("=" * 118)
print("VIRTUAL_FOOTBALL_AUTO — ODDS GEOMETRY CALIBRATION V1")
print("=" * 118)
print(f"Canonical rows : {len(canonical)}")
print()


for label, c in markets.items():

    mean_source = sum(
        f(r[c["src"]])
        for r in canonical
    ) / len(canonical)

    mean_display = sum(
        f(r[c["display"]])
        for r in canonical
    ) / len(canonical)

    actual = sum(
        binary(r[c["target"]])
        for r in canonical
    ) / len(canonical)

    source_brier = brier(
        canonical,
        c["src"],
        c["target"],
    )

    display_brier = brier(
        canonical,
        c["display"],
        c["target"],
    )

    source_ll = logloss(
        canonical,
        c["src"],
        c["target"],
    )

    display_ll = logloss(
        canonical,
        c["display"],
        c["target"],
    )

    profit, roi = flat_roi(
        canonical,
        c["odds"],
        c["target"],
    )

    bins = quantile_bins(
        canonical,
        c["src"],
        c["target"],
        c["odds"],
    )

    report["markets"][label] = {
        "mean_source_probability":
            mean_source,

        "mean_display_probability":
            mean_display,

        "actual_rate":
            actual,

        "source_brier":
            source_brier,

        "display_brier":
            display_brier,

        "source_logloss":
            source_ll,

        "display_logloss":
            display_ll,

        "flat_profit_units":
            profit,

        "flat_roi":
            roi,

        "source_probability_deciles":
            bins,
    }

    print(label)
    print("-" * 118)

    print(
        f"Mean source P : {mean_source:8.4%}   "
        f"Actual : {actual:8.4%}   "
        f"Gap : {(actual-mean_source):+8.4%}"
    )

    print(
        f"Brier source  : {source_brier:.6f}   "
        f"display-normalized : {display_brier:.6f}"
    )

    print(
        f"LogLoss source: {source_ll:.6f}   "
        f"display-normalized : {display_ll:.6f}"
    )

    print(
        f"Flat OVER ROI : {roi:+.2%} "
        f"({profit:+.3f}u)"
    )

    print()
    print(
        "BIN   N     P RANGE            "
        "MEAN P    ACTUAL      GAP      AVG ODDS      ROI"
    )

    for b in bins:
        print(
            f"{b['bin']:>3} "
            f"{b['n']:>4}   "
            f"{b['p_min']:.3f}-{b['p_max']:.3f}   "
            f"{b['mean_source_p']:>7.2%}   "
            f"{b['actual_rate']:>7.2%}   "
            f"{b['actual_minus_source']:>+7.2%}   "
            f"{b['avg_odds']:>8.3f}   "
            f"{b['roi']:>+8.2%}"
        )

    print()


# ------------------------------------------------------------
# Special O1.5 displayed-odds diagnostic.
# This directly tests "short odds = safer?".
# ------------------------------------------------------------

bands = [
    ("<=1.19", lambda o: o <= 1.19),
    ("1.20-1.29", lambda o: 1.20 <= o <= 1.29),
    ("1.30-1.39", lambda o: 1.30 <= o <= 1.39),
    ("1.40-1.49", lambda o: 1.40 <= o <= 1.49),
    (">=1.50", lambda o: o >= 1.50),
]


o15_bands = []

print("=" * 118)
print("O1.5 DISPLAYED-ODDS BANDS — DOES SHORTER REALLY MEAN SAFER?")
print("=" * 118)

print(
    "BAND          N      W      L     STRIKE    "
    "MEAN SRC P   LOW-SCORE FAIL   PROFIT       ROI"
)


for name, predicate in bands:
    part = [
        r
        for r in canonical
        if predicate(
            f(r["odds_over_1_5"])
        )
    ]

    if not part:
        continue

    wins = sum(
        binary(r["target_over_1_5"])
        for r in part
    )

    losses = len(part) - wins

    low_score_failures = sum(
        1
        for r in part
        if int(float(r["total_goals"])) <= 1
    )

    mean_src = sum(
        f(r["src_p_over_1_5"])
        for r in part
    ) / len(part)

    profit, roi = flat_roi(
        part,
        "odds_over_1_5",
        "target_over_1_5",
    )

    item = {
        "band": name,
        "n": len(part),
        "wins": wins,
        "losses": losses,
        "strike_rate": wins / len(part),
        "mean_source_probability": mean_src,
        "low_score_failures": low_score_failures,
        "profit_units": profit,
        "roi": roi,
    }

    o15_bands.append(item)

    print(
        f"{name:<11} "
        f"{len(part):>5} "
        f"{wins:>6} "
        f"{losses:>6} "
        f"{wins/len(part):>9.2%} "
        f"{mean_src:>11.2%} "
        f"{low_score_failures:>16} "
        f"{profit:>+9.3f}u "
        f"{roi:>+9.2%}"
    )


report["o15_display_odds_bands"] = (
    o15_bands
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
print(f"Report                   : {OUT}")
print("SQLite writes            : 0")
print("Prediction rule changes  : NO")
print("STATUS                   : ODDS_GEOMETRY_CALIBRATION_V1_PASS")
print("=" * 118)
