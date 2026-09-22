#!/usr/bin/env bash
set -euo pipefail

ROOT="${PWD}"

if [[ ! -f "$ROOT/research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.sqlite" ]]; then
  echo "ERROR: V2 1X2 capture-time research DB not found."
  echo "Expected: research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.sqlite"
  exit 1
fi

mkdir -p \
  "$ROOT/research/one_x_two_walkforward_v1" \
  "$ROOT/reports/one_x_two_walkforward_v1"

cat > "$ROOT/research/one_x_two_walkforward_v1/vfa_1x2_walkforward_v1.py" <<'PY'
from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]

DB = (
    ROOT
    / "research"
    / "one_x_two_capture_v2"
    / "vfa_1x2_capture_hbv1_v2.sqlite"
)

REPORT_DIR = (
    ROOT
    / "reports"
    / "one_x_two_walkforward_v1"
)

REPORT_TXT = REPORT_DIR / "latest_walkforward_v1.txt"
PRED_CSV = REPORT_DIR / "latest_walkforward_v1_predictions.csv"
META_JSON = REPORT_DIR / "latest_walkforward_v1_meta.json"

MODEL_VERSION = "VFA_1X2_WALK_FORWARD_V1"
POLICY = "EXPANDING_WHOLE_BATCH_FIXED_REGULARIZATION_V1"

CLASS_ORDER = ["HOME", "DRAW", "AWAY"]
CLASS_TO_INDEX = {c: i for i, c in enumerate(CLASS_ORDER)}

MIN_TRAIN_BATCHES = 20
C_VALUE = 0.10

# Fixed before seeing walk-forward results.
BEHAVIOR_PATHS = [
    "home_team.role_last20.win_rate",
    "home_team.role_last20.draw_rate",
    "home_team.role_last20.loss_rate",

    "away_team.role_last20.win_rate",
    "away_team.role_last20.draw_rate",
    "away_team.role_last20.loss_rate",

    "home_team.last20.win_rate",
    "home_team.last20.draw_rate",
    "away_team.last20.win_rate",
    "away_team.last20.draw_rate",

    "h2h.last5_same_orientation.win_rate",
    "h2h.last5_same_orientation.draw_rate",
    "h2h.last5_same_orientation.loss_rate",
    "h2h.last5_same_orientation.n",

    "league.last100.home_win_rate",
    "league.last100.draw_rate",
    "league.last100.away_win_rate",

    "round_history.rolling10.home_win_rate",
    "round_history.rolling10.draw_rate",
    "round_history.rolling10.away_win_rate",

    "home_team.history_count",
    "away_team.history_count",
    "league.history_count",
    "round_history.complete_round_history_count",
]

MARKET_FEATURE_NAMES = [
    "book_log_home_vs_draw",
    "book_log_away_vs_draw",
]

FULL_FEATURE_NAMES = MARKET_FEATURE_NAMES + BEHAVIOR_PATHS


def nested_get(obj, path):
    cur = obj
    for key in path.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def safe_float(x):
    if x is None:
        return np.nan

    if isinstance(x, bool):
        return float(x)

    try:
        v = float(x)
    except Exception:
        return np.nan

    if not np.isfinite(v):
        return np.nan

    return v


