#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
VALUE_PY="$ROOT/intelligence/value_shadow/vfa_value_challenger_v1.py"
VALUE_CTL="$ROOT/vfa_value"
VW_PY="$ROOT/intelligence/value_shadow/vfa_value_watcher.py"
VW_CTL="$ROOT/vfa_value_watch"
SUP_PY="$ROOT/intelligence/vfa_service_supervisor.py"
SUP_CTL="$ROOT/vfa_supervisor"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

required=(
  "$VALUE_PY"
  "$VALUE_CTL"
  "$SUP_PY"
  "$SUP_CTL"
  "$ROOT/vfa_bridge"
  "$ROOT/vfa_watch"
  "$ROOT/reports/consensus_live/history"
)

for f in "${required[@]}"; do
  if [[ ! -e "$f" ]]; then
    echo "REFUSED: required project component missing: $f"
    exit 1
  fi
done

mkdir -p "$ROOT/intelligence/value_shadow" "$ROOT/logs" "$BACKUP_DIR"

cp "$VALUE_PY" "$BACKUP_DIR/vfa_value_challenger_v1_before_autowatch_${STAMP}.py"
cp "$VALUE_CTL" "$BACKUP_DIR/vfa_value_before_autowatch_${STAMP}"
cp "$SUP_PY" "$BACKUP_DIR/vfa_service_supervisor_before_valuewatch_${STAMP}.py"
cp "$SUP_CTL" "$BACKUP_DIR/vfa_supervisor_before_valuewatch_${STAMP}"

echo "Backups created under: $BACKUP_DIR"

echo "Stopping supervisor briefly for safe patch..."
"$SUP_CTL" stop || true

python - <<'PY_PATCH_VALUE'
from pathlib import Path

root = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
p = root / "intelligence/value_shadow/vfa_value_challenger_v1.py"
s = p.read_text(encoding="utf-8")

needle = '''def parse_kickoff(text: str) -> datetime:
'''
insert = '''def consensus_report_for_source(source_file: str) -> Path | None:
    p = CONSENSUS_DIR / (Path(source_file).stem + ".txt")
    return p if p.exists() else None


def parse_kickoff(text: str) -> datetime:
'''
if needle not in s:
    raise SystemExit("REFUSED: value engine patch point 1 not found")
s = s.replace(needle, insert, 1)

needle = '''def freeze() -> int:
    report = latest_consensus_report()
    if report is None:
        print("REFUSED: no consensus history report found")
        return 2
'''
replacement = '''def freeze(source_file: str | None = None) -> int:
    report = consensus_report_for_source(source_file) if source_file else latest_consensus_report()
    if report is None:
        if source_file:
            print(f"REFUSED: consensus history report not found for source: {source_file}")
        else:
            print("REFUSED: no consensus history report found")
        return 2
'''
if needle not in s:
    raise SystemExit("REFUSED: value engine patch point 2 not found")
s = s.replace(needle, replacement, 1)

needle = '''    ap.add_argument(
        "action",
        nargs="?",
        choices=("status", "freeze", "show", "score"),
        default="status",
    )
    args = ap.parse_args()
'''
replacement = '''    ap.add_argument(
        "action",
        nargs="?",
        choices=("status", "freeze", "show", "score"),
        default="status",
    )
    ap.add_argument(
        "source",
        nargs="?",
        default=None,
        help="Exact VFA_prematch_api_*.json source for a source-specific freeze.",
    )
    args = ap.parse_args()
'''
if needle not in s:
    raise SystemExit("REFUSED: value engine patch point 3 not found")
s = s.replace(needle, replacement, 1)

needle = '''    if args.action == "freeze":
        return freeze()
'''
replacement = '''    if args.action == "freeze":
        return freeze(args.source)
'''
if needle not in s:
    raise SystemExit("REFUSED: value engine patch point 4 not found")
s = s.replace(needle, replacement, 1)

p.write_text(s, encoding="utf-8")
PY_PATCH_VALUE

cat > "$VALUE_CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

