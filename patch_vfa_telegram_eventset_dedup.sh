#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/notifications/vfa_telegram_notifier.py"
BACKUP_DIR="$ROOT/intelligence/backups/telegram_eventset_dedup_$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"
mkdir -p "$BACKUP_DIR"

printf '%s\n' "===== VFA TELEGRAM EVENT-SET DEDUP PATCH ====="
printf 'ROOT   : %s\n' "$ROOT"
printf 'BACKUP : %s\n' "$BACKUP_DIR"

[[ -f "$PY" ]] || { echo "ERROR: notifier missing: $PY"; exit 1; }
cp -a "$PY" "$BACKUP_DIR/vfa_telegram_notifier.py"

cat > "$PY" <<'PYEOF'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
FREEZE_DIR = ROOT / "intelligence" / "value_shadow" / "freezes"
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
TOKEN_FILE = ROOT / ".vfa_telegram_token"
CHAT_FILE = ROOT / ".vfa_telegram_chat_id"
STATE_FILE = ROOT / "intelligence" / "notifications" / "vfa_telegram_state.json"

POLL_SECONDS = 0.50
RETRY_SECONDS = 20.0
HTTP_TIMEOUT = 12
TELEGRAM_SAFE_CHARS = 3400

running = True
stable: dict[str, tuple[int, int]] = {}
last_attempt: dict[str, float] = {}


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


def event_set_sha_from_prematch(source_file: str | None) -> str | None:
    if not source_file:
        return None
    path = PREMATCH_DIR / Path(str(source_file)).name
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None

    pairs: set[tuple[str, str]] = set()

    def walk(x) -> None:
        if isinstance(x, dict):
            if "eventId" in x or "gameId" in x:
                pairs.add((str(x.get("eventId", "")), str(x.get("gameId", ""))))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data)
    if not pairs:
        return None

    canonical = json.dumps(sorted(pairs), separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def event_set_sha_for_freeze(d: dict, freeze_name: str) -> str | None:
    source = d.get("sourceFile") or freeze_name
    return event_set_sha_from_prematch(str(source))


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"initialized": False, "processed": {}, "eventSets": {}}
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("state not dict")
        d.setdefault("initialized", True)
        if not isinstance(d.get("processed"), dict):
            d["processed"] = {}
        if not isinstance(d.get("eventSets"), dict):
            d["eventSets"] = {}
        return d
    except Exception:
        return {"initialized": False, "processed": {}, "eventSets": {}}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def stop_handler(signum, frame) -> None:
    global running
    running = False
    log(f"TELEGRAM WATCHER STOP SIGNAL: {signum}")


def secrets() -> tuple[str, str]:
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    chat_id = CHAT_FILE.read_text(encoding="utf-8").strip()
    if not token or not chat_id:
        raise RuntimeError("telegram token/chat id missing")
    return token, chat_id


def telegram_send(text: str) -> tuple[bool, str]:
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
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        d = json.loads(raw)
        if d.get("ok"):
            return True, "PASS"
        return False, str(d.get("description") or "Telegram returned ok=false")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return False, f"HTTP {exc.code}: {body[:300]}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def pct(v) -> str:
    try:
        return f"{float(v) * 100:.1f}%"
    except Exception:
        return "-"


def pp(v) -> str:
    try:
        return f"{float(v) * 100:+.2f}pp"
    except Exception:
        return "-"


def ev(v) -> str:
    try:
        return f"{float(v) * 100:+.2f}%"
    except Exception:
        return "-"


def row_line(r: dict, include_value: bool = False) -> str:
    base = (
        f"{r.get('fixture','?')} | {r.get('league','?')} | "
        f"{r.get('market','?')} @{r.get('odds','?')} | KO {r.get('kickoff','?')}"
    )
    if include_value:
        base += (
            f"\n  Value {r.get('value_tier','?')} | Source {r.get('tier','?')} | "
            f"Hist {pct(r.get('hist_prob'))} | BE {pct(r.get('breakeven'))} | "
            f"Edge {pp(r.get('prob_edge'))} | EV {ev(r.get('expected_roi'))}"
        )
    return base


def chunk_section(title: str, lines: list[str], prefix: str) -> list[str]:
    if not lines:
        return [f"{prefix}\n{title}\nNONE"]
    parts: list[str] = []
    cur = f"{prefix}\n{title}"
    for line in lines:
        candidate = cur + "\n\n" + line
        if len(candidate) > TELEGRAM_SAFE_CHARS and cur != f"{prefix}\n{title}":
            parts.append(cur)
            cur = f"{prefix}\n{title} (continued)\n\n{line}"
        else:
            cur = candidate
    parts.append(cur)
    return parts


def delivery_label(first_kickoff_utc: str | None) -> str:
    if not first_kickoff_utc:
        return "UNKNOWN"
    try:
        kickoff = datetime.fromisoformat(first_kickoff_utc.replace("Z", "+00:00"))
        return "ON-TIME" if datetime.now(timezone.utc) < kickoff else "LATE DELIVERY (freeze itself remains prospective)"
    except Exception:
        return "UNKNOWN"


