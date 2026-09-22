#!/usr/bin/env bash
set -euo pipefail

ROOT="${PWD}"

if [[ ! -f "$ROOT/reports/consensus_live/prospective_ledger.json" ]]; then
  echo "ERROR: run this installer from /teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
  exit 1
fi

mkdir -p \
  "$ROOT/intelligence/survival_shadow/freezes" \
  "$ROOT/reports/survival_shadow/history" \
  "$ROOT/logs"

cat > "$ROOT/intelligence/survival_shadow/vfa_tier_a_survival_v1.py" <<'PY'
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "reports" / "consensus_live" / "prospective_ledger.json"
REPORT_DIR = ROOT / "reports" / "consensus_live" / "history"
FREEZE_DIR = ROOT / "intelligence" / "survival_shadow" / "freezes"
STATE_FILE = ROOT / "intelligence" / "survival_shadow" / "state.json"
LATEST_REPORT = ROOT / "reports" / "survival_shadow" / "latest_survival.txt"
HISTORY_DIR = ROOT / "reports" / "survival_shadow" / "history"
TOKEN_FILE = ROOT / ".vfa_telegram_token"
CHAT_FILE = ROOT / ".vfa_telegram_chat_id"

MODEL = "VFA_TIER_A_SURVIVAL_SHADOW_V1"
POLICY = "TIER_A_CONSENSUS_RELATIVE_RANK_V1"
TOP_NS = (1, 3, 5)


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso_utc(x: dt.datetime | None = None) -> str:
    x = x or now_utc()
    return x.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def parse_time(s: str) -> dt.datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return dt.datetime.fromisoformat(s).astimezone(dt.timezone.utc)


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def atomic_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def source_key(source: str) -> str:
    return source[:-5] if source.endswith(".json") else source


def freeze_path(source: str) -> Path:
    return FREEZE_DIR / f"{source_key(source)}__tier_a_survival_v1.json"


def event_set_sha(events: list[dict]) -> str:
    ids = sorted(str(e.get("eventId", "")) for e in events)
    blob = "\n".join(ids).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def refresh_ledger() -> bool:
    wrapper = ROOT / "vfa_consensus_score"
    if not wrapper.exists():
        return LEDGER.exists()
    try:
        subprocess.run(
            [str(wrapper)],
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )
    except Exception:
        pass
    return LEDGER.exists()


def load_ledger(refresh: bool = False) -> dict:
    if refresh:
        refresh_ledger()
    d = load_json(LEDGER)
    if not isinstance(d, dict):
        raise RuntimeError(f"Invalid/missing ledger: {LEDGER}")
    return d


def find_cohort(ledger: dict, source: str | None = None) -> dict | None:
    cohorts = ledger.get("cohorts", [])
    if source is not None:
        for c in cohorts:
            if c.get("sourceFile") == source:
                return c
        return None
    if not cohorts:
        return None
    return cohorts[-1]


def existing_event_sets() -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(FREEZE_DIR.glob("*__tier_a_survival_v1.json")):
        d = load_json(p, {})
        sha = d.get("eventSetSha256")
        src = d.get("sourceFile")
        if sha and src:
            out[str(sha)] = str(src)
    return out


def rank_tier_a(events: list[dict]) -> list[dict]:
    rows = []
    for e in events:
        if e.get("tier") != "A":
            continue
        if e.get("market") not in ("O1.5", "U3.5"):
            continue
        if e.get("confidence") is None:
            continue

        r = {
            "predictionId": e.get("predictionId"),
            "eventId": e.get("eventId"),
            "freezeId": e.get("freezeId"),
            "league": e.get("league"),
            "home": e.get("home"),
            "away": e.get("away"),
            "kickoffUtc": e.get("kickoffUtc"),
            "market": e.get("market"),
            "direction": e.get("direction"),
            "confidence": float(e.get("confidence")),
            "historicalConfidence": float(e.get("historicalConfidence")),
            "bookmakerConfidence": float(e.get("bookmakerConfidence")),
            "pairSupport": int(e.get("pairSupport")),
            "odds": float(e.get("odds")) if e.get("odds") is not None else None,
        }
        rows.append(r)

    rows.sort(
        key=lambda r: (
            -r["confidence"],
            -r["historicalConfidence"],
            -r["bookmakerConfidence"],
            float("inf") if r["odds"] is None else r["odds"],
            str(r["eventId"]),
        )
    )

    for i, r in enumerate(rows, start=1):
        r["survivalRank"] = i
        r["top1"] = i <= 1
        r["top3"] = i <= 3
        r["top5"] = i <= 5

    return rows


