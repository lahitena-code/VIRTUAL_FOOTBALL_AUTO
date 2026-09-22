from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

from intelligence.core import LIVE_DB, ROOT, parse_utc
from intelligence.v4_core import (
    FULL_TOTAL_LINES,
    LadderValidationError,
    devig_two_way,
    expected_goals_from_buckets,
    goal_buckets_from_over_ladder,
    is_executable_odds_pair,
)


REPORT_DIR = ROOT / "intelligence" / "v4_reports"
POLICY_PATH = (
    ROOT
    / "intelligence"
    / "models"
    / "vfa_intelligence_v4_development_policy.json"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def connect_main_read_only() -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{LIVE_DB}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def load_policy() -> dict:
    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    if policy.get("lifecycle") != "DEVELOPMENT_ONLY":
        raise RuntimeError("Unsafe V4 development lifecycle")
    if policy.get("authorization") != "SHADOW_ONLY":
        raise RuntimeError("Unsafe V4 authorization")
    if policy.get("decisionAuthorization") != "PASS_ONLY":
        raise RuntimeError("Unsafe V4 decision authorization")
    if policy.get("mainDatabaseAccess") != "READ_ONLY":
        raise RuntimeError("V4 main database must remain read-only")
    if policy.get("automaticPromotion") is not False:
        raise RuntimeError("V4 automatic promotion must be disabled")
    return policy


def load_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT
            cf.event_id,
            cf.freeze_id,
            pf.source_batch_id,
            pf.captured_at_utc,
            f.kickoff_utc,
            f.league_key,
            vl.league_name AS league,
            ht.display_name AS home_team,
            at.display_name AS away_team,
            ro.observed_at_utc,
            vr.verified_at_utc,
            ro.home_goals,
            ro.away_goals,
            mq.line_value,
            UPPER(mq.outcome_name) AS outcome_name,
            mq.odds_decimal,
            mq.source_probability
        FROM canonical_similarity_freezes cf
        JOIN prematch_freezes pf
          ON pf.freeze_id=cf.freeze_id
        JOIN fixtures f
          ON f.event_id=cf.event_id
        JOIN virtual_leagues vl
          ON vl.league_key=f.league_key
        JOIN teams ht
          ON ht.team_key=f.home_team_key
        JOIN teams at
          ON at.team_key=f.away_team_key
        JOIN verified_results vr
          ON vr.event_id=f.event_id
        JOIN result_observations ro
          ON ro.result_observation_id=vr.result_observation_id
        JOIN market_quotes mq
          ON mq.freeze_id=cf.freeze_id
        WHERE mq.market_code='TOTALS'
          AND mq.line_value IN (0.5,1.5,2.5,3.5,4.5,5.5,6.5,7.5,8.5,9.5)
          AND mq.odds_decimal IS NOT NULL
          AND mq.source_probability IS NOT NULL
        ORDER BY pf.captured_at_utc,cf.event_id,mq.line_value,mq.outcome_name
        """
    ).fetchall()


def snapshot_summary(connection: sqlite3.Connection) -> dict:
    rows = connection.execute(
        """
        SELECT event_id,COUNT(*) AS captures
        FROM prematch_freezes
        GROUP BY event_id
        """
    ).fetchall()
    distribution = Counter(int(row["captures"]) for row in rows)
    return {
        "events": len(rows),
        "eventsWithMultipleCaptures": sum(
            count for captures, count in distribution.items() if captures >= 2
        ),
        "maximumCapturesPerEvent": max(distribution, default=0),
        "captureCountDistribution": {
            str(captures): count
            for captures, count in sorted(distribution.items())
        },
    }


def assemble_events(rows: list[sqlite3.Row]) -> dict[str, dict]:
    events: dict[str, dict] = {}
    for row in rows:
        event = events.setdefault(
            row["event_id"],
            {
                "event_id": row["event_id"],
                "freeze_id": row["freeze_id"],
                "source_batch_id": row["source_batch_id"],
                "captured_at_utc": row["captured_at_utc"],
                "kickoff_utc": row["kickoff_utc"],
                "league_key": row["league_key"],
                "league": row["league"],
                "home_team": row["home_team"],
                "away_team": row["away_team"],
                "observed_at_utc": row["observed_at_utc"],
                "verified_at_utc": row["verified_at_utc"],
                "home_goals": int(row["home_goals"]),
                "away_goals": int(row["away_goals"]),
                "quotes": defaultdict(dict),
            },
        )

        outcome = str(row["outcome_name"])
        if outcome.startswith("OVER"):
            side = "OVER"
        elif outcome.startswith("UNDER"):
            side = "UNDER"
        else:
            continue

        event["quotes"][float(row["line_value"])][side] = {
            "odds": float(row["odds_decimal"]),
            "source_probability": float(row["source_probability"]),
        }
    return events


def make_dataset(events: dict[str, dict]) -> tuple[list[dict], dict]:
    accepted: list[dict] = []
    rejected = Counter()
    league_counts = Counter()
    source_sum_max_error = 0.0
    source_vs_devig_absolute_differences: list[float] = []
    placeholder_quotes = 0
    events_with_placeholders = 0
    fully_executable_ladders = 0
    core_executable_events = 0
    executable_pair_counts = Counter()

    for event in events.values():
        if parse_utc(event["captured_at_utc"]) >= parse_utc(event["kickoff_utc"]):
            rejected["CAPTURE_NOT_PREKICKOFF"] += 1
            continue

        available = max(
            parse_utc(event["observed_at_utc"]),
            parse_utc(event["verified_at_utc"]),
        )
        if available <= parse_utc(event["captured_at_utc"]):
            rejected["RESULT_NOT_LATER_THAN_CAPTURE"] += 1
            continue

        if any(
            line not in event["quotes"]
            or "OVER" not in event["quotes"][line]
            or "UNDER" not in event["quotes"][line]
            for line in FULL_TOTAL_LINES
        ):
            rejected["INCOMPLETE_FULL_LADDER"] += 1
            continue

        source_over: dict[float, float] = {}
        devig_over: dict[float, float] = {}
        per_line: dict[float, dict] = {}
        invalid_source_pair = False
        event_has_placeholder = False

        for line in FULL_TOTAL_LINES:
            over = event["quotes"][line]["OVER"]
            under = event["quotes"][line]["UNDER"]
            source_sum_error = abs(
                over["source_probability"] + under["source_probability"] - 1.0
            )
            source_sum_max_error = max(source_sum_max_error, source_sum_error)
            if source_sum_error > 1e-6:
                invalid_source_pair = True

            source_over[line] = over["source_probability"]

            executable = is_executable_odds_pair(
                over["odds"],
                under["odds"],
            )

            if executable:
                fair = devig_two_way(over["odds"], under["odds"])
                devig_over[line] = fair["over"]
                source_vs_devig_absolute_differences.append(
                    abs(source_over[line] - devig_over[line])
                )
                executable_pair_counts[str(line)] += 1
                devig_probability = fair["over"]
                overround = fair["overround"]
            else:
                # SportyBet uses 1.00 as a display floor on extreme Under
                # outcomes. The source probability remains useful, but 1.00
                # is not an executable betting price and cannot be de-vigged.
                devig_probability = None
                overround = None
                event_has_placeholder = True
                placeholder_quotes += int(float(over["odds"]) <= 1.0)
                placeholder_quotes += int(float(under["odds"]) <= 1.0)

            per_line[line] = {
                "over_odds": over["odds"],
                "under_odds": under["odds"],
                "source_over": source_over[line],
                "source_under": under["source_probability"],
                "odds_pair_executable": int(executable),
                "devig_over": devig_probability,
                "overround": overround,
            }

        if invalid_source_pair:
            rejected["SOURCE_PROBABILITY_PAIR_NOT_NORMALIZED"] += 1
            continue

        try:
            source_buckets = goal_buckets_from_over_ladder(source_over)
        except LadderValidationError:
            rejected["NON_MONOTONE_OR_INVALID_LADDER"] += 1
            continue

        devig_buckets = None
        if len(devig_over) == len(FULL_TOTAL_LINES):
            try:
                devig_buckets = goal_buckets_from_over_ladder(devig_over)
            except LadderValidationError:
                rejected["NON_MONOTONE_FULL_DEVIG_LADDER"] += 1

        if event_has_placeholder:
            events_with_placeholders += 1
        else:
            fully_executable_ladders += 1

        if all(per_line[line]["odds_pair_executable"] for line in (1.5, 2.5, 3.5)):
            core_executable_events += 1

        output = {
            key: event[key]
            for key in (
                "event_id",
                "freeze_id",
                "source_batch_id",
                "captured_at_utc",
                "kickoff_utc",
                "league_key",
                "league",
                "home_team",
                "away_team",
                "observed_at_utc",
                "verified_at_utc",
                "home_goals",
                "away_goals",
            )
        }
        output["total_goals"] = event["home_goals"] + event["away_goals"]
        output["source_expected_goals_capped"] = expected_goals_from_buckets(
            source_buckets
        )
        output["devig_expected_goals_capped"] = (
            expected_goals_from_buckets(devig_buckets)
            if devig_buckets is not None
            else None
        )
        output["full_odds_ladder_executable"] = int(not event_has_placeholder)
        output["core_1_5_2_5_3_5_executable"] = int(
            all(
                per_line[line]["odds_pair_executable"]
                for line in (1.5, 2.5, 3.5)
            )
        )

        for line in FULL_TOTAL_LINES:
            token = str(line).replace(".", "_")
            for name, value in per_line[line].items():
                output[f"{name}_{token}"] = value

        for bucket, value in source_buckets.items():
            output[f"source_p_total_{bucket.replace('+', '_plus')}"] = value
        for bucket in source_buckets:
            value = devig_buckets[bucket] if devig_buckets is not None else None
            output[f"devig_p_total_{bucket.replace('+', '_plus')}"] = value

        accepted.append(output)
        league_counts[event["league"]] += 1

    mean_difference = (
        sum(source_vs_devig_absolute_differences)
        / len(source_vs_devig_absolute_differences)
        if source_vs_devig_absolute_differences
        else None
    )

    audit = {
        "rawCanonicalSettledEvents": len(events),
        "acceptedFullLadderEvents": len(accepted),
        "acceptedSourceProbabilityLadderEvents": len(accepted),
        "fullyExecutableOddsLadderEvents": fully_executable_ladders,
        "coreExecutableOddsEvents": core_executable_events,
        "nonExecutablePlaceholderQuotes": placeholder_quotes,
        "eventsWithNonExecutablePlaceholders": events_with_placeholders,
        "executableTwoWayPairsByLine": {
            str(line): executable_pair_counts.get(str(line), 0)
            for line in FULL_TOTAL_LINES
        },
        "rejectedEvents": sum(rejected.values()),
        "rejectionReasons": dict(sorted(rejected.items())),
        "leagueCounts": dict(sorted(league_counts.items())),
        "sourceProbabilityMaximumPairSumError": source_sum_max_error,
        "meanAbsoluteSourceVsProportionalDevig": mean_difference,
    }
    return accepted, audit


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the read-only VFA V4 full-totals-ladder development dataset."
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Run all audits without writing the CSV dataset.",
    )
    args = parser.parse_args()

    policy = load_policy()
    created = utc_now()
    connection = connect_main_read_only()
    try:
        project_meta = dict(connection.execute("SELECT key,value FROM project_meta"))
        if project_meta.get("project_id") != "VIRTUAL_FOOTBALL_AUTO":
            raise RuntimeError("Wrong project database")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Main database integrity failure: {integrity}")
        foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_keys:
            raise RuntimeError(f"Main database foreign-key failures: {len(foreign_keys)}")

        rows = load_rows(connection)
        snapshots = snapshot_summary(connection)
    finally:
        connection.close()

    events = assemble_events(rows)
    dataset, dataset_audit = make_dataset(events)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dataset_path = REPORT_DIR / "full_ladder_dataset_v4.csv"
    if not args.report_only:
        write_csv(dataset_path, dataset)

    report = {
        "reportVersion": "VFA_V4_FULL_LADDER_DATASET_AUDIT_1.0",
        "createdAtUtc": created,
        "lifecycle": policy["lifecycle"],
        "authorization": policy["authorization"],
        "decisionAuthorization": policy["decisionAuthorization"],
        "automaticPromotion": policy["automaticPromotion"],
        "mainDatabaseMode": "READ_ONLY_QUERY_ONLY",
        "mainDatabaseWrites": 0,
        "databaseIntegrity": "ok",
        "foreignKeyErrors": 0,
        "policySha256": sha256_file(POLICY_PATH),
        "totalsLines": list(FULL_TOTAL_LINES),
        "dataset": dataset_audit,
        "snapshotSupport": snapshots,
        "csvWritten": not args.report_only and bool(dataset),
        "csvPath": str(dataset_path.relative_to(ROOT)) if dataset else None,
        "csvSha256": (
            sha256_file(dataset_path)
            if not args.report_only and dataset
            else None
        ),
        "status": (
            "V4_FULL_LADDER_DATASET_PASS"
            if dataset
            else "V4_NO_COMPLETE_FULL_LADDER_ROWS"
        ),
    }

    report_path = REPORT_DIR / "full_ladder_dataset_audit_v4.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print("=" * 112)
    print("VFA V4 — FULL TOTALS-LADDER DEVELOPMENT DATASET")
    print("=" * 112)
    print("Lifecycle                  : DEVELOPMENT_ONLY")
    print("Authorization              : SHADOW_ONLY / PASS_ONLY")
    print("Main database              : READ_ONLY + QUERY_ONLY")
    print("Canonical settled events   :", dataset_audit["rawCanonicalSettledEvents"])
    print("Accepted full ladders      :", dataset_audit["acceptedFullLadderEvents"])
    print("Full source ladders        :", dataset_audit["acceptedSourceProbabilityLadderEvents"])
    print("Fully executable ladders   :", dataset_audit["fullyExecutableOddsLadderEvents"])
    print("Core executable events     :", dataset_audit["coreExecutableOddsEvents"])
    print("Non-executable placeholders:", dataset_audit["nonExecutablePlaceholderQuotes"])
    print("Rejected                   :", dataset_audit["rejectedEvents"])
    print("League counts              :", dataset_audit["leagueCounts"])
    print("Events with 2+ captures    :", snapshots["eventsWithMultipleCaptures"])
    print("Maximum captures/event     :", snapshots["maximumCapturesPerEvent"])
    print("Main DB writes             : 0")
    print("Dataset written            :", report["csvWritten"])
    print("Report                     :", report_path.relative_to(ROOT))
    print("STATUS                     :", report["status"])
    print("=" * 112)


if __name__ == "__main__":
    main()
