from __future__ import annotations

import math

from intelligence.core import LIVE_DB, connect_ro, parse_utc, utc_now
from intelligence.v4_shadow_core import ensure_shadow_db, load_phase3_policy


def losses(y, probability):
    p = max(1e-12, min(1-1e-12, float(probability)))
    return -math.log(p if y else 1-p), (p-y)**2


def main():
    load_phase3_policy(); live = connect_ro(LIVE_DB); shadow = ensure_shadow_db()
    settled_now = awaiting = 0
    try:
        if shadow.execute("SELECT COUNT(*) FROM v4_predictions WHERE action<>'PASS'").fetchone()[0]:
            raise RuntimeError("V4 PASS-only firewall violated")
        pending = shadow.execute("SELECT * FROM v4_predictions WHERE settled=0 ORDER BY prediction_id").fetchall()
        ready = []
        for prediction in pending:
            result = live.execute("""
                SELECT ro.home_goals,ro.away_goals,ro.observed_at_utc,vr.verified_at_utc
                FROM verified_results vr JOIN result_observations ro
                  ON ro.result_observation_id=vr.result_observation_id WHERE vr.event_id=?
            """, (prediction["event_id"],)).fetchone()
            if result is None:
                awaiting += 1; continue
            available = max(parse_utc(result["observed_at_utc"]), parse_utc(result["verified_at_utc"]))
            if available <= parse_utc(prediction["information_cutoff_utc"]):
                raise RuntimeError(f"V4 RESULT-TIMING FIREWALL VIOLATION: {prediction['event_id']}")
            ready.append((prediction,result))
        if ready:
            settled_at = utc_now(); shadow.execute("BEGIN IMMEDIATE")
            for prediction, result in ready:
                hg, ag = int(result["home_goals"]), int(result["away_goals"])
                total = hg+ag; y = int(total > 1.5)
                model_ll, model_br = losses(y,prediction["model_o15"])
                source_ll, source_br = losses(y,prediction["source_o15"])
                candidate_win = y if prediction["candidate_outcome"] == "O1.5" else 1-y
                profit = float(prediction["candidate_odds"])-1 if candidate_win else -1.0
                shadow.execute("""
                    UPDATE v4_predictions SET settled=1,total_goals=?,o15_correct=?,model_log_loss=?,
                      source_log_loss=?,model_brier=?,source_brier=?,candidate_profit_at_1u=?,settled_at_utc=?
                    WHERE prediction_id=? AND settled=0
                """, (total,y,model_ll,source_ll,model_br,source_br,profit,settled_at,prediction["prediction_id"]))
                shadow.execute("""
                    INSERT INTO v4_settlement_audit(prediction_id,event_id,settled_at_utc,home_goals,
                      away_goals,result_source) VALUES(?,?,?,?,?,?)
                """, (prediction["prediction_id"],prediction["event_id"],settled_at,hg,ag,
                      "MAIN_DB_VERIFIED_RESULT_READ_ONLY"))
                settled_now += 1
            shadow.commit()
        if shadow.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or shadow.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("V4 shadow integrity failure")
    except Exception:
        if shadow.in_transaction: shadow.rollback()
        raise
    finally:
        live.close(); shadow.close()
    print("="*104); print("VFA V4 PHASE 3 — SHADOW SETTLEMENT"); print("="*104)
    print("Settled now        :", settled_now); print("Awaiting results   :", awaiting)
    print("Temporal violations: 0"); print("Main DB writes     : 0"); print("Decision authority : PASS_ONLY")
    print("STATUS             :", "V4_SETTLEMENTS_UPDATED" if settled_now else "NO_NEW_V4_RESULTS"); print("="*104)


if __name__ == "__main__":
    main()
