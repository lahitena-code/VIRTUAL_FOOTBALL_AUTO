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
from intelligence.lab_full_ladder_v4 import (
    EPS, LEAGUES, add_context, batch_groups, make_outer_folds, source_buckets,
)

PENALTIES = (30.0, 100.0, 300.0, 1000.0)
VARIANTS = ("GLOBAL", "LEAGUE", "GEOMETRY", "ROUND", "COMBINED")


def logit(value):
    value = np.clip(value, EPS, 1.0 - EPS)
    return np.log(value / (1.0 - value))


def expit(value):
    positive = value >= 0
    output = np.empty_like(value, dtype=float)
    output[positive] = 1.0 / (1.0 + np.exp(-value[positive]))
    exponential = np.exp(value[~positive])
    output[~positive] = exponential / (1.0 + exponential)
    return output


def source_o15(row):
    return source_over(row, 1.5)


def source_over(row, line):
    token = str(line).replace(".", "_")
    key = f"source_over_{token}"
    if key in row:
        return float(row[key])
    # Useful for independently constructed test/research rows.
    first_winning_bucket = int(line + 0.5)
    return float(np.sum(source_buckets(row)[first_winning_bucket:]))


def raw_features(row, variant):
    buckets = np.clip(source_buckets(row), EPS, 1.0)
    entropy = float(-np.sum(buckets * np.log(buckets)))
    league = [float(row["league"] == name) for name in LEAGUES]
    geometry = [
        source_o15(row), source_over(row, 2.5),
        source_over(row, 3.5), row["source_expected_goals_capped"],
        entropy, float(np.sum(buckets[4:])),
    ]
    round_features = [row["round_expected_goals_delta"],
                      row["round_expected_goals_percentile"]]
    if variant == "GLOBAL":
        return np.empty(0)
    if variant == "LEAGUE":
        return np.asarray(league)
    if variant == "GEOMETRY":
        return np.asarray(geometry)
    if variant == "ROUND":
        return np.asarray(round_features)
    if variant == "COMBINED":
        return np.asarray(league + geometry + round_features)
    raise ValueError(f"Unknown variant: {variant}")


def design(rows, variant, scaler=None):
    if variant == "GLOBAL":
        return np.ones((len(rows), 1)), {"mean": [], "scale": []}
    raw = np.vstack([raw_features(row, variant) for row in rows])
    if scaler is None:
        mean, scale = raw.mean(axis=0), raw.std(axis=0)
        scale[scale < 1e-9] = 1.0
        scaler = {"mean": mean.tolist(), "scale": scale.tolist()}
    z = (raw - np.asarray(scaler["mean"])) / np.asarray(scaler["scale"])
    return np.column_stack([np.ones(len(rows)), z]), scaler


def fit(rows, variant, penalty):
    x, scaler = design(rows, variant)
    offset = logit(np.asarray([source_o15(row) for row in rows]))
    y = np.asarray([float(row["total_goals"] > 1.5) for row in rows])

    def objective(beta):
        p = expit(offset + x @ beta)
        loss = -np.sum(y*np.log(np.clip(p, EPS, 1)) +
                       (1-y)*np.log(np.clip(1-p, EPS, 1)))
        loss += .5 * penalty * np.sum(beta*beta)
        gradient = x.T @ (p-y) + penalty*beta
        return float(loss), gradient

    result = minimize(objective, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B",
                      options={"maxiter": 500, "ftol": 1e-12})
    if not result.success:
        raise RuntimeError(f"O1.5 optimization failed: {result.message}")
    return {"beta": result.x, "scaler": scaler, "variant": variant,
            "penalty": penalty, "iterations": int(result.nit)}


def predict(rows, model):
    x, _ = design(rows, model["variant"], model["scaler"])
    offset = logit(np.asarray([source_o15(row) for row in rows]))
    return expit(offset + x @ model["beta"])


def scores(rows, probabilities):
    y = np.asarray([float(row["total_goals"] > 1.5) for row in rows])
    p = np.clip(np.asarray(probabilities), EPS, 1-EPS)
    return {
        "n": len(rows),
        "logLoss": float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p))),
        "brier": float(np.mean((p-y)**2)),
    }


def gains(rows, probabilities):
    champion = scores(rows, [source_o15(row) for row in rows])
    challenger = scores(rows, probabilities)
    return {"source": champion, "challenger": challenger,
            "logLossGain": champion["logLoss"]-challenger["logLoss"],
            "brierGain": champion["brier"]-challenger["brier"]}


