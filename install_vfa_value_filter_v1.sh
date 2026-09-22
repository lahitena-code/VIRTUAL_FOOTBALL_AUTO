#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/intelligence/value_shadow/vfa_value_challenger_v1.py"
CTL="$ROOT/vfa_value"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

required=(
  "$ROOT/reports/consensus_live/history"
  "$ROOT/raw_data/prematch_har"
  "$ROOT/raw_data/results"
  "$ROOT/evaluation/vfa_prospective_learning_v1.py"
)

for f in "${required[@]}"; do
  if [[ ! -e "$f" ]]; then
    echo "REFUSED: required project component missing: $f"
    exit 1
  fi
done

mkdir -p \
  "$ROOT/intelligence/value_shadow/freezes" \
  "$ROOT/reports/value_live/history" \
  "$ROOT/intelligence/backups"

if [[ -f "$PY" ]]; then
  cp "$PY" "$BACKUP_DIR/vfa_value_challenger_v1_before_${STAMP}.py"
  echo "PY BACKUP : $BACKUP_DIR/vfa_value_challenger_v1_before_${STAMP}.py"
fi

if [[ -f "$CTL" ]]; then
  cp "$CTL" "$BACKUP_DIR/vfa_value_before_${STAMP}"
  echo "CTL BACKUP: $BACKUP_DIR/vfa_value_before_${STAMP}"
fi

cat > "$PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from evaluation.vfa_prospective_learning_v1 import (
    build_result_index,
    choose_complete_result,
    load_result_files,
    match_selection,
    outcome_for_market,
    parse_history,
)

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
CONSENSUS_DIR = ROOT / "reports" / "consensus_live" / "history"
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
FREEZE_DIR = ROOT / "intelligence" / "value_shadow" / "freezes"
REPORT_DIR = ROOT / "reports" / "value_live"
HISTORY_DIR = REPORT_DIR / "history"
LATEST_REPORT = REPORT_DIR / "latest_value.txt"
LATEST_SCORE = REPORT_DIR / "latest_value_score.txt"

MODEL = "VFA_VALUE_FILTER_V1"
SOURCE_MODEL = "VFA_ODDS_HISTORY_STACK_V1"
AUTH = "SHADOW_ONLY / PASS_ONLY"

# Predeclared research tiers. These are frozen for prospective testing.
VALUE_A_MIN_EV = 0.05
VALUE_B_MIN_EV = 0.03
VALUE_C_MIN_EV = 0.01
MIN_PAIR_SUPPORT = 100

KENYA = ZoneInfo("Africa/Nairobi")


def kenya_now() -> datetime:
    return datetime.now(KENYA)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def latest_consensus_report() -> Path | None:
    reports = sorted(
        CONSENSUS_DIR.glob("VFA_prematch_api_*.txt"),
        key=lambda p: (p.stat().st_mtime_ns, p.name),
    )
    return reports[-1] if reports else None


def parse_kickoff(text: str) -> datetime:
    # Example: 2026-09-21 04:56:00 PM EAT
    s = text.strip()
    if s.endswith(" EAT"):
        s = s[:-4]
    return datetime.strptime(s, "%Y-%m-%d %I:%M:%S %p").replace(tzinfo=KENYA)


def source_sha_from_report(report: Path) -> str:
    text = report.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^Source SHA256\s*:\s*([0-9a-fA-F]{64})\s*$", text, flags=re.MULTILINE)
    if not m:
        raise RuntimeError(f"Missing Source SHA256 in {report.name}")
    return m.group(1).lower()


def source_file_from_report(report: Path) -> str:
    text = report.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^Source file\s*:\s*(\S+)\s*$", text, flags=re.MULTILINE)
    if not m:
        raise RuntimeError(f"Missing Source file in {report.name}")
    return m.group(1)


def value_tier(ev: float, pair_n: int) -> str:
    if pair_n < MIN_PAIR_SUPPORT:
        return "PASS"
    if ev >= VALUE_A_MIN_EV:
        return "VA"
    if ev >= VALUE_B_MIN_EV:
        return "VB"
    if ev >= VALUE_C_MIN_EV:
        return "VC"
    return "PASS"


