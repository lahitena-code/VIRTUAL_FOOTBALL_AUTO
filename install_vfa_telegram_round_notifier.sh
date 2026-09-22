#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="$ROOT/intelligence/backups/telegram_notifier_$TS"
mkdir -p "$BACKUP_DIR" "$ROOT/intelligence/notifications" "$ROOT/logs"

echo "===== VFA TELEGRAM ROUND NOTIFIER INSTALLER ====="
echo "ROOT: $ROOT"
echo "BACKUP: $BACKUP_DIR"

[[ -s "$ROOT/.vfa_telegram_token" ]] || { echo "ERROR: .vfa_telegram_token missing/empty"; exit 1; }
[[ -s "$ROOT/.vfa_telegram_chat_id" ]] || { echo "ERROR: .vfa_telegram_chat_id missing/empty"; exit 1; }
[[ -f "$ROOT/intelligence/vfa_service_supervisor.py" ]] || { echo "ERROR: supervisor missing"; exit 1; }

cp -a "$ROOT/intelligence/vfa_service_supervisor.py" "$BACKUP_DIR/vfa_service_supervisor.py"
[[ -f "$ROOT/vfa_telegram_watch" ]] && cp -a "$ROOT/vfa_telegram_watch" "$BACKUP_DIR/vfa_telegram_watch" || true
[[ -f "$ROOT/intelligence/notifications/vfa_telegram_notifier.py" ]] && cp -a "$ROOT/intelligence/notifications/vfa_telegram_notifier.py" "$BACKUP_DIR/vfa_telegram_notifier.py" || true

cat > "$ROOT/intelligence/notifications/vfa_telegram_notifier.py" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, json, os, signal, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
FREEZE_DIR = ROOT / "intelligence" / "value_shadow" / "freezes"
TOKEN_FILE = ROOT / ".vfa_telegram_token"
CHAT_FILE = ROOT / ".vfa_telegram_chat_id"
STATE_FILE = ROOT / "intelligence" / "notifications" / "vfa_telegram_state.json"
POLL_SECONDS = 0.50
RETRY_SECONDS = 20.0
HTTP_TIMEOUT = 12
TELEGRAM_SAFE_CHARS = 3400
running = True
stable = {}
last_attempt = {}

def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def log(msg):
    print(f"[{utc_now()}] {msg}", flush=True)

def sha256_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

def load_state():
    if not STATE_FILE.exists():
        return {"initialized": False, "processed": {}}
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        d.setdefault("initialized", True)
        if not isinstance(d.get("processed"), dict):
            d["processed"] = {}
        return d
    except Exception:
        return {"initialized": False, "processed": {}}

def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)

def stop_handler(signum, frame):
    global running
    running = False
    log(f"TELEGRAM WATCHER STOP SIGNAL: {signum}")

def secrets():
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    chat_id = CHAT_FILE.read_text(encoding="utf-8").strip()
    if not token or not chat_id:
        raise RuntimeError("telegram token/chat id missing")
    return token, chat_id