if [[ $# -eq 0 ]]; then
  set -- status
fi

exec python -m intelligence.value_shadow.vfa_value_challenger_v1 "$@"
SH
chmod +x "$VALUE_CTL"

cat > "$VW_PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
CONSENSUS_DIR = ROOT / "reports" / "consensus_live" / "history"
VALUE_CTL = ROOT / "vfa_value"
FREEZE_DIR = ROOT / "intelligence" / "value_shadow" / "freezes"
STATE_FILE = ROOT / "intelligence" / "value_shadow" / "vfa_value_watch_state.json"

POLL_SECONDS = 0.10
RETRY_SECONDS = 5.0
COMMAND_TIMEOUT = 15

running = True
stable = {}
last_attempt = {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def log(msg: str) -> None:
    print(f"[{utc_now()}] {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"processed": {}}
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {"processed": {}}
        if not isinstance(d.get("processed"), dict):
            d["processed"] = {}
        return d
    except Exception:
        return {"processed": {}}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def stop_handler(signum, frame) -> None:
    global running
    running = False
    log(f"VALUE WATCHER STOP SIGNAL: {signum}")


def parse_identity(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    sm = re.search(r"^Source file\s*:\s*(\S+)\s*$", text, flags=re.MULTILINE)
    hm = re.search(r"^Source SHA256\s*:\s*([0-9a-fA-F]{64})\s*$", text, flags=re.MULTILINE)
    if not sm or not hm:
        raise RuntimeError("consensus report identity not complete yet")
    return sm.group(1), hm.group(1).lower()


def run_freeze(source_file: str) -> tuple[int, str]:
    try:
        p = subprocess.run(
            [str(VALUE_CTL), "freeze", source_file],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
        return int(p.returncode), p.stdout or ""
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        return 124, out + "\nTIMEOUT"
    except Exception as exc:
        return 125, f"{type(exc).__name__}: {exc}"


def freeze_path_for_source(source_file: str) -> Path:
    return FREEZE_DIR / (Path(source_file).stem + ".json")


def main() -> int:
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    state = load_state()
    processed = state["processed"]

    log("=" * 92)
    log("VFA VALUE FREEZE WATCHER STARTED")
    log(f"CONSENSUS DIR: {CONSENSUS_DIR}")
    log(f"POLL INTERVAL: {POLL_SECONDS:.2f}s")
    log("ACTION: exact-source ./vfa_value freeze <source>")
    log("MAIN DB WRITES BY VALUE WATCHER: 0")
    log("AUTOMATIC STAKING: DISABLED")
    log("LATE/RETRO FREEZE: REFUSED BY VALUE ENGINE")
    log("=" * 92)

    while running:
        reports = sorted(
            CONSENSUS_DIR.glob("VFA_prematch_api_*.txt"),
            key=lambda p: (p.stat().st_mtime_ns, p.name),
        )
        now_mono = time.monotonic()

        for path in reports:
            try:
                stat = path.stat()
                sig = (stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                continue

            prior_sig = stable.get(path.name)
            stable[path.name] = sig
            if prior_sig != sig:
                continue

            try:
                report_sha = sha256_file(path)
                source_file, source_sha = parse_identity(path)
            except Exception:
                continue

            done = processed.get(path.name)
            if isinstance(done, dict) and done.get("reportSha256") == report_sha:
                continue

            fp = freeze_path_for_source(source_file)
            if fp.exists():
                try:
                    frozen = json.loads(fp.read_text(encoding="utf-8"))
                except Exception:
                    frozen = {}
                if (
                    frozen.get("sourceFile") == source_file
                    and frozen.get("sourceSha256") == source_sha
                ):
                    processed[path.name] = {
                        "reportSha256": report_sha,
                        "sourceFile": source_file,
                        "sourceSha256": source_sha,
                        "outcome": "EXISTING_FREEZE",
                        "processedAtUTC": utc_now(),
                    }
                    save_state(state)
                    log(f"ALREADY FROZEN: {source_file}")
                    continue

            last = last_attempt.get(path.name, 0.0)
            if now_mono - last < RETRY_SECONDS:
                continue
            last_attempt[path.name] = now_mono

            log("-" * 92)
            log(f"NEW CONSENSUS REPORT: {path.name}")
            log(f"SOURCE FILE         : {source_file}")
            log(f"SOURCE SHA256       : {source_sha}")
            log("ACTION              : launching exact-source value freeze")

            rc, out = run_freeze(source_file)
            compact = " | ".join(line.strip() for line in out.splitlines() if line.strip())
            if compact:
                log(f"VALUE FREEZE OUTPUT : {compact}")
            log(f"VALUE FREEZE EXIT   : {rc}")

            written = rc == 0 and (
                "FREEZE STATUS     : WRITTEN" in out
                or "STATUS: IMMUTABLE_EXISTING_FREEZE" in out
            )
            late = (
                "REFUSED — FIRST KICKOFF ALREADY PASSED" in out
                or "REFUSED - FIRST KICKOFF ALREADY PASSED" in out
            )

            if written:
                outcome = "WRITTEN" if "FREEZE STATUS     : WRITTEN" in out else "EXISTING_FREEZE"
                processed[path.name] = {
                    "reportSha256": report_sha,
                    "sourceFile": source_file,
                    "sourceSha256": source_sha,
                    "outcome": outcome,
                    "processedAtUTC": utc_now(),
                }
                save_state(state)
                log(f"VALUE WATCH RESULT  : {outcome}")
            elif late:
                processed[path.name] = {
                    "reportSha256": report_sha,
                    "sourceFile": source_file,
                    "sourceSha256": source_sha,
                    "outcome": "LATE_REFUSED",
                    "processedAtUTC": utc_now(),
                }
                save_state(state)
                log("VALUE WATCH RESULT  : LATE_REFUSED — no retro-freeze")
            else:
                log("VALUE WATCH RESULT  : RETRY LATER — no state marked complete")

        slept = 0.0
        while running and slept < POLL_SECONDS:
            step = min(0.05, POLL_SECONDS - slept)
            time.sleep(step)
            slept += step

    log("VFA VALUE FREEZE WATCHER EXITING")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
chmod +x "$VW_PY"

cat > "$VW_CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/value_shadow/vfa_value_watcher.py"
PIDFILE="$ROOT/intelligence/value_shadow/vfa_value_watcher.pid"
LOG="$ROOT/logs/vfa_value_watch.log"

cd "$ROOT"
mkdir -p "$ROOT/logs" "$ROOT/intelligence/value_shadow"

is_running() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid
  pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

start_watcher() {
  if is_running; then
    echo "VFA VALUE WATCHER: ALREADY RUNNING — PID $(cat "$PIDFILE")"
    echo "LOG: $LOG"
    return 0
  fi
  rm -f "$PIDFILE"
  nohup python -u "$PY" >> "$LOG" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$PIDFILE"
  sleep 1
  if kill -0 "$pid" 2>/dev/null; then
    echo "VFA VALUE WATCHER STARTED — PID $pid"
    echo "LOG: $LOG"
  else
    echo "VFA VALUE WATCHER FAILED TO START"
    tail -50 "$LOG" || true
    rm -f "$PIDFILE"
    exit 1
  fi
}

stop_watcher() {
  if ! is_running; then
    echo "VFA VALUE WATCHER IS NOT RUNNING"
    rm -f "$PIDFILE"
    return 0
  fi
  local pid
  pid="$(cat "$PIDFILE")"
  kill "$pid" 2>/dev/null || true
  for _ in 1 2 3 4 5; do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$PIDFILE"
      echo "VFA VALUE WATCHER STOPPED"
      return 0
    fi
    sleep 1
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  echo "VFA VALUE WATCHER STOPPED — forced after timeout"
}

status_watcher() {
  if is_running; then
    echo "VFA VALUE WATCHER: RUNNING — PID $(cat "$PIDFILE")"
    echo "LOG: $LOG"
    return 0
  fi
  echo "VFA VALUE WATCHER: STOPPED"
  return 1
}

case "${1:-status}" in
  start)      start_watcher ;;
  stop)       stop_watcher ;;
  restart)    stop_watcher; start_watcher ;;
  status)     status_watcher ;;
  log)        tail -100 "$LOG" ;;
  follow)     touch "$LOG"; tail -f "$LOG" ;;
  foreground) exec python -u "$PY" ;;
  *)
    echo "Usage: ./vfa_value_watch {start|stop|restart|status|log|follow|foreground}"
    exit 2
    ;;