def build_messages(d: dict, freeze_name: str) -> list[str]:
    rows = d.get("rows")
    if not isinstance(rows, list):
        raise RuntimeError("freeze rows missing")

    source = d.get("sourceFile") or freeze_name
    value_rows = [r for r in rows if r.get("value_tier") not in (None, "", "PASS")]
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
        for i, r in enumerate(value_rows, 1):
            flag = " ⚠ SOURCE TIER C" if r.get("tier") == "C" else ""
            summary.append(f"{i}. {row_line(r, True)}{flag}")
    else:
        summary.append("VALUE CHALLENGER — NO QUALIFYING PICKS")

    if c_value:
        summary += ["", "⚠⚠ SOURCE TIER C VALUE ALERT ⚠⚠"]
        for r in c_value:
            summary.append(
                f"{r.get('fixture','?')} {r.get('market','?')} @{r.get('odds','?')} | "
                f"Value {r.get('value_tier','?')} | EV {ev(r.get('expected_roi'))}"
            )

    messages = chunk_section("VALUE / ROUND SUMMARY", ["\n".join(summary)], prefix)
    a_lines = [f"{i}. {row_line(r)}" for i, r in enumerate(tier_a, 1)]
    b_lines = [f"{i}. {row_line(r)}" for i, r in enumerate(tier_b, 1)]
    messages.extend(chunk_section(f"CONSENSUS TIER A — {len(tier_a)}", a_lines, prefix))
    messages.extend(chunk_section(f"CONSENSUS TIER B — {len(tier_b)}", b_lines, prefix))
    return messages


def validate_freeze(d: dict) -> None:
    if d.get("authorization") != "SHADOW_ONLY / PASS_ONLY":
        raise RuntimeError(f"unexpected authorization: {d.get('authorization')}")
    if d.get("model") != "VFA_VALUE_FILTER_V1":
        raise RuntimeError(f"unexpected model: {d.get('model')}")
    if not isinstance(d.get("rows"), list):
        raise RuntimeError("rows missing")


