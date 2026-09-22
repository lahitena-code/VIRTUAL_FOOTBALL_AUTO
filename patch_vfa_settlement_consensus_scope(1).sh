#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/settlement/vfa_safe_settle_next.py"
CTL="$ROOT/vfa_settle_next"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

for f in \
  "$PY" \
  "$CTL" \
  "$ROOT/database/virtual_football_auto.db" \
  "$ROOT/reports/consensus_live/prospective_ledger.json" \
  "$ROOT/ingestion/results/import_live_results.py" \
  "$ROOT/intelligence/settle_matrix_v1.py" \
  "$ROOT/vfa_consensus_score"
do
  if [[ ! -e "$f" ]]; then
    echo "REFUSED: required component missing: $f"
    exit 1
  fi
done

mkdir -p "$BACKUP_DIR" "$ROOT/settlement/safe_state" "$ROOT/reports/settlement_live/history"

cp "$PY" "$BACKUP_DIR/vfa_safe_settle_next_before_consensus_scope_${STAMP}.py"
cp "$CTL" "$BACKUP_DIR/vfa_settle_next_before_consensus_scope_${STAMP}"
echo "BACKUP PY : $BACKUP_DIR/vfa_safe_settle_next_before_consensus_scope_${STAMP}.py"
echo "BACKUP CTL: $BACKUP_DIR/vfa_settle_next_before_consensus_scope_${STAMP}"

cat > "$PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
DB = ROOT / "database" / "virtual_football_auto.db"
RESULT_DIR = ROOT / "raw_data" / "results"
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
CONSENSUS_HISTORY_DIR = ROOT / "reports" / "consensus_live" / "history"
PROSPECTIVE_LEDGER = ROOT / "reports" / "consensus_live" / "prospective_ledger.json"
BACKUP_DIR = ROOT / "database" / "backups"
STATE_DIR = ROOT / "settlement" / "safe_state"
REPORT_DIR = ROOT / "reports" / "settlement_live"
HISTORY_DIR = REPORT_DIR / "history"
LATEST_REPORT = REPORT_DIR / "latest_settlement.txt"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_RESULT_SOURCE = "SPORTYBET_EVENT_RESULT_LIST_BROWSER"
RESULT_GLOB = "VFA_results_exact*.json"
CONSENSUS_GLOB = "VFA_prematch_api_*.txt"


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


def consensus_report_path(prematch_name: str) -> Path:
    return CONSENSUS_HISTORY_DIR / f"{Path(prematch_name).stem}.txt"


def verify_consensus_freeze(prematch_name: str, prematch_sha: str) -> Path:
    report = consensus_report_path(prematch_name)
    if not report.exists():
        raise RuntimeError("NO_GENUINE_PROSPECTIVE_CONSENSUS_FREEZE")

    text = report.read_text(encoding="utf-8", errors="replace")

    if prematch_name not in text:
        raise RuntimeError("Consensus history source identity mismatch")

    if "SHADOW_ONLY / PASS_ONLY" not in text:
        raise RuntimeError("Consensus history authorization marker missing")

    m = re.search(r"Source SHA256\s*:\s*([0-9a-fA-F]{64})", text)
    if not m:
        raise RuntimeError("Consensus history source SHA256 missing")
    frozen_sha = m.group(1).lower()
    if frozen_sha != prematch_sha.lower():
        raise RuntimeError(
            f"Consensus history SHA mismatch: report={frozen_sha} actual={prematch_sha}"
        )

    return report


