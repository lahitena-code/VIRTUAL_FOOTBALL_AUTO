#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/evaluation/vfa_kickoff_cluster_shadow_v1.py"
CTL="$ROOT/vfa_kickoff_cluster"
REPORT_DIR="$ROOT/reports/kickoff_cluster"
BACKUP_DIR="$ROOT/intelligence/backups/kickoff_cluster_shadow_v1_$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"
mkdir -p "$ROOT/evaluation" "$REPORT_DIR" "$BACKUP_DIR"

echo "===== VFA KICKOFF CLUSTER SHADOW V1 INSTALLER ====="
echo "ROOT   : $ROOT"
echo "BACKUP : $BACKUP_DIR"

[[ -f "$PY" ]] && cp -a "$PY" "$BACKUP_DIR/" || true
[[ -f "$CTL" ]] && cp -a "$CTL" "$BACKUP_DIR/" || true

cat > "$PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
FREEZE_DIR = ROOT / "intelligence" / "value_shadow" / "freezes"
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
REPORT_DIR = ROOT / "reports" / "kickoff_cluster"
LATEST_REPORT = REPORT_DIR / "latest_kickoff_cluster.txt"

MODEL = "VFA_KICKOFF_COHESION_SHADOW_V1"
GAP_MINUTES = 15
FMT = "%Y-%m-%d %I:%M:%S %p EAT"