esac
SH
chmod +x "$VW_CTL"

cat > "$SUP_PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
BRIDGE = ROOT / "vfa_bridge"
WATCH = ROOT / "vfa_watch"
VALUE_WATCH = ROOT / "vfa_value_watch"

CHECK_SECONDS = 10
COMMAND_TIMEOUT = 8
running = True


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def log(message: str) -> None:
    print(f"[{utc_now()}] {message}", flush=True)


def stop_handler(signum, frame) -> None:
    global running
    running = False
    log(f"SUPERVISOR STOP SIGNAL: {signum}")


def run_cmd(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(
            list(args),
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
        return int(p.returncode), (p.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    except Exception as exc:
        return 125, f"{type(exc).__name__}: {exc}"


def bridge_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(BRIDGE), "health")
    compact = " ".join(out.split())
    ok = (
        rc == 0
        and '"ok":true' in compact.replace(" ", "").lower()
        and "VFA_BRIDGE_RECEIVER_V1" in out
    )
    return ok, out


def watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(WATCH), "status")
    return rc == 0 and "VFA WATCHER: RUNNING" in out, out


def value_watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(VALUE_WATCH), "status")
    return rc == 0 and "VFA VALUE WATCHER: RUNNING" in out, out


def recover(label: str, ctl: Path, health_fn) -> bool:
    log(f"{label} UNHEALTHY — attempting safe start")
    rc, out = run_cmd(str(ctl), "start")
    if out:
        log(f"{label} START OUTPUT: {' | '.join(out.splitlines())}")
    time.sleep(1)
    ok, detail = health_fn()
    if ok:
        log(f"{label} RECOVERY: PASS")
        return True
    log(f"{label} RECOVERY: FAIL rc={rc} detail={' | '.join(detail.splitlines())}")
    return False


