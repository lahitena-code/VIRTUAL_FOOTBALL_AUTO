from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUTCOMES = ("HOME", "DRAW", "AWAY")


def connect_ro(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def actual_outcome(home_goals: int, away_goals: int) -> str:
    if home_goals > away_goals:
        return "HOME"
    if home_goals < away_goals:
        return "AWAY"
    return "DRAW"


def odds_band(odds: float) -> str:
    if odds < 1.50:
        return "1.00-1.49"
    if odds < 1.80:
        return "1.50-1.79"
    if odds < 2.20:
        return "1.80-2.19"
    if odds < 3.00:
        return "2.20-2.99"
    return "3.00+"


def probability_band(probability: float) -> str:
    if probability < 0.40:
        return "<40%"
    if probability < 0.50:
        return "40-49%"
    if probability < 0.60:
        return "50-59%"
    if probability < 0.70:
        return "60-69%"
    return "70%+"


def normalize_outcome(value: str | None) -> str | None:
    text = str(value or "").strip().upper()
    aliases = {
        "1": "HOME", "HOME": "HOME",
        "X": "DRAW", "DRAW": "DRAW",
        "2": "AWAY", "AWAY": "AWAY",
    }
    return aliases.get(text)


def favorite(probabilities: dict[str, float]) -> str:
    best = max(probabilities.values())
    winners = [key for key, value in probabilities.items() if abs(value - best) < 1e-12]
    return winners[0] if len(winners) == 1 else "TIE"


def log_loss(probabilities: dict[str, float], actual: str) -> float:
    return -math.log(min(max(probabilities[actual], 1e-15), 1.0 - 1e-15))


def multiclass_brier(probabilities: dict[str, float], actual: str) -> float:
    return sum((probabilities[key] - float(key == actual)) ** 2 for key in OUTCOMES)


def favorite_profit(pick: str, actual: str, odds: float | None) -> float | None:
    if pick == "TIE" or odds is None:
        return None
    return float(odds) - 1.0 if pick == actual else -1.0


def _latest_pending_prematch_batch(connection: sqlite3.Connection) -> dict | None:
    row = connection.execute("""
        SELECT
            ib.batch_id,
            ib.source_filename,
            ib.imported_at_utc,
            COUNT(DISTINCT pf.event_id) AS pending_events
        FROM import_batches ib
        JOIN prematch_freezes pf ON pf.source_batch_id=ib.batch_id
        JOIN freeze_seals fs ON fs.freeze_id=pf.freeze_id
        LEFT JOIN verified_results vr ON vr.event_id=pf.event_id
        WHERE UPPER(ib.batch_type)='PREMATCH_HAR'
          AND UPPER(ib.status)='COMPLETED'
          AND COALESCE(ib.rows_accepted,0)>0
          AND vr.event_id IS NULL
        GROUP BY ib.batch_id,ib.source_filename,ib.imported_at_utc
        HAVING COUNT(DISTINCT pf.event_id)>0
        ORDER BY ib.imported_at_utc DESC,ib.batch_id DESC
        LIMIT 1
    """).fetchone()
    return dict(row) if row is not None else None


def _load_quote_rows(
    connection: sqlite3.Connection,
    settled: bool,
    source_batch_id: str | None = None,
) -> list[sqlite3.Row]:
    if settled:
        sql = """
        SELECT
            cf.event_id,
            cf.freeze_id,
            pf.source_batch_id,
            pf.captured_at_utc,
            f.kickoff_utc,
            vl.league_name AS league,
            ht.display_name AS home_team,
            at.display_name AS away_team,
            ro.home_goals,
            ro.away_goals,
            UPPER(COALESCE(mq.outcome_name,mq.outcome_code)) AS outcome_name,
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
        WHERE UPPER(mq.market_code)='1X2'
        ORDER BY pf.captured_at_utc,cf.event_id,mq.outcome_name
        """
    else:
        # An unsettled event cannot yet appear in canonical_similarity_freezes:
        # that designation is made when an exact verified result is imported.
        # Restrict the prospective view to one exact committed prematch batch.
        # Within that batch, use its latest sealed freeze per unsettled event.
        if source_batch_id is None:
            return []
        sql = """
        SELECT
            f.event_id,
            pf.freeze_id,
            pf.source_batch_id,
            pf.captured_at_utc,
            f.kickoff_utc,
            vl.league_name AS league,
            ht.display_name AS home_team,
            at.display_name AS away_team,
            NULL AS home_goals,
            NULL AS away_goals,
            UPPER(COALESCE(mq.outcome_name,mq.outcome_code)) AS outcome_name,
            mq.odds_decimal,
            COALESCE(mq.source_probability,mq.raw_implied_prob) AS source_probability
        FROM prematch_freezes pf
        JOIN freeze_seals fs ON fs.freeze_id=pf.freeze_id
        JOIN fixtures f ON f.event_id=pf.event_id
        JOIN virtual_leagues vl ON vl.league_key=f.league_key
        JOIN teams ht ON ht.team_key=f.home_team_key
        JOIN teams at ON at.team_key=f.away_team_key
        LEFT JOIN verified_results vr ON vr.event_id=f.event_id
        JOIN market_quotes mq ON mq.freeze_id=pf.freeze_id
        WHERE vr.event_id IS NULL
          AND UPPER(mq.market_code)='1X2'
          AND pf.source_batch_id=?
          AND pf.freeze_id=(
              SELECT pf2.freeze_id
              FROM prematch_freezes pf2
              JOIN freeze_seals fs2 ON fs2.freeze_id=pf2.freeze_id
              WHERE pf2.event_id=pf.event_id
                AND pf2.source_batch_id=pf.source_batch_id
              ORDER BY pf2.captured_at_utc DESC,pf2.freeze_id DESC
              LIMIT 1
          )
        ORDER BY pf.captured_at_utc,f.event_id,mq.outcome_name
        """
    parameters = () if settled else (source_batch_id,)
    return connection.execute(sql, parameters).fetchall()


def assemble(rows: list[sqlite3.Row]) -> list[dict]:
    events: dict[str, dict] = {}
    rejected: set[str] = set()

    for row in rows:
        event_id = str(row["event_id"])
        outcome = normalize_outcome(row["outcome_name"])
        if outcome is None:
            rejected.add(event_id)
            continue

        item = events.setdefault(event_id, {
            "eventId": event_id,
            "freezeId": row["freeze_id"],
            "sourceBatchId": row["source_batch_id"],
            "capturedAtUTC": row["captured_at_utc"],
            "kickoffUTC": row["kickoff_utc"],
            "league": row["league"],
            "homeTeam": row["home_team"],
            "awayTeam": row["away_team"],
            "homeGoals": row["home_goals"],
            "awayGoals": row["away_goals"],
            "probabilities": {},
            "odds": {},
        })
        item["probabilities"][outcome] = float(row["source_probability"])
        item["odds"][outcome] = float(row["odds_decimal"])

    output = []
    for event_id, item in events.items():
        if event_id in rejected or set(item["probabilities"]) != set(OUTCOMES):
            continue
        total = sum(item["probabilities"].values())
        if not math.isfinite(total) or total <= 0:
            continue
        item["probabilities"] = {
            key: item["probabilities"][key] / total for key in OUTCOMES
        }
        pick = favorite(item["probabilities"])
        item["sportyBetPick"] = pick
        item["favoriteProbability"] = max(item["probabilities"].values())
        item["favoriteOdds"] = item["odds"].get(pick) if pick != "TIE" else None
        item["rawOverround"] = sum(1.0 / item["odds"][key] for key in OUTCOMES) - 1.0

        if item["homeGoals"] is not None:
            actual = actual_outcome(int(item["homeGoals"]), int(item["awayGoals"]))
            item["actualOutcome"] = actual
            item["favoriteCorrect"] = pick == actual
            item["logLoss"] = log_loss(item["probabilities"], actual)
            item["brier"] = multiclass_brier(item["probabilities"], actual)
            item["favoriteProfit"] = favorite_profit(pick, actual, item["favoriteOdds"])
        output.append(item)

    return sorted(output, key=lambda item: (item["kickoffUTC"], item["eventId"]))


def grouped(events: list[dict], key_function) -> dict[str, dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        groups[str(key_function(event))].append(event)
    result = {}
    for key, group in sorted(groups.items()):
        eligible = [item for item in group if item["sportyBetPick"] != "TIE"]
        correct = sum(bool(item["favoriteCorrect"]) for item in eligible)
        profit = sum(float(item["favoriteProfit"]) for item in eligible)
        result[key] = {
            "n": len(group),
            "favoriteDecisions": len(eligible),
            "correct": correct,
            "accuracy": correct / len(eligible) if eligible else None,
            "favoriteProfit": profit,
            "favoriteROI": profit / len(eligible) if eligible else None,
            "averageLogLoss": sum(item["logLoss"] for item in group) / len(group),
            "averageBrier": sum(item["brier"] for item in group) / len(group),
        }
    return result


def build_report(connection: sqlite3.Connection) -> dict:
    settled = assemble(_load_quote_rows(connection, settled=True))
    pending_batch = _latest_pending_prematch_batch(connection)
    pending = assemble(_load_quote_rows(
        connection,
        settled=False,
        source_batch_id=pending_batch["batch_id"] if pending_batch else None,
    ))
    eligible = [item for item in settled if item["sportyBetPick"] != "TIE"]
    correct = sum(bool(item["favoriteCorrect"]) for item in eligible)
    favorite_net = sum(float(item["favoriteProfit"]) for item in eligible)
    return {
        "project": "VIRTUAL_FOOTBALL_AUTO",
        "benchmark": "SPORTYBET_1X2_FAVORITE_V1_2",
        "authority": "READ_ONLY_RESEARCH",
        "settledEvents": len(settled),
        "favoriteDecisions": len(eligible),
        "favoriteCorrect": correct,
        "favoriteAccuracy": correct / len(eligible) if eligible else None,
        "favoriteProfit": favorite_net,
        "favoriteROI": favorite_net / len(eligible) if eligible else None,
        "averageLogLoss": sum(item["logLoss"] for item in settled) / len(settled) if settled else None,
        "averageBrier": sum(item["brier"] for item in settled) / len(settled) if settled else None,
        "averageRawOverround": sum(item["rawOverround"] for item in settled) / len(settled) if settled else None,
        "byLeague": grouped(settled, lambda item: item["league"]),
        "byFavoriteOutcome": grouped(settled, lambda item: item["sportyBetPick"]),
        "byFavoriteOdds": grouped(settled, lambda item: odds_band(item["favoriteOdds"])),
        "byFavoriteProbability": grouped(settled, lambda item: probability_band(item["favoriteProbability"])),
        "pendingSourceBatch": pending_batch,
        "pendingEvents": pending,
        "settledEventDetails": settled,
        "mainDatabaseWrites": 0,
    }


def pct(value: float | None) -> str:
    return "unavailable" if value is None else f"{100.0 * value:.2f}%"


def print_groups(title: str, groups: dict[str, dict]) -> None:
    print("-" * 112)
    print(title)
    for key, row in groups.items():
        print(f"{key:14s} N={row['n']:4d} correct={row['correct']:4d} accuracy={pct(row['accuracy']):>8s} "
              f"ROI={pct(row['favoriteROI']):>8s} LL={row['averageLogLoss']:.6f} BR={row['averageBrier']:.6f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show-pending", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    with connect_ro(DB) as connection:
        report = build_report(connection)

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return

    print("=" * 112)
    print("VFA — SPORTYBET PREMATCH 1X2 FAVORITE BENCHMARK")
    print("=" * 112)
    print("Authority                 : READ_ONLY_RESEARCH")
    print("Settled canonical events  :", report["settledEvents"])
    print("Favorite decisions        :", report["favoriteDecisions"])
    print("Favorite correct          :", report["favoriteCorrect"])
    print("Favorite accuracy         :", pct(report["favoriteAccuracy"]))
    print("Favorite flat-stake profit:", f"{report['favoriteProfit']:+.3f} units")
    print("Favorite flat-stake ROI   :", pct(report["favoriteROI"]))
    print("Multiclass log loss       :", f"{report['averageLogLoss']:.6f}" if report["averageLogLoss"] is not None else "unavailable")
    print("Multiclass Brier          :", f"{report['averageBrier']:.6f}" if report["averageBrier"] is not None else "unavailable")
    print("Average raw overround     :", pct(report["averageRawOverround"]))
    print_groups("BY LEAGUE", report["byLeague"])
    print_groups("BY FAVORITE OUTCOME", report["byFavoriteOutcome"])
    print_groups("BY FAVORITE ODDS", report["byFavoriteOdds"])
    print_groups("BY FAVORITE PROBABILITY", report["byFavoriteProbability"])
    print("-" * 112)
    pending_batch = report["pendingSourceBatch"]
    print("Pending source batch      :", pending_batch["batch_id"] if pending_batch else "none")
    print("Pending source file       :", pending_batch["source_filename"] if pending_batch else "none")
    print("Pending prospective events:", len(report["pendingEvents"]))

    if args.show_pending:
        for index, item in enumerate(report["pendingEvents"], 1):
            print(f"{index:3d} {item['kickoffUTC']} {item['league']:8s} "
                  f"{item['homeTeam']}-{item['awayTeam']} PICK={item['sportyBetPick']} "
                  f"P={item['favoriteProbability']:.3f} ODDS={item['favoriteOdds']:.2f}")

    print("Main DB writes            : 0")
    print("STATUS                    : SPORTYBET_1X2_BENCHMARK_PASS")
    print("=" * 112)


if __name__ == "__main__":
    main()