def enrich_rows(parsed: dict) -> list[dict]:
    out = []
    for r in parsed["rows"]:
        odds = float(r["odds"])
        hist = float(r["hist_prob"])
        book = float(r["book_prob"])
        breakeven = 1.0 / odds
        prob_edge = hist - breakeven
        ev = hist * odds - 1.0
        tier = value_tier(ev, int(r["pair_n"]))
        out.append({
            **r,
            "value_prob": hist,
            "breakeven": breakeven,
            "prob_edge": prob_edge,
            "expected_roi": ev,
            "value_tier": tier,
            "book_hist_gap": abs(book - hist),
        })
    return out


def freeze_path(source_file: str) -> Path:
    return FREEZE_DIR / (Path(source_file).stem + ".json")


def report_path(source_file: str) -> Path:
    return HISTORY_DIR / (Path(source_file).stem + ".txt")


def render_freeze_report(payload: dict) -> str:
    rows = payload["rows"]
    selected = [r for r in rows if r["value_tier"] != "PASS"]
    a = sum(r["value_tier"] == "VA" for r in rows)
    b = sum(r["value_tier"] == "VB" for r in rows)
    c = sum(r["value_tier"] == "VC" for r in rows)
    p = sum(r["value_tier"] == "PASS" for r in rows)

    lines = []
    lines.append("=" * 150)
    lines.append("VIRTUAL_FOOTBALL_AUTO — VALUE FILTER CHALLENGER V1 — SHADOW ONLY")
    lines.append("=" * 150)
    lines.append(f"Generated          : {payload['generatedKenya']}")
    lines.append(f"Source file        : {payload['sourceFile']}")
    lines.append(f"Source SHA256      : {payload['sourceSha256']}")
    lines.append(f"Consensus report   : {payload['consensusReport']}")
    lines.append(f"Consensus SHA256   : {payload['consensusReportSha256']}")
    lines.append(f"Model              : {MODEL}")
    lines.append(f"Source model       : {SOURCE_MODEL}")
    lines.append(f"Authorization      : {AUTH}")
    lines.append("Automatic staking  : DISABLED")
    lines.append("Main DB writes     : 0")
    lines.append("Value probability  : historical probability from leakage-safe consensus features")
    lines.append("Price test         : EV = historical_probability * offered_odds - 1")
    lines.append(
        f"Frozen tiers       : VA EV>=+5% | VB EV>=+3% | VC EV>=+1% | pair support>={MIN_PAIR_SUPPORT}"
    )
    lines.append("-" * 150)
    lines.append(f"VA: {a}   VB: {b}   VC: {c}   PASS: {p}   VALUE SELECTED: {len(selected)}   CONSENSUS CANDIDATES: {len(rows)}")
    lines.append("-" * 150)
    lines.append(
        f"{'VT':<4} {'CT':<3} {'FIXTURE':<16} {'LEAGUE':<10} {'MARKET':<6} "
        f"{'ODDS':>6} {'HIST_P':>8} {'BE_P':>8} {'EDGE':>8} {'EXP_ROI':>9} {'PAIR_N':>7} {'KICKOFF (KENYA)'}"
    )
    lines.append("-" * 150)
    for r in rows:
        lines.append(
            f"{r['value_tier']:<4} {r['tier']:<3} {r['fixture']:<16} {r['league']:<10} {r['market']:<6} "
            f"{r['odds']:>6.2f} {r['value_prob']:>8.3f} {r['breakeven']:>8.3f} "
            f"{r['prob_edge']*100:>+7.2f}pp {r['expected_roi']*100:>+8.2f}% {r['pair_n']:>7} {r['kickoff']}"
        )
    lines.append("-" * 150)
    lines.append(f"First kickoff      : {payload['firstKickoffKenya']}")
    lines.append(f"Freeze created     : {payload['generatedKenya']}")
    lines.append("Lifecycle          : GENUINE PROSPECTIVE VALUE RESEARCH / SHADOW ONLY")
    lines.append("Policy isolation   : CURRENT CONSENSUS POLICY REMAINS UNCHANGED")
    lines.append("STATUS             : VALUE_FREEZE_WRITTEN")
    lines.append("=" * 150)
    return "\n".join(lines) + "\n"