def main() -> int:
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    log("=" * 92)
    log("VFA SERVICE SUPERVISOR V2 STARTED")
    log(f"ROOT: {ROOT}")
    log(f"CHECK INTERVAL: {CHECK_SECONDS}s")
    log("GUARDS: bridge + prematch watcher + value-freeze watcher")
    log("MAIN DB WRITES: 0")
    log("PREDICTION/MODEL/POLICY WRITES BY SUPERVISOR: 0")
    log("=" * 92)

    last = {"BRIDGE": None, "WATCHER": None, "VALUE WATCHER": None}

    while running:
        checks = [
            ("BRIDGE", BRIDGE, bridge_healthy),
            ("WATCHER", WATCH, watcher_healthy),
            ("VALUE WATCHER", VALUE_WATCH, value_watcher_healthy),
        ]

        states = []
        for label, ctl, fn in checks:
            ok, detail = fn()
            states.append((label, ctl, fn, ok, detail))
            if last[label] is None or ok != last[label]:
                log(f"{label} STATE: {'HEALTHY' if ok else 'UNHEALTHY'}")
                if not ok and detail:
                    log(f"{label} DETAIL: {' | '.join(detail.splitlines())}")
            last[label] = ok

        for label, ctl, fn, ok, detail in states:
            if not ok:
                last[label] = recover(label, ctl, fn)

        slept = 0
        while running and slept < CHECK_SECONDS:
            time.sleep(1)
            slept += 1

    log("VFA SERVICE SUPERVISOR EXITING")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

python -m py_compile "$VALUE_PY"
python -m py_compile "$VW_PY"
python -m py_compile "$SUP_PY"
bash -n "$VALUE_CTL"
bash -n "$VW_CTL"
bash -n "$SUP_CTL"

echo
echo "Syntax checks: PASS"
echo "Value engine patched for exact-source freezes."
echo "Value watcher: $VW_PY"
echo "Supervisor upgraded to monitor 3 services."
echo

echo "Starting value watcher..."
"$VW_CTL" start

echo
echo "Restarting upgraded supervisor..."
"$SUP_CTL" start
sleep 2

echo
echo "Service status:"
"$SUP_CTL" status
"$ROOT/vfa_bridge" status || true
"$ROOT/vfa_watch" status || true
"$VW_CTL" status

echo
echo "Recent supervisor log:"
tail -30 "$ROOT/logs/vfa_supervisor.log" || true

echo
echo "Recent value watcher log:"
tail -40 "$ROOT/logs/vfa_value_watch.log" || true

echo
echo "================================================================================================================"
echo "VFA VALUE AUTO-FREEZE RELIABILITY PATCH INSTALLED"
echo "================================================================================================================"
echo "Supervisor now protects:"
echo "  1) bridge"
echo "  2) prematch/top10 watcher"
echo "  3) value-freeze watcher"
echo
echo "Value watcher:"
echo "  - polls new immutable consensus reports every 0.10s"
echo "  - calls ./vfa_value freeze with the EXACT source prematch filename"
echo "  - persists processed report SHA/state across restarts"
echo "  - retries transient failures"
echo "  - records late refusals instead of retro-freezing"
echo
echo "Safety:"
echo "  main DB writes     : 0"
echo "  automatic staking : DISABLED"
echo "  consensus policy  : UNCHANGED"
echo "  retro-freeze      : REFUSED"
echo
echo "Commands:"
echo "  ./vfa_value_watch status"
echo "  ./vfa_value_watch log"
echo "  ./vfa_value_watch follow"
echo "  ./vfa_supervisor status"
echo
echo "After a FULL Lightning Studio restart:"
echo "  ./vfa_supervisor start"
echo "The supervisor will start any missing child service."
echo "================================================================================================================"
