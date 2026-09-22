from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

from intelligence.build_dataset_v4 import (
    assemble_events, connect_main_read_only, load_rows, make_dataset, utc_now,
)
from intelligence.core import ROOT, parse_utc
from intelligence.lab_full_ladder_v4 import EPS, add_context, batch_groups, make_outer_folds
from intelligence.o15_tournament_v4 import bootstrap, scores_arrays, source_o15

POLICY_PATH = ROOT / "intelligence" / "models" / "vfa_intelligence_v5_research_policy.json"
REPORT_PATH = ROOT / "intelligence" / "v5_reports" / "champion_anchored_tournament_v5.json"
PENALTIES = (100.0, 300.0, 1000.0, 3000.0, 10000.0)
CAPS = (0.0025, 0.005, 0.01)
LEAGUES = ("England", "France", "Italy", "Spain")  # Germany is reference.
STRATEGIES = ("GLOBAL_SAFE", "LEAGUE_SAFE", "ADAPTIVE_SAFE")


def logit(values):
    values = np.clip(values, EPS, 1.0 - EPS)
    return np.log(values / (1.0 - values))


def expit(values):
    values = np.asarray(values, dtype=float)
    positive = values >= 0
    output = np.empty_like(values)
    output[positive] = 1.0 / (1.0 + np.exp(-values[positive]))
    exponential = np.exp(values[~positive])
    output[~positive] = exponential / (1.0 + exponential)
    return output


def design(rows, variant, scaler=None):
    source_logit = logit(np.asarray([source_o15(row) for row in rows]))
    raw = np.column_stack([source_logit, *[
        np.asarray([float(row["league"] == league) for row in rows])
        for league in LEAGUES
    ]]) if variant == "LEAGUE" else source_logit[:, None]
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
        return float(loss), x.T @ (p-y) + penalty*beta

    result = minimize(objective, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B",
                      options={"maxiter": 500, "ftol": 1e-12})
    if not result.success:
        raise RuntimeError(f"V5 optimization failed: {result.message}")
    return {"variant": variant, "penalty": penalty, "beta": result.x,
            "scaler": scaler, "iterations": int(result.nit)}


def predict(rows, model, cap):
    source = np.asarray([source_o15(row) for row in rows])
    x, _ = design(rows, model["variant"], model["scaler"])
    raw = expit(logit(source) + x @ model["beta"])
    return np.clip(source + np.clip(raw-source, -cap, cap), EPS, 1-EPS)


def gains(rows, probabilities):
    y = np.asarray([float(row["total_goals"] > 1.5) for row in rows])
    source = np.asarray([source_o15(row) for row in rows])
    champion, challenger = scores_arrays(y, source), scores_arrays(y, probabilities)
    return {"n": len(rows), "sourceLogLoss": champion[0],
            "challengerLogLoss": challenger[0], "sourceBrier": champion[1],
            "challengerBrier": challenger[1],
            "logLossGain": champion[0]-challenger[0],
            "brierGain": champion[1]-challenger[1]}


def result_available_before(row, cutoff):
    timestamps = [parse_utc(row[name]) for name in ("observed_at_utc", "verified_at_utc")]
    return max(timestamps) < cutoff and parse_utc(row["kickoff_utc"]) < cutoff


def temporal_train(rows, test):
    cutoff = min(parse_utc(row["captured_at_utc"]) for row in test)
    return [row for row in rows if result_available_before(row, cutoff)], cutoff


def inner_split(rows):
    groups, validation_groups, count = batch_groups(rows), [], 0
    target = max(75, round(len(rows)*.2))
    while groups and count < target:
        group = groups.pop()
        validation_groups.insert(0, group)
        count += len(group)
    validation = [row for group in validation_groups for row in group]
    training = [row for group in groups for row in group]
    if validation:
        training, _ = temporal_train(training, validation)
    return training, validation


def candidate_variants(strategy):
    if strategy == "GLOBAL_SAFE": return ("GLOBAL",)
    if strategy == "LEAGUE_SAFE": return ("LEAGUE",)
    if strategy == "ADAPTIVE_SAFE": return ("GLOBAL", "LEAGUE")
    raise ValueError(f"Unknown strategy: {strategy}")


