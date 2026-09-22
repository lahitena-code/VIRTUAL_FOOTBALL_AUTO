from __future__ import annotations

import argparse
import json
from collections import defaultdict

import numpy as np
from scipy.optimize import minimize

from intelligence.build_dataset_v4 import (
    REPORT_DIR, assemble_events, connect_main_read_only, load_policy, load_rows,
    make_dataset, utc_now,
)
from intelligence.core import ROOT, parse_utc
from intelligence.v4_core import FULL_TOTAL_LINES

EPS = 1e-12
LEAGUES = ("England", "France", "Italy", "Spain")  # Germany is reference.
PENALTIES = (0.3, 1.0, 3.0, 10.0, 30.0)


def softmax(values):
    shifted = values - np.max(values, axis=1, keepdims=True)
    values = np.exp(shifted)
    return values / values.sum(axis=1, keepdims=True)


def source_buckets(row):
    names = [str(i) for i in range(10)] + ["10_plus"]
    return np.asarray([row[f"source_p_total_{name}"] for name in names], dtype=float)


def add_context(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["source_batch_id"], row["league_key"])].append(row)
    for group in groups.values():
        values = np.asarray([row["source_expected_goals_capped"] for row in group])
        mean = float(values.mean())
        for row, value in zip(group, values):
            row["round_expected_goals_delta"] = float(value - mean)
            row["round_expected_goals_percentile"] = float(
                (np.sum(values < value) + 0.5 * np.sum(values == value)) / len(values)
            )


def raw_features(row):
    buckets = np.clip(source_buckets(row), EPS, 1.0)
    entropy = float(-np.sum(buckets * np.log(buckets)))
    return np.asarray([
        row["source_expected_goals_capped"], entropy, np.max(buckets),
        np.sum(buckets[4:]), row["round_expected_goals_delta"],
        row["round_expected_goals_percentile"],
        *[float(row["league"] == league) for league in LEAGUES],
    ], dtype=float)


def design(rows, scaler=None):
    raw = np.vstack([raw_features(row) for row in rows])
    if scaler is None:
        mean, scale = raw.mean(axis=0), raw.std(axis=0)
        scale[scale < 1e-9] = 1.0
        scaler = {"mean": mean.tolist(), "scale": scale.tolist()}
    mean = np.asarray(scaler["mean"])
    scale = np.asarray(scaler["scale"])
    return np.column_stack([np.ones(len(rows)), (raw - mean) / scale]), scaler


def fit_model(rows, penalty):
    x, scaler = design(rows)
    base = np.log(np.clip(np.vstack([source_buckets(row) for row in rows]), EPS, 1.0))
    y = np.asarray([min(int(row["total_goals"]), 10) for row in rows])
    n, p, k = len(rows), x.shape[1], base.shape[1]

    def objective(flat):
        beta = flat.reshape(k, p)
        probabilities = softmax(base + x @ beta.T)
        loss = -np.log(np.clip(probabilities[np.arange(n), y], EPS, 1.0)).sum()
        loss += 0.5 * penalty * np.sum(beta * beta)
        residual = probabilities.copy()
        residual[np.arange(n), y] -= 1.0
        return float(loss), (residual.T @ x + penalty * beta).ravel()

    result = minimize(objective, np.zeros(k * p), jac=True, method="L-BFGS-B",
                      options={"maxiter": 500, "ftol": 1e-11})
    if not result.success:
        raise RuntimeError(f"V4 optimization failed: {result.message}")
    return {"beta": result.x.reshape(k, p), "scaler": scaler,
            "penalty": float(penalty), "iterations": int(result.nit)}


def predict(rows, model):
    x, _ = design(rows, model["scaler"])
    base = np.log(np.clip(np.vstack([source_buckets(row) for row in rows]), EPS, 1.0))
    return softmax(base + x @ model["beta"].T)


def bucket_loss(rows, probabilities):
    y = np.asarray([min(int(row["total_goals"]), 10) for row in rows])
    return float(-np.log(np.clip(probabilities[np.arange(len(rows)), y], EPS, 1.0)).mean())


def batch_groups(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["source_batch_id"]].append(row)
    return sorted(groups.values(), key=lambda group: (
        min(parse_utc(row["kickoff_utc"]) for row in group), group[0]["source_batch_id"]
    ))


def make_outer_folds(rows, minimum_training_rows=500, requested_folds=5):
    groups, start, count = batch_groups(rows), 0, 0
    while start < len(groups) and count < minimum_training_rows:
        count += len(groups[start]); start += 1
    remaining = groups[start:]
    if not remaining:
        return []
    fold_count = min(requested_folds, len(remaining))
    targets = np.linspace(0, sum(map(len, remaining)), fold_count + 1)[1:]
    chunks = [[] for _ in range(fold_count)]
    running = chunk = 0
    for group in remaining:
        chunks[chunk].append(group); running += len(group)
        if chunk < fold_count - 1 and running >= targets[chunk]:
            chunk += 1
    output, prior = [], groups[:start]
    for current in chunks:
        test = [row for group in current for row in group]
        if test:
            output.append(([row for group in prior for row in group], test))
            prior.extend(current)
    return output


