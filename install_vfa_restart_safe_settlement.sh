#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/settlement/vfa_safe_settle_next.py"
CTL="$ROOT/vfa_settle_next"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

required=(
  "$ROOT/database/virtual_football_auto.db"
  "$ROOT/ingestion/results/import_live_results.py"
  "$ROOT/intelligence/settle_matrix_v1.py"
  "$ROOT/vfa_consensus_score"
)

for f in "${required[@]}"; do
  if [[ ! -e "$f" ]]; then
    echo "REFUSED: required project component missing: $f"
    exit 1
  fi
done

mkdir -p "$ROOT/settlement" "$ROOT/database/backups" "$ROOT/reports/settlement_live/history" "$BACKUP_DIR"

if [[ -f "$PY" ]]; then
  cp "$PY" "$BACKUP_DIR/vfa_safe_settle_next_before_${STAMP}.py"
  echo "PY BACKUP  : $BACKUP_DIR/vfa_safe_settle_next_before_${STAMP}.py"
fi

if [[ -f "$CTL" ]]; then
  cp "$CTL" "$BACKUP_DIR/vfa_settle_next_before_${STAMP}"
  echo "CTL BACKUP : $BACKUP_DIR/vfa_settle_next_before_${STAMP}"
fi

cat > "$PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
DB = ROOT / "database" / "virtual_football_auto.db"
RESULT_DIR = ROOT / "raw_data" / "results"
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
BACKUP_DIR = ROOT / "database" / "backups"
STATE_DIR = ROOT / "settlement" / "safe_state"
REPORT_DIR = ROOT / "reports" / "settlement_live"
HISTORY_DIR = REPORT_DIR / "history"
LATEST_REPORT = REPORT_DIR / "latest_settlement.txt"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_RESULT_SOURCE = "SPORTYBET_EVENT_RESULT_LIST_BROWSER"
RESULT_GLOB = "VFA_results_exact*.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"Top-level JSON must be an object: {path.name}")
    return data