def upgrade_state_eventsets(state: dict) -> None:
    state.setdefault("eventSets", {})
    changed = False
    for path in sorted(FREEZE_DIR.glob("*.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            event_sha = event_set_sha_for_freeze(d, path.name)
        except Exception:
            continue
        if event_sha and event_sha not in state["eventSets"]:
            state["eventSets"][event_sha] = path.name
            changed = True
        prior = state.get("processed", {}).get(path.name)
        if isinstance(prior, dict) and event_sha and not prior.get("eventSetSha256"):
            prior["eventSetSha256"] = event_sha
            changed = True
    if changed:
        save_state(state)
    log(f"EVENT-SET DEDUP ARMED: {len(state['eventSets'])} known round(s)")


def initialize_baseline(state: dict) -> None:
    files = sorted(FREEZE_DIR.glob("*.json"))
    state.setdefault("eventSets", {})
    for path in files:
        try:
            sha = sha256_file(path)
            d = json.loads(path.read_text(encoding="utf-8"))
            event_sha = event_set_sha_for_freeze(d, path.name)
        except Exception:
            continue
        if event_sha and event_sha not in state["eventSets"]:
            state["eventSets"][event_sha] = path.name
        state["processed"][path.name] = {
            "freezeSha256": sha,
            "eventSetSha256": event_sha,
            "complete": True,
            "partsSent": [],
            "outcome": "BASELINE_EXISTING_NOT_SENT",
            "processedAtUTC": utc_now(),
        }
    state["initialized"] = True
    state["initializedAtUTC"] = utc_now()
    save_state(state)
    log(f"BASELINE ARMED: {len(files)} existing freeze(s) marked seen; no retro alerts sent")


def send_freeze(path: Path, state: dict, force: bool = False) -> bool:
    sha = sha256_file(path)
    prior = state["processed"].get(path.name)
    if prior and prior.get("freezeSha256") != sha:
        log(f"IMMUTABILITY ALERT: {path.name} SHA changed; notification refused")
        return False

    d = json.loads(path.read_text(encoding="utf-8"))
    validate_freeze(d)
    event_sha = event_set_sha_for_freeze(d, path.name)
    messages = build_messages(d, path.name)

    if force:
        progress = {
            "freezeSha256": sha,
            "eventSetSha256": event_sha,
            "complete": False,
            "partsSent": [],
        }
    else:
        state.setdefault("eventSets", {})
        progress = prior if isinstance(prior, dict) else None
        if progress and progress.get("complete"):
            return True

        if event_sha:
            canonical = state["eventSets"].get(event_sha)
            if canonical and canonical != path.name:
                progress = {
                    "freezeSha256": sha,
                    "eventSetSha256": event_sha,
                    "complete": True,
                    "partsSent": [],
                    "outcome": "DUPLICATE_EVENTSET_SUPPRESSED",
                    "canonicalFreeze": canonical,
                    "processedAtUTC": utc_now(),
                }
                state["processed"][path.name] = progress
                save_state(state)
                log(f"DUPLICATE EVENTSET SUPPRESSED: {path.name} matches canonical {canonical} eventSetSha256={event_sha}")
                return True
            state["eventSets"][event_sha] = path.name

        if not progress:
            progress = {
                "freezeSha256": sha,
                "eventSetSha256": event_sha,
                "complete": False,
                "partsSent": [],
                "outcome": "PENDING",
                "processedAtUTC": utc_now(),
            }
            state["processed"][path.name] = progress
            save_state(state)

    sent = set(int(x) for x in progress.get("partsSent", []) if isinstance(x, int))
    for idx, msg in enumerate(messages):
        if idx in sent:
            continue
        ok, detail = telegram_send(msg)
        if not ok:
            progress["outcome"] = "RETRY"
            progress["lastError"] = detail
            progress["processedAtUTC"] = utc_now()
            state["processed"][path.name] = progress
            save_state(state)
            log(f"TELEGRAM SEND FAIL: {path.name} part {idx+1}/{len(messages)} — {detail}")
            return False
        sent.add(idx)
        progress["partsSent"] = sorted(sent)
        progress["processedAtUTC"] = utc_now()
        state["processed"][path.name] = progress
        save_state(state)
        log(f"TELEGRAM SEND PASS: {path.name} part {idx+1}/{len(messages)}")

    progress["complete"] = True
    progress["outcome"] = "SENT"
    progress["partsTotal"] = len(messages)
    progress["processedAtUTC"] = utc_now()
    state["processed"][path.name] = progress
    save_state(state)
    log(f"ROUND ALERT COMPLETE: {path.name} parts={len(messages)}")
    return True


def test_send() -> int:
    ok, detail = telegram_send(
        "⚡ VFA TELEGRAM WATCHER TEST\n"
        "Round notifier service can reach this chat.\n"
        "Prediction/model/policy writes: 0"
    )
    print(f"TELEGRAM WATCHER TEST: {'PASS' if ok else 'FAIL'}")
    if not ok:
        print(detail)
        return 1
    return 0


def send_latest_preview() -> int:
    files = sorted(FREEZE_DIR.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    if not files:
        print("NO VALUE FREEZE FILES")
        return 1
    state = load_state()
    state.setdefault("processed", {})
    return 0 if send_freeze(files[-1], state, force=True) else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--send-latest-preview", action="store_true")
    args = parser.parse_args()

    if args.test:
        return test_send()
    if args.send_latest_preview:
        return send_latest_preview()

    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    if not TOKEN_FILE.exists() or not CHAT_FILE.exists():
        log("FATAL: Telegram token/chat id secret file missing")
        return 2

    state = load_state()
    if not state.get("initialized"):
        initialize_baseline(state)
    else:
        upgrade_state_eventsets(state)

    log("=" * 92)
    log("VFA TELEGRAM ROUND NOTIFIER STARTED")
    log(f"FREEZE DIR: {FREEZE_DIR}")
    log(f"POLL INTERVAL: {POLL_SECONDS:.2f}s")
    log("ALERT CONTENT: Value Challenger + Consensus Tier A + Consensus Tier B + Tier C value warning")
    log("DUPLICATE GUARD: SportyBet event-set SHA + freeze SHA + per-part delivery state")
    log("MAIN DB WRITES: 0")
    log("PREDICTION/MODEL/POLICY WRITES: 0")
    log("AUTOMATIC STAKING: DISABLED")
    log("=" * 92)

    while running:
        files = sorted(FREEZE_DIR.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
        now_mono = time.monotonic()
        for path in files:
            try:
                st = path.stat()
                sig = (st.st_size, st.st_mtime_ns)
            except FileNotFoundError:
                continue

            prior_sig = stable.get(path.name)
            stable[path.name] = sig
            if prior_sig != sig:
                continue

            prior = state["processed"].get(path.name)
            if isinstance(prior, dict) and prior.get("complete"):
                continue

            last = last_attempt.get(path.name, 0.0)
            if now_mono - last < RETRY_SECONDS:
                continue
            last_attempt[path.name] = now_mono

            try:
                log(f"NEW VALUE FREEZE: {path.name}")
                send_freeze(path, state)
            except Exception as exc:
                log(f"NOTIFIER ERROR: {path.name}: {type(exc).__name__}: {exc}")

        time.sleep(POLL_SECONDS)

    log("VFA TELEGRAM ROUND NOTIFIER EXITING")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PYEOF

chmod 700 "$PY"
python -m py_compile "$PY"

echo
echo "===== PATCH AUDIT ====="
grep -nE 'PREMATCH_DIR|event_set_sha|DUPLICATE EVENTSET|SportyBet event-set SHA|EVENT-SET DEDUP ARMED' "$PY"

echo
echo "Telegram API test..."
"$ROOT/vfa_telegram_watch" test

echo
echo "PATCH STATUS: PASS"
echo "MAIN DB WRITES: 0"
echo "PREDICTION/MODEL/POLICY WRITES: 0"
echo "AUTOMATIC STAKING: DISABLED"
echo
echo "NEXT COMMAND:"
echo "./vfa_telegram_watch restart"
