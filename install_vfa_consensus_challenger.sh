#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
WATCHER="$ROOT/intelligence/vfa_top10_watcher.py"
HELPER="$ROOT/intelligence/vfa_consensus_stage.py"
VIEWER="$ROOT/vfa_consensus"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

if [[ ! -f "$WATCHER" ]]; then
  echo "REFUSED: watcher not found: $WATCHER"
  exit 1
fi

if [[ ! -f "$ROOT/ingestion/prematch/import_live_prematch.py" ]]; then
  echo "REFUSED: live prematch importer missing"
  exit 1
fi

if [[ ! -f "$ROOT/intelligence/predict_matrix_v1.py" ]]; then
  echo "REFUSED: consensus predictor missing"
  exit 1
fi

mkdir -p "$BACKUP_DIR"

cp "$WATCHER" "$BACKUP_DIR/vfa_top10_watcher_before_consensus_${STAMP}.py"
echo "WATCHER BACKUP: $BACKUP_DIR/vfa_top10_watcher_before_consensus_${STAMP}.py"

if [[ -f "$HELPER" ]]; then
  cp "$HELPER" "$BACKUP_DIR/vfa_consensus_stage_before_${STAMP}.py"
  echo "HELPER BACKUP : $BACKUP_DIR/vfa_consensus_stage_before_${STAMP}.py"
fi

cat > "$HELPER" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
DB = ROOT / "database" / "virtual_football_auto.db"
BACKUP_DIR = ROOT / "database" / "backups"
MATRIX_REPORT = ROOT / "intelligence" / "reports" / "latest_prediction_matrix_v1.json"
REPORT_DIR = ROOT / "reports" / "consensus_live"
LATEST_REPORT = REPORT_DIR / "latest_consensus.txt"
HISTORY_DIR = REPORT_DIR / "history"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SOURCE = "SPORTYBET_BROWSER_PCUPCOMINGEVENTS"
EXPECTED_COLLECTOR = "SPORTYBET_PREMATCH_BROWSER_V1"

