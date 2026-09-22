from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

from intelligence.core import (
    batch_prediction_targets, canonical_json, latest_eligible_source_batch,
    sha256_text, utc_now,
)
from intelligence.v3_core import ev_bin
from intelligence.v4_shadow_core import (
    ALGORITHM_PATH, MODEL_VERSION, POLICY_PATH, ensure_shadow_db, evidence_hash,
    file_sha256, frozen_model, load_available_training, load_phase3_policy,
    predict_rows, targets_to_rows,
)


def main():
    parser = argparse.ArgumentParser(description="Freeze VFA V4 prospective O1.5 shadow predictions")
    parser.add_argument("--latest", action="store_true")
    parser.add_argument("--source-file")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    load_phase3_policy()
    created = utc_now()

    if args.self_test:
        training, _ = load_available_training(created, "__SELF_TEST_EXCLUSION__")
        model, selection = frozen_model(training)
        print("="*108); print("VFA V4 PHASE 3 — READ-ONLY MODEL SELF-TEST"); print("="*108)
        print("Training rows     :", len(training)); print("Feature count     :", len(model["beta"]))
        print("Selected penalty  :", model["penalty"]); print("Iterations        :", model["iterations"])
        print("Selection status  :", selection["status"]); print("Main DB writes    : 0")
        print("Shadow DB writes  : 0"); print("STATUS            : V4_PHASE3_SELF_TEST_PASS"); print("="*108)
        return

    if not args.latest and not args.source_file:
        parser.error("Use --latest, --source-file or --self-test")
    batch = latest_eligible_source_batch(args.source_file)
    if not batch:
        raise RuntimeError("No matching committed prematch batch found")
    targets = batch_prediction_targets(batch["batch_id"])
    if not targets:
        print("No still-prekickoff, result-unknown fixtures in selected source batch.")
        print("Main DB writes: 0\nShadow DB writes: 0\nSTATUS: NO_ELIGIBLE_V4_TARGETS")
        return
    rows = targets_to_rows(targets)
    training, audit = load_available_training(created, batch["batch_id"])
    if any(row["source_batch_id"] == batch["batch_id"] for row in training):
        raise RuntimeError("V4 target batch contaminated training")
    model, selection = frozen_model(training)
    probabilities = predict_rows(rows, model)
    policy_sha, algorithm_sha = file_sha256(POLICY_PATH), file_sha256(ALGORITHM_PATH)
    prepared = []
    for row, probability in zip(rows, probabilities):
        choices = [
            ("O1.5", float(probability), row["over_odds_1_5"]),
            ("U1.5", 1.0-float(probability), row["under_odds_1_5"]),
        ]
        outcome, candidate_p, odds = max(choices, key=lambda x: x[1]*x[2]-1)
        prepared.append({"row": row, "probability": float(probability),
                         "candidate_outcome": outcome, "candidate_probability": candidate_p,
                         "candidate_odds": odds, "candidate_ev": candidate_p*odds-1})
    ranked = sorted(prepared, key=lambda item: (-item["candidate_ev"], item["row"]["event_id"]))
    ranks = {item["row"]["event_id"]: i for i, item in enumerate(ranked, 1)}
    run_uuid = "VFA_V4_RUN::" + sha256_text("\x1f".join([batch["batch_id"], MODEL_VERSION]))[:32]
    shadow = ensure_shadow_db()
    try:
        existing = shadow.execute("SELECT run_id FROM v4_runs WHERE source_batch_id=? AND model_version=?",
                                  (batch["batch_id"], MODEL_VERSION)).fetchone()
        if existing:
            print("V4 source batch already frozen safely:", batch["batch_id"])
            print("Main DB writes: 0\nShadow DB writes: 0\nSTATUS: V4_RESTART_SAFE_NOOP")
            return
        shadow.execute("BEGIN IMMEDIATE")
        cursor = shadow.execute("""
            INSERT INTO v4_runs(run_uuid,created_at_utc,information_cutoff_utc,source_batch_id,
              model_version,policy_sha256,algorithm_sha256,training_row_count,selected_penalty,
              feature_variant,scaler_json,coefficients_json,penalty_selection_json,event_count,authorization)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (run_uuid,created,created,batch["batch_id"],MODEL_VERSION,policy_sha,algorithm_sha,
              len(training),model["penalty"],"COMBINED",canonical_json(model["scaler"]),
              canonical_json([float(x) for x in model["beta"]]),canonical_json(selection),len(rows),"SHADOW_ONLY"))
        run_id = cursor.lastrowid
        for item in prepared:
            row = item["row"]
            prediction_uuid = "VFA_V4_PRED::" + sha256_text("\x1f".join([
                row["event_id"], row["freeze_id"], MODEL_VERSION]))[:32]
            digest = evidence_hash(row,item["probability"],model,policy_sha,algorithm_sha)
            shadow.execute("""
                INSERT INTO v4_predictions(run_id,prediction_uuid,created_at_utc,information_cutoff_utc,
                  event_id,freeze_id,source_batch_id,model_version,league,kickoff_utc,home_team,away_team,
                  source_o15,model_o15,over_odds,under_odds,candidate_outcome,candidate_probability,
                  candidate_odds,candidate_ev,candidate_rank,evidence_sha256,result_known_at_prediction,action)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (run_id,prediction_uuid,created,created,row["event_id"],row["freeze_id"],row["source_batch_id"],
                  MODEL_VERSION,row["league"],row["kickoff_utc"],row["home_team"],row["away_team"],row["source_over_1_5"],
                  item["probability"],row["over_odds_1_5"],row["under_odds_1_5"],item["candidate_outcome"],
                  item["candidate_probability"],item["candidate_odds"],item["candidate_ev"],ranks[row["event_id"]],
                  digest,0,"PASS"))
        shadow.commit()
    except Exception:
        shadow.rollback(); raise
    finally:
        shadow.close()
    print("="*124); print("VFA V4 PHASE 3 — PROSPECTIVE O1.5 SHADOW"); print("="*124)
    print("Source file       :", batch["source_filename"]); print("Eligible targets  :", len(rows))
    print("Training rows     :", len(training)); print("Selected penalty  :", model["penalty"])
    print("Authorization     : SHADOW_ONLY"); print("Decision authority: PASS_ONLY"); print("-"*124)
    for item in sorted(prepared, key=lambda x: ranks[x["row"]["event_id"]]):
        row=item["row"]
        print(f"{ranks[row['event_id']]:3d} {row['league']:<9} {row['home_team']}-{row['away_team']} "
              f"SRC={row['source_over_1_5']:.3f} V4={item['probability']:.3f} "
              f"CAND={item['candidate_outcome']} @{item['candidate_odds']:.2f} "
              f"EV={item['candidate_ev']:+.3f} BIN={ev_bin(item['candidate_ev'])} ACTION=PASS")
    print("-"*124); print("Main DB writes    : 0"); print("STATUS            : V4_PHASE3_SHADOW_PREDICTIONS_FROZEN"); print("="*124)


if __name__ == "__main__":
    main()