def read_rows():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row

    try:
        meta = {
            r["key"]: r["value"]
            for r in con.execute(
                "SELECT key,value FROM meta"
            )
        }

        if meta.get("feature_version") != "1X2_CAPTURE_HBV1_V2":
            raise RuntimeError(
                "Wrong source dataset feature_version: "
                f"{meta.get('feature_version')}"
            )

        if (
            meta.get("cutoff_rule")
            != "RESULT_OBSERVED_AT_BEFORE_SPORTYBET_CAPTURE"
        ):
            raise RuntimeError(
                "Wrong source temporal cutoff rule."
            )

        rows = con.execute(
            """
            SELECT
                event_id,
                source_batch_id,
                league_key,
                captured_at_utc,
                kickoff_utc,
                home_team_key,
                away_team_key,

                home_odds,
                draw_odds,
                away_odds,

                home_prob,
                draw_prob,
                away_prob,

                actual_outcome,
                history_fixture_count,
                feature_json

            FROM capture_features

            ORDER BY
                captured_at_utc,
                kickoff_utc,
                event_id
            """
        ).fetchall()

    finally:
        con.close()

    out = []

    for r in rows:
        feature = json.loads(r["feature_json"])

        p_home = float(r["home_prob"])
        p_draw = float(r["draw_prob"])
        p_away = float(r["away_prob"])

        # These two log ratios fully encode a 3-way probability vector.
        market = [
            math.log(max(p_home, 1e-12) / max(p_draw, 1e-12)),
            math.log(max(p_away, 1e-12) / max(p_draw, 1e-12)),
        ]

        behavior = [
            safe_float(nested_get(feature, path))
            for path in BEHAVIOR_PATHS
        ]

        out.append(
            {
                "event_id": r["event_id"],
                "source_batch_id": r["source_batch_id"],
                "league_key": r["league_key"],
                "captured_at_utc": r["captured_at_utc"],
                "kickoff_utc": r["kickoff_utc"],
                "home_team_key": r["home_team_key"],
                "away_team_key": r["away_team_key"],

                "home_odds": float(r["home_odds"]),
                "draw_odds": float(r["draw_odds"]),
                "away_odds": float(r["away_odds"]),

                "book_probs": np.array(
                    [p_home, p_draw, p_away],
                    dtype=float,
                ),

                "market_x": np.array(
                    market,
                    dtype=float,
                ),

                "full_x": np.array(
                    market + behavior,
                    dtype=float,
                ),

                "actual_outcome": r["actual_outcome"],
                "y": CLASS_TO_INDEX[r["actual_outcome"]],
                "history_fixture_count": int(
                    r["history_fixture_count"]
                ),
            }
        )

    return out, meta


def batch_order(rows):
    info = {}

    for r in rows:
        b = r["source_batch_id"]

        if b is None:
            raise RuntimeError(
                f"NULL source_batch_id for {r['event_id']}"
            )

        if b not in info:
            info[b] = {
                "first_capture": r["captured_at_utc"],
                "last_capture": r["captured_at_utc"],
                "n": 0,
            }

        info[b]["first_capture"] = min(
            info[b]["first_capture"],
            r["captured_at_utc"],
        )
        info[b]["last_capture"] = max(
            info[b]["last_capture"],
            r["captured_at_utc"],
        )
        info[b]["n"] += 1

    return sorted(
        info,
        key=lambda b: (
            info[b]["first_capture"],
            b,
        ),
    ), info


def make_model():
    return Pipeline(
        [
            (
                "imputer",
                SimpleImputer(
                    strategy="median",
                    add_indicator=True,
                ),
            ),
            (
                "scaler",
                StandardScaler(),
            ),
            (
                "clf",
                LogisticRegression(
                    C=C_VALUE,
                    penalty="l2",
                    solver="lbfgs",
                    multi_class="multinomial",
                    max_iter=5000,
                    random_state=0,
                ),
            ),
        ]
    )


def reorder_probs(model, probs):
    clf = model.named_steps["clf"]

    class_positions = {
        str(c): i
        for i, c in enumerate(clf.classes_)
    }

    # y is encoded as 0/1/2, so sklearn classes are ints.
    idx = {
        int(c): i
        for i, c in enumerate(clf.classes_)
    }

    return probs[:, [idx[0], idx[1], idx[2]]]


def odds_for_class(row, class_index):
    if class_index == 0:
        return row["home_odds"]
    if class_index == 1:
        return row["draw_odds"]
    return row["away_odds"]


def flat_profit(row, pred_index):
    if pred_index == row["y"]:
        return odds_for_class(row, pred_index) - 1.0
    return -1.0


