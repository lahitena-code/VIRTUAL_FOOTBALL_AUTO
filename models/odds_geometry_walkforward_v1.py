from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


ROOT = Path(__file__).resolve().parents[1]

CSV_PATH = (
    ROOT /
    "features" /
    "odds_geometry_dataset_v1.csv"
)

OUT = (
    ROOT /
    "reports" /
    "odds_geometry_walkforward_v1.json"
)


def dt(x):
    return datetime.fromisoformat(
        x.replace("Z", "+00:00")
    )


def clip_p(x):
    return min(
        1.0 - 1e-9,
        max(1e-9, float(x))
    )


def metric_pack(y, p):
    return {
        "n":
            len(y),

        "brier":
            float(
                brier_score_loss(
                    y,
                    p,
                )
            ),

        "logloss":
            float(
                log_loss(
                    y,
                    p,
                    labels=[0, 1],
                )
            ),

        "mean_prediction":
            float(np.mean(p)),

        "actual_rate":
            float(np.mean(y)),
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
        int(r["is_canonical"]) == 1
        and
        r["origin"] ==
        "HISTORICAL_RESULT_ONLY"
    )
]


if len(dev) != 769:
    raise RuntimeError(
        f"Expected 769 development rows, got {len(dev)}"
    )


dev.sort(
    key=lambda r: (
        dt(r["captured_at_utc"]),
        r["event_id"],
    )
)


# ------------------------------------------------------------
# Treat each genuine capture file as one chronological block.
# We never split one capture batch across train/validation.
# ------------------------------------------------------------

batch_rows = defaultdict(list)
batch_first = {}

for r in dev:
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
    key=lambda name: batch_first[name]
)


if len(batches) < 10:
    raise RuntimeError(
        f"Expected many development batches, got {len(batches)}"
    )


# First 7 batches establish the initial training window.
# Each later batch becomes an untouched forward validation fold.
INITIAL_TRAIN_BATCHES = 7

validation_batches = (
    batches[INITIAL_TRAIN_BATCHES:]
)


# ------------------------------------------------------------
# Compact genuine prematch geometry feature set.
# No score/result fields.
# No prospective Batch1-Batch5 data.
# ------------------------------------------------------------

NUMERIC_FEATURES = [
    # 1X2 geometry
    "src_p_1x2_home",
    "src_p_1x2_draw",
    "src_p_1x2_away",
    "fav_src_probability",
    "fav_margin_vs_second",
    "src_1x2_entropy",
    "src_home_minus_away",

    # Full totals source-probability curve
    "src_p_over_0_5",
    "src_p_over_1_5",
    "src_p_over_2_5",
    "src_p_over_3_5",
    "src_p_over_4_5",
    "src_p_over_5_5",
    "src_p_over_6_5",
    "src_p_over_7_5",
    "src_p_over_8_5",
    "src_p_over_9_5",

    # Goal-mass geometry
    "geom_p_exact_0",
    "geom_p_exact_1",
    "geom_p_exact_2",
    "geom_p_0_or_1_goals",
    "geom_p_exact_2_goals",
    "geom_p_3_plus_goals",
    "geom_expected_goals_trunc10",

    # Important ladder-shape features
    "geom_o15_minus_o25",
    "geom_o25_minus_o35",
    "geom_o15_o25_ratio",
    "geom_low_tail_vs_two_goal_mass",

    # Local curve shape
    "geom_curvature_1_5",
    "geom_curvature_2_5",
    "geom_curvature_3_5",

    # Difference between hidden source probability
    # and displayed-odds normalized probability
    "src_minus_display_p_over_1_5",
    "src_minus_display_p_over_2_5",
    "src_minus_display_p_over_3_5",
]

CATEGORICAL_FEATURES = [
    "league_name",
]