EAT = ZoneInfo("Africa/Nairobi")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(args: list[str]) -> tuple[int, str]:
    completed = subprocess.run(
        args,
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    output = completed.stdout or ""
    if output:
        print(output, end="" if output.endswith("\n") else "\n", flush=True)
    return int(completed.returncode), output


def validate_source(path: Path) -> dict:
    if not path.exists():
        raise RuntimeError(f"prematch file missing: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("project") != EXPECTED_PROJECT:
        raise RuntimeError("prematch project identity mismatch")
    if payload.get("source") != EXPECTED_SOURCE:
        raise RuntimeError("prematch source identity mismatch")
    if payload.get("collectorVersion") != EXPECTED_COLLECTOR:
        raise RuntimeError("prematch collector identity mismatch")
    events = payload.get("canonicalEvents")
    if not isinstance(events, list) or not events:
        raise RuntimeError("prematch canonicalEvents missing/empty")
    declared = payload.get("canonicalPrematchCount")
    if declared is not None and int(declared) != len(events):
        raise RuntimeError(
            f"prematch count mismatch: declared={declared} actual={len(events)}"
        )
    return payload


def db_health() -> tuple[str, list]:
    c = sqlite3.connect(DB)
    try:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        fk = c.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        c.close()
    return str(integrity), fk


def backup_db() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = BACKUP_DIR / f"pre_consensus_prematch_{stamp}.db"
    src = sqlite3.connect(DB)
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
        integrity = out.execute("PRAGMA integrity_check").fetchone()[0]
        fk = out.execute("PRAGMA foreign_key_check").fetchall()
        if integrity != "ok" or fk:
            raise RuntimeError(
                f"backup verification failed: integrity={integrity!r} foreign_keys={fk!r}"
            )
    finally:
        out.close()
        src.close()
    return dst


def eat_text(value: str) -> str:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.astimezone(EAT).strftime("%Y-%m-%d %I:%M:%S %p EAT")


def selected_odds(c: sqlite3.Connection, batch_id: str, event_id: str, direction: str):
    if direction == "OVER_1.5":
        line, prefix = 1.5, "over"
    elif direction == "UNDER_3.5":
        line, prefix = 3.5, "under"
    else:
        return None
    row = c.execute(
        """
        SELECT mq.odds_decimal
        FROM prematch_freezes pf
        JOIN market_quotes mq ON mq.freeze_id=pf.freeze_id
        WHERE pf.source_batch_id=?
          AND pf.event_id=?
          AND mq.market_code='TOTALS'
          AND ABS(mq.line_value-?) < 0.000001
          AND LOWER(mq.outcome_name) LIKE ?
        ORDER BY pf.captured_at_utc DESC
        LIMIT 1
        """,
        (batch_id, event_id, line, prefix + "%"),
    ).fetchone()
    return None if not row else float(row[0])


def build_display(source_file: str, source_sha: str) -> str:
    data = json.loads(MATRIX_REPORT.read_text(encoding="utf-8"))
    batch = data.get("sourceBatch") or {}
    if batch.get("source_filename") != source_file:
        raise RuntimeError(
            "latest prediction matrix does not belong to requested source file"
        )
    batch_id = batch.get("batch_id")
    if not batch_id:
        raise RuntimeError("prediction matrix missing source batch id")

    events = data.get("events") or []
    counts = {"A": 0, "B": 0, "C": 0, "PASS": 0}
    selected = []

    c = sqlite3.connect(DB)
    try:
        for e in events:
            cons = e.get("consensus") or {}
            direction = cons.get("direction")
            tier = cons.get("tier")
            conf = float(cons.get("confidence") or 0.0)
            if not direction or tier not in ("A", "B", "C"):
                counts["PASS"] += 1
                continue
            counts[tier] += 1
            odds = selected_odds(c, batch_id, str(e["eventId"]), str(direction))
            selected.append(
                {
                    "tier": tier,
                    "confidence": conf,
                    "direction": str(direction),
                    "odds": odds,
                    "league": str(e["league"]),
                    "fixture": f"{e['home']}-{e['away']}",
                    "kickoff": eat_text(str(e["kickoffUtc"])),
                    "pair_support": int(e.get("historicalPairSupport") or 0),
                    "book": float(cons.get("bookmakerConfidence") or 0.0),
                    "hist": float(cons.get("historicalConfidence") or 0.0),
                    "event_id": str(e["eventId"]),
                }
            )
    finally:
        c.close()

    tier_order = {"A": 0, "B": 1, "C": 2}
    selected.sort(
        key=lambda x: (
            tier_order[x["tier"]],
            -x["confidence"],
            x["league"],
            x["event_id"],
        )
    )

    lines = [
        "VIRTUAL_FOOTBALL_AUTO — CONSENSUS CHALLENGER — SHADOW ONLY",
        f"Generated          : {eat_text(data['createdAtUtc'])}",
        f"Source file        : {source_file}",
        f"Source SHA256      : {source_sha}",
        f"Model              : {data.get('modelVersion')}",
        "Authorization      : SHADOW_ONLY / PASS_ONLY",
        "Automatic staking  : DISABLED",
        "=" * 140,
        f"A >=0.80: {counts['A']}   B >=0.75: {counts['B']}   C >=0.70: {counts['C']}   PASS: {counts['PASS']}",
        "-" * 140,
        f"{'TIER':<5} {'FIXTURE':<18} {'LEAGUE':<10} {'MARKET':<10} {'ODDS':>6} {'CONF':>7} {'BOOK':>7} {'HIST':>7} {'PAIR_N':>7}  KICKOFF (KENYA)",
        "-" * 140,
    ]

    if not selected:
        lines.append("NO A/B/C CONSENSUS SELECTIONS — PASS")
    else:
        for x in selected:
            odds_text = "-" if x["odds"] is None else f"{x['odds']:.2f}"
            market = "O1.5" if x["direction"] == "OVER_1.5" else "U3.5"
            lines.append(
                f"{x['tier']:<5} {x['fixture']:<18} {x['league']:<10} "
                f"{market:<10} {odds_text:>6} {x['confidence']:>7.3f} "
                f"{x['book']:>7.3f} {x['hist']:>7.3f} {x['pair_support']:>7}  "
                f"{x['kickoff']}"
            )

    lines += [
        "-" * 140,
        f"Selected A/B/C     : {len(selected)}",
        f"Total events       : {len(events)}",
        "Lifecycle          : PROSPECTIVE RESEARCH / SHADOW ONLY",
        "Main DB writes     : legitimate prematch ingestion only; predictor writes 0",
        "=" * 140,
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Safe automatic VFA consensus challenger stage."
    )
    ap.add_argument("--source-file", required=True)
    args = ap.parse_args()

    source_name = Path(args.source_file).name
    source_path = PREMATCH_DIR / source_name

    print("=" * 118)
    print("VFA CONSENSUS CHALLENGER — AUTOMATIC STAGE")
    print("=" * 118)

    try:
        validate_source(source_path)
        source_sha = sha256_file(source_path)
        print("Source file       :", source_name)
        print("Source SHA256     :", source_sha)

        dry_rc, dry_out = run_cmd(
            [
                sys.executable,
                "-m",
                "ingestion.prematch.import_live_prematch",
                str(source_path),
                "--dry-run",
            ]
        )
        if dry_rc != 0:
            raise RuntimeError(f"prematch dry-run failed: exit={dry_rc}")

        already = "Already imported safely:" in dry_out

        if not already:
            if "DRY_RUN_PASS" not in dry_out:
                raise RuntimeError("prematch dry-run did not report DRY_RUN_PASS")

            backup = backup_db()
            print("Verified backup   :", backup.relative_to(ROOT))

            commit_rc, commit_out = run_cmd(
                [
                    sys.executable,
                    "-m",
                    "ingestion.prematch.import_live_prematch",
                    str(source_path),
                ]
            )
            if commit_rc != 0 or "IMPORT_PASS" not in commit_out:
                raise RuntimeError(
                    f"prematch commit failed or missing IMPORT_PASS: exit={commit_rc}"
                )
        else:
            print("Prematch DB       : already imported safely; no duplicate write")

        integrity, fk = db_health()
        print("DB integrity      :", integrity)
        print("Foreign keys      :", fk)
        if integrity != "ok" or fk:
            raise RuntimeError("main DB failed post-import integrity checks")

        pred_rc, pred_out = run_cmd(
            [
                sys.executable,
                "-m",
                "intelligence.predict_matrix_v1",
                "--source-file",
                source_name,
            ]
        )
        if pred_rc != 0:
            raise RuntimeError(f"consensus predictor failed: exit={pred_rc}")

        if "No still-prekickoff, result-unknown fixtures" in pred_out:
            print("CONSENSUS REPORT  : NOT UPDATED — no still-prekickoff targets")
            print("STATUS            : CONSENSUS_STAGE_NO_TARGETS")
            return 0

        if "INTELLIGENCE_SHADOW_PREDICTIONS_FROZEN" not in pred_out:
            raise RuntimeError(
                "predictor exited without INTELLIGENCE_SHADOW_PREDICTIONS_FROZEN"
            )

        display = build_display(source_name, source_sha)
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)

        tmp = LATEST_REPORT.with_suffix(".tmp")
        tmp.write_text(display, encoding="utf-8")
        os.replace(tmp, LATEST_REPORT)

        history = HISTORY_DIR / f"{source_path.stem}.txt"
        if not history.exists():
            history.write_text(display, encoding="utf-8")

        print(display, end="")
        print("CONSENSUS REPORT  :", LATEST_REPORT.relative_to(ROOT))
        print("CONSENSUS HISTORY :", history.relative_to(ROOT))
        print("STATUS            : CONSENSUS_STAGE_PASS")
        return 0

    except Exception as exc:
        print("CONSENSUS ERROR   :", repr(exc))
        print("TOP10 NOTE        : existing source-first freeze/report remains untouched")
        print("STATUS            : CONSENSUS_STAGE_FAIL")
        return 40


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$HELPER"

cat > "$VIEWER" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
LATEST="$ROOT/reports/consensus_live/latest_consensus.txt"
HISTORY="$ROOT/reports/consensus_live/history"

cmd="${1:-show}"

show_report() {
  if [[ -f "$LATEST" ]]; then
    cat "$LATEST"
  else
    echo "No prospective consensus report has been written yet."
    echo "Waiting for the next successful automatic consensus freeze."
  fi
}

case "$cmd" in
  show)
    show_report
    ;;
  follow)
    while true; do
      clear || true
      echo "VFA CONSENSUS CHALLENGER — auto-refresh every 2 seconds"
      echo "Press Ctrl+C to leave this view."
      echo
      show_report
      sleep 2
    done
    ;;
  history)
    mkdir -p "$HISTORY"
    ls -lt "$HISTORY"
    ;;
  *)
    echo "Usage: ./vfa_consensus [show|follow|history]"
    exit 2
    ;;