def inner_split(rows):
    groups, validation, n = batch_groups(rows), [], 0
    target = max(75, round(len(rows)*.2))
    while groups and n < target:
        group = groups.pop(); validation.insert(0, group); n += len(group)
    return ([row for group in groups for row in group],
            [row for group in validation for row in group])


def select_penalty(rows, variant):
    train, validation = inner_split(rows)
    if len(train) < 200 or not validation:
        return 1000.0, {"status": "DEFAULT_MAXIMUM_SHRINKAGE"}
    results = {}
    for penalty in PENALTIES:
        result = gains(validation, predict(validation, fit(train, variant, penalty)))
        results[str(penalty)] = {
            "logLoss": result["challenger"]["logLoss"],
            "brier": result["challenger"]["brier"],
            "logLossGain": result["logLossGain"],
            "brierGain": result["brierGain"],
        }
    selected = min(PENALTIES, key=lambda p: (results[str(p)]["logLoss"], p))
    return selected, {"status": "INNER_GROUPED_SELECTION", "trainingRows": len(train),
                      "validationRows": len(validation), "penalties": results}


def bootstrap(records, replicates=2000, seed=20260918):
    groups = defaultdict(list)
    for record in records:
        groups[record["batch"]].append(record)
    keys, rng, ll_values, br_values = list(groups), np.random.default_rng(seed), [], []
    for _ in range(replicates):
        sample = []
        for key in rng.choice(keys, size=len(keys), replace=True):
            sample.extend(groups[key])
        y = np.asarray([r["y"] for r in sample])
        source = np.asarray([r["source"] for r in sample])
        model = np.asarray([r["model"] for r in sample])
        ll_values.append(scores_arrays(y, source)[0]-scores_arrays(y, model)[0])
        br_values.append(scores_arrays(y, source)[1]-scores_arrays(y, model)[1])
    return {
        "unit": "SOURCE_BATCH_ID", "replicates": replicates,
        "logLossGain95CI": [float(np.percentile(ll_values, 2.5)),
                            float(np.percentile(ll_values, 97.5))],
        "brierGain95CI": [float(np.percentile(br_values, 2.5)),
                          float(np.percentile(br_values, 97.5))],
        "probabilityLogLossGainPositive": float(np.mean(np.asarray(ll_values) > 0)),
        "probabilityBrierGainPositive": float(np.mean(np.asarray(br_values) > 0)),
    }


def scores_arrays(y, p):
    p = np.clip(p, EPS, 1-EPS)
    return (float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p))),
            float(np.mean((p-y)**2)))


def evaluate_variant(folds, variant, replicates):
    records, fold_reports = [], []
    for number, (train, test) in enumerate(folds, 1):
        first_test = min(parse_utc(row["kickoff_utc"]) for row in test)
        train = [row for row in train if parse_utc(row["kickoff_utc"]) < first_test]
        penalty, selection = select_penalty(train, variant)
        probabilities = predict(test, fit(train, variant, penalty))
        result = gains(test, probabilities)
        fold_reports.append({"fold": number, "trainingRows": len(train),
            "testRows": len(test), "selectedPenalty": penalty,
            "logLossGain": result["logLossGain"], "brierGain": result["brierGain"],
            "penaltySelection": selection})
        for row, probability in zip(test, probabilities):
            records.append({"event": row["event_id"], "batch": row["source_batch_id"],
                "league": row["league"], "y": int(row["total_goals"] > 1.5),
                "source": source_o15(row), "model": float(probability)})
    rows = [{"total_goals": 2 if r["y"] else 0, "source_over_1_5": r["source"]}
            for r in records]
    aggregate = gains(rows, [r["model"] for r in records])
    leagues = {}
    for league in sorted({r["league"] for r in records}):
        subset = [r for r in records if r["league"] == league]
        y = np.asarray([r["y"] for r in subset]); source = np.asarray([r["source"] for r in subset])
        model = np.asarray([r["model"] for r in subset])
        source_score, model_score = scores_arrays(y, source), scores_arrays(y, model)
        leagues[league] = {"n": len(subset), "logLossGain": source_score[0]-model_score[0],
                           "brierGain": source_score[1]-model_score[1]}
    uncertainty = bootstrap(records, replicates)
    positive_folds = sum(r["logLossGain"] > 0 and r["brierGain"] > 0 for r in fold_reports)
    positive_leagues = sum(r["logLossGain"] > 0 and r["brierGain"] > 0 for r in leagues.values())
    gate = {
        "aggregateBothPositive": aggregate["logLossGain"] > 0 and aggregate["brierGain"] > 0,
        "positiveFoldsAtLeast4Of5": positive_folds >= 4,
        "positiveLeaguesAtLeast3Of5": positive_leagues >= 3,
        "bootstrapLowerBoundsPositive": uncertainty["logLossGain95CI"][0] > 0 and
                                        uncertainty["brierGain95CI"][0] > 0,
    }
    gate["passesResearchGate"] = all(gate.values())
    return {"variant": variant, "folds": fold_reports, "aggregate": aggregate,
            "leagueMetrics": leagues, "bootstrap": uncertainty,
            "positiveFoldCount": positive_folds, "positiveLeagueCount": positive_leagues,
            "researchGate": gate}


