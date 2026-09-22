from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np

from intelligence.build_dataset_v4 import (
    POLICY_PATH, assemble_events, connect_main_read_only, load_policy, load_rows,
    make_dataset,
)
from intelligence.core import ROOT, canonical_json, parse_utc, sha256_text
from intelligence.lab_full_ladder_v4 import add_context
from intelligence.o15_tournament_v4 import fit, predict, select_penalty
from intelligence.v4_core import (
    FULL_TOTAL_LINES, expected_goals_from_buckets, goal_buckets_from_over_ladder,
)

MODEL_VERSION = "VFA_V4_O15_COMBINED_PROSPECTIVE_SHADOW_20260918"
SHADOW_DB = ROOT / "intelligence" / "shadow" / "vfa_intelligence_v4_shadow.sqlite"
SHADOW_SCHEMA = ROOT / "intelligence" / "shadow_schema_v4.sql"
ALGORITHM_PATH = ROOT / "intelligence" / "o15_tournament_v4.py"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024*1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_phase3_policy():
    policy = load_policy()
    phase3 = policy.get("developmentRules", {}).get("phase3ProspectiveShadow")
    if not phase3 or phase3.get("modelVersion") != MODEL_VERSION:
        raise RuntimeError("Missing or mismatched V4 Phase 3 policy")
    if policy["authorization"] != "SHADOW_ONLY" or policy["decisionAuthorization"] != "PASS_ONLY":
        raise RuntimeError("Unsafe V4 policy")
    return policy


def ensure_shadow_db():
    SHADOW_DB.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(SHADOW_DB)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(SHADOW_SCHEMA.read_text(encoding="utf-8"))
    expected = {
        "model_version": MODEL_VERSION,
        "policy_sha256": file_sha256(POLICY_PATH),
        "algorithm_sha256": file_sha256(ALGORITHM_PATH),
        "authorization": "SHADOW_ONLY",
        "decision_authorization": "PASS_ONLY",
    }
    existing = dict(connection.execute("SELECT key,value FROM v4_metadata"))
    if existing and any(existing.get(k) != v for k, v in expected.items()):
        raise RuntimeError("V4 shadow metadata mismatch")
    for key, value in expected.items():
        connection.execute("INSERT OR IGNORE INTO v4_metadata(key,value) VALUES(?,?)", (key,value))
    connection.commit()
    return connection


def load_available_training(cutoff_utc, excluded_batch_id):
    connection = connect_main_read_only()
    try:
        dataset, audit = make_dataset(assemble_events(load_rows(connection)))
    finally:
        connection.close()
    cutoff = parse_utc(cutoff_utc)
    training = []
    for row in dataset:
        available = max(parse_utc(row["observed_at_utc"]), parse_utc(row["verified_at_utc"]))
        if row["source_batch_id"] == excluded_batch_id:
            continue
        if available >= cutoff or parse_utc(row["captured_at_utc"]) >= cutoff:
            continue
        training.append(row)
    add_context(training)
    return training, audit


def targets_to_rows(targets):
    rows = []
    for target in targets:
        over = {}
        for line in FULL_TOTAL_LINES:
            code = int(round(line*10))
            fields = (f"p_o{code:02d}", f"p_u{code:02d}", f"odds_o{code:02d}", f"odds_u{code:02d}")
            if any(target.get(field) is None for field in fields):
                raise RuntimeError(f"Incomplete V4 target ladder: {target['event_id']} line={line}")
            over[line] = float(target[fields[0]])
            if abs(over[line] + float(target[fields[1]]) - 1.0) > 1e-6:
                raise RuntimeError(f"Unnormalized V4 target ladder: {target['event_id']}")
        buckets = goal_buckets_from_over_ladder(over)
        row = {
            "event_id": target["event_id"], "freeze_id": target["freeze_id"],
            "source_batch_id": target["source_batch_id"], "captured_at_utc": target["captured_at_utc"],
            "kickoff_utc": target["kickoff_utc"], "league_key": target["league_key"],
            "league": target["league"], "home_team": target["home"], "away_team": target["away"],
            "source_expected_goals_capped": expected_goals_from_buckets(buckets),
        }
        for line in FULL_TOTAL_LINES:
            token = str(line).replace(".", "_"); code = int(round(line*10))
            row[f"source_over_{token}"] = over[line]
            row[f"source_under_{token}"] = float(target[f"p_u{code:02d}"])
            row[f"over_odds_{token}"] = float(target[f"odds_o{code:02d}"])
            row[f"under_odds_{token}"] = float(target[f"odds_u{code:02d}"])
        for name, value in buckets.items():
            row[f"source_p_total_{name.replace('+','_plus')}"] = value
        rows.append(row)
    add_context(rows)
    return rows


def fit_prospective(training):
    if len(training) < 500:
        raise RuntimeError(f"Insufficient V4 Phase 3 training rows: {len(training)} < 500")
    penalty, selection = select_penalty(training, "COMBINED")
    model = fit(training, "COMBINED", penalty)
    return model, selection


def evidence_hash(row, probability, model, policy_sha, algorithm_sha):
    payload = {
        "eventId": row["event_id"], "freezeId": row["freeze_id"],
        "sourceBatchId": row["source_batch_id"], "modelVersion": MODEL_VERSION,
        "policySha256": policy_sha, "algorithmSha256": algorithm_sha,
        "trainingRows": model["training_n"], "penalty": model["penalty"],
        "sourceO15": row["source_over_1_5"], "modelO15": float(probability),
    }
    return sha256_text(canonical_json(payload))


def frozen_model(training):
    model, selection = fit_prospective(training)
    model["training_n"] = len(training)
    return model, selection


def predict_rows(rows, model):
    return predict(rows, model)
