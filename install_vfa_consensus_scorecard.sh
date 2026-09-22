#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
SCORER="$ROOT/intelligence/vfa_consensus_score.py"
WRAPPER="$ROOT/vfa_consensus_score"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

if [[ ! -f "$ROOT/intelligence/core.py" ]]; then
  echo "REFUSED: intelligence/core.py missing"
  exit 1
fi

mkdir -p "$BACKUP_DIR"

if [[ -f "$SCORER" ]]; then
  cp "$SCORER" "$BACKUP_DIR/vfa_consensus_score_before_${STAMP}.py"
  echo "SCORER BACKUP : $BACKUP_DIR/vfa_consensus_score_before_${STAMP}.py"
fi

if [[ -f "$WRAPPER" ]]; then
  cp "$WRAPPER" "$BACKUP_DIR/vfa_consensus_score_wrapper_before_${STAMP}"
  echo "WRAPPER BACKUP: $BACKUP_DIR/vfa_consensus_score_wrapper_before_${STAMP}"
fi

cat > "$SCORER" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from intelligence.core import LIVE_DB, ROOT, SHADOW_DB

HISTORY_DIR = ROOT / "reports" / "consensus_live" / "history"
REPORT_DIR = ROOT / "reports" / "consensus_live"
LATEST_SCORE = REPORT_DIR / "latest_score.txt"
LEDGER_JSON = REPORT_DIR / "prospective_ledger.json"

MODEL_VERSION = "VFA_ODDS_HISTORY_STACK_V1"
TIERS = ("A", "B", "C")
EAT = ZoneInfo("Africa/Nairobi")


def eat_now() -> str:
    return datetime.now(timezone.utc).astimezone(EAT).strftime(
        "%Y-%m-%d %I:%M:%S %p EAT"
    )


def parse_source_file(report_path: Path) -> str | None:
    text = report_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^Source file\s*:\s*(\S+)\s*$", text, flags=re.MULTILINE)
    if m:
        return m.group(1)
    if report_path.stem.startswith("VFA_prematch_api_"):
        return report_path.stem + ".json"
    return None


def source_sort_key(source_file: str) -> tuple[str, str]:
    m = re.search(
        r"VFA_prematch_api_(\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-\d{3}Z)\.json$",
        source_file,
    )
    return (m.group(1) if m else "", source_file)


def open_ro(path: Path | str) -> sqlite3.Connection:
    p = Path(path).resolve()
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def selected_odds(live: sqlite3.Connection, freeze_id: str, direction: str):
    if direction == "OVER_1.5":
        line, prefix = 1.5, "over%"
    elif direction == "UNDER_3.5":
        line, prefix = 3.5, "under%"
    else:
        return None

    row = live.execute(
        """
        SELECT odds_decimal
        FROM market_quotes
        WHERE freeze_id=?
          AND market_code='TOTALS'
          AND ABS(line_value-?) < 0.000001
          AND LOWER(outcome_name) LIKE ?
        LIMIT 1
        """,
        (freeze_id, line, prefix),
    ).fetchone()
    return None if row is None else float(row["odds_decimal"])


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    settled = [x for x in rows if x["win"] is not None]
    pending = n - len(settled)
    wins = sum(int(x["win"]) for x in settled)
    losses = len(settled) - wins
    priced = [x for x in settled if x["profit"] is not None]
    profit = sum(float(x["profit"]) for x in priced)
    return {
        "n": n,
        "settled": len(settled),
        "pending": pending,
        "wins": wins,
        "losses": losses,
        "hitRate": wins / len(settled) if settled else None,
        "profit": profit,
        "roi": profit / len(priced) if priced else None,
        "missingOdds": len(settled) - len(priced),
    }


def fmt_pct(v):
    return "-" if v is None else f"{100*v:.2f}%"


def fmt_units(v):
    return "-" if v is None else f"{v:+.3f}u"


def fmt_summary(name: str, s: dict) -> str:
    return (
        f"{name:<12} "
        f"N={s['n']:<3} SET={s['settled']:<3} PEND={s['pending']:<3} "
        f"W={s['wins']:<3} L={s['losses']:<3} "
        f"HIT={fmt_pct(s['hitRate']):>7} "
        f"PROFIT={fmt_units(s['profit']):>9} "
        f"ROI={fmt_pct(s['roi']):>8} "
        f"MISSING_ODDS={s['missingOdds']}"
    )