def telegram_send(text):
    token, chat_id = secrets()
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
        headers={"Content-Type":"application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            d = json.loads(resp.read().decode("utf-8", errors="replace"))
        return (True, "PASS") if d.get("ok") else (False, str(d.get("description") or "ok=false"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return False, f"HTTP {exc.code}: {body[:300]}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"

def pct(v):
    try: return f"{float(v)*100:.1f}%"
    except Exception: return "-"

def pp(v):
    try: return f"{float(v)*100:+.2f}pp"
    except Exception: return "-"

def ev(v):
    try: return f"{float(v)*100:+.2f}%"
    except Exception: return "-"

def row_line(r, include_value=False):
    s = f"{r.get('fixture','?')} | {r.get('league','?')} | {r.get('market','?')} @{r.get('odds','?')} | KO {r.get('kickoff','?')}"
    if include_value:
        s += f"\n  Value {r.get('value_tier','?')} | Source {r.get('tier','?')} | Hist {pct(r.get('hist_prob'))} | BE {pct(r.get('breakeven'))} | Edge {pp(r.get('prob_edge'))} | EV {ev(r.get('expected_roi'))}"
    return s

def chunk_section(title, lines, prefix):
    if not lines:
        return [f"{prefix}\n{title}\nNONE"]
    parts, cur = [], f"{prefix}\n{title}"
    for line in lines:
        cand = cur + "\n\n" + line
        if len(cand) > TELEGRAM_SAFE_CHARS and cur != f"{prefix}\n{title}":
            parts.append(cur)
            cur = f"{prefix}\n{title} (continued)\n\n{line}"
        else:
            cur = cand
    parts.append(cur)
    return parts

def delivery_label(first_kickoff_utc):
    if not first_kickoff_utc:
        return "UNKNOWN"
    try:
        ko = datetime.fromisoformat(first_kickoff_utc.replace("Z","+00:00"))
        return "ON-TIME" if datetime.now(timezone.utc) < ko else "LATE DELIVERY (freeze itself remains prospective)"
    except Exception:
        return "UNKNOWN"

def build_messages(d, freeze_name):
    rows = d.get("rows")
    if not isinstance(rows, list):
        raise RuntimeError("freeze rows missing")
    source = d.get("sourceFile") or freeze_name
    value_rows = [r for r in rows if r.get("value_tier") not in (None,"","PASS")]
    tier_a = [r for r in rows if r.get("tier") == "A"]
    tier_b = [r for r in rows if r.get("tier") == "B"]
    c_value = [r for r in value_rows if r.get("tier") == "C"]
    prefix = f"⚡ VFA ROUND ALERT\n{Path(str(source)).name}"

    summary = [
        f"Freeze: {d.get('generatedKenya','?')}",
        f"First kickoff: {d.get('firstKickoffKenya','?')}",
        f"Delivery: {delivery_label(d.get('firstKickoffUTC'))}",
        f"Authorization: {d.get('authorization','?')}",
        "",
    ]
    if value_rows:
        summary.append(f"VALUE CHALLENGER — {len(value_rows)} PICK(S)")
        for i,r in enumerate(value_rows,1):
            flag = " ⚠ SOURCE TIER C" if r.get("tier") == "C" else ""
            summary.append(f"{i}. {row_line(r, True)}{flag}")
    else:
        summary.append("VALUE CHALLENGER — NO QUALIFYING PICKS")
    if c_value:
        summary += ["", "⚠⚠ SOURCE TIER C VALUE ALERT ⚠⚠"]
        for r in c_value:
            summary.append(f"{r.get('fixture','?')} {r.get('market','?')} @{r.get('odds','?')} | Value {r.get('value_tier','?')} | EV {ev(r.get('expected_roi'))}")

    messages = chunk_section("VALUE / ROUND SUMMARY", ["\n".join(summary)], prefix)
    a_lines = [f"{i}. {row_line(r)}" for i,r in enumerate(tier_a,1)]
    b_lines = [f"{i}. {row_line(r)}" for i,r in enumerate(tier_b,1)]
    messages += chunk_section(f"CONSENSUS TIER A — {len(tier_a)}", a_lines, prefix)
    messages += chunk_section(f"CONSENSUS TIER B — {len(tier_b)}", b_lines, prefix)
    return messages

def validate_freeze(d):
    if d.get("authorization") != "SHADOW_ONLY / PASS_ONLY":
        raise RuntimeError(f"unexpected authorization: {d.get('authorization')}")
    if d.get("model") != "VFA_VALUE_FILTER_V1":
        raise RuntimeError(f"unexpected model: {d.get('model')}")
    if not isinstance(d.get("rows"), list):
        raise RuntimeError("rows missing")

def initialize_baseline(state):
    files = sorted(FREEZE_DIR.glob("*.json"))
    for path in files:
        try: sha = sha256_file(path)
        except Exception: continue
        state["processed"][path.name] = {
            "freezeSha256": sha,
            "complete": True,
            "partsSent": [],
            "outcome": "BASELINE_EXISTING_NOT_SENT",
            "processedAtUTC": utc_now(),
        }
    state["initialized"] = True
    state["initializedAtUTC"] = utc_now()
    save_state(state)
    log(f"BASELINE ARMED: {len(files)} existing freeze(s) marked seen; no retro alerts sent")

def send_freeze(path, state, force=False):
    sha = sha256_file(path)
    prior = state["processed"].get(path.name)
    if prior and prior.get("freezeSha256") != sha:
        log(f"IMMUTABILITY ALERT: {path.name} SHA changed; notification refused")
        return False
    d = json.loads(path.read_text(encoding="utf-8"))
    validate_freeze(d)
    messages = build_messages(d, path.name)
    if force:
        progress = {"freezeSha256":sha,"complete":False,"partsSent":[]}
    else:
        progress = prior if isinstance(prior,dict) else None
        if progress and progress.get("complete"):
            return True
        if not progress:
            progress = {"freezeSha256":sha,"complete":False,"partsSent":[],"outcome":"PENDING","processedAtUTC":utc_now()}
            state["processed"][path.name] = progress
            save_state(state)
    sent = set(x for x in progress.get("partsSent",[]) if isinstance(x,int))
    for idx,msg in enumerate(messages):
        if idx in sent:
            continue
        ok,detail = telegram_send(msg)
        if not ok:
            progress["outcome"]="RETRY"
            progress["lastError"]=detail
            progress["processedAtUTC"]=utc_now()
            state["processed"][path.name]=progress
            save_state(state)
            log(f"TELEGRAM SEND FAIL: {path.name} part {idx+1}/{len(messages)} — {detail}")
            return False
        sent.add(idx)
        progress["partsSent"]=sorted(sent)
        progress["processedAtUTC"]=utc_now()
        state["processed"][path.name]=progress
        save_state(state)
        log(f"TELEGRAM SEND PASS: {path.name} part {idx+1}/{len(messages)}")
    progress["complete"]=True
    progress["outcome"]="SENT"
    progress["partsTotal"]=len(messages)
    progress["processedAtUTC"]=utc_now()
    state["processed"][path.name]=progress
    save_state(state)
    log(f"ROUND ALERT COMPLETE: {path.name} parts={len(messages)}")
    return True

def test_send():
    ok,detail = telegram_send("⚡ VFA TELEGRAM WATCHER TEST\nRound notifier service can reach this chat.\nPrediction/model/policy writes: 0")
    print(f"TELEGRAM WATCHER TEST: {'PASS' if ok else 'FAIL'}")
    if not ok:
        print(detail)
        return 1
    return 0

def send_latest_preview():
    files = sorted(FREEZE_DIR.glob("*.json"), key=lambda p:(p.stat().st_mtime_ns,p.name))
    if not files:
        print("NO VALUE FREEZE FILES")
        return 1
    state = load_state()
    state.setdefault("processed",{})
    return 0 if send_freeze(files[-1], state, force=True) else 1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--send-latest-preview", action="store_true")
    args = ap.parse_args()
    if args.test: return test_send()
    if args.send_latest_preview: return send_latest_preview()

    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    if not TOKEN_FILE.exists() or not CHAT_FILE.exists():
        log("FATAL: Telegram token/chat id secret file missing")
        return 2

    state = load_state()
    if not state.get("initialized"):
        initialize_baseline(state)

    log("="*92)
    log("VFA TELEGRAM ROUND NOTIFIER STARTED")
    log(f"FREEZE DIR: {FREEZE_DIR}")
    log(f"POLL INTERVAL: {POLL_SECONDS:.2f}s")
    log("ALERT CONTENT: Value Challenger + Consensus Tier A + Consensus Tier B + Tier C value warning")
    log("DUPLICATE GUARD: freeze filename + SHA + per-part delivery state")
    log("MAIN DB WRITES: 0")
    log("PREDICTION/MODEL/POLICY WRITES: 0")
    log("AUTOMATIC STAKING: DISABLED")
    log("="*92)

    while running:
        files = sorted(FREEZE_DIR.glob("*.json"), key=lambda p:(p.stat().st_mtime_ns,p.name))
        now = time.monotonic()
        for path in files:
            try:
                st = path.stat()
                sig = (st.st_size,st.st_mtime_ns)
            except FileNotFoundError:
                continue
            prior_sig = stable.get(path.name)
            stable[path.name] = sig
            if prior_sig != sig:
                continue
            prior = state["processed"].get(path.name)
            if isinstance(prior,dict) and prior.get("complete"):
                continue
            last = last_attempt.get(path.name,0.0)
            if now-last < RETRY_SECONDS:
                continue
            last_attempt[path.name]=now
            try:
                log(f"NEW VALUE FREEZE: {path.name}")
                send_freeze(path,state)
            except Exception as exc:
                log(f"NOTIFIER ERROR: {path.name}: {type(exc).__name__}: {exc}")
        time.sleep(POLL_SECONDS)

    log("VFA TELEGRAM ROUND NOTIFIER EXITING")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod 700 "$ROOT/intelligence/notifications/vfa_telegram_notifier.py"

cat > "$ROOT/vfa_telegram_watch" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/notifications/vfa_telegram_notifier.py"
PIDFILE="$ROOT/intelligence/notifications/vfa_telegram_notifier.pid"
LOG="$ROOT/logs/vfa_telegram_watch.log"
cd "$ROOT"
mkdir -p "$ROOT/logs" "$ROOT/intelligence/notifications"

is_running() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid
  pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

start_watcher() {
  if is_running; then
    echo "VFA TELEGRAM WATCHER: ALREADY RUNNING — PID $(cat "$PIDFILE")"
    echo "LOG: $LOG"
    return 0
  fi
  rm -f "$PIDFILE"
  nohup python -u "$PY" >> "$LOG" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$PIDFILE"
  sleep 1
  if kill -0 "$pid" 2>/dev/null; then
    echo "VFA TELEGRAM WATCHER STARTED — PID $pid"
    echo "LOG: $LOG"
  else
    echo "VFA TELEGRAM WATCHER FAILED TO START"
    tail -80 "$LOG" || true
    rm -f "$PIDFILE"
    exit 1
  fi
}

stop_watcher() {
  if ! is_running; then
    echo "VFA TELEGRAM WATCHER IS NOT RUNNING"
    rm -f "$PIDFILE"
    return 0
  fi
  local pid="$(cat "$PIDFILE")"
  kill "$pid" 2>/dev/null || true
  for _ in 1 2 3 4 5; do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$PIDFILE"
      echo "VFA TELEGRAM WATCHER STOPPED"
      return 0
    fi
    sleep 1
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  echo "VFA TELEGRAM WATCHER STOPPED — forced after timeout"
}

status_watcher() {
  if is_running; then
    echo "VFA TELEGRAM WATCHER: RUNNING — PID $(cat "$PIDFILE")"
    echo "LOG: $LOG"
    return 0
  fi
  echo "VFA TELEGRAM WATCHER: STOPPED"
  return 1
}

case "${1:-status}" in
  start) start_watcher ;;
  stop) stop_watcher ;;
  restart) stop_watcher; start_watcher ;;
  status) status_watcher ;;
  log) tail -120 "$LOG" ;;
  follow) touch "$LOG"; tail -f "$LOG" ;;
  foreground) exec python -u "$PY" ;;
  test) exec python "$PY" --test ;;
  preview-latest) exec python "$PY" --send-latest-preview ;;
  *) echo "Usage: ./vfa_telegram_watch {start|stop|restart|status|log|follow|foreground|test|preview-latest}"; exit 2 ;;