def select_model(rows, strategy):
    training, validation = inner_split(rows)
    source_choice = {"selected": "SOURCE", "variant": None, "penalty": None,
                     "cap": 0.0, "logLossGain": 0.0, "brierGain": 0.0}
    if len(training) < 250 or not validation:
        return source_choice, {"status": "SOURCE_INSUFFICIENT_INNER_HISTORY", "candidates": []}
    candidates = []
    for variant in candidate_variants(strategy):
        for penalty in PENALTIES:
            model = fit(training, variant, penalty)
            for cap in CAPS:
                result = gains(validation, predict(validation, model, cap))
                candidates.append({"selected": "MODEL", "variant": variant,
                    "penalty": penalty, "cap": cap,
                    "logLossGain": result["logLossGain"], "brierGain": result["brierGain"]})
    eligible = [x for x in candidates if x["logLossGain"] > 0 and x["brierGain"] > 0]
    choice = max(eligible, key=lambda x: (x["logLossGain"], x["brierGain"])) \
             if eligible else source_choice
    return choice, {"status": "INNER_CHAMPION_CHALLENGER_SELECTION",
                    "trainingRows": len(training), "validationRows": len(validation),
                    "sourceWasSelectable": True, "candidates": candidates}


def evaluate_strategy(folds, strategy, replicates):
    records, fold_reports = [], []
    for number, (outer_train, test) in enumerate(folds, 1):
        training, cutoff = temporal_train(outer_train, test)
        choice, selection = select_model(training, strategy)
        if choice["selected"] == "SOURCE":
            probabilities = np.asarray([source_o15(row) for row in test])
        else:
            model = fit(training, choice["variant"], choice["penalty"])
            probabilities = predict(test, model, choice["cap"])
        result = gains(test, probabilities)
        fold_reports.append({"fold": number, "trainingRows": len(training),
            "testRows": len(test), "testInformationCutoff": cutoff.isoformat(),
            "choice": choice, "logLossGain": result["logLossGain"],
            "brierGain": result["brierGain"], "selection": selection})
        for row, probability in zip(test, probabilities):
            records.append({"event": row["event_id"], "batch": row["source_batch_id"],
                "league": row["league"], "y": int(row["total_goals"] > 1.5),
                "source": source_o15(row), "model": float(probability)})
    y = np.asarray([r["y"] for r in records]); source = np.asarray([r["source"] for r in records])
    model = np.asarray([r["model"] for r in records])
    champion, challenger = scores_arrays(y, source), scores_arrays(y, model)
    aggregate = {"n": len(records), "sourceLogLoss": champion[0],
        "challengerLogLoss": challenger[0], "sourceBrier": champion[1],
        "challengerBrier": challenger[1], "logLossGain": champion[0]-challenger[0],
        "brierGain": champion[1]-challenger[1]}
    leagues = {}
    for league in sorted({r["league"] for r in records}):
        subset = [r for r in records if r["league"] == league]
        sy = np.asarray([r["y"] for r in subset]); ss = np.asarray([r["source"] for r in subset])
        sm = np.asarray([r["model"] for r in subset]); a, b = scores_arrays(sy, ss), scores_arrays(sy, sm)
        leagues[league] = {"n": len(subset), "logLossGain": a[0]-b[0], "brierGain": a[1]-b[1]}
    uncertainty = bootstrap(records, replicates)
    positive_folds = sum(x["logLossGain"] > 0 and x["brierGain"] > 0 for x in fold_reports)
    positive_leagues = sum(x["logLossGain"] > 0 and x["brierGain"] > 0 for x in leagues.values())
    gate = {"aggregateBothPositive": aggregate["logLossGain"] > 0 and aggregate["brierGain"] > 0,
        "positiveFoldsAtLeast4Of5": positive_folds >= 4,
        "positiveLeaguesAtLeast3Of5": positive_leagues >= 3,
        "bootstrapLowerBoundsPositive": uncertainty["logLossGain95CI"][0] > 0 and
                                         uncertainty["brierGain95CI"][0] > 0}
    gate["passesResearchGate"] = all(gate.values())
    return {"strategy": strategy, "folds": fold_reports, "aggregate": aggregate,
            "leagueMetrics": leagues, "bootstrap": uncertainty,
            "positiveFoldCount": positive_folds, "positiveLeagueCount": positive_leagues,
            "sourceSelections": sum(x["choice"]["selected"] == "SOURCE" for x in fold_reports),
            "researchGate": gate}


