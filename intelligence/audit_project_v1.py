from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from intelligence.core import HIST_SCORE_DB, LIVE_DB, ROOT, STACK_MODEL, canonical_json, connect_ro, sha256_file, utc_now

OUT = ROOT / "intelligence" / "reports" / "project_intelligence_audit_v1.json"


def count(c, sql: str, params=()):
    return int(c.execute(sql, params).fetchone()[0])


def main():
    live = connect_ro(LIVE_DB)
    hist = connect_ro(HIST_SCORE_DB)
    try:
        live_counts = {
            "fixtures": count(live, "SELECT COUNT(*) FROM fixtures"),
            "verifiedResults": count(live, "SELECT COUNT(*) FROM verified_results"),
            "prematchFreezes": count(live, "SELECT COUNT(*) FROM prematch_freezes"),
            "marketQuotes": count(live, "SELECT COUNT(*) FROM market_quotes"),
            "oddsResultPairs": count(live, "SELECT COUNT(*) FROM odds_result_pairs"),
            "canonicalSettledOddsExamples": count(live, "SELECT COUNT(*) FROM canonical_similarity_freezes cf JOIN verified_results vr ON vr.event_id=cf.event_id"),
            "auditRows": count(live, "SELECT COUNT(*) FROM audit_log"),
        }
        origins = {
            r[0]: int(r[1])
            for r in live.execute(
                """
                SELECT f.origin,COUNT(*)
                FROM verified_results vr JOIN fixtures f ON f.event_id=vr.event_id
                GROUP BY f.origin
                """
            )
        }
        hist_count = count(hist, "SELECT COUNT(*) FROM score_settlements")
        span = hist.execute("SELECT MIN(calendar_date_eat),MAX(calendar_date_eat) FROM score_settlements").fetchone()
        latest_audit = live.execute("SELECT audit_id,code,created_at_utc FROM audit_log ORDER BY audit_id DESC LIMIT 1").fetchone()
    finally:
        live.close()
        hist.close()

    model = json.loads(STACK_MODEL.read_text(encoding="utf-8"))
    report = {
        "reportVersion": "VFA_PROJECT_INTELLIGENCE_AUDIT_V1",
        "createdAtUtc": utc_now(),
        "project": "VIRTUAL_FOOTBALL_AUTO",
        "mainDbReadOnlyDuringAudit": True,
        "phase2Modified": False,
        "historicalOddsReconstructed": False,
        "sourceHashes": {
            "mainDbSha256": sha256_file(LIVE_DB),
            "historicalScoreWarehouseSha256": sha256_file(HIST_SCORE_DB),
            "stackModelArtifactSha256": sha256_file(STACK_MODEL),
        },
        "liveState": {
            "counts": live_counts,
            "verifiedResultsByOrigin": origins,
            "latestAudit": dict(latest_audit) if latest_audit else None,
        },
        "historicalState": {
            "scoreSettlementRows": hist_count,
            "firstDateEat": span[0],
            "lastDateEat": span[1],
        },
        "intelligenceState": {
            "mode": "CHAMPION_CHALLENGER_SHADOW",
            "modelVersion": model["modelVersion"],
            "authorization": model["authorization"],
            "champions": model["championRouting"],
            "stackChallengers": sorted(model.get("stackModels", {}).keys()),
            "consensusPolicy": model["consensusPolicy"],
        },
        "strengths": [
            "Strict project identity and database provenance",
            "Immutable prematch freezes paired only to later verified results",
            "Large validated score-only historical warehouse",
            "Genuine bookmaker source probabilities preserved without reconstructing missing historical odds",
            "Strict-before-kickoff historical identity features",
            "Prospective Phase-2 protocol remains isolated from new research",
            "Champion/challenger routing keeps bookmaker baseline when correction models fail",
        ],
        "gapsAddressedByIntelligenceLab": [
            "Prediction evidence was fragmented across bookmaker baseline, Phase-2 rank research, and historical identity research",
            "No unified pre-kickoff probability matrix existed",
            "No separate shadow database existed for challenger predictions and prospective settlement",
            "No explicit learning/retrain gate or challenger promotion gate existed",
        ],
        "remainingScientificLimits": [
            "The new consensus challenger was designed after inspecting existing prospective evidence and therefore needs fresh prospective confirmation",
            "O1.5/O2.5 stack gains are small and remain shadow-only",
            "GG has no genuine bookmaker core odds in the captured evidence, so it remains historical-identity research only",
            "No model can be assumed to achieve perfect prediction in a stochastic or regime-changing simulator",
        ],
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("VFA project intelligence audit written:", OUT.relative_to(ROOT))
    print("Historical score rows:", hist_count)
    print("Canonical settled genuine-odds examples:", live_counts["canonicalSettledOddsExamples"])
    print("Model authorization: SHADOW_ONLY")
    print("Phase-2 changed: NO")
    print("Main DB writes: 0")


if __name__ == "__main__":
    main()
