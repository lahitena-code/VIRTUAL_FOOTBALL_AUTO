#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

RUNNER="$ROOT/vfa_top10"
WATCHER="$ROOT/intelligence/vfa_top10_watcher.py"
CONTROL="$ROOT/vfa_watch"

test -x "$RUNNER" || {
  echo "ERROR: ./vfa_top10 is missing or not executable."
  exit 1
}

mkdir -p "$ROOT/intelligence" "$ROOT/intelligence/v6_1_shadow" "$ROOT/logs"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
for f in "$WATCHER" "$CONTROL"; do
  if [ -e "$f" ]; then
    cp -a "$f" "$f.bak.$stamp"
  fi
done

cat > "$WATCHER" <<'PY'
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
RUNNER = ROOT / "vfa_top10"
STATE = ROOT / "intelligence" / "v6_1_shadow" / "watch_state.json"

POLL_SECONDS = 0.10
PARSE_RETRY_SECONDS = 0.05
PARSE_RETRIES = 100

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_COLLECTOR = "SPORTYBET_PREMATCH_BROWSER_V1"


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


def load_state() -> dict:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:
        log(f"STATE WARNING: could not read {STATE.name}: {exc}")
        return {}


def save_state(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE)


def newest_prematch() -> Path | None:
    files = list(WATCH_DIR.glob("VFA_prematch_api_*.json"))
    if not files:
        return None
    return max(files, key=lambda p: (p.stat().st_mtime_ns, p.name))


def load_complete_json(path: Path) -> dict | None:
    last_size = -1
    stable_count = 0

    for _ in range(PARSE_RETRIES):
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return None

        if size > 0 and size == last_size:
            stable_count += 1
        else:
            stable_count = 0
        last_size = size

        if stable_count >= 1:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, OSError, UnicodeDecodeError):
                pass

        time.sleep(PARSE_RETRY_SECONDS)

    return None


def earliest_kickoff(payload: dict) -> str | None:
    events = payload.get("canonicalEvents") or []
    values = []
    for item in events:
        if not isinstance(item, dict):
            continue
        raw = item.get("estimateStartTime")
        if raw is None:
            event = item.get("event")
            if isinstance(event, dict):
                raw = event.get("estimateStartTime")
        try:
            ms = int(raw)
        except (TypeError, ValueError):
            continue
        values.append(ms)

    if not values:
        return None

    return datetime.fromtimestamp(
        min(values) / 1000,
        tz=timezone.utc,
    ).isoformat().replace("+00:00", "Z")