def freeze(source: str | None = None, notify: bool = False) -> tuple[str, dict | None]:
    ledger = load_ledger(refresh=True)
    cohort = find_cohort(ledger, source)
    if cohort is None:
        return "NO_COHORT", None

    src = cohort.get("sourceFile")
    if not src:
        return "NO_SOURCE", None

    fp = freeze_path(src)
    if fp.exists():
        return "EXISTS", load_json(fp, {})

    events = cohort.get("events", [])
    if not isinstance(events, list) or not events:
        return "NO_EVENTS", None

    esha = event_set_sha(events)
    dup = existing_event_sets().get(esha)
    if dup and dup != src:
        return f"DUPLICATE_EVENT_SET::{dup}", None

    kickoffs = [parse_time(e["kickoffUtc"]) for e in events if e.get("kickoffUtc")]
    if not kickoffs:
        return "NO_KICKOFF", None

    earliest = min(kickoffs)
    frozen_at = now_utc()

    # Critical prospective guard: never retro-freeze.
    if frozen_at >= earliest:
        return f"LATE_REFUSED::{iso_utc(earliest)}", None

    ranked = rank_tier_a(events)

    obj = {
        "modelVersion": MODEL,
        "policyVersion": POLICY,
        "mode": "SHADOW_ONLY",
        "staking": "DISABLED",
        "sourceFile": src,
        "batchId": cohort.get("batchId"),
        "eventSetSha256": esha,
        "frozenAtUtc": iso_utc(frozen_at),
        "earliestKickoffUtc": iso_utc(earliest),
        "tierACandidates": len(ranked),
        "topNPolicy": {
            "TOP1": "rank <= 1",
            "TOP3": "rank <= 3",
            "TOP5": "rank <= 5",
            "padding": False,
            "rankPrimary": "consensus confidence descending",
            "tieBreakers": [
                "historical confidence descending",
                "bookmaker confidence descending",
                "odds ascending",
                "eventId ascending",
            ],
        },
        "picks": ranked[:5],
    }
    atomic_json(fp, obj)
    write_latest(obj)

    if notify:
        telegram_send(format_pick_alert(obj))

    return "WRITTEN", obj


def latest_freeze() -> dict | None:
    files = sorted(FREEZE_DIR.glob("*__tier_a_survival_v1.json"), key=lambda p: p.stat().st_mtime)
    if not files:
        return None
    return load_json(files[-1], {})


def write_latest(obj: dict) -> None:
    picks = obj.get("picks", [])
    lines = [
        "=" * 104,
        "VIRTUAL_FOOTBALL_AUTO — TIER-A SURVIVAL SHADOW V1",
        "=" * 104,
        f"Model          : {obj.get('modelVersion')}",
        f"Policy         : {obj.get('policyVersion')}",
        f"Mode           : {obj.get('mode')}",
        f"Staking        : {obj.get('staking')}",
        f"Source         : {obj.get('sourceFile')}",
        f"Frozen UTC     : {obj.get('frozenAtUtc')}",
        f"Earliest KO    : {obj.get('earliestKickoffUtc')}",
        f"Tier-A pool    : {obj.get('tierACandidates')}",
        "-" * 104,
    ]
    if not picks:
        lines.append("NO TIER-A PICKS — PASS")
    else:
        for r in picks:
            tags = ["TOP5"]
            if r["top3"]:
                tags.append("TOP3")
            if r["top1"]:
                tags.append("TOP1")
            lines.append(
                f"#{r['survivalRank']} {'/'.join(tags):<16} "
                f"{r['league']:<8} {r['home']}-{r['away']} {r['market']:<5} "
                f"CONS={r['confidence']:.3f} HIST={r['historicalConfidence']:.3f} "
                f"BOOK={r['bookmakerConfidence']:.3f} ODDS={r['odds']}"
            )
    lines += [
        "-" * 104,
        "RULE: Tier A only; ranked within the round; no padding with Tier B/C.",
        "STATUS: SHADOW_ONLY / PROSPECTIVE_ONLY",
        "=" * 104,
    ]
    text = "\n".join(lines) + "\n"
    LATEST_REPORT.parent.mkdir(parents=True, exist_ok=True)
    LATEST_REPORT.write_text(text, encoding="utf-8")

    hist = HISTORY_DIR / f"{source_key(obj['sourceFile'])}__tier_a_survival_v1.txt"
    hist.write_text(text, encoding="utf-8")


