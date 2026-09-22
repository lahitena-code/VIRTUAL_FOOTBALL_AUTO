from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
POLICY = ROOT / "intelligence" / "models" / "vfa_intelligence_v6_1_selective_policy.json"
REPORT = ROOT / "intelligence" / "v6_reports" / "selective_topn_tournament_v6_1.json"
TOP_NS = (3, 5, 7, 10)


@dataclass(frozen=True)
class Config:
    family: str
    min_odds: float
    max_odds: float
    max_per_league: int


FAMILIES = {
    "O15_ONLY": {("TOTALS", "1.5", "OVER")},
    "SAFER_TOTALS": {
        ("TOTALS", "1.5", "OVER"),
        ("TOTALS", "2.5", "UNDER"),
        ("TOTALS", "3.5", "UNDER"),
    },
    "CORE_TOTALS": {
        ("TOTALS", "1.5", "OVER"),
        ("TOTALS", "2.5", "OVER"),
        ("TOTALS", "2.5", "UNDER"),
        ("TOTALS", "3.5", "UNDER"),
    },
    "CORE_PLUS_1X2": {
        ("TOTALS", "1.5", "OVER"),
        ("TOTALS", "2.5", "OVER"),
        ("TOTALS", "2.5", "UNDER"),
        ("TOTALS", "3.5", "UNDER"),
        ("1X2", "", "HOME"),
        ("1X2", "", "DRAW"),
        ("1X2", "", "AWAY"),
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def connect_ro(path: Path = DB) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def load_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute("""
        SELECT cf.event_id, cf.freeze_id, pf.source_batch_id,
               pf.captured_at_utc, f.kickoff_utc,
               vl.league_name AS league,
               ht.display_name AS home_team, at.display_name AS away_team,
               ro.home_goals, ro.away_goals,
               UPPER(mq.market_code) AS market_code,
               COALESCE(mq.line_key,'') AS line_key,
               UPPER(COALESCE(mq.outcome_code,mq.outcome_name)) AS outcome_code,
               mq.odds_decimal,
               COALESCE(mq.source_probability,mq.raw_implied_prob) AS source_probability
        FROM canonical_similarity_freezes cf
        JOIN prematch_freezes pf ON pf.freeze_id=cf.freeze_id
        JOIN fixtures f ON f.event_id=cf.event_id
        JOIN virtual_leagues vl ON vl.league_key=f.league_key
        JOIN teams ht ON ht.team_key=f.home_team_key
        JOIN teams at ON at.team_key=f.away_team_key
        JOIN verified_results vr ON vr.event_id=f.event_id
        JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id
        JOIN market_quotes mq ON mq.freeze_id=cf.freeze_id
        ORDER BY pf.captured_at_utc, cf.event_id, mq.market_code,
                 mq.line_key, mq.outcome_code
    """).fetchall()


def won(row: sqlite3.Row) -> bool:
    home, away = int(row["home_goals"]), int(row["away_goals"])
    if row["market_code"] == "1X2":
        actual = "HOME" if home > away else "AWAY" if away > home else "DRAW"
        return row["outcome_code"] == actual
    if row["market_code"] == "TOTALS":
        over = home + away > float(row["line_key"])
        return over == (row["outcome_code"] == "OVER")
    raise ValueError("unsupported market")


def assemble(rows: list[sqlite3.Row]) -> list[dict]:
    events: dict[str, dict] = {}
    for row in rows:
        market = str(row["market_code"])
        line = str(row["line_key"])
        outcome = str(row["outcome_code"])
        if market not in {"1X2", "TOTALS"}:
            continue
        if market == "1X2" and outcome not in {"HOME", "DRAW", "AWAY"}:
            continue
        if market == "TOTALS" and (outcome not in {"OVER", "UNDER"} or not line):
            continue
        event = events.setdefault(str(row["event_id"]), {
            "eventId": str(row["event_id"]),
            "freezeId": str(row["freeze_id"]),
            "sourceBatchId": str(row["source_batch_id"]),
            "capturedAtUTC": str(row["captured_at_utc"]),
            "kickoffUTC": str(row["kickoff_utc"]),
            "league": str(row["league"]),
            "homeTeam": str(row["home_team"]),
            "awayTeam": str(row["away_team"]),
            "candidates": [],
        })
        odds = float(row["odds_decimal"])
        probability = float(row["source_probability"])
        if not (math.isfinite(odds) and odds > 1 and math.isfinite(probability)):
            continue
        event["candidates"].append({
            "market": market,
            "line": line,
            "selection": outcome,
            "odds": odds,
            "sourceProbability": probability,
            "won": bool(won(row)),
        })
    return sorted(events.values(), key=lambda x: (x["capturedAtUTC"], x["eventId"]))


def batches(events: list[dict]) -> list[list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    order: dict[str, tuple[str, str]] = {}
    for event in events:
        key = event["sourceBatchId"]
        grouped[key].append(event)
        order.setdefault(key, (event["capturedAtUTC"], key))
    return [grouped[key] for key in sorted(grouped, key=lambda x: order[x])]


def eligible(candidate: dict, config: Config) -> bool:
    key = (candidate["market"], candidate["line"], candidate["selection"])
    return (key in FAMILIES[config.family]
            and config.min_odds <= candidate["odds"] <= config.max_odds)


def pick_batch(batch: list[dict], config: Config, top_n: int) -> list[dict]:
    pool = []
    for event in batch:
        options = [candidate for candidate in event["candidates"] if eligible(candidate, config)]
        if not options:
            continue
        best = max(options, key=lambda x: (x["sourceProbability"], x["odds"]))
        pool.append({**best, "eventId": event["eventId"], "league": event["league"],
                     "homeTeam": event["homeTeam"], "awayTeam": event["awayTeam"],
                     "kickoffUTC": event["kickoffUTC"],
                     "sourceBatchId": event["sourceBatchId"]})
    pool.sort(key=lambda x: (-x["sourceProbability"], x["odds"], x["eventId"]))
    selected, league_counts = [], defaultdict(int)
    for candidate in pool:
        if league_counts[candidate["league"]] >= config.max_per_league:
            continue
        selected.append(candidate)
        league_counts[candidate["league"]] += 1
        if len(selected) == top_n:
            break
    return selected


def wilson_lower(wins: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 0.0
    p = wins / n
    denominator = 1 + z*z/n
    centre = p + z*z/(2*n)
    margin = z * math.sqrt((p*(1-p) + z*z/(4*n))/n)
    return (centre-margin)/denominator


def evaluate(batch_list: list[list[dict]], config: Config, top_n: int) -> dict:
    batch_reports, all_picks = [], []
    for batch in batch_list:
        picks = pick_batch(batch, config, top_n)
        if len(picks) != top_n:
            continue
        wins = sum(int(item["won"]) for item in picks)
        profit = sum(item["odds"]-1 if item["won"] else -1 for item in picks)
        batch_reports.append({
            "sourceBatchId": picks[0]["sourceBatchId"], "selections": len(picks),
            "wins": wins, "accuracy": wins/len(picks), "profit": profit,
            "roi": profit/len(picks),
        })
        all_picks.extend(picks)
    wins = sum(int(item["won"]) for item in all_picks)
    profit = sum(item["odds"]-1 if item["won"] else -1 for item in all_picks)
    n = len(all_picks)
    return {
        "batches": len(batch_reports), "selections": n, "wins": wins,
        "accuracy": wins/n if n else None, "wilson95Lower": wilson_lower(wins, n),
        "profit": profit, "roi": profit/n if n else None,
        "batchesAtLeast70Percent": sum(x["accuracy"] >= .70 for x in batch_reports),
        "perfectBatches": sum(x["wins"] == top_n for x in batch_reports),
        "batchReports": batch_reports, "picks": all_picks,
    }


def config_grid() -> list[Config]:
    return [Config(family, minimum, 3.0, max_league)
            for family in FAMILIES
            for minimum in (1.10, 1.15, 1.20, 1.25, 1.30, 1.35, 1.40)
            for max_league in (3, 4, 10)]


def choose_config(training_batches: list[list[dict]], top_n: int) -> tuple[Config, dict]:
    split = max(1, int(len(training_batches)*.75))
    validation = training_batches[split:]
    if len(validation) < 3:
        validation = training_batches
    scored = []
    for config in config_grid():
        result = evaluate(validation, config, top_n)
        if result["selections"] == 0:
            continue
        # Profitability is a guard, not a quantity optimized without limit.
        profitable = int(result["roi"] is not None and result["roi"] >= 0)
        score = (profitable, result["wilson95Lower"], result["roi"],
                 result["accuracy"], -config.min_odds)
        scored.append((score, config, result))
    if not scored:
        raise RuntimeError("No valid inner-validation selector")
    _, config, result = max(scored, key=lambda x: x[0])
    summary = {key: value for key, value in result.items()
               if key not in {"batchReports", "picks"}}
    return config, summary


def outer_folds(batch_list: list[list[dict]], minimum_training_batches: int = 15,
                requested: int = 5) -> list[tuple[list[list[dict]], list[list[dict]]]]:
    remaining = len(batch_list)-minimum_training_batches
    if remaining < requested:
        raise RuntimeError("Insufficient chronological batches")
    base, extra = divmod(remaining, requested)
    folds, cursor = [], minimum_training_batches
    for number in range(requested):
        size = base + int(number < extra)
        folds.append((batch_list[:cursor], batch_list[cursor:cursor+size]))
        cursor += size
    return folds


def run(events: list[dict], requested_folds: int = 5) -> dict:
    batch_list = batches(events)
    folds = outer_folds(batch_list, requested= requested_folds)
    topn_reports = {}
    for top_n in TOP_NS:
        fold_reports, picks = [], []
        for number, (training, test) in enumerate(folds, 1):
            config, inner = choose_config(training, top_n)
            result = evaluate(test, config, top_n)
            fold_reports.append({
                "fold": number, "trainingBatches": len(training),
                "testBatches": len(test), "selectedConfig": asdict(config),
                "innerValidation": inner,
                "outer": {key: value for key, value in result.items()
                          if key not in {"batchReports", "picks"}},
            })
            picks.extend(result["picks"])
        wins = sum(int(x["won"]) for x in picks)
        profit = sum(x["odds"]-1 if x["won"] else -1 for x in picks)
        n = len(picks)
        topn_reports[str(top_n)] = {
            "selections": n, "wins": wins, "accuracy": wins/n if n else None,
            "wilson95Lower": wilson_lower(wins, n), "profit": profit,
            "roi": profit/n if n else None,
            "positiveOuterFolds": sum(
                x["outer"]["roi"] is not None and x["outer"]["roi"] > 0
                for x in fold_reports),
            "foldsAtLeast70Percent": sum(
                x["outer"]["accuracy"] is not None and x["outer"]["accuracy"] >= .70
                for x in fold_reports),
            "folds": fold_reports,
        }
    return {"datasetEvents": len(events), "datasetBatches": len(batch_list),
            "folds": requested_folds, "topN": topn_reports}


def gate(item: dict) -> bool:
    return (item["selections"] >= 200 and item["accuracy"] >= .70
            and item["wilson95Lower"] >= .65 and item["roi"] > 0
            and item["positiveOuterFolds"] >= 4
            and item["foldsAtLeast70Percent"] >= 4)


def main() -> None:
    parser = argparse.ArgumentParser(description="VFA V6.1 leakage-safe selective Top-N tournament")
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args()
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    connection = connect_ro()
    try:
        before = connection.total_changes
        events = assemble(load_rows(connection))
        result = run(events, args.folds)
        writes = connection.total_changes-before
    finally:
        connection.close()
    for item in result["topN"].values():
        item["passesResearchGate"] = gate(item)
    winners = [int(n) for n, item in result["topN"].items() if item["passesResearchGate"]]
    report = {
        "reportVersion": "VFA_V6_1_SELECTIVE_TOPN_TOURNAMENT_1.0",
        "createdAtUTC": utc_now(), "lifecycle": policy["lifecycle"],
        "authorization": policy["authorization"],
        "decisionAuthority": policy["decisionAuthority"],
        "mainDatabaseMode": "READ_ONLY_QUERY_ONLY", "mainDatabaseWrites": writes,
        **result, "gateWinners": winners, "freezeProspectiveSelector": bool(winners),
        "status": "V6_1_SELECTIVE_RESEARCH_PASS",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("="*120)
    print("VFA V6.1 — LEAKAGE-SAFE SELECTIVE TOP-N RESEARCH TOURNAMENT")
    print("="*120)
    print("Lifecycle / authority      : RESEARCH_ONLY / PASS_ONLY")
    print(f"Dataset / batches / folds  : {result['datasetEvents']} / {result['datasetBatches']} / {result['folds']}")
    print("Verified markets           : 1X2 + TOTALS (no invented GG/NG or double chance)")
    print("Selection timing           : CHRONOLOGICAL BATCH-BY-BATCH")
    print("-"*120)
    for n in TOP_NS:
        item = result["topN"][str(n)]
        print(f"TOP {n:>2} N={item['selections']:>4} W={item['wins']:>4} "
              f"ACC={item['accuracy']:.2%} ROI={item['roi']:+.2%} "
              f"WILSON_LOW={item['wilson95Lower']:.2%} "
              f"POS_FOLDS={item['positiveOuterFolds']}/5 "
              f"70%_FOLDS={item['foldsAtLeast70Percent']}/5 "
              f"GATE={'PASS' if item['passesResearchGate'] else 'FAIL'}")
    print("-"*120)
    print("Research gate winners      :", winners or "NONE")
    print("Freeze prospective selector:", bool(winners))
    print("Decision authority         : PASS_ONLY")
    print("Main DB writes             :", writes)
    print("Report                     :", REPORT.relative_to(ROOT))
    print("STATUS                     : V6_1_SELECTIVE_RESEARCH_PASS")
    print("="*120)


if __name__ == "__main__":
    main()