esac
SH

chmod 700 "$ROOT/vfa_telegram_watch"

python - <<'PY'
from pathlib import Path
p = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO/intelligence/vfa_service_supervisor.py")
s = p.read_text(encoding="utf-8")

repls = [
('VALUE_WATCH = ROOT / "vfa_value_watch"\n',
 'VALUE_WATCH = ROOT / "vfa_value_watch"\nTELEGRAM_WATCH = ROOT / "vfa_telegram_watch"\n'),
('''def value_watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(VALUE_WATCH), "status")
    return rc == 0 and "VFA VALUE WATCHER: RUNNING" in out, out


''',
'''def value_watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(VALUE_WATCH), "status")
    return rc == 0 and "VFA VALUE WATCHER: RUNNING" in out, out


def telegram_watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(TELEGRAM_WATCH), "status")
    return rc == 0 and "VFA TELEGRAM WATCHER: RUNNING" in out, out


'''),
('log("VFA SERVICE SUPERVISOR V2 STARTED")','log("VFA SERVICE SUPERVISOR V3 STARTED")'),
('log("GUARDS: bridge + prematch watcher + value-freeze watcher")',
 'log("GUARDS: bridge + prematch watcher + value-freeze watcher + telegram round notifier")'),
('last = {"BRIDGE": None, "WATCHER": None, "VALUE WATCHER": None}',
 'last = {"BRIDGE": None, "WATCHER": None, "VALUE WATCHER": None, "TELEGRAM WATCHER": None}'),
('''            ("VALUE WATCHER", VALUE_WATCH, value_watcher_healthy),
''',
'''            ("VALUE WATCHER", VALUE_WATCH, value_watcher_healthy),
            ("TELEGRAM WATCHER", TELEGRAM_WATCH, telegram_watcher_healthy),
'''),
]

for old,new in repls:
    if new in s:
        continue
    if old not in s:
        raise SystemExit("SUPERVISOR PATCH REFUSED: expected block not found")
    s = s.replace(old,new,1)
p.write_text(s, encoding="utf-8")
PY

python -m py_compile "$ROOT/intelligence/notifications/vfa_telegram_notifier.py" "$ROOT/intelligence/vfa_service_supervisor.py"

echo
echo "===== INSTALL AUDIT ====="
grep -nE 'TELEGRAM_WATCH|telegram_watcher_healthy|SUPERVISOR V3|telegram round notifier' "$ROOT/intelligence/vfa_service_supervisor.py"

echo
echo "Testing Telegram notifier connection..."
"$ROOT/vfa_telegram_watch" test

echo
echo "INSTALL STATUS: PASS"
echo "MAIN DB WRITES: 0"
echo "PREDICTION/MODEL/POLICY WRITES: 0"
echo "AUTOMATIC STAKING: DISABLED"
echo
echo "NEXT COMMAND:"
echo "./vfa_supervisor restart"