def format_pick_alert(obj: dict) -> str:
    picks = obj.get("picks", [])
    lines = [
        "🧪 VFA TIER-A SURVIVAL — NEW PROSPECTIVE FREEZE",
        "",
        f"Tier-A pool: {obj.get('tierACandidates', 0)}",
        "Rule: rank Tier A by frozen Consensus confidence",
        "",
    ]
    if not picks:
        lines.append("PASS — no Tier-A selections.")
    else:
        for r in picks:
            label = "TOP1" if r["survivalRank"] == 1 else ("TOP3" if r["survivalRank"] <= 3 else "TOP5")
            odds = "-" if r["odds"] is None else f"{r['odds']:.2f}"
            lines.append(
                f"{r['survivalRank']}. [{label}] {r['league']} "
                f"{r['home']}-{r['away']} {r['market']} @ {odds} "
                f"| C {100*r['confidence']:.1f}%"
            )
    lines += ["", "SHADOW ONLY • no automatic staking"]
    return "\n".join(lines)


def telegram_send(message: str) -> bool:
    if not TOKEN_FILE.exists() or not CHAT_FILE.exists():
        return False
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    chat_id = CHAT_FILE.read_text(encoding="utf-8").strip()
    if not token or not chat_id:
        return False

    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": "true",
    }).encode("utf-8")

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=data,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= int(resp.status) < 300
    except Exception:
        return False


def score_data(refresh: bool = True) -> tuple[str, dict]:
    ledger = load_ledger(refresh=refresh)
    cohort_map = {c.get("sourceFile"): c for c in ledger.get("cohorts", [])}
    freezes = []

    for p in sorted(FREEZE_DIR.glob("*__tier_a_survival_v1.json")):
        fz = load_json(p, {})
        src = fz.get("sourceFile")
        cohort = cohort_map.get(src)
        events = {}
        if cohort:
            events = {e.get("eventId"): e for e in cohort.get("events", [])}

        scored_picks = []
        for pick in fz.get("picks", []):
            e = events.get(pick.get("eventId"))
            x = dict(pick)
            if e and e.get("settled") is True and e.get("win") in (0, 1):
                x["settled"] = True
                x["win"] = int(e["win"])
                x["actualHomeGoals"] = e.get("actualHomeGoals")
                x["actualAwayGoals"] = e.get("actualAwayGoals")
            else:
                x["settled"] = False
                x["win"] = None
            scored_picks.append(x)

        freezes.append({
            "sourceFile": src,
            "frozenAtUtc": fz.get("frozenAtUtc"),
            "picks": scored_picks,
        })

    lines = [
        "=" * 112,
        "VIRTUAL_FOOTBALL_AUTO — TIER-A SURVIVAL PROSPECTIVE SCORE V1",
        "=" * 112,
        f"Generated UTC : {iso_utc()}",
        f"Frozen cohorts: {len(freezes)}",
        "Mode          : SHADOW_ONLY / NO STAKING",
        "-" * 112,
    ]

    summary = {}
    for n in TOP_NS:
        eligible = []
        pending = 0
        complete_cohorts = 0

        for fz in freezes:
            picks = fz["picks"][:n]
            if not picks:
                continue
            if all(p["settled"] for p in picks):
                complete_cohorts += 1
                eligible.extend(picks)
            else:
                pending += 1

        w = sum(int(p["win"]) for p in eligible)
        l = len(eligible) - w
        hit = (100.0 * w / len(eligible)) if eligible else None

        summary[f"TOP{n}"] = {
            "completeCohorts": complete_cohorts,
            "pendingCohorts": pending,
            "n": len(eligible),
            "wins": w,
            "losses": l,
            "hitRatePct": hit,
        }

        hs = "-" if hit is None else f"{hit:.2f}%"
        lines.append(
            f"TOP{n:<2} | complete cohorts={complete_cohorts:<3} "
            f"pending={pending:<3} N={len(eligible):<3} W={w:<3} L={l:<3} HIT={hs}"
        )

    lines += [
        "-" * 112,
        "COHORT DETAIL",
        "-" * 112,
    ]

    for fz in freezes:
        lines.append(fz["sourceFile"])
        if not fz["picks"]:
            lines.append("  PASS — no Tier-A picks")
            continue
        for p in fz["picks"]:
            result = "PENDING"
            if p["settled"]:
                result = "WIN" if p["win"] == 1 else "LOSS"
                result += f" {p.get('actualHomeGoals')}-{p.get('actualAwayGoals')}"
            lines.append(
                f"  #{p['survivalRank']} {p['league']:<8} {p['home']}-{p['away']} "
                f"{p['market']:<5} C={p['confidence']:.3f} => {result}"
            )

    lines += [
        "=" * 112,
        "STATUS: TIER_A_SURVIVAL_SCORE_PASS",
        "=" * 112,
    ]

    text = "\n".join(lines) + "\n"
    return text, {"summary": summary, "freezes": freezes}


