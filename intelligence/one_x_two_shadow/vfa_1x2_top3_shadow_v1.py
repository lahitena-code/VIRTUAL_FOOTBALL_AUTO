#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SOURCE_DB = ROOT / "research" / "one_x_two_capture_v2" / "vfa_1x2_capture_hbv1_v2.sqlite"
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
MODEL_DIR = ROOT / "intelligence" / "one_x_two_shadow" / "model"
MODEL_PATH = MODEL_DIR / "vfa_1x2_market_cal_v1.json"
FREEZE_DIR = ROOT / "intelligence" / "one_x_two_shadow" / "freezes"
REPORT_DIR = ROOT / "reports" / "one_x_two_shadow"
LATEST_REPORT = REPORT_DIR / "latest_top3.txt"

MODEL_VERSION = "VFA_1X2_TOP3_SHADOW_V1"
CALIBRATOR_VERSION = "VFA_1X2_MARKET_CAL_V1"
POLICY = "ALL_LEAGUE_TOP3_WHOLE_BATCH_FIXED_MARKET_CAL_V1"
SOURCE_FEATURE_VERSION = "1X2_CAPTURE_HBV1_V2"
SOURCE_CUTOFF_RULE = "RESULT_OBSERVED_AT_BEFORE_SPORTYBET_CAPTURE"
C_VALUE = 0.10
CLASS_ORDER = ["HOME", "DRAW", "AWAY"]
GERMANY = "sv:category:202120004"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SOURCE = "SPORTYBET_BROWSER_PCUPCOMINGEVENTS"
EXPECTED_COLLECTOR = "SPORTYBET_PREMATCH_BROWSER_V1"

from ingestion.prematch.preflight_legacy_prematch_import import (
    APPROVED,
    canonical_json,
    ms_to_dt,
    parse_iso,
    parse_markets,
    sha256_file,
)

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

def softmax(z: np.ndarray) -> np.ndarray:
    z = z - np.max(z)
    e = np.exp(z)
    return e / np.sum(e)

def market_features(p: list[float]) -> np.ndarray:
    ph, pd, pa = p
    return np.array([
        math.log(max(ph, 1e-12) / max(pd, 1e-12)),
        math.log(max(pa, 1e-12) / max(pd, 1e-12)),
    ], dtype=float)

def load_training_rows():
    con = sqlite3.connect(f"file:{SOURCE_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        meta = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM meta")}
        if meta.get("feature_version") != SOURCE_FEATURE_VERSION:
            raise RuntimeError(f"wrong feature_version: {meta.get('feature_version')}")
        if meta.get("cutoff_rule") != SOURCE_CUTOFF_RULE:
            raise RuntimeError(f"wrong cutoff_rule: {meta.get('cutoff_rule')}")
        rows = con.execute("""
            SELECT event_id,home_prob,draw_prob,away_prob,actual_outcome
            FROM capture_features
            ORDER BY captured_at_utc,kickoff_utc,event_id
        """).fetchall()
    finally:
        con.close()
    if len(rows) != 2755:
        raise RuntimeError(f"expected 2755 frozen research rows, found {len(rows)}")
    return rows, meta