def ledger_status_for(prematch_name: str) -> str | None:
    if not PROSPECTIVE_LEDGER.exists():
        return None

    try:
        data = json.loads(PROSPECTIVE_LEDGER.read_text(encoding="utf-8"))
    except Exception:
        return None

    statuses = []

    def walk(obj):
        if isinstance(obj, dict):
            values = [v for v in obj.values() if isinstance(v, str)]
            exact_source = prematch_name in values
            if not exact_source:
                for key in ("source", "sourceFile", "prematchSource", "prematch_file", "prematchFile"):
                    v = obj.get(key)
                    if isinstance(v, str) and v == prematch_name:
                        exact_source = True
                        break
            if exact_source:
                s = obj.get("status")
                if isinstance(s, str):
                    statuses.append(s.upper())
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)

    if "SETTLED" in statuses:
        return "SETTLED"
    if "PENDING" in statuses:
        return "PENDING"
    if statuses:
        return statuses[0]
    return None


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

    prematch_sha = sha256_file(prematch_path)
    consensus_report = verify_consensus_freeze(prematch_name, prematch_sha)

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
        actual = len(recovered) if isinstance(recovered, list) else "not-list"
        raise RuntimeError(f"Recovered array mismatch: declared={target} actual={actual}")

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

    return {
        "resultFile": path.name,
        "resultSha256": file_sha,
        "prematchFile": prematch_name,
        "prematchSha256": prematch_sha,
        "consensusReport": str(consensus_report.relative_to(ROOT)),
        "ledgerStatus": ledger_status_for(prematch_name),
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


def write_adoption_report(meta: dict) -> Path:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    path = HISTORY_DIR / f"{Path(meta['resultFile']).stem}.txt"
    if path.exists():
        return path

    text = (
        "VIRTUAL_FOOTBALL_AUTO — ADOPTED EXISTING SETTLEMENT\n"
        + "=" * 96 + "\n"
        f"Result file       : {meta['resultFile']}\n"
        f"Result SHA256     : {meta['resultSha256']}\n"
        f"Prematch file     : {meta['prematchFile']}\n"
        f"Prematch SHA256   : {meta['prematchSha256']}\n"
        f"Consensus report  : {meta['consensusReport']}\n"
        f"Ledger status     : {meta['ledgerStatus']}\n"
        "Main DB imported  : YES\n"
        "Adoption basis    : exact prospective consensus freeze + imported result SHA + ledger SETTLED\n"
        "SQLite writes     : 0 during adoption\n"
        "STATUS            : ADOPTED_EXISTING_COMPLETE\n"
    )
    path.write_text(text, encoding="utf-8")
    return path


def adopt_existing_completed() -> int:
    adopted = 0
    already = 0
    refused = 0

    for path in sorted(RESULT_DIR.glob(RESULT_GLOB)):
        try:
            meta = preflight(path)
        except Exception:
            continue

        if not (meta["imported"] and meta["ledgerStatus"] == "SETTLED"):
            continue

        state = load_state(meta["resultSha256"])
        if state.get("status") == "COMPLETE":
            already += 1
            continue

        report = write_adoption_report(meta)
        save_state(
            meta["resultSha256"],
            {
                "status": "COMPLETE",
                "completionMode": "ADOPTED_EXISTING_COMPLETE",
                "resultFile": meta["resultFile"],
                "resultSha256": meta["resultSha256"],
                "prematchFile": meta["prematchFile"],
                "prematchSha256": meta["prematchSha256"],
                "consensusReport": meta["consensusReport"],
                "ledgerStatus": meta["ledgerStatus"],
                "settlementReport": str(report.relative_to(ROOT)),
                "adoptedAtUTC": utc_now(),
                "updatedAtUTC": utc_now(),
            },
        )
        adopted += 1

    print("ADOPTED EXISTING COMPLETE :", adopted)
    print("ALREADY COMPLETE          :", already)
    print("REFUSED/IGNORED OLD FILES :", refused)
    print("STATUS                    : ADOPTION_PASS")
    return 0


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


def eligible_result_rows() -> list[tuple[Path, dict, dict]]:
    rows = []
    for path in RESULT_DIR.glob(RESULT_GLOB):
        try:
            meta = preflight(path)
        except Exception:
            continue
        rows.append((path, meta, load_state(meta["resultSha256"])))
    return rows


def pending_candidates() -> list[tuple[Path, dict, dict]]:
    rows = []
    for path, meta, state in eligible_result_rows():
        if state.get("status") != "COMPLETE":
            rows.append((path, meta, state))

    return sorted(
        rows,
        key=lambda row: (str(row[1].get("capturedAtUTC", "")), row[0].name),
    )


def prematch_names_with_consensus_freeze() -> list[str]:
    names = []
    for p in sorted(CONSENSUS_HISTORY_DIR.glob(CONSENSUS_GLOB)):
        candidate = f"{p.stem}.json"
        if (PREMATCH_DIR / candidate).exists():
            names.append(candidate)
    return names


def status() -> int:
    print("=" * 118)
    print("VIRTUAL_FOOTBALL_AUTO — PROSPECTIVE-CONSENSUS SAFE SETTLEMENT QUEUE")
    print("=" * 118)

    rows = eligible_result_rows()
    by_prematch = {}
    for path, meta, state in rows:
        by_prematch.setdefault(meta["prematchFile"], []).append((path, meta, state))

    valid_cohorts = 0
    done = 0
    pending = 0
    waiting = 0
    ambiguous = 0

    for prematch_name in prematch_names_with_consensus_freeze():
        valid_cohorts += 1
        matches = by_prematch.get(prematch_name, [])

        if len(matches) == 0:
            waiting += 1
            print(f"WAIT_RESULT  --- {'':10} {prematch_name}")
            continue

        if len(matches) > 1:
            ambiguous += 1
            print(f"REFUSED      --- {'':10} {prematch_name} :: multiple matching result files")
            continue

        path, meta, state = matches[0]
        is_done = state.get("status") == "COMPLETE"
        if is_done:
            done += 1
            label = "DONE"
        else:
            pending += 1
            label = "PENDING"

        print(
            f"{label:11} "
            f"{meta['targetCount']:>3} "
            f"{'IMPORTED' if meta['imported'] else 'UNIMPORTED':10} "
            f"{meta['ledgerStatus'] or '-':8} "
            f"{meta['resultFile']} -> {prematch_name}"
        )

    print("-" * 118)
    print("Consensus-frozen cohorts : ", valid_cohorts)
    print("Complete safe flows      : ", done)
    print("Pending safe flows       : ", pending)
    print("Waiting for results      : ", waiting)
    print("Ambiguous/refused        : ", ambiguous)
    print("Old/non-consensus files  : EXCLUDED FROM QUEUE")
    print("STATUS                   : SAFE_SETTLEMENT_QUEUE_PASS")
    return 0


def settle_next() -> int:
    candidates = pending_candidates()
    if not candidates:
        print("No pending genuine prospective consensus cohort requires settlement.")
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
    say(f"{'RESULT FILE':<19}: {meta['resultFile']}")
    say(f"{'RESULT SHA256':<19}: {meta['resultSha256']}")
    say(f"{'PREMATCH FILE':<19}: {meta['prematchFile']}")
    say(f"{'PREMATCH SHA256':<19}: {meta['prematchSha256']}")
    say(f"{'CONSENSUS REPORT':<19}: {meta['consensusReport']}")
    say(f"{'LEDGER STATUS':<19}: {meta['ledgerStatus'] or '-'}")
    say(f"{'CAPTURED':<19}: {meta['capturedAtUTC']}")
    say(f"{'TARGET':<19}: {meta['targetCount']}")
    say(f"{'RECOVERED':<19}: {meta['recoveredCount']}")
    say(f"{'MISSING':<19}: {meta['missingCount']}")
    say(f"{'ERRORS':<19}: {meta['errorCount']}")
    say(f"{'FINAL':<19}: {meta['finalCount']}")
    say(f"{'MAIN DB IMPORTED':<19}: {'YES' if meta['imported'] else 'NO'}")
    say(f"{'RESUME STATE':<19}: {state.get('status', 'NEW')}")
    say("-" * 112)

    current = {
        "status": state.get("status", "PREFLIGHT_PASS"),
        "resultFile": meta["resultFile"],
        "resultSha256": meta["resultSha256"],
        "prematchFile": meta["prematchFile"],
        "prematchSha256": meta["prematchSha256"],
        "consensusReport": meta["consensusReport"],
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
        say(f"BACKUP              : {backup.relative_to(ROOT)}")
        say("BACKUP INTEGRITY    : ok")
        say("BACKUP FOREIGN KEYS : []")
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
        say("MAIN SETTLEMENT     : already imported; safely resuming post-commit stages")
        current.update(status="MAIN_COMMIT_PASS", updatedAtUTC=utc_now())
        save_state(meta["resultSha256"], current)

    integrity, foreign = audit_db(DB)
    say(f"MAIN INTEGRITY      : {integrity}")
    say(f"MAIN FOREIGN KEYS   : {foreign}")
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
    say("SAFE FLOW           : COMPLETE")
    say("MAIN DB             : verified settlement only")
    say("INTELLIGENCE        : settled")
    say("SCORECARD           : refreshed")
    say("STATUS              : SAFE_SETTLEMENT_PASS")
    say("=" * 112)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    report_text = "\n".join(audit_lines) + "\n"

    history = HISTORY_DIR / f"{path.stem}.txt"
    if not history.exists():
        history.write_text(report_text, encoding="utf-8")

    tmp = LATEST_REPORT.with_suffix(".tmp")
    tmp.write_text(report_text, encoding="utf-8")
    os.replace(tmp, LATEST_REPORT)

    print("SETTLEMENT REPORT  :", LATEST_REPORT.relative_to(ROOT))
    print("SETTLEMENT HISTORY :", history.relative_to(ROOT))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Restart-safe settlement restricted to genuine prospective consensus cohorts."
    )
    ap.add_argument("action", nargs="?", choices=("status", "adopt", "run"), default="status")
    args = ap.parse_args()

    if args.action == "status":
        return status()
    if args.action == "adopt":
        return adopt_existing_completed()
    return settle_next()


if __name__ == "__main__":
    raise SystemExit(main())
PY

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
  adopt)
    exec python -m settlement.vfa_safe_settle_next adopt
    ;;
  *)
    echo "Usage: ./vfa_settle_next [status|run|adopt]"
    exit 2
    ;;
esac
SH

chmod +x "$PY" "$CTL"

python -m py_compile "$PY"
bash -n "$CTL"

echo
echo "Syntax checks: PASS"
echo "Patch scope  : genuine prospective consensus cohorts ONLY"
echo
echo "Adopting already-settled prospective cohorts..."
"$CTL" adopt

echo
echo "Corrected queue:"
"$CTL" status

echo
echo "================================================================================================"
echo "VFA SETTLEMENT CONSENSUS-SCOPE PATCH INSTALLED"
echo "================================================================================================"
echo "Safety changes:"
echo "  - requires reports/consensus_live/history/<prematch>.txt"
echo "  - requires report Source SHA256 to equal the actual prematch JSON SHA256"
echo "  - excludes old/non-consensus result files"
echo "  - adopts only cohorts that are BOTH imported in main DB AND SETTLED in prospective ledger"
echo "  - Batch 3 remains excluded because it has no genuine prospective consensus freeze"
echo "  - ./vfa_settle_next run still handles only ONE cohort per explicit invocation"
echo "  - no automatic background DB commit"
echo "================================================================================================"
