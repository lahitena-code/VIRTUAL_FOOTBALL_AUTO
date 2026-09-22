from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

from intelligence.build_dataset_v4 import (
    assemble_events,
    connect_main_read_only,
    load_rows,
    make_dataset,
    utc_now,
)
from intelligence.core import ROOT, parse_utc
from intelligence.lab_full_ladder_v4 import add_context, batch_groups, make_outer_folds


EPS = 1e-12
LEAGUES = ("England", "France", "Italy", "Spain")  # Germany is reference.
OUTCOMES = ("HOME", "DRAW", "AWAY")
PENALTIES = (100.0, 300.0, 1000.0, 3000.0)
CAPS = (0.0025, 0.005, 0.01)
POLICY_PATH = ROOT / "intelligence" / "models" / "vfa_intelligence_v6_research_policy.json"
REPORT_PATH = ROOT / "intelligence" / "v6_reports" / "multimarket_tournament_v6.json"


def softmax(values: np.ndarray) -> np.ndarray:
    shifted = values - np.max(values, axis=1, keepdims=True)
    exponential = np.exp(shifted)
    return exponential / exponential.sum(axis=1, keepdims=True)


def logit(values: np.ndarray) -> np.ndarray:
    values = np.clip(values, EPS, 1.0 - EPS)
    return np.log(values / (1.0 - values))