def train() -> int:
    rows, meta = load_training_rows()
    X, y = [], []
    for r in rows:
        probs = [float(r["home_prob"]), float(r["draw_prob"]), float(r["away_prob"])]
        X.append(market_features(probs))
        y.append(CLASS_ORDER.index(r["actual_outcome"]))
    X = np.vstack(X)
    y = np.array(y, dtype=int)

    scaler = StandardScaler()
    Xs = scaler.fit_transform(X)
    clf = LogisticRegression(
        C=C_VALUE,
        penalty="l2",
        solver="lbfgs",
        multi_class="multinomial",
        max_iter=5000,
        random_state=0,
    )
    clf.fit(Xs, y)

    if list(map(int, clf.classes_)) != [0, 1, 2]:
        raise RuntimeError(f"unexpected class order: {clf.classes_.tolist()}")

    dataset_sha = sha256_file(SOURCE_DB)
    artifact = {
        "project": EXPECTED_PROJECT,
        "modelVersion": MODEL_VERSION,
        "calibratorVersion": CALIBRATOR_VERSION,
        "policy": POLICY,
        "authorization": "SHADOW_ONLY_PASS_ONLY",
        "stakingEnabled": False,
        "mainDbWrites": 0,
        "trainedAtUTC": utc_now(),
        "sourceDataset": str(SOURCE_DB),
        "sourceDatasetSha256": dataset_sha,
        "sourceFeatureVersion": meta.get("feature_version"),
        "sourceCutoffRule": meta.get("cutoff_rule"),
        "trainingRows": len(rows),
        "C": C_VALUE,
        "featureNames": ["book_log_home_vs_draw", "book_log_away_vs_draw"],
        "classOrder": CLASS_ORDER,
        "scalerMean": scaler.mean_.tolist(),
        "scalerScale": scaler.scale_.tolist(),
        "coef": clf.coef_.tolist(),
        "intercept": clf.intercept_.tolist(),
        "selectionRule": {
            "scope": "WHOLE_SOURCE_BATCH",
            "rankBy": "MAX_MARKET_CAL_PROB_DESC",
            "tieBreak": "EVENT_ID_ASC",
            "topK": 3,
            "outcomeFilter": None,
            "leagueFilter": None,
            "oddsFilter": None,
            "confidenceThreshold": None,
        },
        "germanyDiagnostic": {
            "leagueKey": GERMANY,
            "role": "POST_HOC_COMPONENT_ONLY_NOT_A_SELECTION_FILTER",
        },
    }
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write(MODEL_PATH, json.dumps(artifact, indent=2, sort_keys=True) + "\n")
    art_sha = sha256_file(MODEL_PATH)

    print("=" * 110)
    print("VFA — 1X2 TOP3 SHADOW V1 — FROZEN CALIBRATOR")
    print("=" * 110)
    print("MODEL          :", MODEL_VERSION)
    print("CALIBRATOR     :", CALIBRATOR_VERSION)
    print("TRAINING ROWS  :", len(rows))
    print("C              :", C_VALUE)
    print("DATASET SHA256 :", dataset_sha)
    print("ARTIFACT SHA256:", art_sha)
    print("STAKING        : DISABLED")
    print("MAIN DB WRITES : 0")
    print("STATUS         : MODEL_FREEZE_PASS")
    return 0

def load_model() -> dict:
    if not MODEL_PATH.exists():
        raise RuntimeError("frozen model artifact missing; run ./vfa_1x2_shadow train first")
    m = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    if m.get("modelVersion") != MODEL_VERSION or m.get("policy") != POLICY:
        raise RuntimeError("model artifact identity mismatch")
    return m

def calibrated_probs(m: dict, book_probs: list[float]) -> list[float]:
    x = market_features(book_probs)
    mean = np.array(m["scalerMean"], dtype=float)
    scale = np.array(m["scalerScale"], dtype=float)
    coef = np.array(m["coef"], dtype=float)
    intercept = np.array(m["intercept"], dtype=float)
    xs = (x - mean) / scale
    return softmax(coef @ xs + intercept).tolist()