def build_payload(report: Path) -> dict:
    parsed = parse_history(report)
    source_file = source_file_from_report(report)
    report_source_sha = source_sha_from_report(report)

    source_path = PREMATCH_DIR / source_file
    if not source_path.exists():
        raise RuntimeError(f"Source prematch JSON missing: {source_file}")

    actual_source_sha = sha256_file(source_path)
    if actual_source_sha != report_source_sha:
        raise RuntimeError(
            f"Source SHA mismatch: report={report_source_sha} actual={actual_source_sha}"
        )

    rows = enrich_rows(parsed)
    if not rows:
        raise RuntimeError("No consensus A/B/C candidates found")

    first = min(parse_kickoff(r["kickoff"]) for r in rows)
    generated = kenya_now()

    return {
        "schema": "VFA_VALUE_FILTER_V1_FREEZE",
        "model": MODEL,
        "sourceModel": SOURCE_MODEL,
        "authorization": AUTH,
        "generatedAtUTC": utc_now().isoformat().replace("+00:00", "Z"),
        "generatedKenya": generated.strftime("%Y-%m-%d %I:%M:%S %p EAT"),
        "sourceFile": source_file,
        "sourceSha256": actual_source_sha,
        "consensusReport": report.name,
        "consensusReportSha256": sha256_file(report),
        "firstKickoffUTC": first.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "firstKickoffKenya": first.strftime("%Y-%m-%d %I:%M:%S %p EAT"),
        "thresholds": {
            "VA_min_expected_roi": VALUE_A_MIN_EV,
            "VB_min_expected_roi": VALUE_B_MIN_EV,
            "VC_min_expected_roi": VALUE_C_MIN_EV,
            "min_pair_support": MIN_PAIR_SUPPORT,
        },
        "rows": rows,
    }


def status() -> int:
    report = latest_consensus_report()
    print("=" * 112)
    print("VIRTUAL_FOOTBALL_AUTO — VALUE FILTER CHALLENGER STATUS")
    print("=" * 112)
    print(f"Model             : {MODEL}")
    print(f"Authorization     : {AUTH}")
    print("Main DB writes    : 0")
    print("Policy changes    : 0")

    if report is None:
        print("Latest consensus  : NONE")
        print("STATUS            : WAITING_CONSENSUS")
        return 0

    try:
        payload = build_payload(report)
    except Exception as exc:
        print(f"Latest consensus  : {report.name}")
        print(f"STATUS            : REFUSED — {exc}")
        return 2

    fp = freeze_path(payload["sourceFile"])
    now = kenya_now()
    first = datetime.fromisoformat(payload["firstKickoffUTC"].replace("Z", "+00:00")).astimezone(KENYA)
    print(f"Latest consensus  : {report.name}")
    print(f"Source file       : {payload['sourceFile']}")
    print(f"First kickoff     : {payload['firstKickoffKenya']}")
    print(f"Now (Kenya)       : {now.strftime('%Y-%m-%d %I:%M:%S %p EAT')}")
    print(f"Freeze exists     : {'YES' if fp.exists() else 'NO'}")
    print(f"Freeze allowed    : {'YES' if now < first else 'NO'}")
    if fp.exists():
        print("STATUS            : VALUE_FREEZE_EXISTS")
    elif now < first:
        print("STATUS            : READY_TO_FREEZE")
    else:
        print("STATUS            : LATE — DISPLAY ONLY / DO NOT RETRO-FREEZE")
    return 0