def expit(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    positive = values >= 0
    output = np.empty_like(values)
    output[positive] = 1.0 / (1.0 + np.exp(-values[positive]))
    exponential = np.exp(values[~positive])
    output[~positive] = exponential / (1.0 + exponential)
    return output


def normalize_outcome(value: object) -> str | None:
    token = str(value or "").strip().upper()
    return {"1": "HOME", "HOME": "HOME", "X": "DRAW", "DRAW": "DRAW",
            "2": "AWAY", "AWAY": "AWAY"}.get(token)


def load_1x2(connection) -> dict[str, dict]:
    rows = connection.execute("""
        SELECT cf.event_id,UPPER(COALESCE(mq.outcome_name,mq.outcome_code)) AS outcome,
               mq.odds_decimal,COALESCE(mq.source_probability,mq.raw_implied_prob) AS probability
        FROM canonical_similarity_freezes cf
        JOIN market_quotes mq ON mq.freeze_id=cf.freeze_id
        WHERE UPPER(mq.market_code)='1X2'
        ORDER BY cf.event_id,mq.outcome_name
    """).fetchall()
    events: dict[str, dict] = defaultdict(lambda: {"probabilities": {}, "odds": {}})
    for row in rows:
        outcome = normalize_outcome(row["outcome"])
        if outcome is None:
            continue
        events[str(row["event_id"])]["probabilities"][outcome] = float(row["probability"])
        events[str(row["event_id"])]["odds"][outcome] = float(row["odds_decimal"])
    output = {}
    for event_id, item in events.items():
        if set(item["probabilities"]) != set(OUTCOMES):
            continue
        values = np.asarray([item["probabilities"][name] for name in OUTCOMES])
        total = float(values.sum())
        if not np.all(np.isfinite(values)) or total <= 0:
            continue
        item["probabilities"] = {
            name: float(item["probabilities"][name] / total) for name in OUTCOMES
        }
        output[event_id] = item
    return output


def build_dataset(connection) -> tuple[list[dict], dict]:
    totals, totals_audit = make_dataset(assemble_events(load_rows(connection)))
    one_x_two = load_1x2(connection)
    accepted = []
    rejected = defaultdict(int)
    for row in totals:
        quote = one_x_two.get(str(row["event_id"]))
        if quote is None:
            rejected["MISSING_COMPLETE_1X2"] += 1
            continue
        row = dict(row)
        row["source_1x2"] = [quote["probabilities"][name] for name in OUTCOMES]
        row["odds_1x2"] = [quote["odds"][name] for name in OUTCOMES]
        if row["home_goals"] > row["away_goals"]:
            row["outcome_1x2"] = 0
        elif row["home_goals"] == row["away_goals"]:
            row["outcome_1x2"] = 1
        else:
            row["outcome_1x2"] = 2
        accepted.append(row)
    return accepted, {
        "totalsAudit": totals_audit,
        "completeMultiMarketEvents": len(accepted),
        "rejected": dict(sorted(rejected.items())),
    }


def raw_features(row: dict, market: str, variant: str) -> np.ndarray:
    league = [float(row["league"] == name) for name in LEAGUES]
    totals = [
        float(row["source_over_1_5"]),
        float(row["source_over_2_5"]),
        float(row["source_over_3_5"]),
        float(row["source_expected_goals_capped"]),
        float(row["round_expected_goals_delta"]),
        float(row["round_expected_goals_percentile"]),
    ]
    one_x_two = list(map(float, row["source_1x2"]))
    if variant == "GLOBAL":
        return np.empty(0)
    if variant == "LEAGUE":
        return np.asarray(league)
    if variant == "COMBINED":
        values = league + totals
        if market == "1X2":
            values += one_x_two
        return np.asarray(values)
    raise ValueError(f"Unknown variant: {variant}")


def design(rows: list[dict], market: str, variant: str, scaler=None):
    if variant == "GLOBAL":
        return np.ones((len(rows), 1)), {"mean": [], "scale": []}
    raw = np.vstack([raw_features(row, market, variant) for row in rows])
    if scaler is None:
        mean, scale = raw.mean(axis=0), raw.std(axis=0)
        scale[scale < 1e-9] = 1.0
        scaler = {"mean": mean.tolist(), "scale": scale.tolist()}
    z = (raw - np.asarray(scaler["mean"])) / np.asarray(scaler["scale"])
    return np.column_stack([np.ones(len(rows)), z]), scaler


def fit_binary(rows: list[dict], variant: str, penalty: float) -> dict:
    x, scaler = design(rows, "O1.5", variant)
    source = np.asarray([float(row["source_over_1_5"]) for row in rows])
    offset = logit(source)
    y = np.asarray([float(row["total_goals"] >= 2) for row in rows])

    def objective(beta):
        p = expit(offset + x @ beta)
        loss = -np.sum(y * np.log(np.clip(p, EPS, 1.0)) +
                       (1.0 - y) * np.log(np.clip(1.0 - p, EPS, 1.0)))
        loss += 0.5 * penalty * np.sum(beta * beta)
        return float(loss), x.T @ (p - y) + penalty * beta

    result = minimize(objective, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B",
                      options={"maxiter": 500, "ftol": 1e-12})
    if not result.success:
        raise RuntimeError(f"V6 O1.5 optimization failed: {result.message}")
    return {"market": "O1.5", "variant": variant, "penalty": penalty,
            "beta": result.x, "scaler": scaler}


def predict_binary(rows: list[dict], model: dict, cap: float) -> np.ndarray:
    source = np.asarray([float(row["source_over_1_5"]) for row in rows])
    x, _ = design(rows, "O1.5", model["variant"], model["scaler"])
    raw = expit(logit(source) + x @ model["beta"])
    return np.clip(source + np.clip(raw - source, -cap, cap), EPS, 1.0 - EPS)


def fit_multiclass(rows: list[dict], variant: str, penalty: float) -> dict:
    x, scaler = design(rows, "1X2", variant)
    source = np.clip(np.asarray([row["source_1x2"] for row in rows]), EPS, 1.0)
    offset = np.log(source)
    y = np.asarray([int(row["outcome_1x2"]) for row in rows])
    n, p, k = len(rows), x.shape[1], len(OUTCOMES)

    def objective(flat):
        beta = flat.reshape(k, p)
        probabilities = softmax(offset + x @ beta.T)
        loss = -np.log(np.clip(probabilities[np.arange(n), y], EPS, 1.0)).sum()
        loss += 0.5 * penalty * np.sum(beta * beta)
        residual = probabilities.copy()
        residual[np.arange(n), y] -= 1.0
        return float(loss), (residual.T @ x + penalty * beta).ravel()

    result = minimize(objective, np.zeros(k * p), jac=True, method="L-BFGS-B",
                      options={"maxiter": 500, "ftol": 1e-12})
    if not result.success:
        raise RuntimeError(f"V6 1X2 optimization failed: {result.message}")
    return {"market": "1X2", "variant": variant, "penalty": penalty,
            "beta": result.x.reshape(k, p), "scaler": scaler}


def predict_multiclass(rows: list[dict], model: dict, cap: float) -> np.ndarray:
    source = np.asarray([row["source_1x2"] for row in rows], dtype=float)
    x, _ = design(rows, "1X2", model["variant"], model["scaler"])
    raw = softmax(np.log(np.clip(source, EPS, 1.0)) + x @ model["beta"].T)
    corrected = source + np.clip(raw - source, -cap, cap)
    corrected = np.clip(corrected, EPS, None)
    return corrected / corrected.sum(axis=1, keepdims=True)


def binary_score(rows: list[dict], probabilities: np.ndarray) -> dict:
    y = np.asarray([float(row["total_goals"] >= 2) for row in rows])
    source = np.asarray([float(row["source_over_1_5"]) for row in rows])
    def metrics(p):
        p = np.clip(p, EPS, 1.0 - EPS)
        return (-np.mean(y*np.log(p)+(1-y)*np.log(1-p)), np.mean((p-y)**2))
    champion, challenger = metrics(source), metrics(probabilities)
    return {"n": len(rows), "sourceLogLoss": float(champion[0]),
            "challengerLogLoss": float(challenger[0]), "sourceBrier": float(champion[1]),
            "challengerBrier": float(challenger[1]),
            "logLossGain": float(champion[0]-challenger[0]),
            "brierGain": float(champion[1]-challenger[1])}


def multiclass_score(rows: list[dict], probabilities: np.ndarray) -> dict:
    y = np.asarray([int(row["outcome_1x2"]) for row in rows])
    source = np.asarray([row["source_1x2"] for row in rows], dtype=float)
    eye = np.eye(len(OUTCOMES))[y]
    def metrics(p):
        ll = -np.log(np.clip(p[np.arange(len(rows)), y], EPS, 1.0)).mean()
        br = np.sum((p-eye)**2, axis=1).mean()
        return ll, br
    champion, challenger = metrics(source), metrics(probabilities)
    return {"n": len(rows), "sourceLogLoss": float(champion[0]),
            "challengerLogLoss": float(challenger[0]), "sourceBrier": float(champion[1]),
            "challengerBrier": float(challenger[1]),
            "logLossGain": float(champion[0]-challenger[0]),
            "brierGain": float(champion[1]-challenger[1])}


def temporal_train(rows: list[dict], test: list[dict]):
    cutoff = min(parse_utc(row["captured_at_utc"]) for row in test)
    training = [row for row in rows if
                parse_utc(row["captured_at_utc"]) < cutoff and
                parse_utc(row["kickoff_utc"]) < cutoff and
                max(parse_utc(row["observed_at_utc"]),
                    parse_utc(row["verified_at_utc"])) < cutoff]
    return training, cutoff


def inner_split(rows: list[dict]):
    groups = batch_groups(rows)
    validation_groups, count = [], 0
    target = max(100, round(len(rows) * 0.2))
    while groups and count < target:
        group = groups.pop()
        validation_groups.insert(0, group)
        count += len(group)
    validation = [row for group in validation_groups for row in group]
    training = [row for group in groups for row in group]
    if validation:
        training, _ = temporal_train(training, validation)
    return training, validation


def select_candidate(rows: list[dict], market: str, variants: tuple[str, ...]):
    training, validation = inner_split(rows)
    source = {"selected": "SOURCE_FALLBACK", "variant": None,
              "penalty": None, "cap": 0.0, "logLossGain": 0.0, "brierGain": 0.0}
    if len(training) < 300 or not validation:
        return source, {"status": "SOURCE_INSUFFICIENT_INNER_HISTORY", "candidates": []}
    candidates = []
    for variant in variants:
        for penalty in PENALTIES:
            model = (fit_binary(training, variant, penalty) if market == "O1.5"
                     else fit_multiclass(training, variant, penalty))
            for cap in CAPS:
                probabilities = (predict_binary(validation, model, cap) if market == "O1.5"
                                 else predict_multiclass(validation, model, cap))
                score = (binary_score(validation, probabilities) if market == "O1.5"
                         else multiclass_score(validation, probabilities))
                candidates.append({"selected": "MODEL", "variant": variant,
                    "penalty": penalty, "cap": cap,
                    "logLossGain": score["logLossGain"], "brierGain": score["brierGain"]})
    eligible = [item for item in candidates
                if item["logLossGain"] > 0 and item["brierGain"] > 0]
    choice = max(eligible, key=lambda item: (item["logLossGain"], item["brierGain"])) \
        if eligible else source
    return choice, {"status": "INNER_GROUPED_SOURCE_SELECTABLE",
                    "trainingRows": len(training), "validationRows": len(validation),
                    "candidates": candidates}


def batch_bootstrap(records: list[dict], replicates: int, seed: int = 20260919) -> dict:
    grouped = defaultdict(list)
    for record in records:
        grouped[record["batch"]].append(record)
    batches = sorted(grouped)
    rng = np.random.default_rng(seed)
    ll_gains, br_gains = [], []
    for _ in range(replicates):
        sample = [batches[index] for index in rng.integers(0, len(batches), len(batches))]
        rows = [record for batch in sample for record in grouped[batch]]
        ll_gains.append(float(np.mean([r["sourceLL"]-r["modelLL"] for r in rows])))
        br_gains.append(float(np.mean([r["sourceBR"]-r["modelBR"] for r in rows])))
    return {"unit": "SOURCE_BATCH", "replicates": replicates,
            "logLossGain95CI": np.quantile(ll_gains, [.025, .975]).tolist(),
            "brierGain95CI": np.quantile(br_gains, [.025, .975]).tolist(),
            "probabilityLogLossGainPositive": float(np.mean(np.asarray(ll_gains) > 0)),
            "probabilityBrierGainPositive": float(np.mean(np.asarray(br_gains) > 0))}


def records_for(rows: list[dict], probabilities: np.ndarray, market: str) -> list[dict]:
    output = []
    for index, row in enumerate(rows):
        if market == "O1.5":
            y = float(row["total_goals"] >= 2)
            source = float(row["source_over_1_5"])
            model = float(probabilities[index])
            source_ll = -(y*math.log(max(source, EPS))+(1-y)*math.log(max(1-source, EPS)))
            model_ll = -(y*math.log(max(model, EPS))+(1-y)*math.log(max(1-model, EPS)))
            source_br, model_br = (source-y)**2, (model-y)**2
        else:
            y = int(row["outcome_1x2"])
            source = np.asarray(row["source_1x2"], dtype=float)
            model = np.asarray(probabilities[index], dtype=float)
            eye = np.eye(3)[y]
            source_ll, model_ll = -math.log(max(source[y], EPS)), -math.log(max(model[y], EPS))
            source_br, model_br = float(np.sum((source-eye)**2)), float(np.sum((model-eye)**2))
        output.append({"event": row["event_id"], "batch": row["source_batch_id"],
                       "league": row["league"], "sourceLL": float(source_ll),
                       "modelLL": float(model_ll), "sourceBR": float(source_br),
                       "modelBR": float(model_br)})
    return output


def roi_diagnostic(rows: list[dict], probabilities: np.ndarray, market: str) -> dict:
    output = {}
    for threshold in (0.0, 0.01, 0.02, 0.03, 0.05):
        bets = []
        for index, row in enumerate(rows):
            if market == "O1.5":
                choices = [(float(probabilities[index]), float(row["over_odds_1_5"]),
                            row["total_goals"] >= 2),
                           (1.0-float(probabilities[index]), float(row["under_odds_1_5"]),
                            row["total_goals"] <= 1)]
            else:
                choices = [(float(probabilities[index][side]), float(row["odds_1x2"][side]),
                            int(row["outcome_1x2"]) == side) for side in range(3)]
            probability, odds, won = max(choices, key=lambda item: item[0]*item[1]-1.0)
            ev = probability*odds-1.0
            if ev >= threshold:
                bets.append((ev, odds-1.0 if won else -1.0))
        profit = sum(item[1] for item in bets)
        output[str(threshold)] = {"n": len(bets),
            "averageForecastEV": float(np.mean([item[0] for item in bets])) if bets else None,
            "profit": float(profit), "roi": float(profit/len(bets)) if bets else None}
    return output


def evaluate_market(folds, market: str, variants: tuple[str, ...], replicates: int) -> dict:
    fold_reports, records, evaluated_rows, predictions = [], [], [], []
    for number, (outer_train, test) in enumerate(folds, 1):
        training, cutoff = temporal_train(outer_train, test)
        choice, selection = select_candidate(training, market, variants)
        if choice["selected"] == "SOURCE_FALLBACK":
            probability = (np.asarray([row["source_over_1_5"] for row in test])
                           if market == "O1.5" else np.asarray([row["source_1x2"] for row in test]))
        else:
            model = (fit_binary(training, choice["variant"], choice["penalty"])
                     if market == "O1.5" else
                     fit_multiclass(training, choice["variant"], choice["penalty"]))
            probability = (predict_binary(test, model, choice["cap"])
                           if market == "O1.5" else predict_multiclass(test, model, choice["cap"]))
        score = binary_score(test, probability) if market == "O1.5" else multiclass_score(test, probability)
        fold_reports.append({"fold": number, "trainingRows": len(training), "testRows": len(test),
            "testInformationCutoff": cutoff.isoformat(), "choice": choice,
            "logLossGain": score["logLossGain"], "brierGain": score["brierGain"],
            "selection": selection})
        records.extend(records_for(test, probability, market))
        evaluated_rows.extend(test)
        predictions.append(probability)
    probability_matrix = np.concatenate(predictions) if market == "O1.5" else np.vstack(predictions)
    aggregate = (binary_score(evaluated_rows, probability_matrix) if market == "O1.5"
                 else multiclass_score(evaluated_rows, probability_matrix))
    leagues = {}
    for league in sorted({row["league"] for row in evaluated_rows}):
        indexes = [i for i, row in enumerate(evaluated_rows) if row["league"] == league]
        subset = [evaluated_rows[i] for i in indexes]
        subset_probability = probability_matrix[indexes]
        leagues[league] = (binary_score(subset, subset_probability) if market == "O1.5"
                           else multiclass_score(subset, subset_probability))
    uncertainty = batch_bootstrap(records, replicates)
    positive_folds = sum(item["logLossGain"] > 0 and item["brierGain"] > 0
                         for item in fold_reports)
    positive_leagues = sum(item["logLossGain"] > 0 and item["brierGain"] > 0
                           for item in leagues.values())
    gate = {"aggregateBothPositive": aggregate["logLossGain"] > 0 and aggregate["brierGain"] > 0,
            "positiveFoldsAtLeast4Of5": positive_folds >= 4,
            "positiveLeaguesAtLeast3Of5": positive_leagues >= 3,
            "batchBootstrapLowerBoundsPositive":
                uncertainty["logLossGain95CI"][0] > 0 and uncertainty["brierGain95CI"][0] > 0}
    gate["passesResearchGate"] = all(gate.values())
    return {"market": market, "folds": fold_reports, "aggregate": aggregate,
            "leagueMetrics": leagues, "batchBootstrap": uncertainty,
            "positiveFoldCount": positive_folds, "positiveLeagueCount": positive_leagues,
            "sourceFallbackCount": sum(item["choice"]["selected"] == "SOURCE_FALLBACK"
                                       for item in fold_reports),
            "roiObservationOnly": roi_diagnostic(evaluated_rows, probability_matrix, market),
            "researchGate": gate}


def run_tournament(rows: list[dict], minimum_training_rows=500,
                   requested_folds=5, replicates=2000) -> dict:
    rows = sorted(rows, key=lambda row: (parse_utc(row["kickoff_utc"]), row["event_id"]))
    add_context(rows)
    folds = make_outer_folds(rows, minimum_training_rows, requested_folds)
    if len(folds) != requested_folds:
        raise RuntimeError(f"Expected {requested_folds} folds, got {len(folds)}")
    for train, test in folds:
        if {row["source_batch_id"] for row in train} & {row["source_batch_id"] for row in test}:
            raise RuntimeError("Source-batch contamination in V6 outer fold")
    o15 = evaluate_market(folds, "O1.5", ("GLOBAL", "LEAGUE", "COMBINED"), replicates)
    one_x_two = evaluate_market(folds, "1X2", ("GLOBAL", "LEAGUE", "COMBINED"), replicates)
    winners = [item["market"] for item in (o15, one_x_two)
               if item["researchGate"]["passesResearchGate"]]
    return {"markets": {"O1.5": o15, "1X2": one_x_two},
            "researchGateWinners": winners,
            "freezeProspectiveModel": bool(winners)}


def load_policy() -> dict:
    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    required = {"lifecycle": "RESEARCH_ONLY", "authorization": "SHADOW_ONLY",
                "decisionAuthorization": "PASS_ONLY", "mainDatabaseAccess": "READ_ONLY",
                "automaticPromotion": False, "automaticStaking": False}
    for key, expected in required.items():
        if policy.get(key) != expected:
            raise RuntimeError(f"Unsafe V6 policy: {key}")
    return policy


def main() -> None:
    parser = argparse.ArgumentParser(description="VFA V6 leakage-safe multi-market research tournament")
    parser.add_argument("--minimum-training-rows", type=int, default=500)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--bootstrap-replicates", type=int, default=2000)
    args = parser.parse_args()
    policy = load_policy()
    connection = connect_main_read_only()
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
        if integrity != "ok" or foreign_keys:
            raise RuntimeError("Main database integrity failure")
        dataset, audit = build_dataset(connection)
    finally:
        connection.close()
    result = run_tournament(dataset, args.minimum_training_rows,
                            args.folds, args.bootstrap_replicates)
    report = {"reportVersion": "VFA_V6_MULTIMARKET_TOURNAMENT_1.0",
              "createdAtUtc": utc_now(), **policy,
              "mainDatabaseMode": "READ_ONLY_QUERY_ONLY", "mainDatabaseWrites": 0,
              "databaseIntegrity": "ok", "foreignKeyErrors": 0,
              "datasetAudit": audit, **result,
              "status": "V6_MULTIMARKET_RESEARCH_PASS"}
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("="*120)
    print("VFA V6 — LEAKAGE-SAFE MULTI-MARKET RESEARCH TOURNAMENT")
    print("="*120)
    print("Lifecycle / authority      : RESEARCH_ONLY / PASS_ONLY")
    print("Dataset / folds            :", len(dataset), "/", args.folds)
    print("Bootstrap unit             : SOURCE_BATCH")
    for name in ("O1.5", "1X2"):
        item = result["markets"][name]; score = item["aggregate"]; boot = item["batchBootstrap"]
        print("-"*120)
        print(f"{name:<5} LL_GAIN={score['logLossGain']:+.6f} BR_GAIN={score['brierGain']:+.6f} "
              f"FOLDS={item['positiveFoldCount']}/5 LEAGUES={item['positiveLeagueCount']}/5 "
              f"SOURCE_FALLBACKS={item['sourceFallbackCount']}/5 "
              f"LL_CI=[{boot['logLossGain95CI'][0]:+.6f},{boot['logLossGain95CI'][1]:+.6f}] "
              f"GATE={'PASS' if item['researchGate']['passesResearchGate'] else 'FAIL'}")
        print("  league gains:", {league: round(metrics["logLossGain"], 6)
                                   for league, metrics in item["leagueMetrics"].items()})
        print("  ROI observation:", {threshold: (row["n"], None if row["roi"] is None
                                        else round(row["roi"], 4))
                                      for threshold, row in item["roiObservationOnly"].items()})
    print("-"*120)
    print("Research gate winners      :", result["researchGateWinners"] or "NONE")
    print("Freeze prospective model   :", result["freezeProspectiveModel"])
    print("Decision authority         : PASS_ONLY")
    print("Main DB writes             : 0")
    print("Report                     :", REPORT_PATH.relative_to(ROOT))
    print("STATUS                     : V6_MULTIMARKET_RESEARCH_PASS")
    print("="*120)


if __name__ == "__main__":
    main()