def load_cohort(live, shadow, source_file: str) -> dict:
    batch = live.execute(
        """
        SELECT batch_id,source_filename,imported_at_utc
        FROM import_batches
        WHERE batch_type='PREMATCH_HAR'
          AND status='COMPLETED'
          AND source_filename=?
        ORDER BY imported_at_utc DESC
        LIMIT 1
        """,
        (source_file,),
    ).fetchone()

    if not batch:
        return {"sourceFile": source_file, "status": "MISSING_BATCH", "events": []}

    rows = shadow.execute(
        """
        SELECT
            p.prediction_id,p.event_id,p.freeze_id,p.league,p.home_team,p.away_team,
            p.kickoff_utc,p.created_at_utc,p.settled,
            p.actual_home_goals,p.actual_away_goals,
            c.selected_direction,c.consensus_confidence,c.bookmaker_confidence,
            c.historical_confidence,c.pair_support,c.tier,c.selected_correct
        FROM intelligence_predictions p
        JOIN intelligence_consensus c
          ON c.prediction_id=p.prediction_id
        WHERE p.source_batch_id=?
          AND p.model_version=?
        ORDER BY p.kickoff_utc,p.event_id
        """,
        (batch["batch_id"], MODEL_VERSION),
    ).fetchall()

    events = []
    for r in rows:
        direction = r["selected_direction"]
        tier = r["tier"]

        market = (
            "O1.5" if direction == "OVER_1.5"
            else "U3.5" if direction == "UNDER_3.5"
            else None
        )

        odds = None
        win = None
        profit = None

        if direction and tier in TIERS:
            odds = selected_odds(live, r["freeze_id"], direction)
            if r["selected_correct"] is not None:
                win = int(r["selected_correct"])
                if odds is not None:
                    profit = odds - 1.0 if win else -1.0

        events.append({
            "predictionId": int(r["prediction_id"]),
            "eventId": str(r["event_id"]),
            "freezeId": str(r["freeze_id"]),
            "league": str(r["league"]),
            "home": str(r["home_team"]),
            "away": str(r["away_team"]),
            "kickoffUtc": str(r["kickoff_utc"]),
            "createdAtUtc": str(r["created_at_utc"]),
            "tier": tier,
            "direction": direction,
            "market": market,
            "confidence": None if r["consensus_confidence"] is None else float(r["consensus_confidence"]),
            "bookmakerConfidence": None if r["bookmaker_confidence"] is None else float(r["bookmaker_confidence"]),
            "historicalConfidence": None if r["historical_confidence"] is None else float(r["historical_confidence"]),
            "pairSupport": None if r["pair_support"] is None else int(r["pair_support"]),
            "settled": bool(r["settled"]),
            "actualHomeGoals": None if r["actual_home_goals"] is None else int(r["actual_home_goals"]),
            "actualAwayGoals": None if r["actual_away_goals"] is None else int(r["actual_away_goals"]),
            "win": win,
            "odds": odds,
            "profit": profit,
        })

    if not rows:
        status = "NO_PREDICTIONS"
    elif all(bool(r["settled"]) for r in rows):
        status = "SETTLED"
    elif any(bool(r["settled"]) for r in rows):
        status = "PARTIAL"
    else:
        status = "PENDING"

    return {
        "sourceFile": source_file,
        "status": status,
        "batchId": str(batch["batch_id"]),
        "importedAtUtc": str(batch["imported_at_utc"]),
        "events": events,
    }


def selected(events):
    return [
        e for e in events
        if e["tier"] in TIERS
        and e["direction"] in ("OVER_1.5", "UNDER_3.5")
    ]


def metrics_for(cohort: dict) -> dict:
    picks = selected(cohort["events"])
    tiers = {t: summarize([x for x in picks if x["tier"] == t]) for t in TIERS}
    tiers["A+B"] = summarize([x for x in picks if x["tier"] in ("A", "B")])
    tiers["A+B+C"] = summarize(picks)
    markets = {m: summarize([x for x in picks if x["market"] == m]) for m in ("O1.5", "U3.5")}
    leagues = {
        lg: summarize([x for x in picks if x["league"] == lg])
        for lg in sorted({x["league"] for x in picks})
    }
    return {
        "totalEvents": len(cohort["events"]),
        "selected": len(picks),
        "pass": len(cohort["events"]) - len(picks),
        "tiers": tiers,
        "markets": markets,
        "leagues": leagues,
    }