esac
SH

chmod +x "$VIEWER"

python - <<'PY'
from pathlib import Path

watcher = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO/intelligence/vfa_top10_watcher.py")
text = watcher.read_text(encoding="utf-8")

const = 'CONSENSUS_RUNNER = ROOT / "intelligence" / "vfa_consensus_stage.py"'
marker = 'log("CONSENSUS ACTION: launching safe prematch import + shadow consensus")'
has_const = const in text
has_block = marker in text

if has_const != has_block:
    raise SystemExit("REFUSED: watcher appears partially patched; inspect manually")

if not has_const:
    anchor = 'RUNNER = ROOT / "vfa_top10"\n'
    replacement = anchor + const + "\n"
    if anchor not in text:
        raise SystemExit("REFUSED: watcher RUNNER anchor not found")
    text = text.replace(anchor, replacement, 1)

    anchor2 = '        log(f"PREDICTION HISTORY: {history}")\n'
    block = """        log(f"PREDICTION HISTORY: {history}")

        # Fail-independent consensus challenger stage.
        # The source-first Top10 freeze above remains valid even if this stage fails.
        log("CONSENSUS ACTION: launching safe prematch import + shadow consensus")
        consensus = subprocess.run(
            [
                sys.executable,
                str(CONSENSUS_RUNNER),
                "--source-file",
                path.name,
            ],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )

        consensus_output = consensus.stdout or ""
        if consensus_output:
            print(
                consensus_output,
                end="" if consensus_output.endswith("\\n") else "\\n",
                flush=True,
            )

        if consensus.returncode == 0:
            log("CONSENSUS STAGE: PASS")
        else:
            log(
                f"CONSENSUS STAGE: FAILED exit={consensus.returncode}; "
                "existing Top10 freeze/report remains valid"
            )
"""
    if anchor2 not in text:
        raise SystemExit("REFUSED: watcher prediction-history anchor not found")
    text = text.replace(anchor2, block, 1)

    watcher.write_text(text, encoding="utf-8")
    print("WATCHER PATCHED:", watcher)
else:
    print("WATCHER ALREADY PATCHED:", watcher)
PY

python -m py_compile "$HELPER" "$WATCHER"
bash -n "$VIEWER"

echo
echo "Syntax checks: PASS"
echo "Helper        : $HELPER"
echo "Viewer        : $VIEWER"
echo
echo "Restarting watcher so the new stage becomes active..."
./vfa_watch restart
./vfa_watch status

echo
echo "================================================================================================"
echo "VFA CONSENSUS CHALLENGER INSTALLED"
echo "================================================================================================"
echo "Existing Top10 source-first freeze remains first and fail-independent."
echo "New automatic sequence:"
echo "  source JSON -> Top10 freeze -> safe prematch DB import -> consensus SHADOW prediction"
echo
echo "View latest consensus:"
echo "  ./vfa_consensus"
echo
echo "Follow live:"
echo "  ./vfa_consensus follow"
echo
echo "History:"
echo "  ./vfa_consensus history"
echo
echo "Settlement of result files remains MANUAL."
echo "Automatic staking remains DISABLED."
echo "================================================================================================"