def run_tournament(rows, minimum_training_rows=500, requested_folds=5, replicates=2000):
    rows = sorted(rows, key=lambda row: (parse_utc(row["kickoff_utc"]), row["event_id"]))
    add_context(rows)
    folds = make_outer_folds(rows, minimum_training_rows, requested_folds)
    if len(folds) != requested_folds:
        raise RuntimeError(f"Expected {requested_folds} folds, got {len(folds)}")
    variants = [evaluate_variant(folds, variant, replicates) for variant in VARIANTS]
    winner = max(variants, key=lambda result: (
        result["aggregate"]["logLossGain"], result["aggregate"]["brierGain"]
    ))
    return {"variants": variants, "bestVariant": winner["variant"],
            "anyVariantPassesResearchGate": any(v["researchGate"]["passesResearchGate"] for v in variants)}


def main():
    parser = argparse.ArgumentParser(description="VFA V4 O1.5 residual challenger tournament")
    parser.add_argument("--minimum-training-rows", type=int, default=500)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--bootstrap-replicates", type=int, default=2000)
    args = parser.parse_args(); policy = load_policy()
    connection = connect_main_read_only()
    try:
        raw = load_rows(connection)
    finally:
        connection.close()
    dataset, audit = make_dataset(assemble_events(raw))
    result = run_tournament(dataset, args.minimum_training_rows, args.folds,
                            args.bootstrap_replicates)
    report = {"reportVersion": "VFA_V4_O15_RESIDUAL_TOURNAMENT_1.0",
        "createdAtUtc": utc_now(), "lifecycle": policy["lifecycle"],
        "authorization": policy["authorization"], "decisionAuthorization": policy["decisionAuthorization"],
        "mainDatabaseMode": "READ_ONLY_QUERY_ONLY", "mainDatabaseWrites": 0,
        "datasetAudit": audit, **result, "status": "V4_O15_TOURNAMENT_PASS"}
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / "o15_residual_tournament_v4.json"
    path.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("="*120); print("VFA V4 PHASE 2.1 — O1.5 SHRINKAGE AND FEATURE TOURNAMENT"); print("="*120)
    print("Lifecycle                  : DEVELOPMENT_ONLY")
    print("Authorization              : SHADOW_ONLY / PASS_ONLY")
    print("Dataset / folds            :", len(dataset), "/", args.folds)
    for variant in result["variants"]:
        aggregate, boot = variant["aggregate"], variant["bootstrap"]
        print("-"*120)
        print(f"{variant['variant']:<10} LL_GAIN={aggregate['logLossGain']:+.6f} "
              f"BR_GAIN={aggregate['brierGain']:+.6f} "
              f"FOLDS={variant['positiveFoldCount']}/5 LEAGUES={variant['positiveLeagueCount']}/5 "
              f"LL_CI=[{boot['logLossGain95CI'][0]:+.6f},{boot['logLossGain95CI'][1]:+.6f}] "
              f"GATE={'PASS' if variant['researchGate']['passesResearchGate'] else 'FAIL'}")
        print("  penalties:", [fold["selectedPenalty"] for fold in variant["folds"]])
        print("  league gains:", {name: round(value["logLossGain"], 6)
                                       for name, value in variant["leagueMetrics"].items()})
    print("-"*120); print("Best point estimate         :", result["bestVariant"])
    print("Any research-gate pass     :", result["anyVariantPassesResearchGate"])
    print("Decision authority         : PASS_ONLY")
    print("Main DB writes             : 0")
    print("Report                     :", path.relative_to(ROOT))
    print("STATUS                     : V4_O15_TOURNAMENT_PASS"); print("="*120)


if __name__ == "__main__":
    main()