def process(path: Path, payload: dict, digest: str) -> int:
    project = payload.get("project")
    collector = payload.get("collectorVersion")
    captured = payload.get("capturedAtUTC")
    canonical = payload.get("canonicalPrematchCount")
    first = earliest_kickoff(payload)

    log("=" * 88)
    log(f"NEW PREMATCH FILE: {path.name}")
    log(f"SHA256           : {digest}")
    log(f"SOURCE CAPTURE   : {captured}")
    log(f"FIRST KICKOFF    : {first}")
    log(f"CANONICAL EVENTS : {canonical}")

    if project != EXPECTED_PROJECT:
        log(f"REFUSED: project={project!r}")
        return 20

    if collector != EXPECTED_COLLECTOR:
        log(f"REFUSED: collectorVersion={collector!r}")
        return 21

    try:
        count = int(canonical)
    except (TypeError, ValueError):
        count = 0

    if count <= 0:
        log("REFUSED: no canonical prematch events")
        return 22

    log("ACTION: launching ./vfa_top10 immediately")

    completed = subprocess.run(
        [str(RUNNER)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )

    log(f"./vfa_top10 EXIT CODE: {completed.returncode}")
    log("=" * 88)
    return int(completed.returncode)


def main() -> int:
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    STATE.parent.mkdir(parents=True, exist_ok=True)

    state = load_state()
    last_name = state.get("filename")
    last_sha = state.get("sha256")

    log("VFA TOP10 WATCHER STARTED")
    log(f"WATCHING: {WATCH_DIR}")
    log(f"POLL INTERVAL: {POLL_SECONDS:.2f}s")
    log("MODE: source-file trigger -> existing ./vfa_top10")
    log("MAIN DB WRITES BY WATCHER: 0")
    log("CTRL-C only stops foreground mode; nohup mode uses ./vfa_watch stop")

    while True:
        try:
            path = newest_prematch()

            if path is None:
                time.sleep(POLL_SECONDS)
                continue

            payload = load_complete_json(path)
            if payload is None:
                log(f"WAITING: file not yet complete/parseable: {path.name}")
                time.sleep(POLL_SECONDS)
                continue

            digest = sha256(path)

            if path.name == last_name and digest == last_sha:
                time.sleep(POLL_SECONDS)
                continue

            rc = process(path, payload, digest)

            state = {
                "filename": path.name,
                "sha256": digest,
                "processedAtUTC": utc_now(),
                "runnerExitCode": rc,
                "sourceCapturedAtUTC": payload.get("capturedAtUTC"),
                "earliestKickoffUTC": earliest_kickoff(payload),
            }
            save_state(state)

            last_name = path.name
            last_sha = digest

            time.sleep(POLL_SECONDS)

        except KeyboardInterrupt:
            log("WATCHER STOPPED")
            return 0
        except Exception as exc:
            log(f"WATCHER ERROR: {type(exc).__name__}: {exc}")
            time.sleep(0.5)


if __name__ == "__main__":
    raise SystemExit(main())
PY

cat > "$CONTROL" <<'SH'
#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/vfa_top10_watcher.py"
PIDFILE="$ROOT/.vfa_top10_watch.pid"
LOG="$ROOT/logs/vfa_top10_watch.log"

mkdir -p "$ROOT/logs"

alive() {
  [ -f "$PIDFILE" ] || return 1
  pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null
}

case "${1:-status}" in
  start)
    if alive; then
      echo "VFA WATCHER ALREADY RUNNING — PID $(cat "$PIDFILE")"
      exit 0
    fi

    rm -f "$PIDFILE"
    nohup python -u "$PY" >> "$LOG" 2>&1 < /dev/null &
    pid=$!
    echo "$pid" > "$PIDFILE"
    sleep 0.4

    if kill -0 "$pid" 2>/dev/null; then
      echo "VFA WATCHER STARTED — PID $pid"
      echo "LOG: $LOG"
      exit 0
    fi

    echo "ERROR: watcher failed to start."
    tail -40 "$LOG" 2>/dev/null || true
    exit 1
    ;;

  stop)
    if ! alive; then
      echo "VFA WATCHER IS NOT RUNNING"
      rm -f "$PIDFILE"
      exit 0
    fi

    pid="$(cat "$PIDFILE")"
    kill "$pid"
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      if ! kill -0 "$pid" 2>/dev/null; then
        rm -f "$PIDFILE"
        echo "VFA WATCHER STOPPED"
        exit 0
      fi
      sleep 0.2
    done

    kill -9 "$pid" 2>/dev/null || true
    rm -f "$PIDFILE"
    echo "VFA WATCHER STOPPED"
    ;;

  restart)
    "$0" stop
    "$0" start
    ;;

  status)
    if alive; then
      echo "VFA WATCHER: RUNNING — PID $(cat "$PIDFILE")"
      echo "LOG: $LOG"
    else
      echo "VFA WATCHER: STOPPED"
      rm -f "$PIDFILE"
    fi
    ;;

  log)
    tail -80 "$LOG" 2>/dev/null || echo "No watcher log yet."
    ;;

  follow)
    touch "$LOG"
    tail -f "$LOG"
    ;;

  foreground)
    exec python -u "$PY"
    ;;

  *)
    echo "Usage: ./vfa_watch {start|stop|restart|status|log|follow|foreground}"
    exit 2
    ;;
esac
SH

chmod +x "$WATCHER" "$CONTROL"
python -m py_compile "$WATCHER"

echo "============================================================"
echo "VFA AUTOMATIC TOP10 WATCHER INSTALLED"
echo "============================================================"
echo "Watcher : $WATCHER"
echo "Control : $CONTROL"
echo
echo "Starting watcher now..."
"$CONTROL" start
echo
"$CONTROL" status
echo
echo "USE LATER:"
echo "  ./vfa_watch status"
echo "  ./vfa_watch log"
echo "  ./vfa_watch stop"
echo "  ./vfa_watch start"
echo
echo "IMPORTANT:"
echo "The watcher survives terminal closure via nohup."
echo "If the Lightning machine/studio itself restarts, run: ./vfa_watch start"