MARKETS = {
    "O1.5": {
        "target":
            "target_over_1_5",

        "baseline":
            "src_p_over_1_5",
    },

    "O2.5": {
        "target":
            "target_over_2_5",

        "baseline":
            "src_p_over_2_5",
    },

    "O3.5": {
        "target":
            "target_over_3_5",

        "baseline":
            "src_p_over_3_5",
    },
}


def matrix(rows):
    out = []

    for r in rows:
        item = {}

        for c in NUMERIC_FEATURES:
            v = r.get(c)

            item[c] = (
                None
                if v in (None, "")
                else float(v)
            )

        for c in CATEGORICAL_FEATURES:
            item[c] = r[c]

        out.append(item)

    return pd.DataFrame(
        out,
        columns=(
            NUMERIC_FEATURES
            +
            CATEGORICAL_FEATURES
        ),
    )


def make_pipeline(C):
    numeric_pipe = Pipeline([
        (
            "imputer",
            SimpleImputer(
                strategy="median"
            ),
        ),
        (
            "scale",
            StandardScaler(),
        ),
    ])

    categorical_pipe = Pipeline([
        (
            "imputer",
            SimpleImputer(
                strategy="most_frequent"
            ),
        ),
        (
            "onehot",
            OneHotEncoder(
                handle_unknown="ignore"
            ),
        ),
    ])

    prep = ColumnTransformer([
        (
            "numeric",
            numeric_pipe,
            NUMERIC_FEATURES,
        ),
        (
            "categorical",
            categorical_pipe,
            CATEGORICAL_FEATURES,
        ),
    ])

    return Pipeline([
        (
            "prep",
            prep,
        ),
        (
            "model",
            LogisticRegression(
                C=C,
                penalty="l2",
                solver="liblinear",
                max_iter=5000,
            ),
        ),
    ])


C_GRID = [
    0.01,
    0.03,
    0.1,
    0.3,
    1.0,
]


report = {
    "version":
        "ODDS_GEOMETRY_WALKFORWARD_V1",

    "development_rows":
        len(dev),

    "development_batches":
        batches,

    "initial_train_batches":
        INITIAL_TRAIN_BATCHES,

    "validation_batches":
        validation_batches,

    "numeric_features":
        NUMERIC_FEATURES,

    "categorical_features":
        CATEGORICAL_FEATURES,

    "markets": {},
}


print("=" * 120)
print("VIRTUAL_FOOTBALL_AUTO — ODDS GEOMETRY DEVELOPMENT WALK-FORWARD V1")
print("=" * 120)

print(
    f"Development rows       : {len(dev)}"
)

print(
    f"Development batches    : {len(batches)}"
)

print(
    f"Initial train batches  : {INITIAL_TRAIN_BATCHES}"
)

print(
    f"Forward folds          : {len(validation_batches)}"
)

print(
    f"Numeric features       : {len(NUMERIC_FEATURES)}"
)

print(
    f"Categorical features   : {len(CATEGORICAL_FEATURES)}"
)

print()