def eventset_sha(source_file: str | None) -> str | None:
    if not source_file:
        return None
    p = PREMATCH_DIR / Path(source_file).name
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None

    pairs = set()

    def walk(x):
        if isinstance(x, dict):
            if "eventId" in x or "gameId" in x:
                pairs.add((str(x.get("eventId", "")), str(x.get("gameId", ""))))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(d)
    if not pairs:
        return None
    payload = json.dumps(sorted(pairs), separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def parse_time(value: str) -> datetime:
    return datetime.strptime(value, FMT)


def build_clusters(times: list[datetime]) -> list[list[datetime]]:
    if not times:
        return []
    clusters = [[times[0]]]
    for t in times[1:]:
        gap = int((t - clusters[-1][-1]).total_seconds() / 60)
        if gap > GAP_MINUTES:
            clusters.append([t])
        else:
            clusters[-1].append(t)
    return clusters


def analyze_freeze(path: Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    rows = d.get("rows", [])
    times = sorted({parse_time(r["kickoff"]) for r in rows if r.get("kickoff")})
    clusters = build_clusters(times)

    time_to_cluster = {}
    for idx, cluster in enumerate(clusters, start=1):
        for t in cluster:
            time_to_cluster[t] = idx

    enriched = []
    for r in rows:
        rr = dict(r)
        kickoff = rr.get("kickoff")
        cid = time_to_cluster.get(parse_time(kickoff)) if kickoff else None
        rr["kickoff_cluster"] = cid
        rr["kickoff_cluster_role"] = (
            "PRIMARY" if cid == 1 else ("LATER_CLUSTER" if cid else "UNKNOWN")
        )
        enriched.append(rr)

    source_file = d.get("sourceFile") or path.name
    return {
        "path": path,
        "source_file": source_file,
        "eventset_sha": eventset_sha(source_file),
        "rows": enriched,
        "times": times,
        "clusters": clusters,
    }


def cluster_text(cluster):
    return " ".join(t.strftime("%H:%M") for t in cluster)


def render() -> str:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(
        FREEZE_DIR.glob("VFA_prematch_api_*.json"),
        key=lambda p: (p.stat().st_mtime_ns, p.name),
    )
    analyses = [analyze_freeze(p) for p in files]

    canonical = []
    seen_eventsets = {}
    duplicate_files = []

    for a in analyses:
        es = a["eventset_sha"]
        if es and es in seen_eventsets:
            duplicate_files.append((a["path"].name, seen_eventsets[es]))
            continue
        if es:
            seen_eventsets[es] = a["path"].name
        canonical.append(a)

    lines = []
    lines.append("=" * 118)
    lines.append("VIRTUAL_FOOTBALL_AUTO — KICKOFF COHESION SHADOW V1")
    lines.append("=" * 118)
    lines.append(f"Model                 : {MODEL}")
    lines.append(f"Split rule            : adjacent kickoff gap > {GAP_MINUTES} minutes starts a new cluster")
    lines.append("Primary cluster       : earliest contiguous kickoff cluster")
    lines.append("Authorization         : SHADOW / DIAGNOSTIC ONLY")
    lines.append("Selection changes     : 0")
    lines.append("Main DB writes        : 0")
    lines.append("Automatic staking     : DISABLED")
    lines.append("Duplicate handling    : underlying SportyBet event-set SHA when source is available")
    lines.append("-" * 118)

    if duplicate_files:
        lines.append(f"DUPLICATE FREEZES EXCLUDED FROM AGGREGATES: {len(duplicate_files)}")
        for dup, canon in duplicate_files:
            lines.append(f"  {dup}  -> canonical {canon}")
        lines.append("-" * 118)

    if not canonical:
        lines.append("NO VALUE FREEZES FOUND")
        lines.append("STATUS                : NO_DATA")
        return "\n".join(lines) + "\n"

    latest = canonical[-1]
    lines.append("LATEST CANONICAL FREEZE")
    lines.append(f"Source                : {latest['source_file']}")
    lines.append(f"Freeze file           : {latest['path'].name}")
    lines.append(f"Distinct kickoff times: {len(latest['times'])}")
    lines.append(f"Clusters              : {len(latest['clusters'])}")
    for i, c in enumerate(latest["clusters"], start=1):
        role = "PRIMARY" if i == 1 else "LATER_CLUSTER"
        lines.append(
            f"  Cluster {i:<2} {role:<13} {c[0].strftime('%H:%M')} -> {c[-1].strftime('%H:%M')}  "
            f"times={len(c)}  [{cluster_text(c)}]"
        )

    latest_value = [r for r in latest["rows"] if r.get("value_tier") != "PASS"]
    lines.append("")
    lines.append("LATEST VALUE PICKS")
    if not latest_value:
        lines.append("  NONE")
    else:
        for r in latest_value:
            lines.append(
                f"  {r.get('value_tier','?'):<3} {r.get('tier','?'):<2} "
                f"{r.get('fixture','?'):<12} {r.get('league','?'):<9} "
                f"{r.get('market','?'):<5} @{r.get('odds','?')}  "
                f"{r.get('kickoff','?')}  "
                f"CLUSTER={r.get('kickoff_cluster')} {r.get('kickoff_cluster_role')}"
            )

    total_rows = primary_rows = later_rows = 0
    total_value = primary_value = later_value = 0
    gap_counts = Counter()

    lines.append("")
    lines.append("CANONICAL FREEZE SUMMARY")
    for a in canonical:
        for x, y in zip(a["times"], a["times"][1:]):
            gap_counts[int((y - x).total_seconds() / 60)] += 1

        pr = sum(r["kickoff_cluster_role"] == "PRIMARY" for r in a["rows"])
        lr = sum(r["kickoff_cluster_role"] == "LATER_CLUSTER" for r in a["rows"])
        vp = [r for r in a["rows"] if r.get("value_tier") != "PASS"]
        pvp = sum(r["kickoff_cluster_role"] == "PRIMARY" for r in vp)
        lvp = sum(r["kickoff_cluster_role"] == "LATER_CLUSTER" for r in vp)

        total_rows += len(a["rows"])
        primary_rows += pr
        later_rows += lr
        total_value += len(vp)
        primary_value += pvp
        later_value += lvp

        lines.append(
            f"  {a['path'].name:<58} "
            f"clusters={len(a['clusters'])} rows={len(a['rows']):>3} "
            f"primary={pr:>3} later={lr:>3} "
            f"value={len(vp):>2} value_primary={pvp:>2} value_later={lvp:>2}"
        )

    lines.append("")
    lines.append("AGGREGATE SHADOW DIAGNOSTIC")
    lines.append(f"Canonical freezes     : {len(canonical)}")
    lines.append(f"All rows              : {total_rows}")
    lines.append(f"Primary-cluster rows  : {primary_rows}")
    lines.append(f"Later-cluster rows    : {later_rows}")
    lines.append(f"All Value picks       : {total_value}")
    lines.append(f"Primary Value picks   : {primary_value}")
    lines.append(f"Later Value picks     : {later_value}")
    lines.append("Observed gap counts   : " + " | ".join(f"{g}m={n}" for g, n in sorted(gap_counts.items())))
    lines.append("")
    lines.append("INTERPRETATION")
    lines.append("This report only labels kickoff cohesion. It does not suppress, change, or re-rank any Consensus or Value prediction.")
    lines.append("A later-cluster Value pick remains a normal frozen Value pick until separate prospective evidence justifies a live guard.")
    lines.append("STATUS                : KICKOFF_CLUSTER_SHADOW_PASS")
    lines.append("=" * 118)
    return "\n".join(lines) + "\n"


def main() -> int:
    text = render()
    LATEST_REPORT.write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"Report                : {LATEST_REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod 700 "$PY"

cat > "$CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"
exec "$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')" -u evaluation/vfa_kickoff_cluster_shadow_v1.py
SH

chmod 700 "$CTL"
python -m py_compile "$PY"

echo
echo "===== INSTALL AUDIT ====="
grep -nE 'GAP_MINUTES|Primary cluster|SHADOW|eventset_sha|LATER_CLUSTER|Main DB writes' "$PY" | head -40

echo
echo "INSTALL STATUS: PASS"
echo "MAIN DB WRITES: 0"
echo "PREDICTION/MODEL/POLICY WRITES: 0"
echo "AUTOMATIC STAKING: DISABLED"
echo
echo "NEXT COMMAND:"
echo "./vfa_kickoff_cluster"