def metric_logloss(y, probs):
    eps = 1e-15
    vals = []

    for i, yi in enumerate(y):
        vals.append(
            -math.log(
                min(
                    1.0 - eps,
                    max(eps, float(probs[i, yi])),
                )
            )
        )

    return float(np.mean(vals))


def metric_brier(y, probs):
    total = 0.0

    for i, yi in enumerate(y):
        target = np.zeros(3, dtype=float)
        target[yi] = 1.0
        total += float(
            np.sum((probs[i] - target) ** 2)
        )

    return total / len(y)


def metric_ece10(y, probs):
    pred = np.argmax(probs, axis=1)
    conf = np.max(probs, axis=1)

    bins = np.linspace(0.0, 1.0, 11)
    ece = 0.0

    for j in range(10):
        lo = bins[j]
        hi = bins[j + 1]

        if j == 9:
            mask = (conf >= lo) & (conf <= hi)
        else:
            mask = (conf >= lo) & (conf < hi)

        n = int(np.sum(mask))

        if not n:
            continue

        acc = float(
            np.mean(pred[mask] == y[mask])
        )
        avg_conf = float(
            np.mean(conf[mask])
        )

        ece += (n / len(y)) * abs(acc - avg_conf)

    return ece


def summarize_system(records, key):
    y = np.array(
        [r["y"] for r in records],
        dtype=int,
    )

    probs = np.vstack(
        [r[key] for r in records]
    )

    pred = np.argmax(probs, axis=1)

    acc = float(np.mean(pred == y))
    ll = metric_logloss(y, probs)
    br = metric_brier(y, probs)
    ece = metric_ece10(y, probs)

    profit = sum(
        flat_profit(r, int(pred[i]))
        for i, r in enumerate(records)
    )

    return {
        "n": len(records),
        "accuracy": acc,
        "log_loss": ll,
        "brier": br,
        "ece10": ece,
        "profit": profit,
        "roi": profit / len(records),
    }


def topk_summary(records, key, batch_ids, k):
    wins = 0
    total = 0
    profit = 0.0
    perfect = 0
    eligible_batches = 0

    by_batch = defaultdict(list)

    for r in records:
        by_batch[r["source_batch_id"]].append(r)

    for batch_id in batch_ids:
        rr = by_batch.get(batch_id, [])

        if len(rr) < k:
            continue

        eligible_batches += 1

        ranked = sorted(
            rr,
            key=lambda r: (
                -float(np.max(r[key])),
                r["event_id"],
            ),
        )[:k]

        batch_wins = 0

        for r in ranked:
            pred = int(np.argmax(r[key]))
            win = int(pred == r["y"])

            wins += win
            batch_wins += win
            total += 1
            profit += flat_profit(r, pred)

        if batch_wins == k:
            perfect += 1

    return {
        "k": k,
        "batches": eligible_batches,
        "n": total,
        "wins": wins,
        "hit_rate": wins / total if total else None,
        "profit": profit,
        "roi": profit / total if total else None,
        "perfect_batches": perfect,
        "perfect_batch_rate": (
            perfect / eligible_batches
            if eligible_batches else None
        ),
    }


def fmt_pct(x):
    if x is None:
        return "-"
    return f"{100.0*x:.2f}%"


def fmt_num(x, digits=4):
    return f"{x:.{digits}f}"