def score(refresh: bool = True) -> str:
    text, _ = score_data(refresh=refresh)
    return text


def state_load() -> dict:
    d = load_json(STATE_FILE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("seenReports", [])
    d.setdefault("resultAlerted", [])
    return d


def result_alerts(state: dict) -> None:
    ledger = load_ledger(refresh=False)
    cohort_map = {c.get("sourceFile"): c for c in ledger.get("cohorts", [])}
    alerted = set(state.get("resultAlerted", []))

    for p in sorted(FREEZE_DIR.glob("*__tier_a_survival_v1.json")):
        fz = load_json(p, {})
        src = fz.get("sourceFile")
        if not src or src in alerted:
            continue

        picks = fz.get("picks", [])
        if not picks:
            alerted.add(src)
            continue

        cohort = cohort_map.get(src)
        if not cohort:
            continue
        events = {e.get("eventId"): e for e in cohort.get("events", [])}

        top5 = []
        complete = True
        for pick in picks[:5]:
            e = events.get(pick.get("eventId"))
            if not e or e.get("settled") is not True or e.get("win") not in (0,1):
                complete = False
                break
            top5.append((pick, e))

        if not complete:
            continue

        lines = ["✅ VFA TIER-A SURVIVAL — RESULTS", ""]
        for pick, e in top5:
            mark = "✅" if int(e["win"]) == 1 else "❌"
            lines.append(
                f"{mark} #{pick['survivalRank']} {pick['home']}-{pick['away']} "
                f"{pick['market']} | {e.get('actualHomeGoals')}-{e.get('actualAwayGoals')}"
            )

        for n in TOP_NS:
            arm = top5[:min(n, len(top5))]
            w = sum(int(e["win"]) for _, e in arm)
            lines.append(f"TOP{n}: {w}/{len(arm)}")

        lines += ["", "Prospective shadow evidence only"]
        telegram_send("\n".join(lines))
        alerted.add(src)

    state["resultAlerted"] = sorted(alerted)


def watch(poll: float = 1.0) -> None:
    FREEZE_DIR.mkdir(parents=True, exist_ok=True)
    state = state_load()
    seen = set(state.get("seenReports", []))
    ledger_mtime = LEDGER.stat().st_mtime if LEDGER.exists() else 0.0

    print(f"{MODEL} watcher started")
    print("Main DB writes: 0")
    print("Staking: DISABLED")
    sys.stdout.flush()

    while True:
        try:
            reports = sorted(REPORT_DIR.glob("VFA_prematch_api_*.txt"), key=lambda p: p.stat().st_mtime)

            for rpt in reports:
                name = rpt.name
                if name in seen:
                    continue

                src = name[:-4] + ".json"
                status, obj = freeze(src, notify=True)
                print(f"{iso_utc()} {src} -> {status}")
                sys.stdout.flush()

                # Mark as seen whether written or safely refused. A late report must never
                # become eligible later.
                seen.add(name)
                state["seenReports"] = sorted(seen)
                atomic_json(STATE_FILE, state)

            current_mtime = LEDGER.stat().st_mtime if LEDGER.exists() else 0.0
            if current_mtime != ledger_mtime:
                ledger_mtime = current_mtime
                result_alerts(state)
                atomic_json(STATE_FILE, state)

        except Exception as e:
            print(f"{iso_utc()} WATCH_ERROR {type(e).__name__}: {e}")
            sys.stdout.flush()

        time.sleep(max(0.25, poll))


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("freeze")
    p.add_argument("source", nargs="?")
    p.add_argument("--notify", action="store_true")

    sub.add_parser("show")
    sub.add_parser("score")

    p = sub.add_parser("watch")
    p.add_argument("--poll", type=float, default=1.0)

    args = ap.parse_args()

    if args.cmd == "freeze":
        status, obj = freeze(args.source, notify=args.notify)
        print(f"FREEZE STATUS : {status}")
        if obj:
            write_latest(obj)
            print(LATEST_REPORT.read_text(encoding="utf-8"), end="")
        return 0 if status in ("WRITTEN", "EXISTS") or status.startswith("DUPLICATE_EVENT_SET") or status.startswith("LATE_REFUSED") else 1

    if args.cmd == "show":
        obj = latest_freeze()
        if not obj:
            print("NO SURVIVAL FREEZE YET")
            return 0
        write_latest(obj)
        print(LATEST_REPORT.read_text(encoding="utf-8"), end="")
        return 0

    if args.cmd == "score":
        print(score(refresh=True), end="")
        return 0

    if args.cmd == "watch":
        watch(args.poll)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
PY

cat > "$ROOT/vfa_survival" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')"

case "${1:-show}" in
  freeze)
    shift
    exec "$PYTHON_BIN" "$ROOT/intelligence/survival_shadow/vfa_tier_a_survival_v1.py" freeze "$@"
    ;;
  show)
    exec "$PYTHON_BIN" "$ROOT/intelligence/survival_shadow/vfa_tier_a_survival_v1.py" show
    ;;
  score)
    exec "$PYTHON_BIN" "$ROOT/intelligence/survival_shadow/vfa_tier_a_survival_v1.py" score
    ;;
  *)
    echo "Usage: ./vfa_survival {freeze [source]|show|score}"
    exit 2
    ;;
