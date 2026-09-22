from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from intelligence.core import (
    LIVE_DB,
    ROOT,
    STACK_MODEL,
    batch_prediction_targets,
    canonical_json,
    dynamic_historical_features,
    ensure_shadow_db,
    latest_eligible_source_batch,
    load_stack_model,
    manual_logistic_probability,
    parse_utc,
    sha256_file,
    sha256_text,
    tier_from_confidence,
    utc_now,
)

REPORT_DIR = ROOT / "intelligence" / "reports"


def normalized_1x2(t):
    vals = [float(t["p_1x2_home"]), float(t["p_1x2_draw"]), float(t["p_1x2_away"])]
    s = sum(vals)
    if s <= 0:
        raise RuntimeError("Invalid 1X2 probabilities")
    return [v / s for v in vals]


def add_market(c, pid, market, role, outcome, p, compare=None, support=None, tier=None):
    edge = None if compare is None else float(p) - float(compare)
    c.execute(
        """
        INSERT INTO intelligence_market_predictions(
            prediction_id,market,model_role,outcome,probability,
            comparison_probability,edge_vs_comparison,support,tier
        ) VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (pid, market, role, outcome, float(p), compare, edge, support, tier),
    )


def main():
    ap = argparse.ArgumentParser(description="Create leakage-safe VFA Intelligence shadow predictions.")
    ap.add_argument("--latest", action="store_true", help="Use latest committed prematch source batch")
    ap.add_argument("--source-file", help="Use exact imported prematch source filename")
    args = ap.parse_args()

    if not args.latest and not args.source_file:
        ap.error("Use --latest or --source-file")

    model = load_stack_model()
    if model.get("authorization") != "SHADOW_ONLY":
        raise RuntimeError("Intelligence model authorization is not SHADOW_ONLY")

    batch = latest_eligible_source_batch(args.source_file)
    if not batch:
        raise RuntimeError("No matching committed prematch batch found")

    now = datetime.now(timezone.utc)
    targets = batch_prediction_targets(batch["batch_id"], now=now)
    if not targets:
        print("No still-prekickoff, result-unknown fixtures in selected source batch.")
        print("Main DB writes: 0")
        return

    dynamic_historical_features(targets, model["marketAlphas"])

    required_common = [
        "p_1x2_home", "p_1x2_draw", "p_1x2_away",
        "p_o05", "p_o15", "p_u15", "p_o25", "p_u25",
        "p_o35", "p_u35", "p_o45",
    ]

    shadow = ensure_shadow_db()
    model_sha = sha256_file(STACK_MODEL)
    created = utc_now()
    created_dt = parse_utc(created)
    report_events = []
    inserted = skipped = 0

    try:
        shadow.execute("BEGIN IMMEDIATE")
        shadow.execute(
            "INSERT OR REPLACE INTO intelligence_metadata(key,value) VALUES('model_version',?)",
            (model["modelVersion"],),
        )
        shadow.execute(
            "INSERT OR REPLACE INTO intelligence_metadata(key,value) VALUES('model_sha256',?)",
            (model_sha,),
        )
        shadow.execute(
            "INSERT OR REPLACE INTO intelligence_metadata(key,value) VALUES('authorization','SHADOW_ONLY')"
        )

        for t in targets:
            if any(k not in t for k in required_common):
                skipped += 1
                continue
            if created_dt >= parse_utc(t["kickoff_utc"]):
                skipped += 1
                continue

            pred_uuid = "VFA_INTELLIGENCE::" + sha256_text(
                "\x1f".join([t["event_id"], t["freeze_id"], model["modelVersion"]])
            )[:32]

            existing = shadow.execute(
                """
                SELECT prediction_id FROM intelligence_predictions
                WHERE event_id=? AND freeze_id=? AND model_version=?
                """,
                (t["event_id"], t["freeze_id"], model["modelVersion"]),
            ).fetchone()
            if existing:
                skipped += 1
                continue

            cur = shadow.execute(
                """
                INSERT INTO intelligence_predictions(
                    prediction_uuid,created_at_utc,event_id,freeze_id,source_batch_id,
                    league,kickoff_utc,home_team,away_team,model_version,model_sha256,
                    result_known_at_prediction,authorization
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    pred_uuid, created, t["event_id"], t["freeze_id"], t["source_batch_id"],
                    t["league"], t["kickoff_utc"], t["home"], t["away"],
                    model["modelVersion"], model_sha, 0, "SHADOW_ONLY",
                ),
            )
            pid = cur.lastrowid

            ph, pd, pa = normalized_1x2(t)
            add_market(shadow, pid, "1X2", "CHAMPION_BOOKMAKER", "HOME", ph)
            add_market(shadow, pid, "1X2", "CHAMPION_BOOKMAKER", "DRAW", pd)
            add_market(shadow, pid, "1X2", "CHAMPION_BOOKMAKER", "AWAY", pa)

            # Bookmaker champions.
            add_market(shadow, pid, "O1.5", "CHAMPION_BOOKMAKER", "OVER_1.5", t["p_o15"])
            add_market(shadow, pid, "O2.5", "CHAMPION_BOOKMAKER", "OVER_2.5", t["p_o25"])
            add_market(shadow, pid, "O3.5", "CHAMPION_BOOKMAKER", "OVER_3.5", t["p_o35"])

            # V1 stack challengers, only where the validation report retained them.
            stack_values = {}
            for market in ("O1.5", "O2.5"):
                spec = model.get("stackModels", {}).get(market)
                if not spec:
                    continue
                p_stack = manual_logistic_probability(spec, t)
                stack_values[market] = p_stack
                book_p = t["p_o15"] if market == "O1.5" else t["p_o25"]
                add_market(
                    shadow, pid, market, "CHALLENGER_ODDS_HISTORY_STACK",
                    "OVER_1.5" if market == "O1.5" else "OVER_2.5",
                    p_stack, compare=book_p, support=int(t["hist_pair_n"]),
                )

            # Historical GG/NG research probability. No bookmaker GG odds are invented.
            p_gg = float(t["p_hist_gg"])
            gg_outcome = "GG" if p_gg >= 0.5 else "NG"
            gg_conf = max(p_gg, 1.0 - p_gg)
            add_market(
                shadow, pid, "GG", "CHALLENGER_HISTORICAL_IDENTITY",
                gg_outcome, gg_conf, compare=None, support=int(t["hist_pair_n"]),
                tier=tier_from_confidence(gg_conf),
            )

            # New consensus challenger: O1.5 vs U3.5 using the weaker of
            # bookmaker and historical confidence, with a >=100 pair-support gate.
            hist_o15 = float(t["p_hist_o15"])
            hist_u35 = 1.0 - float(t["p_hist_o35"])
            book_o15 = float(t["p_o15"])
            book_u35 = float(t["p_u35"])
            c_o15 = min(hist_o15, book_o15)
            c_u35 = min(hist_u35, book_u35)
            if c_o15 >= c_u35:
                direction, consensus, hconf, bconf = "OVER_1.5", c_o15, hist_o15, book_o15
            else:
                direction, consensus, hconf, bconf = "UNDER_3.5", c_u35, hist_u35, book_u35
            tier = tier_from_confidence(consensus) if int(t["hist_pair_n"]) >= 100 else None
            if tier is None:
                direction = None
            shadow.execute(
                """
                INSERT INTO intelligence_consensus(
                    prediction_id,selected_direction,consensus_confidence,
                    historical_confidence,bookmaker_confidence,pair_support,tier
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (pid, direction, consensus, hconf, bconf, int(t["hist_pair_n"]), tier),
            )

            report_events.append({
                "eventId": t["event_id"],
                "league": t["league"],
                "kickoffUtc": t["kickoff_utc"],
                "home": t["home"],
                "away": t["away"],
                "roundSize": int(t["round_size"]),
                "o25RoundRank": int(t["o25_rank"]),
                "historicalPairSupport": int(t["hist_pair_n"]),
                "bookmaker": {
                    "1X2": {"home": ph, "draw": pd, "away": pa},
                    "O1.5": float(t["p_o15"]),
                    "O2.5": float(t["p_o25"]),
                    "O3.5": float(t["p_o35"]),
                    "U3.5": float(t["p_u35"]),
                },
                "historicalIdentity": {
                    "O1.5": float(t["p_hist_o15"]),
                    "O2.5": float(t["p_hist_o25"]),
                    "O3.5": float(t["p_hist_o35"]),
                    "GG": float(t["p_hist_gg"]),
                },
                "stackChallenger": stack_values,
                "consensus": {
                    "direction": direction,
                    "confidence": consensus,
                    "tier": tier,
                    "historicalConfidence": hconf,
                    "bookmakerConfidence": bconf,
                },
                "phase2Observer": {
                    "rank2": bool(int(t["round_size"]) >= 9 and int(t["o25_rank"]) == 2),
                    "note": "OBSERVATION_ONLY_DOES_NOT_WRITE_PHASE2_AUDIT",
                },
            })
            inserted += 1

        shadow.commit()
    except Exception:
        shadow.rollback()
        raise
    finally:
        shadow.close()

    report = {
        "reportVersion": "VFA_INTELLIGENCE_PREDICTION_MATRIX_V1",
        "createdAtUtc": created,
        "sourceBatch": batch,
        "modelVersion": model["modelVersion"],
        "modelSha256": model_sha,
        "authorization": "SHADOW_ONLY",
        "phase2Changed": False,
        "mainDatabaseWrites": 0,
        "insertedPredictions": inserted,
        "skipped": skipped,
        "events": report_events,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = created.replace(":", "-").replace(".", "-")
    out = REPORT_DIR / f"prediction_matrix_v1_{stamp}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (REPORT_DIR / "latest_prediction_matrix_v1.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print("=" * 118)
    print("VFA INTELLIGENCE — PREDICTION MATRIX V1")
    print("=" * 118)
    print("Source file       :", batch["source_filename"])
    print("Eligible targets  :", len(targets))
    print("Inserted          :", inserted)
    print("Skipped           :", skipped)
    print("Authorization     : SHADOW_ONLY")
    print("Main DB writes    : 0")
    print("Phase-2 changed   : NO")
    print("-" * 118)
    for e in report_events:
        c = e["consensus"]
        consensus_text = "PASS" if not c["direction"] else f"{c['direction']} {c['tier']} {c['confidence']:.3f}"
        stack25 = e["stackChallenger"].get("O2.5")
        stack25_text = "-" if stack25 is None else f"{stack25:.3f}"
        print(
            f"{e['league']:9} {e['home']}-{e['away']:7} "
            f"KO={e['kickoffUtc']} "
            f"BOOK_O25={e['bookmaker']['O2.5']:.3f} STACK_O25={stack25_text} "
            f"CONSENSUS={consensus_text}"
        )
    print("-" * 118)
    print("Report            :", out.relative_to(ROOT))
    print("STATUS            : INTELLIGENCE_SHADOW_PREDICTIONS_FROZEN")
    print("=" * 118)


if __name__ == "__main__":
    main()