def select_penalty(rows):
    groups = batch_groups(rows)
    if len(groups) < 3 or len(rows) < 300:
        return 3.0, {"status": "DEFAULT_INSUFFICIENT_INNER_HISTORY"}
    target, validation_groups, n = max(75, round(len(rows) * .2)), [], 0
    while groups and n < target:
        group = groups.pop(); validation_groups.insert(0, group); n += len(group)
    train = [row for group in groups for row in group]
    validation = [row for group in validation_groups for row in group]
    if len(train) < 200:
        return 3.0, {"status": "DEFAULT_INSUFFICIENT_INNER_HISTORY"}
    scores = {str(p): bucket_loss(validation, predict(validation, fit_model(train, p)))
              for p in PENALTIES}
    selected = min(PENALTIES, key=lambda p: (scores[str(p)], p))
    return selected, {"status": "INNER_GROUPED_SELECTION", "trainingRows": len(train),
                      "validationRows": len(validation), "bucketLogLossByPenalty": scores}


def over_probabilities(bucket_matrix):
    return np.column_stack([bucket_matrix[:, i + 1:].sum(axis=1) for i in range(10)])


def binary_metrics(y, p):
    p = np.clip(p, EPS, 1.0 - EPS)
    return {"n": len(y), "logLoss": float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p))),
            "brier": float(np.mean((p-y)**2))}


def evaluate(rows, challenger):
    source = np.vstack([source_buckets(row) for row in rows])
    y_bucket = np.asarray([min(int(row["total_goals"]), 10) for row in rows])
    source_over, challenger_over = over_probabilities(source), over_probabilities(challenger)
    lines = {}
    for i, line in enumerate(FULL_TOTAL_LINES):
        y = np.asarray([float(row["total_goals"] > line) for row in rows])
        champion, model = binary_metrics(y, source_over[:, i]), binary_metrics(y, challenger_over[:, i])
        lines[str(line)] = {"source": champion, "challenger": model,
                            "logLossGain": champion["logLoss"]-model["logLoss"],
                            "brierGain": champion["brier"]-model["brier"]}
    eye = np.eye(11)[y_bucket]
    return {"n": len(rows), "sourceBucketLogLoss": bucket_loss(rows, source),
            "challengerBucketLogLoss": bucket_loss(rows, challenger),
            "sourceBucketBrier": float(np.mean(np.sum((source-eye)**2, axis=1))),
            "challengerBucketBrier": float(np.mean(np.sum((challenger-eye)**2, axis=1))),
            "lineMetrics": lines}


def roi_diagnostic(rows, challenger):
    over, output = over_probabilities(challenger), {}
    for threshold in (0.0, .01, .02, .03, .05):
        candidates = []
        for r, row in enumerate(rows):
            for i, line in enumerate(FULL_TOTAL_LINES):
                token = str(line).replace(".", "_")
                if not row[f"odds_pair_executable_{token}"]:
                    continue
                choices = [(over[r, i], row[f"over_odds_{token}"], row["total_goals"] > line),
                           (1-over[r, i], row[f"under_odds_{token}"], row["total_goals"] < line)]
                probability, odds, won = max(choices, key=lambda x: x[0]*x[1]-1)
                ev = probability*odds-1
                if ev >= threshold:
                    candidates.append((ev, odds-1 if won else -1))
        profit = sum(x[1] for x in candidates)
        output[str(threshold)] = {"n": len(candidates),
            "averageForecastEv": float(np.mean([x[0] for x in candidates])) if candidates else None,
            "profit": float(profit), "roi": float(profit/len(candidates)) if candidates else None}
    return output


def availability_audit(train, test):
    cutoff = min(parse_utc(row["captured_at_utc"]) for row in test)
    available = [row for row in train if max(parse_utc(row["observed_at_utc"]),
                 parse_utc(row["verified_at_utc"])) <= cutoff]
    return {"testInformationCutoffUtc": cutoff.isoformat().replace("+00:00", "Z"),
            "eventTimeTrainingRows": len(train), "recordedAvailableTrainingRows": len(available),
            "recordedAvailabilityCoverage": len(available)/len(train) if train else 0.0}