for market, cfg in MARKETS.items():

    print("=" * 120)
    print(market)
    print("=" * 120)

    market_results = {}

    for C in C_GRID:

        all_y = []
        all_base = []
        all_model = []

        fold_results = []

        for fold_index, valid_batch in enumerate(
            validation_batches,
            start=1,
        ):
            valid_pos = batches.index(
                valid_batch
            )

            train_batches = (
                batches[:valid_pos]
            )

            train_rows = [
                r
                for b in train_batches
                for r in batch_rows[b]
            ]

            valid_rows = (
                batch_rows[valid_batch]
            )

            X_train = matrix(
                train_rows
            )

            X_valid = matrix(
                valid_rows
            )

            y_train = np.array([
                int(r[cfg["target"]])
                for r in train_rows
            ])

            y_valid = np.array([
                int(r[cfg["target"]])
                for r in valid_rows
            ])

            base_valid = np.array([
                clip_p(
                    r[cfg["baseline"]]
                )
                for r in valid_rows
            ])

            model = make_pipeline(
                C
            )

            model.fit(
                X_train,
                y_train,
            )

            pred = model.predict_proba(
                X_valid
            )[:, 1]

            all_y.extend(
                y_valid.tolist()
            )

            all_base.extend(
                base_valid.tolist()
            )

            all_model.extend(
                pred.tolist()
            )

            bm = metric_pack(
                y_valid,
                base_valid,
            )

            mm = metric_pack(
                y_valid,
                pred,
            )

            fold_results.append({
                "fold":
                    fold_index,

                "validation_batch":
                    valid_batch,

                "train_rows":
                    len(train_rows),

                "valid_rows":
                    len(valid_rows),

                "baseline":
                    bm,

                "geometry_model":
                    mm,

                "brier_gain":
                    bm["brier"]
                    -
                    mm["brier"],

                "logloss_gain":
                    bm["logloss"]
                    -
                    mm["logloss"],
            })


        baseline_metrics = metric_pack(
            np.array(all_y),
            np.array(all_base),
        )

        model_metrics = metric_pack(
            np.array(all_y),
            np.array(all_model),
        )

        market_results[str(C)] = {
            "baseline":
                baseline_metrics,

            "geometry_model":
                model_metrics,

            "brier_gain":
                (
                    baseline_metrics["brier"]
                    -
                    model_metrics["brier"]
                ),

            "logloss_gain":
                (
                    baseline_metrics["logloss"]
                    -
                    model_metrics["logloss"]
                ),

            "folds":
                fold_results,
        }


    # Select only using development walk-forward logloss.
    best_C = min(
        C_GRID,
        key=lambda C:
            market_results[str(C)][
                "geometry_model"
            ]["logloss"]
    )

    best = market_results[
        str(best_C)
    ]

    report["markets"][market] = {
        "selected_C":
            best_C,

        "selection_rule":
            "MINIMUM_DEVELOPMENT_WALKFORWARD_LOGLOSS",

        "candidates":
            market_results,

        "selected":
            best,
    }


    print(
        "C       "
        "BASE LL     MODEL LL    LL GAIN     "
        "BASE BRIER  MODEL BRIER BRIER GAIN"
    )

    print("-" * 120)

    for C in C_GRID:
        r = market_results[
            str(C)
        ]

        print(
            f"{C:<7} "
            f"{r['baseline']['logloss']:.6f}   "
            f"{r['geometry_model']['logloss']:.6f}   "
            f"{r['logloss_gain']:+.6f}   "
            f"{r['baseline']['brier']:.6f}   "
            f"{r['geometry_model']['brier']:.6f}   "
            f"{r['brier_gain']:+.6f}"
        )

    print()

    print(
        f"SELECTED C              : {best_C}"
    )

    print(
        "Selected logloss gain  : "
        f"{best['logloss_gain']:+.6f}"
    )

    print(
        "Selected Brier gain    : "
        f"{best['brier_gain']:+.6f}"
    )

    print()

    print(
        "FOLD    VALID BATCH                                      "
        "N     LL GAIN     BRIER GAIN"
    )

    print("-" * 120)

    for fr in best["folds"]:
        print(
            f"{fr['fold']:>4}    "
            f"{fr['validation_batch']:<48} "
            f"{fr['valid_rows']:>4}   "
            f"{fr['logloss_gain']:+.6f}   "
            f"{fr['brier_gain']:+.6f}"
        )

    print()


OUT.write_text(
    json.dumps(
        report,
        indent=2,
        ensure_ascii=False,
    ),
    encoding="utf-8",
)


print("=" * 120)
print(f"Report                   : {OUT}")
print("Prospective B1-B5 used   : NO")
print("SQLite writes            : 0")
print("Prediction rules changed : NO")
print("STATUS                   : ODDS_GEOMETRY_WALKFORWARD_V1_PASS")
print("=" * 120)
