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

mkdir -p "$ROOT/research/one_x_two_capture" "$ROOT/reports/one_x_two_capture"

cat > "$ROOT/research/one_x_two_capture/vfa_1x2_capture_hbv1_v1.py" <<'PY'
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
OUT_DB = ROOT / "research" / "one_x_two_capture" / "vfa_1x2_capture_hbv1_v1.sqlite"
REPORT = ROOT / "reports" / "one_x_two_capture" / "latest_capture_hbv1.txt"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
FEATURE_VERSION = "1X2_CAPTURE_HBV1_V1"
BUILDER_VERSION = "vfa_1x2_capture_hbv1_builder_v1.0"
CUTOFF_RULE = "STRICTLY_BEFORE_SPORTYBET_CAPTURE"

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


def iso_utc():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def stable_snapshot_id(event_id, captured_at_utc):
    h = sha256_text(f"{event_id}\x1f{captured_at_utc}\x1f{FEATURE_VERSION}")[:32]
    return f"1X2CAP::{h}"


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
            vr.round_status
        FROM fixtures f
        JOIN verified_results vres
          ON vres.event_id=f.event_id
        JOIN result_observations ro
          ON ro.result_observation_id=vres.result_observation_id
        JOIN virtual_rounds vr
          ON vr.round_key=f.round_key
        WHERE f.origin='HISTORICAL_RESULT_ONLY'
        ORDER BY f.league_key, f.kickoff_utc, f.event_id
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
            JOIN fixtures fx ON fx.event_id=f.event_id
            JOIN market_quotes q ON q.freeze_id=f.freeze_id

            WHERE q.market_code='1X2'
              AND f.captured_at_utc < fx.kickoff_utc

            GROUP BY
                f.event_id, f.freeze_id, f.source_batch_id,
                f.captured_at_utc, fx.kickoff_utc, fx.league_key,
                fx.home_team_key, fx.away_team_key

            HAVING n_quotes=3 AND n_outcomes=3
        ),
        ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY event_id
                       ORDER BY captured_at_utc DESC, freeze_id DESC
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
        JOIN verified_results vr ON vr.event_id=c.event_id
        JOIN result_observations ro
          ON ro.result_observation_id=vr.result_observation_id
        ORDER BY c.league_key, c.captured_at_utc, c.event_id
        """
    ).fetchall()

    targets = []

    for r in rows:
        oh = float(r["home_odds"])
        od = float(r["draw_odds"])
        oa = float(r["away_odds"])

        ih, idr, ia = 1.0 / oh, 1.0 / od, 1.0 / oa
        z = ih + idr + ia

        hg = int(r["home_goals"])
        ag = int(r["away_goals"])
        actual = "HOME" if hg > ag else "AWAY" if hg < ag else "DRAW"

        targets.append(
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

    return targets


def add_history_group(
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

        historical_row = {k: v for k, v in row.items() if k != "kickoff_dt"}
        league_history.append(historical_row)

        home_view = {
            "kickoff_utc": kickoff_utc,
            "gf": hg, "ga": ag,
            "win": int(hg > ag),
            "draw": int(hg == ag),
            "loss": int(hg < ag),
        }
        away_view = {
            "kickoff_utc": kickoff_utc,
            "gf": ag, "ga": hg,
            "win": int(ag > hg),
            "draw": int(hg == ag),
            "loss": int(ag < hg),
        }

        team_all[home].append(home_view)
        team_home[home].append(home_view)
        team_all[away].append(away_view)
        team_away[away].append(away_view)

        pair_key = tuple(sorted((home, away)))
        pair_history[pair_key].append(historical_row)
        orientation_history[(home, away)].append(historical_row)

    if group[0]["round_status"] == "COMPLETE":
        clean_group = [
            {k: v for k, v in r.items() if k != "kickoff_dt"}
            for r in group
        ]
        round_summary = summarize_finished_round(clean_group)
        round_summary["kickoff_utc"] = kickoff_utc
        complete_round_history.append(round_summary)


def build_capture_features(history_rows, targets):
    hist_by_league = defaultdict(list)
    target_by_league = defaultdict(list)

    for row in history_rows:
        hist_by_league[row["league_key"]].append(row)
    for row in targets:
        target_by_league[row["league_key"]].append(row)

    out = []
    violations = []

    for league_key in sorted(target_by_league):
        history = sorted(
            hist_by_league.get(league_key, []),
            key=lambda r: (r["kickoff_dt"], str(r["event_id"])),
        )
        targets_lg = sorted(
            target_by_league[league_key],
            key=lambda r: (r["captured_dt"], str(r["event_id"])),
        )

        hist_groups = []
        current = []
        current_dt = None

        for row in history:
            if current_dt is None or row["kickoff_dt"] == current_dt:
                current.append(row)
                current_dt = row["kickoff_dt"]
            else:
                hist_groups.append(current)
                current = [row]
                current_dt = row["kickoff_dt"]

        if current:
            hist_groups.append(current)

        league_history = []
        team_all = defaultdict(list)
        team_home = defaultdict(list)
        team_away = defaultdict(list)
        pair_history = defaultdict(list)
        orientation_history = defaultdict(list)
        complete_round_history = []

        gi = 0

        for target in targets_lg:
            cutoff = target["captured_dt"]

            while gi < len(hist_groups):
                group = hist_groups[gi]
                if group[0]["kickoff_dt"] >= cutoff:
                    break

                add_history_group(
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

            max_hist = league_history[-1]["kickoff_utc"] if league_history else None
            max_round = (
                complete_round_history[-1]["kickoff_utc"]
                if complete_round_history else None
            )

            if max_hist is not None and parse_utc(max_hist) >= cutoff:
                violations.append(
                    (
                        target["event_id"],
                        "MAX_HISTORY_NOT_BEFORE_CAPTURE",
                        max_hist,
                        target["captured_at_utc"],
                    )
                )

            if max_round is not None and parse_utc(max_round) >= cutoff:
                violations.append(
                    (
                        target["event_id"],
                        "MAX_ROUND_NOT_BEFORE_CAPTURE",
                        max_round,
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
                    "max_history_kickoff_utc": max_hist,
                    "max_complete_round_kickoff_utc": max_round,
                    "feature_json": feature_json,
                    "feature_sha256": sha256_text(feature_json),
                }
            )
            out.append(row)

    out.sort(key=lambda r: (r["kickoff_dt"], str(r["event_id"])))
    return out, violations


def prepare_out_db():
    OUT_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(OUT_DB)
    con.executescript(
        """
        PRAGMA foreign_keys = ON;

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
            actual_outcome TEXT NOT NULL
                CHECK(actual_outcome IN ('HOME','DRAW','AWAY')),
            history_cutoff_rule TEXT NOT NULL,
            history_fixture_count INTEGER NOT NULL,
            history_complete_round_count INTEGER NOT NULL,
            max_history_kickoff_utc TEXT,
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

        created = iso_utc()

        sql = """
        INSERT INTO capture_features (
            snapshot_id,event_id,freeze_id,source_batch_id,league_key,
            captured_at_utc,kickoff_utc,home_team_key,away_team_key,
            home_odds,draw_odds,away_odds,home_prob,draw_prob,away_prob,
            actual_home_goals,actual_away_goals,actual_outcome,
            history_cutoff_rule,history_fixture_count,
            history_complete_round_count,max_history_kickoff_utc,
            max_complete_round_kickoff_utc,feature_json,feature_sha256,
            created_at_utc
        )
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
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
                    r["max_complete_round_kickoff_utc"],
                    r["feature_json"], r["feature_sha256"], created,
                ),
            )

        meta = {
            "project_id": EXPECTED_PROJECT,
            "feature_version": FEATURE_VERSION,
            "builder_version": BUILDER_VERSION,
            "cutoff_rule": CUTOFF_RULE,
            "source_main_db": str(MAIN_DB),
            "rows": str(len(rows)),
            "generated_at_utc": created,
            "main_db_writes": "0",
        }

        for k, v in meta.items():
            con.execute("INSERT INTO meta(key,value) VALUES (?,?)", (k, str(v)))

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

    for r in rows:
        by_league[r["league_key"]] += 1
        outcomes[r["actual_outcome"]] += 1
        depths.append(int(r["history_fixture_count"]))

    lines = [
        "=" * 112,
        "VIRTUAL_FOOTBALL_AUTO — 1X2 CAPTURE-TIME HBV1 V1",
        "=" * 112,
        f"Feature version        : {FEATURE_VERSION}",
        f"Builder version        : {BUILDER_VERSION}",
        f"Cutoff rule            : {CUTOFF_RULE}",
        f"Canonical settled 1X2  : {len(rows)}",
        f"Leakage violations     : {len(violations)}",
        "Main DB writes         : 0",
        "-" * 112,
        f"OUTCOMES: HOME={outcomes['HOME']} DRAW={outcomes['DRAW']} AWAY={outcomes['AWAY']}",
        "-" * 112,
        "BY LEAGUE",
    ]

    for lg, n in sorted(by_league.items()):
        lines.append(f"{lg:<28} {n}")

    if depths:
        s = sorted(depths)
        lines += [
            "-" * 112,
            f"HISTORY DEPTH: MIN={s[0]} MEDIAN={s[len(s)//2]} MAX={s[-1]}",
        ]

    lines += [
        "-" * 112,
        "TEMPORAL CONTRACT",
        "History accepts only HISTORICAL_RESULT_ONLY fixtures with kickoff < SportyBet captured_at_utc.",
        "Target uses latest complete genuine SportyBet 1X2 freeze before kickoff.",
        "Existing HBV1 table untouched.",
        "Consensus / Value / Survival untouched.",
        "Staking disabled.",
        "=" * 112,
    ]
    return "\n".join(lines) + "\n"


def build(write):
    con = open_main_ro()
    try:
        verify_project(con)
        history_rows = load_history_rows(con)
        targets = load_targets(con)
    finally:
        con.close()

    rows, violations = build_capture_features(history_rows, targets)

    if len(rows) != 2755:
        raise RuntimeError(f"Expected 2755 rows, built {len(rows)}")

    if violations:
        raise RuntimeError(
            "CAPTURE-TIME LEAKAGE DETECTED:\n"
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
        "1X2_CAPTURE_HBV1_BUILD_PASS"
        if write else "1X2_CAPTURE_HBV1_PREFLIGHT_PASS"
    )

    if not write:
        print("DRY RUN ONLY — no research DB written.")

    return 0


def status():
    print("=" * 100)
    print("VFA — 1X2 CAPTURE HBV1 STATUS")
    print("=" * 100)

    if not OUT_DB.exists():
        print("DATASET: NOT BUILT")
        print(f"PATH   : {OUT_DB}")
        return 0

    con = sqlite3.connect(OUT_DB)
    try:
        n = con.execute("SELECT COUNT(*) FROM capture_features").fetchone()[0]
        first, last = con.execute(
            "SELECT MIN(kickoff_utc), MAX(kickoff_utc) FROM capture_features"
        ).fetchone()
        violations = con.execute(
            """
            SELECT COUNT(*)
            FROM capture_features
            WHERE
                (max_history_kickoff_utc IS NOT NULL
                 AND julianday(max_history_kickoff_utc) >= julianday(captured_at_utc))
             OR (max_complete_round_kickoff_utc IS NOT NULL
                 AND julianday(max_complete_round_kickoff_utc) >= julianday(captured_at_utc))
             OR julianday(captured_at_utc) >= julianday(kickoff_utc)
            """
        ).fetchone()[0]

        print("DATASET      : BUILT")
        print(f"ROWS         : {n}")
        print(f"FIRST KO     : {first}")
        print(f"LAST KO      : {last}")
        print(f"VIOLATIONS   : {violations}")
        print(f"RESEARCH DB  : {OUT_DB}")
        print("MAIN DB WRITE: 0")
        print("STATUS       :", "PASS" if n == 2755 and violations == 0 else "REVIEW")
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

cat > "$ROOT/vfa_1x2_capture" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="$(python -c 'import sys,os; print(os.path.realpath(sys.executable))')"

case "${1:-status}" in
  preflight)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_capture/vfa_1x2_capture_hbv1_v1.py" preflight
    ;;
  build)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_capture/vfa_1x2_capture_hbv1_v1.py" build
    ;;
  status)
    exec "$PYTHON_BIN" "$ROOT/research/one_x_two_capture/vfa_1x2_capture_hbv1_v1.py" status
    ;;
  *)
    echo "Usage: ./vfa_1x2_capture {preflight|build|status}"
    exit 2
    ;;
esac
SH

chmod +x "$ROOT/vfa_1x2_capture"

echo
echo "===== VFA 1X2 CAPTURE-TIME HBV1 V1 INSTALLED ====="
echo "Existing HBV1            : UNTOUCHED"
echo "Main DB                  : READ ONLY"
echo "Consensus/Value/Survival : UNTOUCHED"
echo "Research output          : research/one_x_two_capture/vfa_1x2_capture_hbv1_v1.sqlite"
echo "Cutoff                   : STRICTLY_BEFORE_SPORTYBET_CAPTURE"
echo "Staking                  : DISABLED"
echo
echo "NEXT:"
echo "  ./vfa_1x2_capture preflight"