def db_connect_ro() -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{DB.resolve()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def result_already_imported(file_sha: str) -> bool:
    c = db_connect_ro()
    try:
        row = c.execute(
            "SELECT 1 FROM import_batches WHERE file_sha256=? LIMIT 1",
            (file_sha,),
        ).fetchone()
        return row is not None
    finally:
        c.close()


def normalize_status(v):
    try:
        return int(v)
    except Exception:
        return None


def event_ids_from_prematch(prematch: dict) -> dict[str, dict]:
    out = {}
    for item in prematch.get("canonicalEvents") or []:
        if not isinstance(item, dict):
            continue
        event = item.get("event")
        if not isinstance(event, dict):
            continue
        eid = item.get("eventId") or event.get("eventId")
        if isinstance(eid, str):
            out[eid] = item
    return out


def preflight(path: Path) -> dict:
    result = load_json(path)

    if result.get("project") != EXPECTED_PROJECT:
        raise RuntimeError(f"Project mismatch: {result.get('project')!r}")

    if result.get("source") != EXPECTED_RESULT_SOURCE:
        raise RuntimeError(f"Unexpected result source: {result.get('source')!r}")

    prematch_name = result.get("prematchSource")
    if not isinstance(prematch_name, str) or not prematch_name.startswith("VFA_prematch_api_"):
        raise RuntimeError("Missing/invalid prematchSource")

    prematch_path = PREMATCH_DIR / prematch_name
    if not prematch_path.exists():
        raise RuntimeError(f"Paired prematch source missing: {prematch_name}")

    prematch = load_json(prematch_path)
    if prematch.get("project") != EXPECTED_PROJECT:
        raise RuntimeError("Paired prematch project identity mismatch")

    target = int(result.get("targetCount", -1))
    recovered_count = int(result.get("recoveredCount", -1))
    missing = int(result.get("missingCount", -1))
    errors = int(result.get("errorCount", -1))

    if target <= 0:
        raise RuntimeError(f"Invalid targetCount: {target}")
    if recovered_count != target:
        raise RuntimeError(f"Incomplete results: target={target} recovered={recovered_count}")
    if missing != 0 or errors != 0:
        raise RuntimeError(f"Result file incomplete: missing={missing} errors={errors}")

    recovered = result.get("recovered")
    if not isinstance(recovered, list) or len(recovered) != target:
        raise RuntimeError(
            f"Recovered array mismatch: declared={target} actual={len(recovered) if isinstance(recovered,list) else 'not-list'}"
        )

    prematch_ids = event_ids_from_prematch(prematch)
    prematch_declared = prematch.get("canonicalPrematchCount")
    if prematch_declared is not None and int(prematch_declared) != len(prematch_ids):
        raise RuntimeError(
            f"Prematch canonical identity mismatch: declared={prematch_declared} actual={len(prematch_ids)}"
        )

    seen = set()
    final_count = 0
    for i, item in enumerate(recovered):
        if not isinstance(item, dict):
            raise RuntimeError(f"Recovered item {i} is not an object")

        t = item.get("target")
        e = item.get("exactEvent")
        if not isinstance(t, dict) or not isinstance(e, dict):
            raise RuntimeError(f"Recovered item {i} missing target/exactEvent")

        eid = t.get("eventId")
        exact_eid = e.get("eventId")
        if not isinstance(eid, str) or eid not in prematch_ids:
            raise RuntimeError(f"Recovered event not in prematch cohort: {eid!r}")
        if exact_eid != eid:
            raise RuntimeError(f"Recovered exactEvent identity mismatch: {eid!r} vs {exact_eid!r}")
        if eid in seen:
            raise RuntimeError(f"Duplicate recovered event: {eid}")
        seen.add(eid)

        status = normalize_status(e.get("status"))
        match_status = str(e.get("matchStatus", "")).strip().lower()
        if status == 3 and match_status in ("end", "ended"):
            final_count += 1

    if len(seen) != target:
        raise RuntimeError(f"Unique recovered event mismatch: target={target} unique={len(seen)}")
    if final_count != target:
        raise RuntimeError(f"Not all results are final: final={final_count}/{target}")

    if len(prematch_ids) != target:
        raise RuntimeError(
            f"Result/prematch cohort size mismatch: results={target} prematch={len(prematch_ids)}"
        )

    captured = result.get("capturedAtUTC")
    if not isinstance(captured, str) or not captured:
        raise RuntimeError("Missing capturedAtUTC")

    file_sha = sha256_file(path)
    prematch_sha = sha256_file(prematch_path)

    return {
        "resultFile": path.name,
        "resultSha256": file_sha,
        "prematchFile": prematch_name,
        "prematchSha256": prematch_sha,
        "capturedAtUTC": captured,
        "targetCount": target,
        "recoveredCount": recovered_count,
        "missingCount": missing,
        "errorCount": errors,
        "finalCount": final_count,
        "imported": result_already_imported(file_sha),
    }


def state_path(file_sha: str) -> Path:
    return STATE_DIR / f"{file_sha}.json"


def load_state(file_sha: str) -> dict:
    p = state_path(file_sha)
    if not p.exists():
        return {}
    try:
        x = json.loads(p.read_text(encoding="utf-8"))
        return x if isinstance(x, dict) else {}
    except Exception:
        return {}


def save_state(file_sha: str, data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = state_path(file_sha)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def run_cmd(args: list[str]) -> tuple[int, str]:
    p = subprocess.run(
        args,
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    return int(p.returncode), p.stdout or ""


def audit_db(path: Path) -> tuple[str, list]:
    c = sqlite3.connect(path)
    try:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        foreign = c.execute("PRAGMA foreign_key_check").fetchall()
        return str(integrity), foreign
    finally:
        c.close()


def make_backup(meta: dict) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stem = Path(meta["prematchFile"]).stem
    out = BACKUP_DIR / f"pre_safe_settlement_{stem}_{stamp()}.db"

    src = sqlite3.connect(DB)
    dst = sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    integrity, foreign = audit_db(out)
    if integrity != "ok" or foreign:
        raise RuntimeError(
            f"Backup verification failed: integrity={integrity!r} foreign={foreign!r}"
        )
    return out


def pending_candidates() -> list[tuple[Path, dict, dict]]:
    candidates = []
    for path in RESULT_DIR.glob(RESULT_GLOB):
        try:
            meta = preflight(path)
        except Exception:
            continue
        state = load_state(meta["resultSha256"])
        if state.get("status") != "COMPLETE":
            candidates.append((path, meta, state))

    def key(row):
        path, meta, _ = row
        return (str(meta.get("capturedAtUTC", "")), path.name)

    return sorted(candidates, key=key)


def print_meta(meta: dict, state: dict) -> None:
    print("RESULT FILE      :", meta["resultFile"])
    print("RESULT SHA256    :", meta["resultSha256"])
    print("PREMATCH FILE    :", meta["prematchFile"])
    print("PREMATCH SHA256  :", meta["prematchSha256"])
    print("CAPTURED         :", meta["capturedAtUTC"])
    print("TARGET           :", meta["targetCount"])
    print("RECOVERED        :", meta["recoveredCount"])
    print("MISSING          :", meta["missingCount"])
    print("ERRORS           :", meta["errorCount"])
    print("FINAL            :", meta["finalCount"])
    print("MAIN DB IMPORTED :", "YES" if meta["imported"] else "NO")
    print("SAFE STATE       :", state.get("status", "NEW"))


def status() -> int:
    print("=" * 112)
    print("VIRTUAL_FOOTBALL_AUTO — SAFE SETTLEMENT QUEUE")
    print("=" * 112)

    paths = sorted(RESULT_DIR.glob(RESULT_GLOB), key=lambda p: (p.stat().st_mtime_ns, p.name))
    if not paths:
        print("No result files found.")
        return 0

    valid = 0
    pending = 0
    for p in paths:
        try:
            meta = preflight(p)
            valid += 1
            state = load_state(meta["resultSha256"])
            done = state.get("status") == "COMPLETE"
            if not done:
                pending += 1
            print(
                f"{'DONE' if done else 'PENDING':7} "
                f"{meta['targetCount']:>3} "
                f"{'IMPORTED' if meta['imported'] else 'UNIMPORTED':10} "
                f"{meta['resultFile']} -> {meta['prematchFile']}"
            )
        except Exception as exc:
            print(f"REFUSED  --- {p.name} :: {exc}")

    print("-" * 112)
    print("Valid result files :", valid)
    print("Pending safe flows :", pending)
    print("STATUS             : SAFE_SETTLEMENT_QUEUE_PASS")
    return 0


def settle_next() -> int:
    candidates = pending_candidates()
    if not candidates:
        print("No pending verified result cohort requires settlement.")
        print("STATUS: NO_PENDING_SAFE_SETTLEMENT")
        return 0

    path, meta, state = candidates[0]
    audit_lines = []

    def say(line=""):
        print(line)
        audit_lines.append(line)

    say("=" * 112)
    say("VIRTUAL_FOOTBALL_AUTO — SAFE ONE-COHORT SETTLEMENT")
    say("=" * 112)
    for k, label in (
        ("resultFile", "RESULT FILE"),
        ("resultSha256", "RESULT SHA256"),
        ("prematchFile", "PREMATCH FILE"),
        ("prematchSha256", "PREMATCH SHA256"),
        ("capturedAtUTC", "CAPTURED"),
        ("targetCount", "TARGET"),
        ("recoveredCount", "RECOVERED"),
        ("missingCount", "MISSING"),
        ("errorCount", "ERRORS"),
        ("finalCount", "FINAL"),
    ):
        say(f"{label:<17}: {meta[k]}")
    say(f"{'MAIN DB IMPORTED':<17}: {'YES' if meta['imported'] else 'NO'}")
    say(f"{'RESUME STATE':<17}: {state.get('status', 'NEW')}")
    say("-" * 112)

    current = {
        "status": state.get("status", "PREFLIGHT_PASS"),
        "resultFile": meta["resultFile"],
        "resultSha256": meta["resultSha256"],
        "prematchFile": meta["prematchFile"],
        "prematchSha256": meta["prematchSha256"],
        "updatedAtUTC": utc_now(),
    }
    save_state(meta["resultSha256"], current)

    if not meta["imported"]:
        rc, out = run_cmd([
            sys.executable, "-m", "ingestion.results.import_live_results",
            str(path.relative_to(ROOT)), "--dry-run",
        ])
        say(out.rstrip())
        if rc != 0 or "STATUS: DRY_RUN_PASS" not in out or "Action: ROLLED BACK" not in out:
            current.update(status="DRY_RUN_FAILED", updatedAtUTC=utc_now())
            save_state(meta["resultSha256"], current)
            raise RuntimeError("Importer dry-run did not pass")

        current.update(status="DRY_RUN_PASS", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)

        backup = make_backup(meta)
        say(f"BACKUP            : {backup.relative_to(ROOT)}")
        say("BACKUP INTEGRITY  : ok")
        say("BACKUP FOREIGN KEY: []")
        current.update(
            status="BACKUP_PASS",
            backup=str(backup.relative_to(ROOT)),
            updatedAtUTC=utc_now(),
        )
        save_state(meta["resultSha256"], current)

        rc, out = run_cmd([
            sys.executable, "-m", "ingestion.results.import_live_results",
            str(path.relative_to(ROOT)),
        ])
        say(out.rstrip())
        if rc != 0 or "STATUS: SETTLEMENT_PASS" not in out or "Action: COMMITTED" not in out:
            current.update(status="COMMIT_FAILED", updatedAtUTC=utc_now())
            save_state(meta["resultSha256"], current)
            raise RuntimeError("Importer commit did not pass")

        current.update(status="MAIN_COMMIT_PASS", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)
    else:
        say("MAIN SETTLEMENT   : already imported; safely resuming post-commit stages")
        current.update(status="MAIN_COMMIT_PASS", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)

    integrity, foreign = audit_db(DB)
    say(f"MAIN INTEGRITY    : {integrity}")
    say(f"MAIN FOREIGN KEYS : {foreign}")
    if integrity != "ok" or foreign:
        current.update(status="POST_COMMIT_AUDIT_FAILED", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)
        raise RuntimeError("Post-commit database audit failed")

    current.update(status="POST_COMMIT_AUDIT_PASS", updatedAtUTC=utc_now())
    save_state(meta["resultSha256"], current)

    rc, out = run_cmd([sys.executable, "-m", "intelligence.settle_matrix_v1"])
    say(out.rstrip())
    if rc != 0:
        current.update(status="INTELLIGENCE_SETTLEMENT_FAILED", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)
        raise RuntimeError("Intelligence settlement command failed")

    current.update(status="INTELLIGENCE_SETTLEMENT_PASS", updatedAtUTC=utc_now())
    save_state(meta["resultSha256"], current)

    rc, out = run_cmd([str(ROOT / "vfa_consensus_score")])
    say(out.rstrip())
    if rc != 0 or "STATUS            : CONSENSUS_SCORE_PASS" not in out:
        current.update(status="SCORECARD_FAILED", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)
        raise RuntimeError("Consensus scorecard did not pass")

    current.update(status="COMPLETE", completedAtUTC=utc_now(), updatedAtUTC=utc_now())
    save_state(meta["resultSha256"], current)

    say("-" * 112)
    say("SAFE FLOW         : COMPLETE")
    say("MAIN DB           : verified settlement only")
    say("INTELLIGENCE      : settled")
    say("SCORECARD         : refreshed")
    say("STATUS            : SAFE_SETTLEMENT_PASS")
    say("=" * 112)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    report = "\n".join(audit_lines) + "\n"

    history = HISTORY_DIR / f"{path.stem}.txt"
    if not history.exists():
        history.write_text(report, encoding="utf-8")
    tmp = LATEST_REPORT.with_suffix(".tmp")
    tmp.write_text(report, encoding="utf-8")
    os.replace(tmp, LATEST_REPORT)

    print("SETTLEMENT REPORT :", LATEST_REPORT.relative_to(ROOT))
    print("SETTLEMENT HISTORY:", history.relative_to(ROOT))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Restart-safe, one-cohort-at-a-time VFA result settlement."
    )
    ap.add_argument("action", nargs="?", choices=("status", "run"), default="status")
    args = ap.parse_args()

    if args.action == "status":
        return status()
    return settle_next()


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$PY"

cat > "$CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

case "${1:-status}" in
  status)
    exec python -m settlement.vfa_safe_settle_next status
    ;;
  run)
    exec python -m settlement.vfa_safe_settle_next run
    ;;
  *)
    echo "Usage: ./vfa_settle_next [status|run]"
    exit 2
    ;;