def extract_events(path: Path) -> tuple[dict, list[dict]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("project") != EXPECTED_PROJECT:
        raise RuntimeError("project identity mismatch")
    if payload.get("source") != EXPECTED_SOURCE:
        raise RuntimeError("source identity mismatch")
    if payload.get("collectorVersion") != EXPECTED_COLLECTOR:
        raise RuntimeError("collector identity mismatch")
    captured = parse_iso(payload.get("capturedAtUTC"))
    if captured is None:
        raise RuntimeError("missing/invalid capturedAtUTC")
    events = payload.get("canonicalEvents")
    if not isinstance(events, list) or not events:
        raise RuntimeError("canonicalEvents missing/empty")

    out = []
    for item in events:
        if not isinstance(item, dict):
            continue
        event = item.get("event")
        if not isinstance(event, dict):
            continue
        eid = event.get("eventId")
        if not isinstance(eid, str):
            continue
        sport = event.get("sport") or {}
        category = sport.get("category") or {}
        league = category.get("id")
        if league not in APPROVED:
            continue
        kickoff = ms_to_dt(event.get("estimateStartTime"))
        if kickoff is None or captured >= kickoff:
            continue
        parsed = parse_markets(event)
        q = [x for x in parsed.get("quotes", []) if x.get("market_code") == "1X2"]
        by = {x["outcome_code"]: x for x in q if x.get("outcome_code") in CLASS_ORDER}
        if set(by) != set(CLASS_ORDER):
            continue
        odds = [float(by[c]["odds_decimal"]) for c in CLASS_ORDER]
        inv = [1.0 / x for x in odds]
        z = sum(inv)
        probs = [x / z for x in inv]
        out.append({
            "eventId": eid,
            "leagueKey": league,
            "leagueName": APPROVED[league],
            "kickoffUTC": kickoff.isoformat().replace("+00:00", "Z"),
            "home": event.get("homeTeamName"),
            "away": event.get("awayTeamName"),
            "odds": dict(zip(CLASS_ORDER, odds)),
            "bookProb": dict(zip(CLASS_ORDER, probs)),
        })
    return payload, out

def prior_freezes() -> list[dict]:
    ans = []
    if not FREEZE_DIR.exists():
        return ans
    for p in sorted(FREEZE_DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("modelVersion") == MODEL_VERSION:
                ans.append(d)
        except Exception:
            pass
    return ans

def freeze(source_name: str) -> int:
    path = PREMATCH_DIR / Path(source_name).name
    if not path.exists():
        raise RuntimeError(f"missing source file: {path}")
    model = load_model()
    payload, events = extract_events(path)
    if len(events) < 3:
        raise RuntimeError(f"need >=3 complete pre-kickoff 1X2 events; found {len(events)}")

    capture_dt = parse_iso(payload["capturedAtUTC"])
    earliest = min(parse_iso(x["kickoffUTC"]) for x in events)
    now = datetime.now(timezone.utc)
    if now >= earliest:
        raise RuntimeError("refused: prospective freeze attempted at/after earliest kickoff")

    event_ids = sorted(x["eventId"] for x in events)
    event_set_sha = sha256_text(canonical_json(event_ids))
    source_sha = sha256_file(path)

    for old in prior_freezes():
        if old.get("eventSetSha256") == event_set_sha:
            print("STATUS         : DUPLICATE_EVENT_SET_IGNORED")
            return 0
        old_ids = set(old.get("eligibleEventIds") or [])
        new_ids = set(event_ids)
        old_cap = parse_iso(old.get("sourceCapturedAtUTC"))
        if old_ids and old_cap and abs((capture_dt - old_cap).total_seconds()) <= 2.0:
            if new_ids.issubset(old_ids):
                print("STATUS         : NEAR_SIMULTANEOUS_SUBSET_IGNORED")
                return 0

    for e in events:
        cp = calibrated_probs(model, [e["bookProb"][c] for c in CLASS_ORDER])
        e["calProb"] = dict(zip(CLASS_ORDER, cp))
        i = int(np.argmax(cp))
        e["selectedOutcome"] = CLASS_ORDER[i]
        e["confidence"] = float(cp[i])
        e["selectedOdds"] = float(e["odds"][CLASS_ORDER[i]])

    ranked = sorted(events, key=lambda e: (-e["confidence"], e["eventId"]))
    picks = []
    for rank, e in enumerate(ranked[:3], start=1):
        p = dict(e)
        p["rank"] = rank
        p["germanyComponent"] = e["leagueKey"] == GERMANY
        picks.append(p)

    freeze_id = "VFA_1X2_TOP3::" + sha256_text(source_sha + event_set_sha)[:32]
    record = {
        "project": EXPECTED_PROJECT,
        "modelVersion": MODEL_VERSION,
        "calibratorVersion": CALIBRATOR_VERSION,
        "policy": POLICY,
        "authorization": "SHADOW_ONLY_PASS_ONLY",
        "stakingEnabled": False,
        "mainDbWrites": 0,
        "freezeId": freeze_id,
        "frozenAtUTC": utc_now(),
        "sourceFilename": path.name,
        "sourceSha256": source_sha,
        "sourceBatchDeclared": payload.get("batchId"),
        "sourceCapturedAtUTC": payload.get("capturedAtUTC"),
        "earliestKickoffUTC": earliest.isoformat().replace("+00:00", "Z"),
        "eventSetSha256": event_set_sha,
        "eligibleEventCount": len(events),
        "eligibleEventIds": event_ids,
        "modelArtifactSha256": sha256_file(MODEL_PATH),
        "top3": picks,
        "germanyTracking": "COMPONENT_OF_ALL_LEAGUE_TOP3_ONLY",
    }

    FREEZE_DIR.mkdir(parents=True, exist_ok=True)
    out = FREEZE_DIR / f"{freeze_id.replace('::','_')}.json"
    if out.exists():
        raise RuntimeError(f"immutable freeze already exists: {out.name}")
    atomic_write(out, json.dumps(record, indent=2, sort_keys=True) + "\n")

    lines = [
        "=" * 126,
        "VFA — 1X2 TOP3 SHADOW V1 — PROSPECTIVE FREEZE",
        "=" * 126,
        f"SOURCE         : {path.name}",
        f"CAPTURED       : {payload.get('capturedAtUTC')}",
        f"EARLIEST KO    : {record['earliestKickoffUTC']}",
        f"ELIGIBLE       : {len(events)}",
        f"EVENT SET SHA  : {event_set_sha}",
        f"MODEL ART SHA  : {record['modelArtifactSha256']}",
        "-" * 126,
    ]
    for p in picks:
        lines.append(
            f"RANK {p['rank']} | {p['leagueName']:<8} | {p['home']}-{p['away']} | "
            f"PICK={p['selectedOutcome']} | CONF={p['confidence']:.4f} | ODDS={p['selectedOdds']:.2f} | "
            f"GERMANY_COMPONENT={'YES' if p['germanyComponent'] else 'NO'}"
        )
    lines += [
        "-" * 126,
        "RULE CHANGED    : NO",
        "FILTERS ADDED   : NONE",
        "STAKING         : DISABLED",
        "MAIN DB WRITES  : 0",
        "STATUS          : PROSPECTIVE_TOP3_FREEZE_WRITTEN",
        "=" * 126,
    ]
    text = "\n".join(lines) + "\n"
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write(LATEST_REPORT, text)
    print(text, end="")
    return 0

def show() -> int:
    if not LATEST_REPORT.exists():
        print("NO 1X2 TOP3 PROSPECTIVE FREEZE YET")
        return 0
    print(LATEST_REPORT.read_text(encoding="utf-8"), end="")
    return 0

def status() -> int:
    model = "READY" if MODEL_PATH.exists() else "MISSING"
    freezes = len(list(FREEZE_DIR.glob("*.json"))) if FREEZE_DIR.exists() else 0
    print("=" * 90)
    print("VFA — 1X2 TOP3 SHADOW V1 STATUS")
    print("=" * 90)
    print("MODEL         :", model)
    print("FREEZES       :", freezes)
    print("POLICY        :", POLICY)
    print("STAKING       : DISABLED")
    print("MAIN DB WRITES: 0")
    print("STATUS        :", "PASS" if model == "READY" else "MODEL_NOT_BUILT")
    return 0

def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("train")
    f = sub.add_parser("freeze")
    f.add_argument("source")
    sub.add_parser("show")
    sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "train":
        return train()
    if a.cmd == "freeze":
        return freeze(a.source)
    if a.cmd == "show":
        return show()
    return status()

if __name__ == "__main__":
    raise SystemExit(main())