def freeze() -> int:
    report = latest_consensus_report()
    if report is None:
        print("REFUSED: no consensus history report found")
        return 2

    payload = build_payload(report)
    fp = freeze_path(payload["sourceFile"])
    rp = report_path(payload["sourceFile"])

    first = datetime.fromisoformat(payload["firstKickoffUTC"].replace("Z", "+00:00")).astimezone(KENYA)
    now = kenya_now()

    if fp.exists():
        existing = json.loads(fp.read_text(encoding="utf-8"))
        if (
            existing.get("sourceSha256") == payload["sourceSha256"]
            and existing.get("consensusReportSha256") == payload["consensusReportSha256"]
            and existing.get("thresholds") == payload["thresholds"]
        ):
            print(f"VALUE FREEZE EXISTS: {fp.relative_to(ROOT)}")
            print("STATUS: IMMUTABLE_EXISTING_FREEZE")
            return 0
        print("REFUSED: existing freeze identity differs; immutable freeze will not be overwritten")
        return 3

    print("=" * 112)
    print("VIRTUAL_FOOTBALL_AUTO — VALUE FILTER FREEZE")
    print("=" * 112)
    print(f"Source file       : {payload['sourceFile']}")
    print(f"Source SHA256     : {payload['sourceSha256']}")
    print(f"Consensus report  : {payload['consensusReport']}")
    print(f"First kickoff     : {payload['firstKickoffKenya']}")
    print(f"Now (Kenya)       : {now.strftime('%Y-%m-%d %I:%M:%S %p EAT')}")
    print(f"Candidates        : {len(payload['rows'])}")

    if now >= first:
        print("FREEZE STATUS     : REFUSED — FIRST KICKOFF ALREADY PASSED")
        print("OUTPUT STATUS     : DISPLAY ONLY")
        return 4

    selected = [r for r in payload["rows"] if r["value_tier"] != "PASS"]
    print(f"Value selected    : {len(selected)}")
    print(f"PASS              : {len(payload['rows']) - len(selected)}")

    FREEZE_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    atomic_write(fp, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    report_text = render_freeze_report(payload)
    atomic_write(rp, report_text)
    atomic_write(LATEST_REPORT, report_text)

    print(f"FREEZE FILE       : {fp.relative_to(ROOT)}")
    print(f"REPORT            : {rp.relative_to(ROOT)}")
    print("FREEZE STATUS     : WRITTEN")
    print("Main DB writes    : 0")
    print("Automatic staking : DISABLED")
    return 0


def load_freezes() -> list[tuple[Path, dict]]:
    out = []
    for p in sorted(FREEZE_DIR.glob("VFA_prematch_api_*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d, dict) and d.get("schema") == "VFA_VALUE_FILTER_V1_FREEZE":
            out.append((p, d))
    return out


def metric_line(label: str, rows: list[dict]) -> str:
    n = len(rows)
    if n == 0:
        return f"{label:<24} N=0"
    wins = sum(int(r["win"]) for r in rows)
    profit = sum(float(r["profit"]) for r in rows)
    hit = wins / n
    roi = profit / n
    avg_ev = statistics.fmean(float(r["expected_roi"]) for r in rows)
    return (
        f"{label:<24} N={n:<3} W={wins:<3} L={n-wins:<3} "
        f"HIT={hit*100:>6.2f}% PROFIT={profit:>+8.3f}u ROI={roi*100:>+7.2f}% "
        f"AVG_FROZEN_EV={avg_ev*100:>+7.2f}%"
    )


def score() -> int:
    result_map = load_result_files()
    freezes = load_freezes()
    scored = []
    pending = []
    unresolved = []

    for freeze_file, payload in freezes:
        source = payload["sourceFile"]
        chosen = choose_complete_result(result_map.get(source, []))
        if chosen is None:
            pending.append(source)
            continue

        result_path, result_data = chosen
        index, clean = build_result_index(result_data)

        for r in payload["rows"]:
            if r["value_tier"] == "PASS":
                continue
            matched, method = match_selection(r, index, clean)
            if matched is None or matched.get("score") is None:
                unresolved.append((source, r["fixture"], r["market"], method))
                continue

            hs, aas = matched["score"]
            win = outcome_for_market(r["market"], (hs, aas))
            odds = float(r["odds"])
            profit = odds - 1.0 if win else -1.0
            scored.append({
                **r,
                "source": source,
                "result_file": result_path.name,
                "home_score": hs,
                "away_score": aas,
                "win": win,
                "profit": profit,
            })

    lines = []
    lines.append("=" * 128)
    lines.append("VIRTUAL_FOOTBALL_AUTO — PROSPECTIVE VALUE FILTER SCORECARD V1")
    lines.append("=" * 128)
    lines.append(f"Generated (Kenya) : {kenya_now().strftime('%Y-%m-%d %I:%M:%S %p EAT')}")
    lines.append(f"Model             : {MODEL}")
    lines.append("Evidence          : GENUINE PROSPECTIVE VALUE FREEZES ONLY")
    lines.append("SQLite writes     : 0")
    lines.append(f"Frozen cohorts    : {len(freezes)}")
    lines.append(f"Pending cohorts   : {len(pending)}")
    lines.append(f"Scored selections : {len(scored)}")
    lines.append(f"Unresolved        : {len(unresolved)}")
    lines.append("")

    if unresolved:
        lines.append("STRICT REFUSAL")
        lines.append("-" * 128)
        for x in unresolved:
            lines.append(" | ".join(map(str, x)))
        lines.append("STATUS            : VALUE_SCORE_INCOMPLETE")
        text = "\n".join(lines) + "\n"
        atomic_write(LATEST_SCORE, text)
        print(text, end="")
        return 2

    if not scored:
        lines.append("No settled value selections yet.")
        if pending:
            lines.append("Waiting for results:")
            lines.extend(f"  {x}" for x in pending)
        lines.append("STATUS            : VALUE_SCORE_WAITING")
        text = "\n".join(lines) + "\n"
        atomic_write(LATEST_SCORE, text)
        print(text, end="")
        return 0

    lines.append("OVERALL")
    lines.append("-" * 128)
    lines.append(metric_line("ALL VALUE", scored))
    lines.append("")

    for title, key in (
        ("BY VALUE TIER", "value_tier"),
        ("BY MARKET", "market"),
        ("BY LEAGUE", "league"),
        ("BY SOURCE CONSENSUS TIER", "tier"),
        ("BY COHORT", "source"),
    ):
        groups = defaultdict(list)
        for r in scored:
            groups[str(r[key])].append(r)
        lines.append(title)
        lines.append("-" * 128)
        for g in sorted(groups):
            lines.append(metric_line(g, groups[g]))
        lines.append("")

    lines.append("INTERPRETATION")
    lines.append("-" * 128)
    lines.append(
        "This challenger tests whether leakage-safe historical probability exceeds the actual offered-price breakeven "
        "by enough to create positive frozen expected value. It does not modify the existing consensus policy."
    )
    lines.append("STATUS            : VALUE_SCORE_PASS")
    lines.append("=" * 128)

    text = "\n".join(lines) + "\n"
    atomic_write(LATEST_SCORE, text)
    print(text, end="")
    return 0


def show() -> int:
    if not LATEST_REPORT.exists():
        print("No value freeze report exists yet.")
        return 0
    print(LATEST_REPORT.read_text(encoding="utf-8"), end="")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="VFA prospective value filter challenger V1")
    ap.add_argument(
        "action",
        nargs="?",
        choices=("status", "freeze", "show", "score"),
        default="status",
    )
    args = ap.parse_args()

    if args.action == "status":
        return status()
    if args.action == "freeze":
        return freeze()
    if args.action == "show":
        return show()
    if args.action == "score":
        return score()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$PY"

cat > "$CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

exec python -m intelligence.value_shadow.vfa_value_challenger_v1 "${1:-status}"
SH

chmod +x "$CTL"
touch "$ROOT/intelligence/value_shadow/__init__.py"

python -m py_compile "$PY"
bash -n "$CTL"

echo
echo "Syntax checks: PASS"
echo "Engine       : $PY"
echo "Command      : $CTL"
echo
echo "Current status:"
"$CTL" status || true
echo
echo "================================================================================================================"
echo "VFA VALUE FILTER CHALLENGER V1 INSTALLED"
echo "================================================================================================================"
echo "Authorization     : SHADOW_ONLY / PASS_ONLY"
echo "Automatic staking : DISABLED"
echo "Main DB writes    : 0"
echo "Current consensus : UNCHANGED"
echo
echo "Prospective probability source:"
echo "  leakage-safe historical probability already frozen in the consensus report"
echo
echo "Value test:"
echo "  expected ROI = historical_probability * offered_odds - 1"
echo
echo "Frozen research tiers:"
echo "  VA : expected ROI >= +5%"
echo "  VB : expected ROI >= +3%"
echo "  VC : expected ROI >= +1%"
echo "  PASS otherwise"
echo "  pair support must be >= 100"
echo
echo "Commands:"
echo "  ./vfa_value status"
echo "  ./vfa_value freeze"
echo "  ./vfa_value show"
echo "  ./vfa_value score"
echo
echo "IMPORTANT:"
echo "  No old cohorts are backfilled as prospective value freezes."
echo "  ./vfa_value freeze refuses after the first kickoff."
echo "  The installer itself does NOT create a freeze."
echo "================================================================================================================"
