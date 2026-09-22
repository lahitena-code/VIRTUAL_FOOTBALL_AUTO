#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/evaluation/vfa_kickoff_cluster_score_v1.py"
CTL="$ROOT/vfa_kickoff_cluster_score"
REPORT_DIR="$ROOT/reports/kickoff_cluster"
BACKUP_DIR="$ROOT/intelligence/backups/kickoff_cluster_score_v1_$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"
mkdir -p "$ROOT/evaluation" "$REPORT_DIR" "$BACKUP_DIR"

echo "===== VFA KICKOFF CLUSTER SCORE V1 INSTALLER ====="
echo "ROOT   : $ROOT"
echo "BACKUP : $BACKUP_DIR"

[[ -f "$PY" ]] && cp -a "$PY" "$BACKUP_DIR/" || true
[[ -f "$CTL" ]] && cp -a "$CTL" "$BACKUP_DIR/" || true

cat > "$PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import statistics
from collections import defaultdict
from pathlib import Path

from evaluation.vfa_prospective_learning_v1 import (
    build_result_index,
    choose_complete_result,
    load_result_files,
    match_selection,
    outcome_for_market,
)
from evaluation.vfa_kickoff_cluster_shadow_v1 import (
    analyze_freeze,
    eventset_sha,
)
from intelligence.value_shadow.vfa_value_challenger_v1 import (
    load_freezes,
    kenya_now,
)

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
REPORT_DIR = ROOT / "reports" / "kickoff_cluster"
LATEST_SCORE = REPORT_DIR / "latest_kickoff_cluster_score.txt"

MODEL = "VFA_KICKOFF_COHESION_SHADOW_V1"
SOURCE_MODEL = "VFA_VALUE_FILTER_V1"


def metric_line(label: str, rows: list[dict]) -> str:
    n = len(rows)
    if n == 0:
        return f"{label:<24} N=0"
    wins = sum(int(r["win"]) for r in rows)
    profit = sum(float(r["profit"]) for r in rows)
    hit = wins / n
    roi = profit / n
    avg_ev = statistics.fmean(float(r["expected_roi"]) for r in rows)
    avg_odds = statistics.fmean(float(r["odds"]) for r in rows)
    return (
        f"{label:<24} N={n:<3} W={wins:<3} L={n-wins:<3} "
        f"HIT={hit*100:>6.2f}% PROFIT={profit:>+8.3f}u ROI={roi*100:>+7.2f}% "
        f"AVG_ODDS={avg_odds:>5.2f} AVG_FROZEN_EV={avg_ev*100:>+7.2f}%"
    )


