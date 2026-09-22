from __future__ import annotations

import hashlib, json, sqlite3
from pathlib import Path
import numpy as np

from intelligence.build_dataset_v4 import assemble_events, connect_main_read_only, load_rows, make_dataset
from intelligence.core import ROOT, parse_utc
from intelligence.lab_full_ladder_v4 import add_context, batch_groups
from intelligence.v4_shadow_core import targets_to_rows
from intelligence.v5_champion_tournament import fit, predict, gains

MODEL_VERSION="VFA_V5_1_GLOBAL_STABILITY_GATE_SHADOW_20260918"
POLICY_PATH=ROOT/"intelligence"/"models"/"vfa_intelligence_v5_research_policy.json"
SHADOW_DB=ROOT/"intelligence"/"shadow"/"vfa_intelligence_v5_1_shadow.sqlite"
SHADOW_SCHEMA=ROOT/"intelligence"/"shadow_schema_v5_1.sql"
ALGORITHM_PATH=Path(__file__)
PENALTIES=(100.0,300.0,1000.0,3000.0,10000.0)
CAPS=(0.0025,0.005)
MIN_LL_GAIN=.00015
MIN_BR_GAIN=.00005

def file_sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()

def load_policy():
    policy=json.loads(POLICY_PATH.read_text(encoding="utf-8")); phase=policy.get("phase2ProspectiveShadow",{})
    if phase.get("modelVersion")!=MODEL_VERSION: raise RuntimeError("Missing or mismatched V5.1 policy")
    if policy.get("decisionAuthorization")!="PASS_ONLY" or phase.get("authorizedAction")!="PASS":
        raise RuntimeError("Unsafe V5.1 policy")
    return policy

def ensure_shadow_db():
    SHADOW_DB.parent.mkdir(parents=True,exist_ok=True); c=sqlite3.connect(SHADOW_DB); c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON"); c.executescript(SHADOW_SCHEMA.read_text(encoding="utf-8"))
    expected={"model_version":MODEL_VERSION,"policy_sha256":file_sha256(POLICY_PATH),
              "algorithm_sha256":file_sha256(ALGORITHM_PATH),"authorization":"SHADOW_ONLY",
              "decision_authorization":"PASS_ONLY"}
    existing=dict(c.execute("SELECT key,value FROM v5_metadata"))
    if existing and any(existing.get(k)!=v for k,v in expected.items()): raise RuntimeError("V5.1 metadata mismatch")
    for k,v in expected.items(): c.execute("INSERT OR IGNORE INTO v5_metadata VALUES(?,?)",(k,v))
    c.commit(); return c

def load_available_training(cutoff_utc,excluded_batch_id):
    c=connect_main_read_only()
    try: dataset,audit=make_dataset(assemble_events(load_rows(c)))
    finally: c.close()
    cutoff=parse_utc(cutoff_utc); output=[]
    for row in dataset:
        available=max(parse_utc(row["observed_at_utc"]),parse_utc(row["verified_at_utc"]))
        if row["source_batch_id"]==excluded_batch_id or available>=cutoff or parse_utc(row["captured_at_utc"])>=cutoff: continue
        output.append(row)
    add_context(output); return output,audit

def two_recent_blocks(rows,target=75):
    groups=batch_groups(rows); blocks=[]
    for _ in range(2):
        selected=[]; n=0
        while groups and n<target:
            g=groups.pop(); selected.insert(0,g); n+=len(g)
        blocks.insert(0,[r for g in selected for r in g])
    return [r for g in groups for r in g],blocks[0],blocks[1]

def stable_selection(rows):
    base,first,second=two_recent_blocks(rows)
    fallback={"selected":"SOURCE_FALLBACK","variant":None,"penalty":None,"cap":0.0}
    if len(base)<250 or not first or not second:
        return fallback,{"status":"SOURCE_INSUFFICIENT_STABILITY_HISTORY"}
    candidates=[]
    for penalty in PENALTIES:
        first_result=gains(first,predict(first,fit(base,"GLOBAL",penalty),.005))
        expanded=base+first
        for cap in CAPS:
            first_result=gains(first,predict(first,fit(base,"GLOBAL",penalty),cap))
            second_result=gains(second,predict(second,fit(expanded,"GLOBAL",penalty),cap))
            combined_rows=first+second
            combined_p=np.concatenate([predict(first,fit(base,"GLOBAL",penalty),cap),
                                       predict(second,fit(expanded,"GLOBAL",penalty),cap)])
            combined=gains(combined_rows,combined_p)
            candidates.append({"selected":"GLOBAL_CORRECTION","variant":"GLOBAL","penalty":penalty,"cap":cap,
              "firstLogLossGain":first_result["logLossGain"],"firstBrierGain":first_result["brierGain"],
              "secondLogLossGain":second_result["logLossGain"],"secondBrierGain":second_result["brierGain"],
              "combinedLogLossGain":combined["logLossGain"],"combinedBrierGain":combined["brierGain"]})
    eligible=[x for x in candidates if x["firstLogLossGain"]>=0 and x["firstBrierGain"]>=0 and
              x["secondLogLossGain"]>=0 and x["secondBrierGain"]>=0 and
              x["combinedLogLossGain"]>=MIN_LL_GAIN and x["combinedBrierGain"]>=MIN_BR_GAIN]
    choice=max(eligible,key=lambda x:(x["combinedLogLossGain"],x["combinedBrierGain"])) if eligible else fallback
    return choice,{"status":"TWO_BLOCK_STABILITY_SELECTION","baseRows":len(base),"firstRows":len(first),
                   "secondRows":len(second),"thresholds":{"logLossGain":MIN_LL_GAIN,"brierGain":MIN_BR_GAIN},
                   "candidates":candidates}

def frozen_model(rows):
    if len(rows)<500: raise RuntimeError(f"Insufficient V5.1 training rows: {len(rows)} < 500")
    choice,audit=stable_selection(rows)
    model=fit(rows,"GLOBAL",choice["penalty"]) if choice["selected"]=="GLOBAL_CORRECTION" else None
    return model,choice,audit

def predict_rows(rows,model,choice):
    if model is None: return np.asarray([float(r["source_over_1_5"]) for r in rows])
    return predict(rows,model,choice["cap"])
