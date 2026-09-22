#!/usr/bin/env bash
set -euo pipefail

ROOT="${PWD}"

if [[ ! -f "$ROOT/database/virtual_football_auto.db" ]]; then
  echo "ERROR: run this installer from /teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
  exit 1
fi

if [[ ! -f "$ROOT/features/build_historical_behavior_v1.py" ]]; then
  echo "ERROR: existing HBV1 builder not found."
  exit 1
fi

mkdir -p "$ROOT/research/one_x_two_capture_v2" "$ROOT/reports/one_x_two_capture_v2"

cat > "$ROOT/research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.py" <<'PY'
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN_DB = ROOT / "database" / "virtual_football_auto.db"
OUT_DB = ROOT / "research" / "one_x_two_capture_v2" / "vfa_1x2_capture_hbv1_v2.sqlite"
REPORT = ROOT / "reports" / "one_x_two_capture_v2" / "latest_capture_hbv1_v2.txt"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
FEATURE_VERSION = "1X2_CAPTURE_HBV1_V2"
BUILDER_VERSION = "vfa_1x2_capture_hbv1_builder_v2.0"
CUTOFF_RULE = "RESULT_OBSERVED_AT_BEFORE_SPORTYBET_CAPTURE"

sys.path.insert(0, str(ROOT))

from features.build_historical_behavior_v1 import (
    canonical_json,
    h2h_pack,
    league_pack,
    round_pack,
    summarize_finished_round,
    team_pack,
)


def parse_utc(s):
    x = str(s)
    if x.endswith("Z"):
        x = x[:-1] + "+00:00"
    return dt.datetime.fromisoformat(x).astimezone(dt.timezone.utc)


def now_utc():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def stable_snapshot_id(event_id, captured_at_utc):
    h = sha256_text(
        f"{event_id}\x1f{captured_at_utc}\x1f{FEATURE_VERSION}"
    )[:32]
    return f"1X2CAPV2::{h}"