def score() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    result_map = load_result_files()
    freezes = load_freezes()

    canonical = []
    duplicate_freezes = []
    seen_eventsets = {}

    for freeze_file, payload in freezes:
        source = payload["sourceFile"]
        es = eventset_sha(source)
        if es and es in seen_eventsets:
            duplicate_freezes.append((freeze_file.name, seen_eventsets[es]))
            continue
        if es:
            seen_eventsets[es] = freeze_file.name
        canonical.append((freeze_file, payload))

    scored = []
    pending_sources = []
    unresolved = []

    for freeze_file, payload in canonical:
        source = payload["sourceFile"]
        chosen = choose_complete_result(result_map.get(source, []))
        if chosen is None:
            pending_sources.append(source)
            continue

        result_path, result_data = chosen
        index, clean = build_result_index(result_data)

        # Reuse the shadow classifier to assign PRIMARY/LATER_CLUSTER
        cluster_view = analyze_freeze(freeze_file)
        cluster_rows = cluster_view["rows"]

        # Match each original frozen row to its classified counterpart by stable row identity.
        # Value freeze rows are deterministic, so this preserves the exact frozen evidence.
        classified = {}
        for r in cluster_rows:
            key = (
                r.get("fixture"),
                r.get("league"),
                r.get("market"),
                str(r.get("odds")),
                r.get("kickoff"),
                r.get("tier"),
                r.get("value_tier"),
            )
            classified.setdefault(key, []).append(r)

        for r in payload["rows"]:
            if r["value_tier"] == "PASS":
                continue

            key = (
                r.get("fixture"),
                r.get("league"),
                r.get("market"),
                str(r.get("odds")),
                r.get("kickoff"),
                r.get("tier"),
                r.get("value_tier"),
            )
            bucket = classified.get(key, [])
            role = bucket[0].get("kickoff_cluster_role") if bucket else "UNKNOWN"
            cluster_id = bucket[0].get("kickoff_cluster") if bucket else None

            matched, method = match_selection(r, index, clean)
            if matched is None or matched.get("score") is None:
                unresolved.append((source, r["fixture"], r["market"], method, role))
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
                "kickoff_cluster": cluster_id,
                "kickoff_cluster_role": role,
            })

    primary = [r for r in scored if r["kickoff_cluster_role"] == "PRIMARY"]
    later = [r for r in scored if r["kickoff_cluster_role"] == "LATER_CLUSTER"]
    unknown = [r for r in scored if r["kickoff_cluster_role"] == "UNKNOWN"]

    lines = []
    lines.append("=" * 136)
    lines.append("VIRTUAL_FOOTBALL_AUTO — KICKOFF CLUSTER VALUE PERFORMANCE SCORE V1")
    lines.append("=" * 136)
    lines.append(f"Generated (Kenya)     : {kenya_now().strftime('%Y-%m-%d %I:%M:%S %p EAT')}")
    lines.append(f"Cluster model         : {MODEL}")
    lines.append(f"Value source          : {SOURCE_MODEL}")
    lines.append("Evidence              : GENUINE PROSPECTIVE VALUE FREEZES + VERIFIED COMPLETE RESULTS ONLY")
    lines.append("Split rule            : adjacent kickoff gap > 15 minutes starts a new cluster")
    lines.append("Primary cluster       : earliest contiguous kickoff cluster")
    lines.append("Authorization         : SHADOW / DIAGNOSTIC ONLY")
    lines.append("SQLite writes         : 0")
    lines.append("Selection changes     : 0")
    lines.append("Automatic staking     : DISABLED")
    lines.append(f"Canonical freezes     : {len(canonical)}")
    lines.append(f"Duplicate freezes excl: {len(duplicate_freezes)}")
    lines.append(f"Pending cohorts       : {len(pending_sources)}")
    lines.append(f"Scored Value picks    : {len(scored)}")
    lines.append(f"Unresolved            : {len(unresolved)}")
    lines.append("")

    lines.append("PRIMARY VS LATER")
    lines.append("-" * 136)
    lines.append(metric_line("PRIMARY", primary))
    lines.append(metric_line("LATER_CLUSTER", later))
    if unknown:
        lines.append(metric_line("UNKNOWN", unknown))
    lines.append("")

    lines.append("BY SOURCE CONSENSUS TIER")
    lines.append("-" * 136)
    for tier in ("A", "B", "C"):
        lines.append(metric_line(f"PRIMARY {tier}", [r for r in primary if r.get("tier") == tier]))
        lines.append(metric_line(f"LATER   {tier}", [r for r in later if r.get("tier") == tier]))
    lines.append("")

    lines.append("BY MARKET")
    lines.append("-" * 136)
    for market in ("O1.5", "U3.5"):
        lines.append(metric_line(f"PRIMARY {market}", [r for r in primary if r.get("market") == market]))
        lines.append(metric_line(f"LATER   {market}", [r for r in later if r.get("market") == market]))
    lines.append("")

    lines.append("SCORED VALUE PICKS")
    lines.append("-" * 136)
    if not scored:
        lines.append("NONE")
    else:
        for r in sorted(scored, key=lambda x: (x["source"], x.get("kickoff", ""), x.get("fixture", ""))):
            wl = "W" if r["win"] else "L"
            lines.append(
                f"{r['kickoff_cluster_role']:<13} C{str(r.get('kickoff_cluster') or '-'):>2} "
                f"{r.get('value_tier','?'):<3} {r.get('tier','?'):<2} "
                f"{r.get('fixture','?'):<12} {r.get('league','?'):<9} "
                f"{r.get('market','?'):<5} @{float(r.get('odds')):.2f} "
                f"{wl} {r['home_score']}-{r['away_score']} "
                f"PROFIT={r['profit']:+.2f}u "
                f"{r.get('kickoff','?')} "
                f"SRC={Path(r['source']).name}"
            )

    if pending_sources:
        lines.append("")
        lines.append("PENDING COHORTS")
        lines.append("-" * 136)
        for s in pending_sources:
            lines.append(f"  {s}")

    if duplicate_freezes:
        lines.append("")
        lines.append("DUPLICATE FREEZES EXCLUDED")
        lines.append("-" * 136)
        for dup, canon in duplicate_freezes:
            lines.append(f"  {dup} -> canonical {canon}")

    if unresolved:
        lines.append("")
        lines.append("UNRESOLVED")
        lines.append("-" * 136)
        for source, fixture, market, method, role in unresolved:
            lines.append(f"  {source} | {fixture} | {market} | {role} | {method}")

    lines.append("")
    lines.append("INTERPRETATION")
    lines.append("-" * 136)
    lines.append("This scorer compares already-frozen Value picks by kickoff-cluster role using the same verified result matching and market outcome logic as the existing Value scorer.")
    lines.append("It does not suppress later-cluster picks and does not modify Consensus, Value thresholds, collection, the main DB, or staking.")
    lines.append("Small samples must not be promoted into a live guard without additional prospective evidence.")
    lines.append("STATUS                : KICKOFF_CLUSTER_SCORE_PASS")
    lines.append("=" * 136)

    text = "\n".join(lines) + "\n"
    LATEST_SCORE.write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"Report                : {LATEST_SCORE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(score())
PY

chmod 700 "$PY"

cat > "$CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"
exec "$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')" -u evaluation/vfa_kickoff_cluster_score_v1.py
SH

chmod 700 "$CTL"
python -m py_compile "$PY"

echo
echo "===== INSTALL AUDIT ====="
grep -nE 'build_result_index|choose_complete_result|match_selection|outcome_for_market|eventset_sha|PRIMARY VS LATER|SQLite writes|Selection changes|STATUS' "$PY" | head -60

echo
echo "INSTALL STATUS: PASS"
echo "MAIN DB WRITES: 0"
echo "PREDICTION/MODEL/POLICY WRITES: 0"
echo "AUTOMATIC STAKING: DISABLED"
echo
echo "NEXT COMMAND:"
echo "./vfa_kickoff_cluster_score"
