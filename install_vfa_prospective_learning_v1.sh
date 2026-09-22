#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
PY="$ROOT/evaluation/vfa_prospective_learning_v1.py"
CTL="$ROOT/vfa_learning"
BACKUP_DIR="$ROOT/intelligence/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

cd "$ROOT"

required=(
  "$ROOT/reports/consensus_live/history"
  "$ROOT/raw_data/results"
)

for f in "${required[@]}"; do
  if [[ ! -e "$f" ]]; then
    echo "REFUSED: required project component missing: $f"
    exit 1
  fi
done

mkdir -p "$ROOT/evaluation" "$ROOT/reports/learning_diagnostics/history" "$BACKUP_DIR"

if [[ -f "$PY" ]]; then
  cp "$PY" "$BACKUP_DIR/vfa_prospective_learning_v1_before_${STAMP}.py"
  echo "PY BACKUP : $BACKUP_DIR/vfa_prospective_learning_v1_before_${STAMP}.py"
fi
if [[ -f "$CTL" ]]; then
  cp "$CTL" "$BACKUP_DIR/vfa_learning_before_${STAMP}"
  echo "CTL BACKUP: $BACKUP_DIR/vfa_learning_before_${STAMP}"
fi

cat > "$PY" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import math
import os
import re
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
CONSENSUS_DIR = ROOT / "reports" / "consensus_live" / "history"
RESULT_DIR = ROOT / "raw_data" / "results"
OUT_DIR = ROOT / "reports" / "learning_diagnostics"
HISTORY_DIR = OUT_DIR / "history"
LATEST_TXT = OUT_DIR / "latest_learning.txt"
LATEST_CSV = OUT_DIR / "latest_rows.csv"

MODEL = "VFA_ODDS_HISTORY_STACK_V1"

ROW_RE = re.compile(
    r"^(A|B|C)\s+"
    r"(\S+)\s+"
    r"(\S+)\s+"
    r"(O1\.5|U3\.5)\s+"
    r"([0-9.]+)\s+"
    r"([0-9.]+)\s+"
    r"([0-9.]+)\s+"
    r"([0-9.]+)\s+"
    r"(\d+)\s+"
    r"(.+?)\s*$"
)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def kenya_now_text() -> str:
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.now(ZoneInfo("Africa/Nairobi"))
        return dt.strftime("%Y-%m-%d %I:%M:%S %p EAT")
    except Exception:
        return now_utc()


def norm_token(x: Any) -> str:
    s = str(x or "").strip().upper()
    s = re.sub(r"[^A-Z0-9]+", "", s)
    return s


def parse_fixture(fixture: str) -> tuple[str, str]:
    if "-" not in fixture:
        return norm_token(fixture), ""
    a, b = fixture.split("-", 1)
    return norm_token(a), norm_token(b)