def open_main_ro():
    con = sqlite3.connect(f"file:{MAIN_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def verify_project(con):
    project = con.execute(
        "SELECT value FROM project_meta WHERE key='project_id'"
    ).fetchone()
    version = con.execute(
        "SELECT value FROM project_meta WHERE key='schema_version'"
    ).fetchone()

    if not project or project[0] != EXPECTED_PROJECT:
        raise RuntimeError("Wrong database project identity.")

    if not version or int(version[0]) < 5:
        raise RuntimeError("Schema version 5+ required.")


def load_history_rows(con):
    rows = con.execute(
        """
        SELECT
            f.event_id,
            f.league_key,
            f.kickoff_utc,
            f.home_team_key,
            f.away_team_key,
            ro.home_goals,
            ro.away_goals,
            ro.observed_at_utc,
            vr.round_status
        FROM fixtures f
        JOIN verified_results vres
          ON vres.event_id=f.event_id
        JOIN result_observations ro
          ON ro.result_observation_id=vres.result_observation_id
        JOIN virtual_rounds vr
          ON vr.round_key=f.round_key
        WHERE f.origin='HISTORICAL_RESULT_ONLY'
        ORDER BY f.league_key,f.kickoff_utc,f.event_id
        """
    ).fetchall()

    return [
        {
            "event_id": r["event_id"],
            "league_key": r["league_key"],
            "kickoff_utc": r["kickoff_utc"],
            "kickoff_dt": parse_utc(r["kickoff_utc"]),
            "home_team_key": r["home_team_key"],
            "away_team_key": r["away_team_key"],
            "home_goals": int(r["home_goals"]),
            "away_goals": int(r["away_goals"]),
            "observed_at_utc": r["observed_at_utc"],
            "observed_dt": parse_utc(r["observed_at_utc"]),
            "round_status": r["round_status"],
        }
        for r in rows
    ]


def load_targets(con):
    rows = con.execute(
        """
        WITH snap AS (
            SELECT
                f.event_id,
                f.freeze_id,
                f.source_batch_id,
                f.captured_at_utc,
                fx.kickoff_utc,
                fx.league_key,
                fx.home_team_key,
                fx.away_team_key,
                MAX(CASE WHEN q.outcome_code='HOME' THEN q.odds_decimal END) AS home_odds,
                MAX(CASE WHEN q.outcome_code='DRAW' THEN q.odds_decimal END) AS draw_odds,
                MAX(CASE WHEN q.outcome_code='AWAY' THEN q.odds_decimal END) AS away_odds,
                COUNT(*) AS n_quotes,
                COUNT(DISTINCT q.outcome_code) AS n_outcomes
            FROM prematch_freezes f
            JOIN fixtures fx
              ON fx.event_id=f.event_id
            JOIN market_quotes q
              ON q.freeze_id=f.freeze_id
            WHERE q.market_code='1X2'
              AND f.captured_at_utc < fx.kickoff_utc
            GROUP BY
                f.event_id,f.freeze_id,f.source_batch_id,
                f.captured_at_utc,fx.kickoff_utc,fx.league_key,
                fx.home_team_key,fx.away_team_key
            HAVING n_quotes=3 AND n_outcomes=3
        ),
        ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY event_id
                       ORDER BY captured_at_utc DESC,freeze_id DESC
                   ) AS rn
            FROM snap
        ),
        canon AS (
            SELECT * FROM ranked WHERE rn=1
        )
        SELECT
            c.*,
            ro.home_goals,
            ro.away_goals
        FROM canon c
        JOIN verified_results vr
          ON vr.event_id=c.event_id
        JOIN result_observations ro
          ON ro.result_observation_id=vr.result_observation_id
        ORDER BY c.league_key,c.captured_at_utc,c.event_id
        """
    ).fetchall()

    out = []

    for r in rows:
        oh = float(r["home_odds"])
        od = float(r["draw_odds"])
        oa = float(r["away_odds"])

        ih, idr, ia = 1.0 / oh, 1.0 / od, 1.0 / oa
        z = ih + idr + ia

        hg = int(r["home_goals"])
        ag = int(r["away_goals"])
        actual = "HOME" if hg > ag else "AWAY" if hg < ag else "DRAW"

        out.append(
            {
                "event_id": r["event_id"],
                "freeze_id": r["freeze_id"],
                "source_batch_id": r["source_batch_id"],
                "captured_at_utc": r["captured_at_utc"],
                "captured_dt": parse_utc(r["captured_at_utc"]),
                "kickoff_utc": r["kickoff_utc"],
                "kickoff_dt": parse_utc(r["kickoff_utc"]),
                "league_key": r["league_key"],
                "home_team_key": r["home_team_key"],
                "away_team_key": r["away_team_key"],
                "home_odds": oh,
                "draw_odds": od,
                "away_odds": oa,
                "home_prob": ih / z,
                "draw_prob": idr / z,
                "away_prob": ia / z,
                "actual_home_goals": hg,
                "actual_away_goals": ag,
                "actual_outcome": actual,
            }
        )

    return out


def clean_history_row(r):
    return {
        k: v for k, v in r.items()
        if k not in ("kickoff_dt", "observed_dt")
    }


def add_group(
    group,
    league_history,
    team_all,
    team_home,
    team_away,
    pair_history,
    orientation_history,
    complete_round_history,
):
    kickoff_utc = group[0]["kickoff_utc"]

    for row in group:
        home = row["home_team_key"]
        away = row["away_team_key"]
        hg = row["home_goals"]
        ag = row["away_goals"]

        hist = clean_history_row(row)
        league_history.append(hist)

        hv = {
            "kickoff_utc": kickoff_utc,
            "gf": hg,
            "ga": ag,
            "win": int(hg > ag),
            "draw": int(hg == ag),
            "loss": int(hg < ag),
        }

        av = {
            "kickoff_utc": kickoff_utc,
            "gf": ag,
            "ga": hg,
            "win": int(ag > hg),
            "draw": int(ag == hg),
            "loss": int(ag < hg),
        }

        team_all[home].append(hv)
        team_home[home].append(hv)
        team_all[away].append(av)
        team_away[away].append(av)

        pair_key = tuple(sorted((home, away)))
        pair_history[pair_key].append(hist)
        orientation_history[(home, away)].append(hist)

    if group[0]["round_status"] == "COMPLETE":
        clean_group = [clean_history_row(r) for r in group]
        summary = summarize_finished_round(clean_group)
        summary["kickoff_utc"] = kickoff_utc
        complete_round_history.append(summary)


def build_features(history_rows, targets):
    hist_by_league = defaultdict(list)
    targets_by_league = defaultdict(list)

    for r in history_rows:
        hist_by_league[r["league_key"]].append(r)

    for r in targets:
        targets_by_league[r["league_key"]].append(r)

    built = []
    violations = []

    for league_key in sorted(targets_by_league):
        history = sorted(
            hist_by_league.get(league_key, []),
            key=lambda r: (r["kickoff_dt"], str(r["event_id"])),
        )

        target_rows = sorted(
            targets_by_league[league_key],
            key=lambda r: (r["captured_dt"], str(r["event_id"])),
        )

        # Preserve HBV1 same-kickoff groups.
        groups = []
        current = []
        current_ko = None

        for r in history:
            if current_ko is None or r["kickoff_dt"] == current_ko:
                current.append(r)
                current_ko = r["kickoff_dt"]
            else:
                groups.append(current)
                current = [r]
                current_ko = r["kickoff_dt"]

        if current:
            groups.append(current)

        # Conservative availability time = latest observed result in group.
        available_groups = [
            (max(r["observed_dt"] for r in g), g)
            for g in groups
        ]
        available_groups.sort(
            key=lambda x: (
                x[0],
                x[1][0]["kickoff_dt"],
                str(x[1][0]["event_id"]),
            )
        )

        league_history = []
        team_all = defaultdict(list)
        team_home = defaultdict(list)
        team_away = defaultdict(list)
        pair_history = defaultdict(list)
        orientation_history = defaultdict(list)
        complete_round_history = []

        gi = 0

        for target in target_rows:
            cutoff = target["captured_dt"]

            while gi < len(available_groups):
                available_at, group = available_groups[gi]

                if available_at >= cutoff:
                    break

                add_group(
                    group,
                    league_history,
                    team_all,
                    team_home,
                    team_away,
                    pair_history,
                    orientation_history,
                    complete_round_history,
                )
                gi += 1

            max_hist_kickoff = (
                max((r["kickoff_utc"] for r in league_history), default=None)
            )
            max_hist_observed = (
                max((r["observed_at_utc"] for r in league_history), default=None)
            )
            max_round_kickoff = (
                max(
                    (r["kickoff_utc"] for r in complete_round_history),
                    default=None,
                )
            )

            if (
                max_hist_observed is not None
                and parse_utc(max_hist_observed) >= cutoff
            ):
                violations.append(
                    (
                        target["event_id"],
                        "MAX_HISTORY_OBSERVED_NOT_BEFORE_CAPTURE",
                        max_hist_observed,
                        target["captured_at_utc"],
                    )
                )

            if target["captured_dt"] >= target["kickoff_dt"]:
                violations.append(
                    (
                        target["event_id"],
                        "CAPTURE_NOT_BEFORE_KICKOFF",
                        target["captured_at_utc"],
                        target["kickoff_utc"],
                    )
                )

            home = target["home_team_key"]
            away = target["away_team_key"]
            pair_key = tuple(sorted((home, away)))

            feature = {
                "feature_version": FEATURE_VERSION,
                "source_feature_family": "HBV1",
                "league_key": league_key,
                "history_policy": CUTOFF_RULE,
                "league": league_pack(league_history),
                "home_team": team_pack(team_all[home], team_home[home]),
                "away_team": team_pack(team_all[away], team_away[away]),
                "h2h": h2h_pack(
                    pair_history[pair_key],
                    orientation_history[(home, away)],
                    home,
                    away,
                ),
                "round_history": round_pack(complete_round_history),
            }

            feature_json = canonical_json(feature)

            row = dict(target)
            row.update(
                {
                    "snapshot_id": stable_snapshot_id(
                        target["event_id"],
                        target["captured_at_utc"],
                    ),
                    "history_cutoff_rule": CUTOFF_RULE,
                    "history_fixture_count": len(league_history),
                    "history_complete_round_count": len(complete_round_history),
                    "max_history_kickoff_utc": max_hist_kickoff,
                    "max_history_observed_at_utc": max_hist_observed,
                    "max_complete_round_kickoff_utc": max_round_kickoff,
                    "feature_json": feature_json,
                    "feature_sha256": sha256_text(feature_json),
                }
            )
            built.append(row)

    built.sort(key=lambda r: (r["kickoff_dt"], str(r["event_id"])))
    return built, violations


def prepare_out_db():
    OUT_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(OUT_DB)

    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS capture_features (
            snapshot_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE,
            freeze_id TEXT NOT NULL,
            source_batch_id TEXT,
            league_key TEXT NOT NULL,
            captured_at_utc TEXT NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team_key TEXT NOT NULL,
            away_team_key TEXT NOT NULL,
            home_odds REAL NOT NULL,
            draw_odds REAL NOT NULL,
            away_odds REAL NOT NULL,
            home_prob REAL NOT NULL,
            draw_prob REAL NOT NULL,
            away_prob REAL NOT NULL,
            actual_home_goals INTEGER NOT NULL,
            actual_away_goals INTEGER NOT NULL,
            actual_outcome TEXT NOT NULL,
            history_cutoff_rule TEXT NOT NULL,
            history_fixture_count INTEGER NOT NULL,
            history_complete_round_count INTEGER NOT NULL,
            max_history_kickoff_utc TEXT,
            max_history_observed_at_utc TEXT,
            max_complete_round_kickoff_utc TEXT,
            feature_json TEXT NOT NULL,
            feature_sha256 TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );
        """
    )
    return con


def write_dataset(rows):
    con = prepare_out_db()

    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM capture_features")
        con.execute("DELETE FROM meta")

        created = now_utc()

        sql = """
        INSERT INTO capture_features (
            snapshot_id,event_id,freeze_id,source_batch_id,league_key,
            captured_at_utc,kickoff_utc,home_team_key,away_team_key,
            home_odds,draw_odds,away_odds,home_prob,draw_prob,away_prob,
            actual_home_goals,actual_away_goals,actual_outcome,
            history_cutoff_rule,history_fixture_count,
            history_complete_round_count,max_history_kickoff_utc,
            max_history_observed_at_utc,max_complete_round_kickoff_utc,
            feature_json,feature_sha256,created_at_utc
        )
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """

        for r in rows:
            con.execute(
                sql,
                (
                    r["snapshot_id"], r["event_id"], r["freeze_id"],
                    r["source_batch_id"], r["league_key"],
                    r["captured_at_utc"], r["kickoff_utc"],
                    r["home_team_key"], r["away_team_key"],
                    r["home_odds"], r["draw_odds"], r["away_odds"],
                    r["home_prob"], r["draw_prob"], r["away_prob"],
                    r["actual_home_goals"], r["actual_away_goals"],
                    r["actual_outcome"], r["history_cutoff_rule"],
                    r["history_fixture_count"],
                    r["history_complete_round_count"],
                    r["max_history_kickoff_utc"],
                    r["max_history_observed_at_utc"],
                    r["max_complete_round_kickoff_utc"],
                    r["feature_json"], r["feature_sha256"], created,
                ),
            )

        meta = {
            "project_id": EXPECTED_PROJECT,
            "feature_version": FEATURE_VERSION,
            "builder_version": BUILDER_VERSION,
            "cutoff_rule": CUTOFF_RULE,
            "rows": str(len(rows)),
            "generated_at_utc": created,
            "main_db_writes": "0",
            "v1_preserved": "1",
        }

        for k, v in meta.items():
            con.execute(
                "INSERT INTO meta(key,value) VALUES (?,?)",
                (k, str(v)),
            )

        con.commit()

    except Exception:
        con.rollback()
        raise

    finally:
        con.close()


def report_text(rows, violations):
    by_league = defaultdict(int)
    outcomes = defaultdict(int)
    depths = []
    zero_history = 0

    for r in rows:
        by_league[r["league_key"]] += 1
        outcomes[r["actual_outcome"]] += 1
        depths.append(int(r["history_fixture_count"]))
        zero_history += int(r["history_fixture_count"] == 0)

    lines = [
        "=" * 112,
        "VIRTUAL_FOOTBALL_AUTO — 1X2 CAPTURE-TIME HBV1 V2",
        "=" * 112,
        f"Feature version        : {FEATURE_VERSION}",
        f"Builder version        : {BUILDER_VERSION}",
        f"Cutoff rule            : {CUTOFF_RULE}",
        f"Canonical settled 1X2  : {len(rows)}",
        f"Leakage violations     : {len(violations)}",
        f"Zero-history targets   : {zero_history}",
        "Main DB writes         : 0",
        "V1 preserved           : YES",
        "-" * 112,
        f"OUTCOMES: HOME={outcomes['HOME']} DRAW={outcomes['DRAW']} AWAY={outcomes['AWAY']}",
        "-" * 112,
        "BY LEAGUE",
    ]

    for lg, n in sorted(by_league.items()):
        lines.append(f"{lg:<28} {n}")

    if depths:
        s = sorted(depths)
        lines.extend(
            [
                "-" * 112,
                f"HISTORY DEPTH: MIN={s[0]} MEDIAN={s[len(s)//2]} MAX={s[-1]}",
            ]
        )

    lines.extend(
        [
            "-" * 112,
            "TEMPORAL CONTRACT",
            "A same-kickoff historical group enters state only when ALL its result observations existed before SportyBet capture.",
            "No historical result with observed_at_utc >= target captured_at_utc may enter target features.",
            "Target uses latest complete genuine SportyBet 1X2 freeze before kickoff.",
            "Existing HBV1 untouched.",
            "1X2_CAPTURE_HBV1_V1 preserved.",
            "O/U Consensus / Value / Survival untouched.",
            "Staking disabled.",
            "=" * 112,
        ]
    )

    return "\n".join(lines) + "\n"


def build(write):
    con = open_main_ro()

    try:
        verify_project(con)
        history_rows = load_history_rows(con)
        targets = load_targets(con)
    finally:
        con.close()

    if len(history_rows) != 9052:
        raise RuntimeError(
            f"Expected 9052 historical rows, found {len(history_rows)}"
        )

    rows, violations = build_features(history_rows, targets)

    if len(rows) != 2755:
        raise RuntimeError(
            f"Expected 2755 canonical settled 1X2 rows, built {len(rows)}"
        )

    if violations:
        raise RuntimeError(
            "RESULT-AVAILABILITY LEAKAGE DETECTED:\n"
            + "\n".join(str(x) for x in violations[:20])
        )

    text = report_text(rows, violations)

    if write:
        write_dataset(rows)
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(text, encoding="utf-8")

    print(text, end="")
    print(
        "STATUS:",
        "1X2_CAPTURE_HBV1_V2_BUILD_PASS"
        if write
        else "1X2_CAPTURE_HBV1_V2_PREFLIGHT_PASS"
    )

    if not write:
        print("DRY RUN ONLY — no V2 research DB written.")

    return 0


def status():
    print("=" * 100)
    print("VFA — 1X2 CAPTURE HBV1 V2 STATUS")
    print("=" * 100)

    if not OUT_DB.exists():
        print("DATASET: NOT BUILT")
        print(f"PATH   : {OUT_DB}")
        return 0

    con = sqlite3.connect(OUT_DB)

    try:
        n = con.execute(
            "SELECT COUNT(*) FROM capture_features"
        ).fetchone()[0]

        first, last = con.execute(
            "SELECT MIN(kickoff_utc),MAX(kickoff_utc) FROM capture_features"
        ).fetchone()

        violations = con.execute(
            """
            SELECT COUNT(*)
            FROM capture_features
            WHERE
                (max_history_observed_at_utc IS NOT NULL
                 AND julianday(max_history_observed_at_utc) >= julianday(captured_at_utc))
             OR julianday(captured_at_utc) >= julianday(kickoff_utc)
            """
        ).fetchone()[0]

        zero = con.execute(
            "SELECT COUNT(*) FROM capture_features WHERE history_fixture_count=0"
        ).fetchone()[0]

        print("DATASET      : BUILT")
        print(f"ROWS         : {n}")
        print(f"FIRST KO     : {first}")
        print(f"LAST KO      : {last}")
        print(f"ZERO HISTORY : {zero}")
        print(f"VIOLATIONS   : {violations}")
        print(f"RESEARCH DB  : {OUT_DB}")
        print("MAIN DB WRITE: 0")
        print("V1 PRESERVED : YES")
        print(
            "STATUS       :",
            "PASS" if n == 2755 and violations == 0 else "REVIEW",
        )

    finally:
        con.close()

    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight")
    sub.add_parser("build")
    sub.add_parser("status")
    args = ap.parse_args()

    if args.cmd == "preflight":
        return build(False)
    if args.cmd == "build":
        return build(True)
    return status()


if __name__ == "__main__":
    raise SystemExit(main())
PY

cat > "$ROOT/vfa_1x2_capture_v2" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')"

case "${1:-status}" in
  preflight)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.py" preflight
    ;;
  build)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.py" build
    ;;
  status)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.py" status
    ;;
  *)
    echo "Usage: ./vfa_1x2_capture_v2 {preflight|build|status}"
    exit 2
    ;;
esac
SH

chmod +x "$ROOT/vfa_1x2_capture_v2"

echo
echo "===== VFA 1X2 CAPTURE-TIME HBV1 V2 INSTALLED ====="
echo "Existing HBV1            : UNTOUCHED"
echo "1X2 V1                   : PRESERVED"
echo "Main DB                  : READ ONLY"
echo "O/U systems              : UNTOUCHED"
echo "Research output          : research/one_x_two_capture_v2/vfa_1x2_capture_hbv1_v2.sqlite"
echo "Cutoff                   : RESULT_OBSERVED_AT_BEFORE_SPORTYBET_CAPTURE"
echo "Same-kickoff group rule  : ALL results observed before capture"
echo "Staking                  : DISABLED"
echo
echo "NEXT:"
echo "  ./vfa_1x2_capture_v2 preflight"