def cumulative_metrics(cohorts: list[dict]) -> dict:
    all_picks = []
    total_events = 0
    passes = 0

    for c in cohorts:
        total_events += len(c["events"])
        cpicks = selected(c["events"])
        all_picks.extend(cpicks)
        passes += len(c["events"]) - len(cpicks)

    tiers = {t: summarize([x for x in all_picks if x["tier"] == t]) for t in TIERS}
    tiers["A+B"] = summarize([x for x in all_picks if x["tier"] in ("A", "B")])
    tiers["A+B+C"] = summarize(all_picks)
    markets = {m: summarize([x for x in all_picks if x["market"] == m]) for m in ("O1.5", "U3.5")}
    leagues = {
        lg: summarize([x for x in all_picks if x["league"] == lg])
        for lg in sorted({x["league"] for x in all_picks})
    }

    return {
        "cohorts": len(cohorts),
        "settledCohorts": sum(c["status"] == "SETTLED" for c in cohorts),
        "pendingCohorts": sum(c["status"] in ("PENDING", "PARTIAL") for c in cohorts),
        "totalEvents": total_events,
        "selected": len(all_picks),
        "pass": passes,
        "tiers": tiers,
        "markets": markets,
        "leagues": leagues,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Score genuine prospective VFA consensus cohorts.")
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()

    history_files = sorted(HISTORY_DIR.glob("VFA_prematch_api_*.txt"))
    sources = sorted(
        {s for p in history_files if (s := parse_source_file(p))},
        key=source_sort_key,
    )

    live = open_ro(LIVE_DB)
    shadow = open_ro(SHADOW_DB)
    try:
        cohorts = [load_cohort(live, shadow, s) for s in sources]
    finally:
        live.close()
        shadow.close()

    valid = [c for c in cohorts if c["status"] not in ("MISSING_BATCH", "NO_PREDICTIONS")]
    for c in valid:
        c["metrics"] = metrics_for(c)

    cumulative = cumulative_metrics(valid)
    latest = valid[-1] if valid else None

    ledger = {
        "ledgerVersion": "VFA_CONSENSUS_PROSPECTIVE_LEDGER_V1",
        "generatedAtKenya": eat_now(),
        "modelVersion": MODEL_VERSION,
        "eligibilityRule": "Only immutable prospective consensus history reports with matching committed prematch batch and shadow predictions.",
        "databaseWrites": 0,
        "cohorts": valid,
        "cumulative": cumulative,
    }

    out = []
    out.append("=" * 118)
    out.append("VIRTUAL_FOOTBALL_AUTO — PROSPECTIVE CONSENSUS SCORECARD")
    out.append("=" * 118)
    out.append(f"Generated (Kenya) : {ledger['generatedAtKenya']}")
    out.append(f"Model             : {MODEL_VERSION}")
    out.append("Evidence          : GENUINE PROSPECTIVE CONSENSUS HISTORY ONLY")
    out.append("SQLite writes     : 0")
    out.append("Stake basis       : flat 1.00 unit per selected prediction")
    out.append("")

    if latest:
        m = latest["metrics"]
        out.append("LATEST COHORT")
        out.append("-" * 118)
        out.append(f"Source            : {latest['sourceFile']}")
        out.append(f"Status            : {latest['status']}")
        out.append(f"Events            : {m['totalEvents']}")
        out.append(f"Selected          : {m['selected']}")
        out.append(f"PASS              : {m['pass']}")
        out.append("")
        for name in ("A", "B", "C", "A+B", "A+B+C"):
            out.append(fmt_summary(name, m["tiers"][name]))
        out.append("")
        out.append("LATEST MARKET SPLIT")
        for name in ("O1.5", "U3.5"):
            out.append(fmt_summary(name, m["markets"][name]))
        out.append("")
    else:
        out.append("No eligible prospective consensus cohorts found.")
        out.append("")

    out.append("CUMULATIVE PROSPECTIVE EVIDENCE")
    out.append("-" * 118)
    out.append(f"Cohorts           : {cumulative['cohorts']}")
    out.append(f"Settled cohorts   : {cumulative['settledCohorts']}")
    out.append(f"Pending cohorts   : {cumulative['pendingCohorts']}")
    out.append(f"Events            : {cumulative['totalEvents']}")
    out.append(f"Selected          : {cumulative['selected']}")
    out.append(f"PASS              : {cumulative['pass']}")
    out.append("")
    for name in ("A", "B", "C", "A+B", "A+B+C"):
        out.append(fmt_summary(name, cumulative["tiers"][name]))

    out.append("")
    out.append("CUMULATIVE MARKET SPLIT")
    for name in ("O1.5", "U3.5"):
        out.append(fmt_summary(name, cumulative["markets"][name]))

    out.append("")
    out.append("CUMULATIVE LEAGUE SPLIT")
    if cumulative["leagues"]:
        for name in sorted(cumulative["leagues"]):
            out.append(fmt_summary(name, cumulative["leagues"][name]))
    else:
        out.append("No league observations yet.")

    out.append("")
    out.append("COHORT LEDGER")
    out.append("-" * 118)
    out.append(
        f"{'#':<3} {'STATUS':<8} {'EVENTS':>6} {'SEL':>5} "
        f"{'A HIT':>8} {'B HIT':>8} {'C HIT':>8} {'A+B ROI':>9} {'ALL ROI':>9}  SOURCE"
    )
    for i, c in enumerate(valid, 1):
        m = c["metrics"]
        out.append(
            f"{i:<3} {c['status']:<8} {m['totalEvents']:>6} {m['selected']:>5} "
            f"{fmt_pct(m['tiers']['A']['hitRate']):>8} "
            f"{fmt_pct(m['tiers']['B']['hitRate']):>8} "
            f"{fmt_pct(m['tiers']['C']['hitRate']):>8} "
            f"{fmt_pct(m['tiers']['A+B']['roi']):>9} "
            f"{fmt_pct(m['tiers']['A+B+C']['roi']):>9}  {c['sourceFile']}"
        )

    out.append("=" * 118)
    report = "\n".join(out) + "\n"
    print(report, end="")

    if not args.no_write:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)

        tmp = LATEST_SCORE.with_suffix(".tmp")
        tmp.write_text(report, encoding="utf-8")
        os.replace(tmp, LATEST_SCORE)

        tmpj = LEDGER_JSON.with_suffix(".tmp")
        tmpj.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmpj, LEDGER_JSON)

        print("Score report      :", LATEST_SCORE.relative_to(ROOT))
        print("Prospective ledger:", LEDGER_JSON.relative_to(ROOT))

    print("STATUS            : CONSENSUS_SCORE_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$SCORER"

cat > "$WRAPPER" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

case "${1:-show}" in
  show)
    exec python -m intelligence.vfa_consensus_score
    ;;
  follow)
    while true; do
      clear || true
      python -m intelligence.vfa_consensus_score --no-write || true
      echo
      echo "Auto-refresh every 5 seconds. Press Ctrl+C to leave."
      sleep 5
    done
    ;;
  *)
    echo "Usage: ./vfa_consensus_score [show|follow]"
    exit 2
    ;;
esac
SH

chmod +x "$WRAPPER"

python -m py_compile "$SCORER"
bash -n "$WRAPPER"

echo
echo "Syntax checks: PASS"
echo "Scorer       : $SCORER"
echo "Command      : $WRAPPER"
echo
echo "Running first scorecard..."
"$WRAPPER"

echo
echo "================================================================================================"
echo "VFA PROSPECTIVE CONSENSUS SCORECARD INSTALLED"
echo "================================================================================================"
echo "Use:"
echo "  ./vfa_consensus_score"
echo
echo "Live refresh:"
echo "  ./vfa_consensus_score follow"
echo
echo "Outputs:"
echo "  reports/consensus_live/latest_score.txt"
echo "  reports/consensus_live/prospective_ledger.json"
echo
echo "The scorer writes NO SQLite data."
echo "It only scores genuine prospective consensus history cohorts."
echo "Pending cohorts remain pending until their intelligence settlements exist."
echo "================================================================================================"