def run():
    rows, source_meta = read_rows()

    if len(rows) != 2755:
        raise RuntimeError(
            f"Expected 2755 rows, found {len(rows)}"
        )

    batches, batch_info = batch_order(rows)

    if len(batches) != 52:
        raise RuntimeError(
            f"Expected 52 source batches, found {len(batches)}"
        )

    if MIN_TRAIN_BATCHES >= len(batches):
        raise RuntimeError(
            "MIN_TRAIN_BATCHES leaves no test batches."
        )

    first_train_batches = batches[:MIN_TRAIN_BATCHES]
    test_batches = batches[MIN_TRAIN_BATCHES:]

    predictions = []
    fold_rows = []

    for fold_num, test_batch in enumerate(
        test_batches,
        start=1,
    ):
        test_pos = batches.index(test_batch)

        train_batches = set(
            batches[:test_pos]
        )

        train = [
            r for r in rows
            if r["source_batch_id"] in train_batches
        ]

        test = [
            r for r in rows
            if r["source_batch_id"] == test_batch
        ]

        y_train = np.array(
            [r["y"] for r in train],
            dtype=int,
        )

        if set(y_train.tolist()) != {0, 1, 2}:
            raise RuntimeError(
                f"Fold {fold_num}: not all 3 classes in training."
            )

        X_market = np.vstack(
            [r["market_x"] for r in train]
        )

        X_full = np.vstack(
            [r["full_x"] for r in train]
        )

        X_market_test = np.vstack(
            [r["market_x"] for r in test]
        )

        X_full_test = np.vstack(
            [r["full_x"] for r in test]
        )

        market_model = make_model()
        full_model = make_model()

        market_model.fit(
            X_market,
            y_train,
        )

        full_model.fit(
            X_full,
            y_train,
        )

        market_probs = reorder_probs(
            market_model,
            market_model.predict_proba(
                X_market_test
            ),
        )

        full_probs = reorder_probs(
            full_model,
            full_model.predict_proba(
                X_full_test
            ),
        )

        for i, r in enumerate(test):
            row = dict(r)

            row["baseline_probs"] = (
                r["book_probs"].copy()
            )
            row["market_probs"] = (
                market_probs[i].copy()
            )
            row["full_probs"] = (
                full_probs[i].copy()
            )

            row["fold"] = fold_num
            predictions.append(row)

        fold_pred = predictions[-len(test):]

        base_m = summarize_system(
            fold_pred,
            "baseline_probs",
        )

        full_m = summarize_system(
            fold_pred,
            "full_probs",
        )

        fold_rows.append(
            {
                "fold": fold_num,
                "test_batch": test_batch,
                "train_batches": test_pos,
                "train_n": len(train),
                "test_n": len(test),
                "baseline_acc": base_m["accuracy"],
                "baseline_ll": base_m["log_loss"],
                "full_acc": full_m["accuracy"],
                "full_ll": full_m["log_loss"],
            }
        )

    systems = [
        ("SPORTYBET_NO_VIG", "baseline_probs"),
        ("MARKET_CAL", "market_probs"),
        ("MARKET_PLUS_BEHAVIOR", "full_probs"),
    ]

    aggregate = {
        name: summarize_system(
            predictions,
            key,
        )
        for name, key in systems
    }

    topk = {}

    for name, key in systems:
        topk[name] = {
            str(k): topk_summary(
                predictions,
                key,
                test_batches,
                k,
            )
            for k in (1, 3, 5)
        }

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    with PRED_CSV.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as f:
        writer = csv.writer(f)

        writer.writerow(
            [
                "fold",
                "source_batch_id",
                "event_id",
                "league_key",
                "captured_at_utc",
                "kickoff_utc",
                "home_team_key",
                "away_team_key",
                "actual_outcome",
                "history_fixture_count",

                "home_odds",
                "draw_odds",
                "away_odds",

                "book_p_home",
                "book_p_draw",
                "book_p_away",

                "market_p_home",
                "market_p_draw",
                "market_p_away",

                "full_p_home",
                "full_p_draw",
                "full_p_away",
            ]
        )

        for r in predictions:
            writer.writerow(
                [
                    r["fold"],
                    r["source_batch_id"],
                    r["event_id"],
                    r["league_key"],
                    r["captured_at_utc"],
                    r["kickoff_utc"],
                    r["home_team_key"],
                    r["away_team_key"],
                    r["actual_outcome"],
                    r["history_fixture_count"],

                    r["home_odds"],
                    r["draw_odds"],
                    r["away_odds"],

                    *r["baseline_probs"].tolist(),
                    *r["market_probs"].tolist(),
                    *r["full_probs"].tolist(),
                ]
            )

    meta = {
        "modelVersion": MODEL_VERSION,
        "policy": POLICY,
        "sourceDataset": str(DB),
        "sourceFeatureVersion": source_meta.get(
            "feature_version"
        ),
        "sourceCutoffRule": source_meta.get(
            "cutoff_rule"
        ),
        "rows": len(rows),
        "batches": len(batches),
        "minTrainBatches": MIN_TRAIN_BATCHES,
        "testBatches": len(test_batches),
        "testRows": len(predictions),
        "C": C_VALUE,
        "marketFeatureNames": MARKET_FEATURE_NAMES,
        "behaviorFeatureNames": BEHAVIOR_PATHS,
        "stakingEnabled": False,
        "mainDbWrites": 0,
        "aggregate": aggregate,
        "topK": topk,
    }

    META_JSON.write_text(
        json.dumps(
            meta,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    lines = []

    lines.append("=" * 118)
    lines.append(
        "VIRTUAL_FOOTBALL_AUTO — 1X2 WALK-FORWARD V1"
    )
    lines.append("=" * 118)

    lines.append(
        f"MODEL              : {MODEL_VERSION}"
    )
    lines.append(
        f"POLICY             : {POLICY}"
    )
    lines.append(
        "SOURCE             : 1X2_CAPTURE_HBV1_V2"
    )
    lines.append(
        "TEMPORAL CUTOFF    : RESULT_OBSERVED_AT_BEFORE_SPORTYBET_CAPTURE"
    )
    lines.append(
        f"TOTAL EVENTS       : {len(rows)}"
    )
    lines.append(
        f"TOTAL BATCHES      : {len(batches)}"
    )
    lines.append(
        f"INITIAL TRAIN      : {MIN_TRAIN_BATCHES} whole batches"
    )
    lines.append(
        f"UNSEEN TEST        : {len(test_batches)} whole batches / {len(predictions)} events"
    )
    lines.append(
        f"FIXED REGULARIZER  : C={C_VALUE}"
    )
    lines.append(
        f"FULL FEATURE COUNT : {len(FULL_FEATURE_NAMES)}"
    )
    lines.append(
        "HYPERPARAM TUNING  : NONE ON TEST"
    )
    lines.append(
        "STAKING            : DISABLED"
    )
    lines.append(
        "MAIN DB WRITES     : 0"
    )

    lines.append("")
    lines.append("AGGREGATE UNSEEN-BATCH PERFORMANCE")
    lines.append("-" * 118)

    lines.append(
        f"{'SYSTEM':<24}"
        f"{'N':>7}"
        f"{'ACC':>11}"
        f"{'LOGLOSS':>12}"
        f"{'BRIER':>12}"
        f"{'ECE10':>11}"
        f"{'PROFIT':>12}"
        f"{'ROI':>11}"
    )

    for name, _ in systems:
        m = aggregate[name]

        lines.append(
            f"{name:<24}"
            f"{m['n']:>7}"
            f"{fmt_pct(m['accuracy']):>11}"
            f"{fmt_num(m['log_loss']):>12}"
            f"{fmt_num(m['brier']):>12}"
            f"{fmt_num(m['ece10']):>11}"
            f"{m['profit']:>+12.2f}"
            f"{fmt_pct(m['roi']):>11}"
        )

    lines.append("")
    lines.append(
        "TOP1 / TOP3 / TOP5 WITHIN EACH UNSEEN SOURCE BATCH"
    )
    lines.append("-" * 118)

    for name, _ in systems:
        lines.append("")
        lines.append(name)

        for k in (1, 3, 5):
            m = topk[name][str(k)]

            lines.append(
                f"  TOP{k} | "
                f"BATCHES={m['batches']:>2} | "
                f"PICKS={m['n']:>3} | "
                f"W={m['wins']:>3} | "
                f"HIT={fmt_pct(m['hit_rate']):>7} | "
                f"PROFIT={m['profit']:+8.2f}u | "
                f"ROI={fmt_pct(m['roi']):>8} | "
                f"{k}/{k} BATCHES="
                f"{m['perfect_batches']}/{m['batches']} "
                f"({fmt_pct(m['perfect_batch_rate'])})"
            )

    lines.append("")
    lines.append("FOLD-BY-FOLD — BASELINE VS FULL")
    lines.append("-" * 118)

    for fr in fold_rows:
        lines.append(
            f"F{fr['fold']:02d} | "
            f"TRAIN_BATCHES={fr['train_batches']:>2} "
            f"TRAIN_N={fr['train_n']:>4} | "
            f"TEST_N={fr['test_n']:>3} | "
            f"BASE_ACC={fmt_pct(fr['baseline_acc']):>7} "
            f"BASE_LL={fr['baseline_ll']:.4f} | "
            f"FULL_ACC={fmt_pct(fr['full_acc']):>7} "
            f"FULL_LL={fr['full_ll']:.4f}"
        )

    lines.append("")
    lines.append("FEATURE CONTRACT")
    lines.append("-" * 118)
    lines.append(
        "Market anchor: SportyBet no-vig HOME/DRAW/AWAY encoded by two log probability ratios."
    )
    lines.append(
        "Behavior: fixed pre-specified team-role, team, H2H, league and complete-round outcome-rate features."
    )
    lines.append(
        "No target batch is used in fitting its own model. Every test batch is completely unseen."
    )
    lines.append(
        "All rows in a test source_batch_id remain together; no batch is split across train/test."
    )
    lines.append(
        "This is historical research only. No production promotion and no automatic staking."
    )
    lines.append("=" * 118)

    text = "\n".join(lines) + "\n"

    REPORT_TXT.write_text(
        text,
        encoding="utf-8",
    )

    print(text, end="")
    print(
        "STATUS: 1X2_WALK_FORWARD_V1_COMPLETE"
    )
    print(
        f"REPORT: {REPORT_TXT}"
    )
    print(
        f"PREDICTIONS: {PRED_CSV}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(run())
PY

cat > "$ROOT/vfa_1x2_wf" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')"

case "${1:-run}" in
  run)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_walkforward_v1/vfa_1x2_walkforward_v1.py"
    ;;
  show)
    if [[ ! -f "$ROOT/reports/one_x_two_walkforward_v1/latest_walkforward_v1.txt" ]]; then
      echo "NO WALK-FORWARD REPORT YET"
      exit 0
    fi
    cat "$ROOT/reports/one_x_two_walkforward_v1/latest_walkforward_v1.txt"
    ;;
  *)
    echo "Usage: ./vfa_1x2_wf {run|show}"
    exit 2
    ;;
esac
SH

chmod +x "$ROOT/vfa_1x2_wf"

echo
echo "===== VFA 1X2 WALK-FORWARD V1 INSTALLED ====="
echo "Source dataset           : 1X2_CAPTURE_HBV1_V2"
echo "Evaluation               : expanding, whole-source-batch"
echo "Initial training         : 20 batches"
echo "Unseen test batches      : remaining batches, one at a time"
echo "Models                   : SportyBet baseline + market calibration + market+behavior"
echo "Regularization           : fixed C=0.10"
echo "Top ranking              : Top1 / Top3 / Top5 by predicted confidence"
echo "Hyperparameter test-tune : NONE"
echo "Main DB writes           : 0"
echo "O/U systems              : UNTOUCHED"
echo "Staking                  : DISABLED"
echo
echo "NEXT:"
echo "  ./vfa_1x2_wf run"
