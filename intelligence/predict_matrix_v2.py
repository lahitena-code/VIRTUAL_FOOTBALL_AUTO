from __future__ import annotations

import sys
from pathlib import Path
ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

import argparse
import json
from datetime import datetime, timezone
from intelligence.core import (
    ROOT,
    batch_prediction_targets,
    latest_eligible_source_batch,
    load_stack_model,
    sha256_text,
    canonical_json,
    utc_now,
)
from intelligence.v2_core import (
    HistoricalScoreEngine,
    V2_MODEL,
    V2_SHADOW_DB,
    blended_constraint_targets,
    bookmaker_market_probs,
    bookmaker_odds,
    ensure_v2_shadow_db,
    evidence_state_digest,
    load_v2_policy,
    market_probabilities_from_grid,
    maxent_calibrate,
    top_correct_scores,
    uncertainty_and_meta,
)

REPORT_DIR = ROOT / "intelligence" / "v2_reports"


def main():
    ap = argparse.ArgumentParser(description="Freeze VFA Intelligence V2 shadow predictions before kickoff.")
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--source-file")
    args = ap.parse_args()
    if not args.latest and not args.source_file:
        ap.error("Use --latest or --source-file")

    policy = load_v2_policy()
    if policy["authorization"] != "SHADOW_ONLY" or policy["phase2Changed"] is not False:
        raise RuntimeError("Unsafe V2 policy authorization")

    batch = latest_eligible_source_batch(args.source_file)
    if not batch:
        raise RuntimeError("No matching committed prematch batch found")

    created = utc_now()
    created_dt = datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone(timezone.utc)
    targets = batch_prediction_targets(batch["batch_id"], now=created_dt)
    if not targets:
        print("No still-prekickoff, result-unknown fixtures in selected source batch.")
        print("Main DB writes: 0")
        return

    engine = HistoricalScoreEngine(policy)
    stack_model = load_stack_model()
    shadow = ensure_v2_shadow_db()
    report_events = []
    inserted = skipped = 0

    try:
        shadow.execute("BEGIN IMMEDIATE")
        shadow.execute("INSERT OR REPLACE INTO v2_metadata(key,value) VALUES('model_version',?)", (policy["modelVersion"],))
        shadow.execute("INSERT OR REPLACE INTO v2_metadata(key,value) VALUES('model_sha256',?)", (policy["modelSha256"],))
        shadow.execute("INSERT OR REPLACE INTO v2_metadata(key,value) VALUES('authorization','SHADOW_ONLY')")
        shadow.execute("INSERT OR REPLACE INTO v2_metadata(key,value) VALUES('phase2_changed','NO')")

        for t in targets:
            if created_dt >= datetime.fromisoformat(t["kickoff_utc"].replace("Z", "+00:00")):
                skipped += 1
                continue
            existing = shadow.execute(
                "SELECT prediction_id FROM v2_predictions WHERE event_id=? AND freeze_id=? AND model_version=?",
                (t["event_id"], t["freeze_id"], policy["modelVersion"]),
            ).fetchone()
            if existing:
                skipped += 1
                continue

            cutoff_ms = int(created_dt.timestamp() * 1000)
            prior, evidence = engine.score_prior(t["league"], t["home"], t["away"], cutoff_ms)
            prior_markets = market_probabilities_from_grid(prior)
            identity, identity_support = engine.identity_market_probabilities(
                t["league"], t["home"], t["away"], stack_model["marketAlphas"], cutoff_ms
            )
            t["p_hist_o15"] = identity["O1.5"]
            t["p_hist_o25"] = identity["O2.5"]
            t["p_hist_o35"] = identity["O3.5"]
            t["p_hist_gg"] = identity["GG"]
            t["hist_pair_n"] = int(identity_support["pair_n"])
            t["hist_home_n"] = int(identity_support["home_n"])
            t["hist_away_n"] = int(identity_support["away_n"])

            constraint_targets, book, hist = blended_constraint_targets(t, prior, policy, stack_model)
            final_grid, residual = maxent_calibrate(prior, constraint_targets, policy)
            probs = market_probabilities_from_grid(final_grid)
            odds = bookmaker_odds(t)
            meta = uncertainty_and_meta(t, final_grid, evidence, policy)
            digest = evidence_state_digest(t, prior, evidence, final_grid, meta)

            pred_uuid = "VFA_INTELLIGENCE_V2::" + sha256_text(
                "\x1f".join([t["event_id"], t["freeze_id"], policy["modelVersion"]])
            )[:32]
            cur = shadow.execute(
                """
                INSERT INTO v2_predictions(
                    prediction_uuid,created_at_utc,information_cutoff_utc,event_id,freeze_id,source_batch_id,
                    league,kickoff_utc,home_team,away_team,model_version,model_sha256,evidence_state_sha256,
                    result_known_at_prediction,authorization
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    pred_uuid, created, created, t["event_id"], t["freeze_id"], t["source_batch_id"],
                    t["league"], t["kickoff_utc"], t["home"], t["away"], policy["modelVersion"],
                    policy["modelSha256"], digest, 0, "SHADOW_ONLY",
                ),
            )
            pid = cur.lastrowid

            market_keys = ["HOME", "DRAW", "AWAY", "GG", "NG"] + [f"{side}{x}.5" for x in range(10) for side in ("O", "U")]
            for key in market_keys:
                p = float(probs[key])
                bp = book.get(key)
                od = odds.get(key)
                ev = p * od - 1.0 if od else None
                if key in ("HOME", "DRAW", "AWAY"):
                    market = "1X2"
                elif key in ("GG", "NG"):
                    market = "GGNG"
                else:
                    market = key[1:]
                shadow.execute(
                    """
                    INSERT INTO v2_market_predictions(
                        prediction_id,market,outcome,probability,bookmaker_probability,odds_decimal,expected_value
                    ) VALUES(?,?,?,?,?,?,?)
                    """,
                    (pid, market, key, p, bp, od, ev),
                )

            for idx, p in enumerate(final_grid):
                hg, ag = divmod(idx, 11)
                shadow.execute(
                    "INSERT INTO v2_score_cells(prediction_id,home_goals,away_goals,probability) VALUES(?,?,?,?)",
                    (pid, hg, ag, float(p)),
                )

            regime = evidence["regime"]
            shadow.execute(
                """
                INSERT INTO v2_regime(
                    prediction_id,regime_state,regime_score,js_divergence,max_rate_shift,mean_goal_shift,recent_n,reference_n
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (pid, regime.state, regime.score, regime.js, regime.max_rate_shift, regime.mean_goal_shift, regime.recent_n, regime.reference_n),
            )

            sel = meta["selection"]
            shadow.execute(
                """
                INSERT INTO v2_decisions(
                    prediction_id,action,selected_market,selection_source,selected_probability,selected_lower_probability,
                    selected_odds,selected_expected_value,uncertainty_index,uncertainty_margin,pair_support,
                    max_book_model_disagreement
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    pid, "PLAY" if sel else "PASS", sel["market"] if sel else None,
                    sel.get("source") if sel else None, sel["probability"] if sel else None, sel["lowerProbability"] if sel else None,
                    sel["odds"] if sel else None, sel["expectedValue"] if sel else None,
                    meta["uncertaintyIndex"], meta["uncertaintyMargin"], int(meta["pairSupport"]),
                    meta["maxBookModelDisagreement"],
                ),
            )

            report_events.append({
                "eventId": t["event_id"], "freezeId": t["freeze_id"], "league": t["league"],
                "kickoffUtc": t["kickoff_utc"], "home": t["home"], "away": t["away"],
                "evidenceStateSha256": digest,
                "historicalSupport": {
                    "pair": int(evidence["rawPairN"]), "home": int(evidence["rawHomeN"]),
                    "away": int(evidence["rawAwayN"]), "league": int(evidence["rawLeagueN"]),
                },
                "regime": {
                    "state": regime.state, "score": regime.score, "js": regime.js,
                    "maxRateShift": regime.max_rate_shift, "meanGoalShift": regime.mean_goal_shift,
                },
                "maxEntResidual": residual,
                "bookmaker": book,
                "historicalPrior": hist,
                "scoreModel": probs,
                "topCorrectScores": top_correct_scores(final_grid, 8),
                "decision": meta,
                "phase2Observer": {"changed": False, "note": "V2_SHADOW_ONLY"},
            })
            inserted += 1

        shadow.commit()
    except Exception:
        shadow.rollback()
        raise
    finally:
        shadow.close()

    report = {
        "reportVersion": "VFA_INTELLIGENCE_PREDICTION_MATRIX_V2",
        "createdAtUtc": created,
        "sourceBatch": batch,
        "modelVersion": policy["modelVersion"],
        "modelSha256": policy["modelSha256"],
        "authorization": "SHADOW_ONLY",
        "phase2Changed": False,
        "mainDatabaseWrites": 0,
        "insertedPredictions": inserted,
        "skipped": skipped,
        "events": report_events,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = created.replace(":", "-").replace(".", "-")
    out = REPORT_DIR / f"prediction_matrix_v2_{stamp}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (REPORT_DIR / "latest_prediction_matrix_v2.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("=" * 124)
    print("VFA INTELLIGENCE — PREDICTION MATRIX V2 (FULL SCORE + REGIME + META-SELECTOR)")
    print("=" * 124)
    print("Source file       :", batch["source_filename"])
    print("Eligible targets  :", len(targets))
    print("Inserted          :", inserted)
    print("Skipped           :", skipped)
    print("Authorization     : SHADOW_ONLY")
    print("Main DB writes    : 0")
    print("Phase-2 changed   : NO")
    print("-" * 124)
    for e in report_events:
        d = e["decision"]
        s = d["selection"]
        choice = "PASS" if not s else f"PLAY {s['market']} [{s['source']}] @{s['odds']:.2f} P={s['probability']:.3f} LCB={s['lowerProbability']:.3f} EV={s['expectedValue']:+.3f}"
        print(
            f"{e['league']:9} {e['home']}-{e['away']:7} "
            f"REGIME={e['regime']['state']}({e['regime']['score']:.2f}) "
            f"UNC={d['uncertaintyIndex']:.2f} PAIR_N={e['historicalSupport']['pair']:4d}  {choice}"
        )
    print("-" * 124)
    print("Report            :", out.relative_to(ROOT))
    print("STATUS            : V2_SHADOW_PREDICTIONS_FROZEN")
    print("=" * 124)


if __name__ == "__main__":
    main()
