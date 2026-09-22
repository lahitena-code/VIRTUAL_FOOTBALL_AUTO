#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
WATCH_DIR = ROOT / "raw_data" / "prematch_har"
CORE = ROOT / "intelligence" / "one_x_two_shadow" / "vfa_1x2_top3_shadow_v1.py"
STATE = ROOT / "intelligence" / "one_x_two_shadow" / "state.json"

POLL_SECONDS = 0.20
DEBOUNCE_SECONDS = 1.0
CLUSTER_SECONDS = 2.0

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def log(msg: str) -> None:
    print(f"[{utc_now()}] {msg}", flush=True)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def load_json(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None

def parse_capture(payload: dict):
    raw = payload.get("capturedAtUTC")
    if not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc)
    except Exception:
        return None

def canonical_count(payload: dict) -> int:
    events = payload.get("canonicalEvents")
    return len(events) if isinstance(events, list) else 0

def load_state() -> dict:
    try:
        x = json.loads(STATE.read_text(encoding="utf-8"))
        return x if isinstance(x, dict) else {}
    except Exception:
        return {}

def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE)

def current_files():
    rows = []
    for p in WATCH_DIR.glob("VFA_prematch_api_*.json"):
        try:
            st = p.stat()
        except FileNotFoundError:
            continue
        payload = load_json(p)
        if not payload:
            continue
        cap = parse_capture(payload)
        if cap is None:
            continue
        rows.append({
            "path": p,
            "sha": sha256(p),
            "mtime": st.st_mtime,
            "capture": cap,
            "count": canonical_count(payload),
        })
    return rows

def seed_existing() -> int:
    rows = current_files()
    state = {
        "version": "VFA_1X2_TOP3_WATCH_V1",
        "seededAtUTC": utc_now(),
        "seen": {r["path"].name: r["sha"] for r in rows},
    }
    save_state(state)
    log(f"SEEDED EXISTING PREMATCH FILES: {len(rows)}")
    log("RETRO-FREEZE: DISABLED")
    return len(rows)

def process_group(group, state):
    chosen = max(group, key=lambda r: (r["count"], r["capture"], r["path"].name))
    names = ", ".join(f"{r['path'].name}[{r['count']}]" for r in group)
    log(f"NEW CAPTURE CLUSTER: {names}")
    log(f"CHOSEN SOURCE: {chosen['path'].name} events={chosen['count']}")
    cp = subprocess.run(
        [sys.executable, str(CORE), "freeze", chosen["path"].name],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if cp.stdout:
        print(cp.stdout, end="" if cp.stdout.endswith("\n") else "\n", flush=True)
    for r in group:
        state.setdefault("seen", {})[r["path"].name] = r["sha"]
    state["lastProcessedAtUTC"] = utc_now()
    state["lastChosenSource"] = chosen["path"].name
    state["lastExitCode"] = int(cp.returncode)
    save_state(state)
    if cp.returncode == 0:
        log("1X2 TOP3 STAGE: PASS")
    else:
        log(f"1X2 TOP3 STAGE: FAIL exit={cp.returncode}")

def main() -> int:
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    STATE.parent.mkdir(parents=True, exist_ok=True)

    state = load_state()
    if not state.get("seen"):
        seed_existing()
        state = load_state()

    log("VFA 1X2 TOP3 WATCHER STARTED")
    log(f"WATCHING: {WATCH_DIR}")
    log("MODE: FUTURE FILES ONLY / NO RETRO FREEZE")
    log(f"DEBOUNCE: {DEBOUNCE_SECONDS:.1f}s")
    log(f"NEAR-SIMULTANEOUS CLUSTER: {CLUSTER_SECONDS:.1f}s")
    log("STAKING: DISABLED")
    log("MAIN DB WRITES: 0")

    while True:
        try:
            rows = current_files()
            seen = state.setdefault("seen", {})
            unseen = [
                r for r in rows
                if seen.get(r["path"].name) != r["sha"]
                and (time.time() - r["mtime"]) >= DEBOUNCE_SECONDS
            ]
            if not unseen:
                time.sleep(POLL_SECONDS)
                continue

            unseen.sort(key=lambda r: (r["capture"], r["path"].name))
            anchor = unseen[0]["capture"]
            group = [
                r for r in unseen
                if abs((r["capture"] - anchor).total_seconds()) <= CLUSTER_SECONDS
            ]
            process_group(group, state)
            time.sleep(POLL_SECONDS)

        except KeyboardInterrupt:
            log("WATCHER STOPPED")
            return 0
        except Exception as exc:
            log(f"WATCHER ERROR: {type(exc).__name__}: {exc}")
            time.sleep(1.0)

if __name__ == "__main__":
    raise SystemExit(main())