esac
SH

chmod +x "$CTL"

# Ensure package import works.
touch "$ROOT/settlement/__init__.py"

python -m py_compile "$PY"
bash -n "$CTL"

echo
echo "Syntax checks: PASS"
echo "Runner       : $PY"
echo "Command      : $CTL"
echo
echo "Current queue:"
"$CTL" status
echo
echo "================================================================================================"
echo "VFA RESTART-SAFE SETTLEMENT RUNNER INSTALLED"
echo "================================================================================================"
echo "Nothing was settled by this installer."
echo
echo "Inspect queue:"
echo "  ./vfa_settle_next status"
echo
echo "Safely settle ONE oldest pending verified cohort:"
echo "  ./vfa_settle_next run"
echo
echo "Each run performs:"
echo "  identity/count/finality verification"
echo "  -> importer DRY RUN"
echo "  -> verified SQLite backup"
echo "  -> result COMMIT"
echo "  -> post-commit DB integrity/FK audit"
echo "  -> intelligence.settle_matrix_v1"
echo "  -> prospective consensus scorecard refresh"
echo "  -> immutable-ish settlement history report"
echo
echo "Restart safety:"
echo "  - imported result SHA is detected"
echo "  - incomplete safe flows resume post-commit instead of re-importing"
echo "  - completed result files are skipped"
echo "  - only one cohort is processed per explicit 'run'"
echo
echo "This is SEMI-AUTOMATIC by design: no background auto-commit."
echo "================================================================================================"