def parse_history(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")

    sm = re.search(r"^Source file\s*:\s*(\S+)\s*$", text, flags=re.MULTILINE)
    hm = re.search(r"^Source SHA256\s*:\s*([0-9a-fA-F]{64})\s*$", text, flags=re.MULTILINE)

    if not sm:
        raise RuntimeError(f"Missing Source file in {path.name}")

    rows = []
    for line in text.splitlines():
        m = ROW_RE.match(line.strip())
        if not m:
            continue
        tier, fixture, league, market, odds, conf, book, hist, pair_n, kickoff = m.groups()
        home_code, away_code = parse_fixture(fixture)
        rows.append({
            "tier": tier,
            "fixture": fixture,
            "home_code": home_code,
            "away_code": away_code,
            "league": league,
            "market": market,
            "odds": float(odds),
            "confidence": float(conf),
            "book_prob": float(book),
            "hist_prob": float(hist),
            "pair_n": int(pair_n),
            "kickoff": kickoff,
        })

    if not rows:
        raise RuntimeError(f"No A/B/C selection rows parsed from {path.name}")

    return {
        "report": path.name,
        "source_file": sm.group(1),
        "source_sha256": hm.group(1).lower() if hm else None,
        "rows": rows,
    }


def load_result_files() -> dict[str, list[tuple[Path, dict]]]:
    by_source: dict[str, list[tuple[Path, dict]]] = defaultdict(list)
    for path in RESULT_DIR.glob("VFA_results_exact*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        src = data.get("prematchSource")
        if isinstance(src, str):
            by_source[src].append((path, data))

    for src in by_source:
        by_source[src].sort(
            key=lambda x: (str(x[1].get("capturedAtUTC", "")), x[0].name)
        )
    return by_source


def choose_complete_result(items: list[tuple[Path, dict]]) -> tuple[Path, dict] | None:
    complete = []
    for p, d in items:
        try:
            target = int(d.get("targetCount", -1))
            recovered = int(d.get("recoveredCount", -1))
            missing = int(d.get("missingCount", -1))
            errors = int(d.get("errorCount", -1))
        except Exception:
            continue
        if target > 0 and recovered == target and missing == 0 and errors == 0:
            complete.append((p, d))
    return complete[-1] if complete else None


def numeric(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", s):
            return float(s)
    return None


def pair_from_dict(d: dict, home_keys: list[str], away_keys: list[str]) -> tuple[int, int] | None:
    for hk in home_keys:
        if hk not in d:
            continue
        h = numeric(d.get(hk))
        if h is None:
            continue
        for ak in away_keys:
            if ak not in d:
                continue
            a = numeric(d.get(ak))
            if a is None:
                continue
            if h >= 0 and a >= 0 and float(h).is_integer() and float(a).is_integer():
                return int(h), int(a)
    return None


def score_from_string(v: Any) -> tuple[int, int] | None:
    if not isinstance(v, str):
        return None
    m = re.search(r"(?<!\d)(\d{1,2})\s*[:\-]\s*(\d{1,2})(?!\d)", v.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def extract_final_score(event: dict) -> tuple[int, int] | None:
    # Highest-confidence explicit full-time shapes first.
    dict_candidates = [event]
    for k in ("result", "score", "scores", "fullTime", "full_time", "ftScore", "finalScore"):
        v = event.get(k)
        if isinstance(v, dict):
            dict_candidates.append(v)

    home_keys = [
        "homeScore", "home_score", "homeGoals", "home_goals",
        "homeTeamScore", "home_team_score", "home",
    ]
    away_keys = [
        "awayScore", "away_score", "awayGoals", "away_goals",
        "awayTeamScore", "away_team_score", "away",
    ]

    for d in dict_candidates:
        found = pair_from_dict(d, home_keys, away_keys)
        if found is not None:
            return found

    for k in (
        "fullTimeScore", "full_time_score", "finalScore", "final_score",
        "matchScore", "match_score", "setScore", "score"
    ):
        found = score_from_string(event.get(k))
        if found is not None:
            return found

    # Carefully recurse only into result/score-like containers.
    for k, v in event.items():
        lk = str(k).lower()
        if not isinstance(v, dict):
            continue
        if any(token in lk for token in ("score", "result", "final", "fulltime", "full_time")):
            found = extract_final_score(v)
            if found is not None:
                return found

    return None


def target_codes(target: dict, event: dict) -> list[tuple[str, str]]:
    pairs = []

    def add(h, a):
        hh, aa = norm_token(h), norm_token(a)
        if hh and aa and (hh, aa) not in pairs:
            pairs.append((hh, aa))

    add(target.get("home"), target.get("away"))
    add(target.get("homeCode"), target.get("awayCode"))

    for obj in (event, event.get("homeTeam") if isinstance(event.get("homeTeam"), dict) else {},
                event.get("awayTeam") if isinstance(event.get("awayTeam"), dict) else {}):
        if not isinstance(obj, dict):
            continue

    home_obj = event.get("homeTeam") if isinstance(event.get("homeTeam"), dict) else {}
    away_obj = event.get("awayTeam") if isinstance(event.get("awayTeam"), dict) else {}
    if home_obj and away_obj:
        for hk in ("code", "shortName", "name", "abbr", "abbreviation"):
            for ak in ("code", "shortName", "name", "abbr", "abbreviation"):
                add(home_obj.get(hk), away_obj.get(ak))

    add(event.get("home"), event.get("away"))
    add(event.get("homeCode"), event.get("awayCode"))
    add(event.get("homeTeam"), event.get("awayTeam"))

    return pairs


def build_result_index(result_data: dict) -> tuple[dict[tuple[str, str], list[dict]], list[dict]]:
    index: dict[tuple[str, str], list[dict]] = defaultdict(list)
    recovered = result_data.get("recovered") or []
    if not isinstance(recovered, list):
        recovered = []

    clean = []
    for item in recovered:
        if not isinstance(item, dict):
            continue
        target = item.get("target")
        event = item.get("exactEvent")
        if not isinstance(target, dict) or not isinstance(event, dict):
            continue
        score = extract_final_score(event)
        row = {
            "event_id": target.get("eventId") or event.get("eventId"),
            "target": target,
            "event": event,
            "score": score,
            "pairs": target_codes(target, event),
        }
        clean.append(row)
        for pair in row["pairs"]:
            index[pair].append(row)
    return index, clean


def match_selection(sel: dict, index: dict, clean: list[dict]) -> tuple[dict | None, str]:
    key = (sel["home_code"], sel["away_code"])
    candidates = index.get(key, [])
    if len(candidates) == 1:
        return candidates[0], "EXACT_CODE"
    if len(candidates) > 1:
        scored = [x for x in candidates if x["score"] is not None]
        if len(scored) == 1:
            return scored[0], "EXACT_CODE_UNIQUE_SCORE"
        return None, f"AMBIGUOUS_CODE_{len(candidates)}"

    # Suffix/prefix rescue for names like FCBarcelona vs FCB only when unique.
    rescues = []
    h, a = key
    for row in clean:
        for rh, ra in row["pairs"]:
            h_ok = (h == rh) or (len(h) >= 3 and (rh.startswith(h) or h.startswith(rh)))
            a_ok = (a == ra) or (len(a) >= 3 and (ra.startswith(a) or a.startswith(ra)))
            if h_ok and a_ok:
                rescues.append(row)
                break
    unique = []
    seen = set()
    for r in rescues:
        marker = str(r["event_id"])
        if marker not in seen:
            unique.append(r)
            seen.add(marker)

    if len(unique) == 1:
        return unique[0], "UNIQUE_PREFIX"
    if len(unique) > 1:
        return None, f"AMBIGUOUS_PREFIX_{len(unique)}"
    return None, "NO_MATCH"


def outcome_for_market(market: str, score: tuple[int, int]) -> int:
    total = score[0] + score[1]
    if market == "O1.5":
        return 1 if total >= 2 else 0
    if market == "U3.5":
        return 1 if total <= 3 else 0
    raise RuntimeError(f"Unsupported market: {market}")


def pp(x: float) -> str:
    return f"{x*100:.2f}%"


def metric_line(label: str, rows: list[dict]) -> str:
    n = len(rows)
    wins = sum(r["win"] for r in rows)
    profit = sum(r["profit"] for r in rows)
    hit = wins / n if n else 0.0
    roi = profit / n if n else 0.0
    avg_conf = statistics.fmean(r["confidence"] for r in rows) if n else 0.0
    avg_be = statistics.fmean(r["breakeven"] for r in rows) if n else 0.0
    avg_edge = statistics.fmean(r["edge"] for r in rows) if n else 0.0
    brier = statistics.fmean((r["confidence"] - r["win"]) ** 2 for r in rows) if n else 0.0
    cal_gap = hit - avg_conf
    return (
        f"{label:<22} N={n:<3} W={wins:<3} HIT={hit*100:>6.2f}% "
        f"AVG_CONF={avg_conf*100:>6.2f}% CAL_GAP={cal_gap*100:>+6.2f}pp "
        f"AVG_BE={avg_be*100:>6.2f}% EDGE={avg_edge*100:>+6.2f}pp "
        f"BRIER={brier:.4f} PROFIT={profit:>+8.3f}u ROI={roi*100:>+7.2f}%"
    )


def grouped_lines(title: str, rows: list[dict], keyfunc) -> list[str]:
    groups = defaultdict(list)
    for r in rows:
        groups[keyfunc(r)].append(r)
    out = [title, "-" * 132]
    for key in sorted(groups, key=lambda x: str(x)):
        out.append(metric_line(str(key), groups[key]))
    return out


def confidence_bin(r):
    c = r["confidence"]
    if c >= .85: return "CONF >=85%"
    if c >= .80: return "CONF 80-84.99%"
    if c >= .75: return "CONF 75-79.99%"
    return "CONF 70-74.99%"


def odds_bin(r):
    o = r["odds"]
    if o < 1.15: return "ODDS <1.15"
    if o < 1.20: return "ODDS 1.15-1.19"
    if o < 1.25: return "ODDS 1.20-1.24"
    if o < 1.30: return "ODDS 1.25-1.29"
    return "ODDS >=1.30"


def edge_bin(r):
    e = r["edge"]
    if e < -.05: return "EDGE <-5pp"
    if e < -.02: return "EDGE -5 to -2pp"
    if e < 0: return "EDGE -2 to 0pp"
    if e < .02: return "EDGE 0 to +2pp"
    return "EDGE >=+2pp"


def agreement_bin(r):
    g = r["agreement_gap"]
    if g < .01: return "GAP <1pp"
    if g < .02: return "GAP 1-2pp"
    if g < .04: return "GAP 2-4pp"
    return "GAP >=4pp"


def support_bin(r):
    n = r["pair_n"]
    if n < 150: return "PAIR <150"
    if n < 200: return "PAIR 150-199"
    if n < 250: return "PAIR 200-249"
    return "PAIR >=250"


def write_csv(rows: list[dict]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fields = [
        "cohort_source", "report", "result_file", "tier", "fixture", "league", "market",
        "odds", "confidence", "book_prob", "hist_prob", "pair_n", "kickoff",
        "event_id", "home_score", "away_score", "total_goals", "win",
        "breakeven", "edge", "agreement_gap", "profit", "match_method"
    ]
    tmp = LATEST_CSV.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fields})
    os.replace(tmp, LATEST_CSV)


def main() -> int:
    histories = sorted(CONSENSUS_DIR.glob("VFA_prematch_api_*.txt"))
    result_map = load_result_files()

    parsed = []
    errors = []
    for h in histories:
        try:
            parsed.append(parse_history(h))
        except Exception as exc:
            errors.append(f"{h.name}: {exc}")

    rows = []
    unresolved = []
    waiting = []

    for cohort in parsed:
        result_choice = choose_complete_result(result_map.get(cohort["source_file"], []))
        if result_choice is None:
            waiting.append(cohort["source_file"])
            continue

        result_path, result_data = result_choice
        index, clean = build_result_index(result_data)

        for sel in cohort["rows"]:
            matched, method = match_selection(sel, index, clean)
            if matched is None:
                unresolved.append({
                    "source": cohort["source_file"],
                    "fixture": sel["fixture"],
                    "market": sel["market"],
                    "reason": method,
                })
                continue
            if matched["score"] is None:
                unresolved.append({
                    "source": cohort["source_file"],
                    "fixture": sel["fixture"],
                    "market": sel["market"],
                    "reason": "SCORE_UNRESOLVED",
                })
                continue

            hs, aas = matched["score"]
            win = outcome_for_market(sel["market"], (hs, aas))
            odds = sel["odds"]
            be = 1.0 / odds
            edge = sel["confidence"] - be
            agreement = abs(sel["book_prob"] - sel["hist_prob"])
            profit = (odds - 1.0) if win else -1.0

            rows.append({
                "cohort_source": cohort["source_file"],
                "report": cohort["report"],
                "result_file": result_path.name,
                **sel,
                "event_id": matched["event_id"],
                "home_score": hs,
                "away_score": aas,
                "total_goals": hs + aas,
                "win": win,
                "breakeven": be,
                "edge": edge,
                "agreement_gap": agreement,
                "profit": profit,
                "match_method": method,
            })

    lines = []
    lines.append("=" * 136)
    lines.append("VIRTUAL_FOOTBALL_AUTO — PROSPECTIVE LEARNING DIAGNOSTICS V1")
    lines.append("=" * 136)
    lines.append(f"Generated (Kenya) : {kenya_now_text()}")
    lines.append(f"Model             : {MODEL}")
    lines.append("Evidence          : IMMUTABLE GENUINE PROSPECTIVE CONSENSUS HISTORY + EXACT SPORTYBET RESULTS ONLY")
    lines.append("SQLite writes     : 0")
    lines.append("Model changes     : 0")
    lines.append("Policy changes    : 0")
    lines.append(f"Consensus reports : {len(parsed)}")
    lines.append(f"Settled rows      : {len(rows)}")
    lines.append(f"Waiting cohorts   : {len(waiting)}")
    lines.append(f"Unresolved rows   : {len(unresolved)}")
    lines.append("")

    if errors:
        lines.append("PARSE WARNINGS")
        lines.append("-" * 136)
        lines.extend(errors)
        lines.append("")

    if waiting:
        lines.append("COHORTS WAITING FOR COMPLETE RESULTS")
        lines.append("-" * 136)
        lines.extend(waiting)
        lines.append("")

    if unresolved:
        lines.append("STRICT INTEGRITY REFUSAL")
        lines.append("-" * 136)
        lines.append("Some selected rows could not be matched unambiguously to an exact final result.")
        lines.append("No learning-performance conclusions are emitted while unresolved rows exist.")
        for x in unresolved[:50]:
            lines.append(f"{x['source']} | {x['fixture']} | {x['market']} | {x['reason']}")
        if len(unresolved) > 50:
            lines.append(f"... plus {len(unresolved)-50} more")
        lines.append("")
        lines.append("STATUS            : LEARNING_DIAGNOSTIC_INCOMPLETE")

        OUT_DIR.mkdir(parents=True, exist_ok=True)
        report = "\n".join(lines) + "\n"
        tmp = LATEST_TXT.with_suffix(".tmp")
        tmp.write_text(report, encoding="utf-8")
        os.replace(tmp, LATEST_TXT)
        print(report, end="")
        print(f"Diagnostic report : {LATEST_TXT.relative_to(ROOT)}")
        return 2

    if not rows:
        lines.append("No settled prospective selections available for learning diagnostics.")
        lines.append("STATUS            : NO_SETTLED_PROSPECTIVE_ROWS")
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        report = "\n".join(lines) + "\n"
        tmp = LATEST_TXT.with_suffix(".tmp")
        tmp.write_text(report, encoding="utf-8")
        os.replace(tmp, LATEST_TXT)
        print(report, end="")
        return 0

    lines.append("OVERALL")
    lines.append("-" * 136)
    lines.append(metric_line("ALL A+B+C", rows))
    lines.append("")

    price_negative = [r for r in rows if r["edge"] < 0]
    price_positive = [r for r in rows if r["edge"] >= 0]
    lines.append("PRICE / VALUE DIAGNOSTIC")
    lines.append("-" * 136)
    lines.append(metric_line("CONF < BREAKEVEN", price_negative))
    lines.append(metric_line("CONF >= BREAKEVEN", price_positive))
    lines.append(
        f"Negative-price selections: {len(price_negative)}/{len(rows)} "
        f"({len(price_negative)/len(rows)*100:.2f}%)"
    )
    lines.append("")

    for title, keyfunc in (
        ("BY TIER", lambda r: r["tier"]),
        ("BY MARKET", lambda r: r["market"]),
        ("BY LEAGUE", lambda r: r["league"]),
        ("BY CONFIDENCE BAND", confidence_bin),
        ("BY ODDS BAND", odds_bin),
        ("BY MODEL EDGE VS BREAKEVEN", edge_bin),
        ("BY BOOK-vs-HISTORY AGREEMENT GAP", agreement_bin),
        ("BY PAIR SUPPORT", support_bin),
        ("BY COHORT", lambda r: r["cohort_source"]),
    ):
        lines.extend(grouped_lines(title, rows, keyfunc))
        lines.append("")

    # Calibration summary.
    mean_conf = statistics.fmean(r["confidence"] for r in rows)
    hit = statistics.fmean(r["win"] for r in rows)
    mean_be = statistics.fmean(r["breakeven"] for r in rows)
    mean_edge = statistics.fmean(r["edge"] for r in rows)
    brier = statistics.fmean((r["confidence"] - r["win"]) ** 2 for r in rows)

    lines.append("CALIBRATION / DECISION SIGNALS")
    lines.append("-" * 136)
    lines.append(f"Mean model confidence          : {pp(mean_conf)}")
    lines.append(f"Observed hit rate              : {pp(hit)}")
    lines.append(f"Calibration gap (hit - conf)   : {(hit-mean_conf)*100:+.2f}pp")
    lines.append(f"Mean raw breakeven probability : {pp(mean_be)}")
    lines.append(f"Mean confidence-price edge     : {mean_edge*100:+.2f}pp")
    lines.append(f"Brier score                    : {brier:.4f}")
    lines.append("")
    lines.append("INTERPRETATION RULE")
    lines.append("-" * 136)
    lines.append(
        "This report is descriptive prospective evidence only. It does NOT authorize threshold, league, market, "
        "or staking changes. The frozen consensus policy remains unchanged until the predeclared evidence window is reached."
    )
    lines.append("")
    lines.append("STATUS            : LEARNING_DIAGNOSTIC_PASS")
    lines.append("=" * 136)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(rows)

    report = "\n".join(lines) + "\n"
    tmp = LATEST_TXT.with_suffix(".tmp")
    tmp.write_text(report, encoding="utf-8")
    os.replace(tmp, LATEST_TXT)

    history_name = datetime.now(timezone.utc).strftime("learning_%Y%m%dT%H%M%SZ.txt")
    history = HISTORY_DIR / history_name
    history.write_text(report, encoding="utf-8")

    print(report, end="")
    print(f"Learning report    : {LATEST_TXT.relative_to(ROOT)}")
    print(f"Row ledger CSV     : {LATEST_CSV.relative_to(ROOT)}")
    print(f"History snapshot   : {history.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$PY"

cat > "$CTL" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

exec python -m evaluation.vfa_prospective_learning_v1
SH

chmod +x "$CTL"
touch "$ROOT/evaluation/__init__.py"

python -m py_compile "$PY"
bash -n "$CTL"

echo
echo "Syntax checks: PASS"
echo "Learning engine: $PY"
echo "Command        : $CTL"
echo
echo "Running read-only prospective diagnostic..."
set +e
"$CTL"
RC=$?
set -e
echo
echo "Diagnostic exit code: $RC"
echo
echo "================================================================================================================"
echo "VFA PROSPECTIVE LEARNING DIAGNOSTICS V1 INSTALLED"
echo "================================================================================================================"
echo "Writes SQLite data : NO"
echo "Changes model      : NO"
echo "Changes thresholds : NO"
echo "Changes policy     : NO"
echo
echo "Command:"
echo "  ./vfa_learning"
echo
echo "Outputs:"
echo "  reports/learning_diagnostics/latest_learning.txt"
echo "  reports/learning_diagnostics/latest_rows.csv"
echo "  reports/learning_diagnostics/history/"
echo
echo "Strict rule:"
echo "  If any selected prediction cannot be matched unambiguously to its exact final SportyBet result,"
echo "  the diagnostic refuses to issue performance conclusions and reports the unresolved rows."
echo "================================================================================================================"

exit 0