def run_lab(rows, minimum_training_rows=500, requested_folds=5):
    rows = sorted(rows, key=lambda row: (parse_utc(row["kickoff_utc"]), row["event_id"]))
    add_context(rows)
    folds, reports, all_test, all_predictions = make_outer_folds(
        rows, minimum_training_rows, requested_folds), [], [], []
    if not folds:
        raise RuntimeError("Insufficient grouped history for V4 walk-forward folds")
    for number, (train, test) in enumerate(folds, 1):
        train_batches = {r["source_batch_id"] for r in train}
        test_batches = {r["source_batch_id"] for r in test}
        if train_batches & test_batches:
            raise RuntimeError("Source batch contamination in V4 fold")
        first_test = min(parse_utc(r["kickoff_utc"]) for r in test)
        train = [r for r in train if parse_utc(r["kickoff_utc"]) < first_test]
        if len(train) < 200:
            continue
        penalty, selection = select_penalty(train)
        predictions = predict(test, fit_model(train, penalty))
        reports.append({"fold": number, "trainingRows": len(train), "testRows": len(test),
            "trainingBatches": len(train_batches), "testBatches": len(test_batches),
            "selectedPenalty": penalty, "penaltySelection": selection,
            "availabilityAudit": availability_audit(train, test), "score": evaluate(test, predictions)})
        all_test.extend(test); all_predictions.append(predictions)
    if not all_predictions:
        raise RuntimeError("No valid V4 walk-forward folds remained")
    aggregate = evaluate(all_test, np.vstack(all_predictions))
    aggregate["roiObservationOnly"] = roi_diagnostic(all_test, np.vstack(all_predictions))
    aggregate["bucketLogLossGain"] = aggregate["sourceBucketLogLoss"]-aggregate["challengerBucketLogLoss"]
    aggregate["bucketBrierGain"] = aggregate["sourceBucketBrier"]-aggregate["challengerBucketBrier"]
    return {"folds": reports, "aggregate": aggregate}


def main():
    parser = argparse.ArgumentParser(description="VFA V4 grouped walk-forward full-ladder laboratory")
    parser.add_argument("--minimum-training-rows", type=int, default=500)
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args(); policy = load_policy()
    connection = connect_main_read_only()
    try:
        rows = load_rows(connection)
    finally:
        connection.close()
    dataset, audit = make_dataset(assemble_events(rows))
    result = run_lab(dataset, args.minimum_training_rows, args.folds)
    aggregate = result["aggregate"]
    report = {"reportVersion": "VFA_V4_FULL_LADDER_WALK_FORWARD_LAB_1.0",
        "createdAtUtc": utc_now(), "lifecycle": policy["lifecycle"],
        "authorization": policy["authorization"], "decisionAuthorization": policy["decisionAuthorization"],
        "mainDatabaseMode": "READ_ONLY_QUERY_ONLY", "mainDatabaseWrites": 0,
        "datasetAudit": audit, **result, "status": "V4_PHASE2_WALK_FORWARD_LAB_PASS"}
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / "full_ladder_walk_forward_lab_v4.json"
    path.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("="*120); print("VFA V4 PHASE 2 — GROUPED WALK-FORWARD FULL-LADDER LAB"); print("="*120)
    print("Lifecycle                  : DEVELOPMENT_ONLY")
    print("Authorization              : SHADOW_ONLY / PASS_ONLY")
    print("Accepted dataset rows      :", len(dataset)); print("Completed folds            :", len(result["folds"]))
    print("Out-of-fold predictions    :", aggregate["n"])
    print("Source bucket log loss     :", round(aggregate["sourceBucketLogLoss"], 6))
    print("V4 bucket log loss         :", round(aggregate["challengerBucketLogLoss"], 6))
    print("Bucket log-loss gain       :", round(aggregate["bucketLogLossGain"], 6))
    print("Source bucket Brier        :", round(aggregate["sourceBucketBrier"], 6))
    print("V4 bucket Brier            :", round(aggregate["challengerBucketBrier"], 6))
    print("Bucket Brier gain          :", round(aggregate["bucketBrierGain"], 6)); print("-"*120)
    print("CORE LINE CHALLENGER GAINS (positive is better)")
    for line in (1.5, 2.5, 3.5):
        score = aggregate["lineMetrics"][str(line)]
        print(f"O{line:<3} LL_GAIN={score['logLossGain']:+.6f} BR_GAIN={score['brierGain']:+.6f}")
    print("-"*120); print("EXECUTABLE PRICE ROI — OBSERVATION ONLY")
    for threshold, score in aggregate["roiObservationOnly"].items():
        roi = "n/a" if score["roi"] is None else f"{score['roi']:+.4f}"
        print(f"EV>={float(threshold):.0%}: N={score['n']:4d} ROI={roi}")
    print("Main DB writes             : 0"); print("Report                     :", path.relative_to(ROOT))
    print("STATUS                     : V4_PHASE2_WALK_FORWARD_LAB_PASS"); print("="*120)


if __name__ == "__main__":
    main()