esac
SH

cat > "$ROOT/vfa_survival_watch" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$ROOT/.vfa_survival_watch.pid"
LOG="$ROOT/logs/vfa_survival_watch.log"
PYTHON_BIN="$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')"
CMD=("$PYTHON_BIN" "-u" "$ROOT/intelligence/survival_shadow/vfa_tier_a_survival_v1.py" "watch")

alive() {
  [[ -f "$PIDFILE" ]] || return 1
  local p
  p="$(cat "$PIDFILE" 2>/dev/null || true)"
  [[ -n "$p" ]] && kill -0 "$p" 2>/dev/null
}

case "${1:-status}" in
  start)
    if alive; then
      echo "VFA SURVIVAL WATCHER: RUNNING — PID $(cat "$PIDFILE")"
      exit 0
    fi
    rm -f "$PIDFILE"
    nohup "${CMD[@]}" >>"$LOG" 2>&1 &
    echo $! > "$PIDFILE"
    sleep 0.5
    if alive; then
      echo "VFA SURVIVAL WATCHER: RUNNING — PID $(cat "$PIDFILE")"
      echo "LOG: $LOG"
    else
      echo "ERROR: survival watcher failed to start"
      tail -50 "$LOG" || true
      exit 1
    fi
    ;;
  stop)
    if alive; then
      p="$(cat "$PIDFILE")"
      kill "$p" 2>/dev/null || true
      for _ in 1 2 3 4 5; do
        kill -0 "$p" 2>/dev/null || break
        sleep 0.2
      done
    fi
    rm -f "$PIDFILE"
    echo "VFA SURVIVAL WATCHER: STOPPED"
    ;;
  restart)
    "$0" stop
    "$0" start
    ;;
  status)
    if alive; then
      echo "VFA SURVIVAL WATCHER: RUNNING — PID $(cat "$PIDFILE")"
      echo "LOG: $LOG"
    else
      echo "VFA SURVIVAL WATCHER: STOPPED"
      exit 1
    fi
    ;;
  log)
    tail -100 "$LOG"
    ;;
  follow)
    tail -f "$LOG"
    ;;
  foreground)
    exec "${CMD[@]}"
    ;;
  *)
    echo "Usage: ./vfa_survival_watch {start|stop|restart|status|log|follow|foreground}"
    exit 2
    ;;
esac
SH

chmod +x "$ROOT/vfa_survival" "$ROOT/vfa_survival_watch"

# Seed watcher state with all existing reports so installation can NEVER retro-freeze old rounds.
python - <<'PY'
import json
from pathlib import Path
root = Path.cwd()
report_dir = root / "reports" / "consensus_live" / "history"
state_file = root / "intelligence" / "survival_shadow" / "state.json"
seen = sorted(p.name for p in report_dir.glob("VFA_prematch_api_*.txt"))
state = {
    "seenReports": seen,
    "resultAlerted": [],
    "installedAtUtc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat().replace("+00:00","Z"),
    "retroFreeze": "DISABLED",
}
tmp = state_file.with_suffix(".json.tmp")
tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
tmp.replace(state_file)
print(f"SEEDED EXISTING REPORTS: {len(seen)}")
print("RETRO-FREEZE: DISABLED")
PY

echo
echo "===== VFA TIER-A SURVIVAL SHADOW V1 INSTALLED ====="
echo "MODEL   : VFA_TIER_A_SURVIVAL_SHADOW_V1"
echo "POLICY  : Tier A only -> rank by frozen consensus confidence -> track TOP1/TOP3/TOP5"
echo "PADDING : NO"
echo "STAKING : DISABLED"
echo "MAIN DB : NO WRITES"
echo "OLD ROUNDS: SEEDED AS SEEN / WILL NOT BE RETRO-FROZEN"
echo

"$ROOT/vfa_survival_watch" start
"$ROOT/vfa_survival_watch" status