def run_tournament(rows, minimum_training_rows=500, requested_folds=5, replicates=2000):
    rows = sorted(rows, key=lambda row: (parse_utc(row["kickoff_utc"]), row["event_id"]))
    add_context(rows)
    folds = make_outer_folds(rows, minimum_training_rows, requested_folds)
    if len(folds) != requested_folds:
        raise RuntimeError(f"Expected {requested_folds} folds, got {len(folds)}")
    results = [evaluate_strategy(folds, strategy, replicates) for strategy in STRATEGIES]
    passing = [x for x in results if x["researchGate"]["passesResearchGate"]]
    winner = max(passing, key=lambda x: x["aggregate"]["logLossGain"]) if passing else None
    return {"strategies": results, "researchWinner": winner["strategy"] if winner else None,
            "freezeProspectiveChallenger": bool(winner)}


def main():
    parser = argparse.ArgumentParser(description="VFA V5 source-anchored O1.5 research tournament")
    parser.add_argument("--minimum-training-rows", type=int, default=500)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--bootstrap-replicates", type=int, default=2000)
    args = parser.parse_args()
    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    connection = connect_main_read_only()
    try: raw = load_rows(connection)
    finally: connection.close()
    dataset, audit = make_dataset(assemble_events(raw))
    result = run_tournament(dataset, args.minimum_training_rows, args.folds, args.bootstrap_replicates)
    report = {"reportVersion": "VFA_V5_CHAMPION_ANCHORED_TOURNAMENT_1.0",
        "createdAtUtc": utc_now(), "lifecycle": policy["lifecycle"],
        "authorization": policy["authorization"], "decisionAuthorization": policy["decisionAuthorization"],
        "mainDatabaseMode": "READ_ONLY_QUERY_ONLY", "mainDatabaseWrites": 0,
        "datasetAudit": audit, **result, "status": "V5_RESEARCH_TOURNAMENT_PASS"}
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("="*120); print("VFA V5 PHASE 1 — CHAMPION-ANCHORED O1.5 RESEARCH TOURNAMENT"); print("="*120)
    print("Lifecycle / authority      : RESEARCH_ONLY / PASS_ONLY")
    print("Dataset / folds            :", len(dataset), "/", args.folds)
    print("Maximum probability change : 0.0100")
    for item in result["strategies"]:
        a, b = item["aggregate"], item["bootstrap"]
        print("-"*120)
        print(f"{item['strategy']:<14} LL_GAIN={a['logLossGain']:+.6f} BR_GAIN={a['brierGain']:+.6f} "
              f"FOLDS={item['positiveFoldCount']}/5 LEAGUES={item['positiveLeagueCount']}/5 "
              f"SOURCE_FALLBACKS={item['sourceSelections']}/5 "
              f"LL_CI=[{b['logLossGain95CI'][0]:+.6f},{b['logLossGain95CI'][1]:+.6f}] "
              f"GATE={'PASS' if item['researchGate']['passesResearchGate'] else 'FAIL'}")
    print("-"*120); print("Research winner             :", result["researchWinner"] or "NONE")
    print("Freeze prospective model   :", result["freezeProspectiveChallenger"])
    print("Decision authority         : PASS_ONLY")
    print("Main DB writes             : 0")
    print("Report                     :", REPORT_PATH.relative_to(ROOT))
    print("STATUS                     : V5_RESEARCH_TOURNAMENT_PASS"); print("="*120)


if __name__ == "__main__":
    main()
