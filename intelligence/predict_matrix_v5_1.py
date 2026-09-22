from __future__ import annotations
import argparse
from intelligence.core import latest_eligible_source_batch,batch_prediction_targets,utc_now,sha256_text,canonical_json
from intelligence.v5_stability_core import *

def main():
    p=argparse.ArgumentParser();p.add_argument("--latest",action="store_true");p.add_argument("--source-file");p.add_argument("--self-test",action="store_true");a=p.parse_args()
    load_policy();created=utc_now()
    if a.self_test:
        training,_=load_available_training(created,"__SELF_TEST__");model,choice,audit=frozen_model(training)
        print("VFA V5.1 — READ-ONLY SELF-TEST");print("Training rows    :",len(training));print("Selection mode   :",choice["selected"])
        print("Correction cap   :",choice["cap"]);print("Main DB writes   : 0");print("Shadow DB writes : 0");print("STATUS           : V5_1_SELF_TEST_PASS");return
    if not a.latest and not a.source_file:p.error("Use --latest, --source-file or --self-test")
    batch=latest_eligible_source_batch(a.source_file)
    if not batch:raise RuntimeError("No matching committed prematch batch found")
    targets=batch_prediction_targets(batch["batch_id"])
    if not targets:print("STATUS: NO_ELIGIBLE_V5_1_TARGETS");return
    rows=targets_to_rows(targets);training,_=load_available_training(created,batch["batch_id"]);model,choice,audit=frozen_model(training)
    probabilities=predict_rows(rows,model,choice);policy_sha=file_sha256(POLICY_PATH);algo_sha=file_sha256(ALGORITHM_PATH)
    run_uuid="VFA_V5_1_RUN::"+sha256_text(batch["batch_id"]+MODEL_VERSION)[:32];c=ensure_shadow_db()
    try:
        if c.execute("SELECT 1 FROM v5_runs WHERE source_batch_id=? AND model_version=?",(batch["batch_id"],MODEL_VERSION)).fetchone():
            print("STATUS: V5_1_RESTART_SAFE_NOOP");return
        c.execute("BEGIN IMMEDIATE");cur=c.execute("""INSERT INTO v5_runs(run_uuid,created_at_utc,information_cutoff_utc,source_batch_id,model_version,
          policy_sha256,algorithm_sha256,training_row_count,selection_mode,selected_penalty,correction_cap,selection_audit_json,event_count,authorization)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(run_uuid,created,created,batch["batch_id"],MODEL_VERSION,policy_sha,algo_sha,len(training),
          choice["selected"],choice.get("penalty"),choice["cap"],canonical_json(audit),len(rows),"SHADOW_ONLY"));rid=cur.lastrowid
        for row,prob in zip(rows,probabilities):
            puid="VFA_V5_1_PRED::"+sha256_text(row["event_id"]+row["freeze_id"]+MODEL_VERSION)[:32]
            c.execute("""INSERT INTO v5_predictions(run_id,prediction_uuid,created_at_utc,information_cutoff_utc,event_id,freeze_id,source_batch_id,
              model_version,league,kickoff_utc,home_team,away_team,selection_mode,source_o15,model_o15,correction,over_odds,under_odds,result_known_at_prediction,action)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(rid,puid,created,created,row["event_id"],row["freeze_id"],row["source_batch_id"],MODEL_VERSION,
              row["league"],row["kickoff_utc"],row["home_team"],row["away_team"],choice["selected"],row["source_over_1_5"],float(prob),
              float(prob)-row["source_over_1_5"],row["over_odds_1_5"],row["under_odds_1_5"],0,"PASS"))
        c.commit()
    except Exception:c.rollback();raise
    finally:c.close()
    print("="*112);print("VFA V5.1 — PROSPECTIVE SHADOW");print("="*112);print("Source file       :",batch["source_filename"])
    print("Eligible targets  :",len(rows));print("Training rows     :",len(training));print("Selection mode    :",choice["selected"])
    print("Penalty / cap     :",choice.get("penalty"),"/",choice["cap"]);print("Main DB writes    : 0");print("Decision authority: PASS_ONLY")
    print("STATUS            : V5_1_SHADOW_PREDICTIONS_FROZEN");print("="*112)
if __name__=="__main__":main()
