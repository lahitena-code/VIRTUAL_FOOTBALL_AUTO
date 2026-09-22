#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/vfa_service_supervisor.py"
CTL="$ROOT/vfa_supervisor"
LOG="$ROOT/logs/vfa_supervisor.log"
PIDFILE="$ROOT/intelligence/vfa_supervisor.pid"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

for f in "$ROOT/vfa_bridge" "$ROOT/vfa_watch"; do
  if [[ ! -x "$f" ]]; then
    echo "REFUSED: required control command missing/not executable: $f"
    exit 1
  fi
done

mkdir -p "$BACKUP_DIR" "$ROOT/logs" "$ROOT/intelligence"

if [[ -f "$PY" ]]; then
  cp "$PY" "$BACKUP_DIR/vfa_service_supervisor_before_${STAMP}.py"
  echo "PY BACKUP  : $BACKUP_DIR/vfa_service_supervisor_before_${STAMP}.py"
fi

if [[ -f "$CTL" ]]; then
  cp "$CTL" "$BACKUP_DIR/vfa_supervisor_before_${STAMP}"
  echo "CTL BACKUP : $BACKUP_DIR/vfa_supervisor_before_${STAMP}"
fi

cat > "$PY" <<'PY'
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
    compact = "".join(out.split()).lower()
    ok = rc == 0 and '"ok":true' in compact and "VFA_BRIDGE_RECEIVER_V1" in out
    return ok, out


def watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(WATCH), "status")
    return (rc == 0 and "VFA WATCHER: RUNNING" in out), out


def recover_bridge() -> bool:
    log("BRIDGE UNHEALTHY — attempting safe start")
    rc, out = run_cmd(str(BRIDGE), "start")
    if out:
        log(f"BRIDGE START OUTPUT: {' | '.join(out.splitlines())}")
    time.sleep(1)
    ok, health = bridge_healthy()
    if ok:
        log("BRIDGE RECOVERY: PASS")
        return True
    log(f"BRIDGE RECOVERY: FAIL rc={rc} health={' | '.join(health.splitlines())}")
    return False


def recover_watcher() -> bool:
    log("WATCHER UNHEALTHY — attempting safe start")
    rc, out = run_cmd(str(WATCH), "start")
    if out:
        log(f"WATCHER START OUTPUT: {' | '.join(out.splitlines())}")
    time.sleep(1)
    ok, status = watcher_healthy()
    if ok:
        log("WATCHER RECOVERY: PASS")
        return True
    log(f"WATCHER RECOVERY: FAIL rc={rc} status={' | '.join(status.splitlines())}")
    return False


def main() -> int:
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    log("=" * 88)
    log("VFA SERVICE SUPERVISOR STARTED")
    log(f"ROOT: {ROOT}")
    log(f"CHECK INTERVAL: {CHECK_SECONDS}s")
    log("GUARDS: bridge health + watcher running status")
    log("MAIN DB WRITES: 0")
    log("PREDICTION/MODEL/POLICY WRITES: 0")
    log("=" * 88)

    last_bridge = None
    last_watch = None

    while running:
        b_ok, b_out = bridge_healthy()
        w_ok, w_out = watcher_healthy()

        if last_bridge is None or b_ok != last_bridge:
            log(f"BRIDGE STATE: {'HEALTHY' if b_ok else 'UNHEALTHY'}")
            if not b_ok and b_out:
                log(f"BRIDGE DETAIL: {' | '.join(b_out.splitlines())}")
        if last_watch is None or w_ok != last_watch:
            log(f"WATCHER STATE: {'HEALTHY' if w_ok else 'UNHEALTHY'}")
            if not w_ok and w_out:
                log(f"WATCHER DETAIL: {' | '.join(w_out.splitlines())}")

        last_bridge = b_ok
        last_watch = w_ok

        if not b_ok:
            last_bridge = recover_bridge()

        if not w_ok:
            last_watch = recover_watcher()

        slept = 0
        while running and slept < CHECK_SECONDS:
            time.sleep(1)
            slept += 1

    log("VFA SERVICE SUPERVISOR EXITING")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$PY"

cat > "$CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/vfa_service_supervisor.py"
PIDFILE="$ROOT/intelligence/vfa_supervisor.pid"
LOG="$ROOT/logs/vfa_supervisor.log"

cd "$ROOT"
mkdir -p "$ROOT/logs" "$ROOT/intelligence"

is_running() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid
  pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

start_supervisor() {
  if is_running; then
    echo "VFA SUPERVISOR: ALREADY RUNNING — PID $(cat "$PIDFILE")"
    echo "LOG: $LOG"
    return 0
  fi

  rm -f "$PIDFILE"
  nohup python -u "$PY" >> "$LOG" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$PIDFILE"
  sleep 1

  if kill -0 "$pid" 2>/dev/null; then
    echo "VFA SUPERVISOR STARTED — PID $pid"
    echo "LOG: $LOG"
  else
    echo "VFA SUPERVISOR FAILED TO START"
    tail -40 "$LOG" || true
    rm -f "$PIDFILE"
    exit 1
  fi
}

stop_supervisor() {
  if ! is_running; then
    echo "VFA SUPERVISOR IS NOT RUNNING"
    rm -f "$PIDFILE"
    return 0
  fi

  local pid
  pid="$(cat "$PIDFILE")"
  kill "$pid" 2>/dev/null || true

  for _ in 1 2 3 4 5; do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$PIDFILE"
      echo "VFA SUPERVISOR STOPPED"
      return 0
    fi
    sleep 1
  done

  kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  echo "VFA SUPERVISOR STOPPED — forced after timeout"
}

status_supervisor() {
  if is_running; then
    echo "VFA SUPERVISOR: RUNNING — PID $(cat "$PIDFILE")"
    echo "LOG: $LOG"
    return 0
  fi
  echo "VFA SUPERVISOR: STOPPED"
  return 1
}

case "${1:-status}" in
  start) start_supervisor ;;
  stop) stop_supervisor ;;
  restart) stop_supervisor; start_supervisor ;;
  status) status_supervisor ;;
  log) tail -80 "$LOG" ;;
  follow) touch "$LOG"; tail -f "$LOG" ;;
  foreground) exec python -u "$PY" ;;
  *)
    echo "Usage: ./vfa_supervisor {start|stop|restart|status|log|follow|foreground}"
    exit 2
    ;;
esac
SH

chmod +x "$CTL"

python -m py_compile "$PY"
bash -n "$CTL"

echo
echo "Syntax checks: PASS"
echo "Supervisor   : $PY"
echo "Control      : $CTL"
echo "Log          : $LOG"
echo
echo "Starting supervisor..."
"$CTL" start
sleep 2
"$CTL" status
echo
echo "Recent supervisor log:"
tail -30 "$LOG" || true
echo
echo "=============================================================================================="
echo "VFA SERVICE SUPERVISOR INSTALLED"
echo "=============================================================================================="
echo "Monitors every 10 seconds:"
echo "  - ./vfa_bridge health"
echo "  - ./vfa_watch status"
echo
echo "Automatically safe-starts either service if it dies."
echo "Does NOT write to the main DB."
echo "Does NOT alter predictions, thresholds, models, freezes, results, or staking."
echo
echo "Commands:"
echo "  ./vfa_supervisor status"
echo "  ./vfa_supervisor log"
echo "  ./vfa_supervisor follow"
echo "  ./vfa_supervisor restart"
echo
echo "IMPORTANT: this protects services while the Lightning Studio machine is running."
echo "It cannot prevent Lightning itself from suspending/stopping the machine."
echo "After a full Studio restart, run: ./vfa_supervisor start"
echo "=============================================================================================="
