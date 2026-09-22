from __future__ import annotations

import sqlite3
from collections import defaultdict

from intelligence.v4_shadow_core import MODEL_VERSION, SHADOW_DB, load_phase3_policy


def summary(rows):
    if not rows: return None
    n=len(rows)
    return {"n":n, "model_ll":sum(r["model_log_loss"] for r in rows)/n,
            "source_ll":sum(r["source_log_loss"] for r in rows)/n,
            "model_br":sum(r["model_brier"] for r in rows)/n,
            "source_br":sum(r["source_brier"] for r in rows)/n}


def main():
    policy=load_phase3_policy(); gate=policy["developmentRules"]["phase3ProspectiveShadow"]
    if not SHADOW_DB.exists():
        print("V4 Phase 3 shadow database has not been initialized.\nSTATUS: V4_PHASE3_NOT_INITIALIZED"); return
    c=sqlite3.connect(f"file:{SHADOW_DB}?mode=ro",uri=True); c.row_factory=sqlite3.Row
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or c.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("V4 shadow integrity failure")
        unauthorized=c.execute("SELECT COUNT(*) FROM v4_predictions WHERE action<>'PASS'").fetchone()[0]
        if unauthorized: raise RuntimeError("V4 PASS-only firewall violated")
        runs=c.execute("SELECT COUNT(*) FROM v4_runs").fetchone()[0]
        predictions=c.execute("SELECT COUNT(*) FROM v4_predictions").fetchone()[0]
        rows=c.execute("SELECT * FROM v4_predictions WHERE settled=1 ORDER BY information_cutoff_utc,event_id").fetchall()
        overall=summary(rows); grouped=defaultdict(list); leagues=defaultdict(list)
        for row in rows: grouped[row["source_batch_id"]].append(row); leagues[row["league"]].append(row)
        complete=c.execute("""SELECT source_batch_id FROM v4_predictions GROUP BY source_batch_id
          HAVING COUNT(*)=SUM(settled) ORDER BY MIN(information_cutoff_utc),source_batch_id""").fetchall()
        records=[]
        for item in complete[:12]:
            score=summary(grouped[item["source_batch_id"]])
            gain=score["source_ll"]-score["model_ll"]
            records.append("W" if gain>1e-12 else "L" if gain< -1e-12 else "T")
        wins,losses,ties=records.count("W"),records.count("L"),records.count("T")
        italy_spain=sum(1 for row in rows if row["league"] in ("Italy","Spain"))
        ll_gain=(overall["source_ll"]-overall["model_ll"]) if overall else None
        br_gain=(overall["source_br"]-overall["model_br"]) if overall else None
        candidate=[row for row in rows if row["candidate_ev"]>0]
        roi=sum(row["candidate_profit_at_1u"] for row in candidate)/len(candidate) if candidate else None
        minimums=(len(complete)>=gate["minimumFutureBatches"] and len(rows)>=gate["minimumFutureSettledEvents"]
                  and italy_spain>=gate["minimumItalySpainEvents"])
        performance=(ll_gain is not None and ll_gain>0 and br_gain is not None and br_gain>0
                     and len(records)==12 and wins>=gate["minimumWinningBatches"])
        print("="*120); print("VFA V4 PHASE 3 — PROSPECTIVE SHADOW STATUS"); print("="*120)
        print("Model version              :",MODEL_VERSION); print("Authorization              : SHADOW_ONLY")
        print("Decision authority         : PASS_ONLY"); print("Runs / predictions         :",runs,"/",predictions)
        print("Settled / pending          :",len(rows),"/",predictions-len(rows)); print("Complete settled batches   :",len(complete))
        print("Italy + Spain settled      :",italy_spain); print("Unauthorized PLAY decisions:",unauthorized); print("-"*120)
        if overall:
            print(f"O1.5 N={overall['n']} V4_LL={overall['model_ll']:.6f} SOURCE_LL={overall['source_ll']:.6f} LL_GAIN={ll_gain:+.6f}")
            print(f"O1.5 N={overall['n']} V4_BR={overall['model_br']:.6f} SOURCE_BR={overall['source_br']:.6f} BR_GAIN={br_gain:+.6f}")
        else: print("No settled future V4 predictions.")
        print(f"Locked first-12 record     : {wins}W/{losses}L/{ties}T ({len(records)}/12 complete)")
        print("League gains:")
        for league in sorted(leagues):
            value=summary(leagues[league]); print(f"  {league:<9} N={value['n']:4d} LL_GAIN={value['source_ll']-value['model_ll']:+.6f} BR_GAIN={value['source_br']-value['model_br']:+.6f}")
        print("-"*120); print("POSITIVE-EV CANDIDATES — OBSERVATION ONLY")
        print("Settled candidates         :",len(candidate)); print("Realized ROI               :","unavailable" if roi is None else f"{roi:+.4f}")
        print("-"*120); print("FUTURE RESEARCH GATE — AUTOMATIC PROMOTION DISABLED")
        print(f"Complete batches           : {len(complete)}/{gate['minimumFutureBatches']}")
        print(f"Settled events             : {len(rows)}/{gate['minimumFutureSettledEvents']}")
        print(f"Italy + Spain events       : {italy_spain}/{gate['minimumItalySpainEvents']}")
        print(f"First-12 batch wins        : {wins}/{gate['minimumWinningBatches']} required")
        print("Probability scores positive:","YES" if performance else "NOT YET")
        print("Minimum evidence reached   :","YES" if minimums else "NOT YET")
        print("Production ready           : NO"); print("Automatic staking          : NO")
        print("Main DB writes             : 0"); print("STATUS                     :", "V4_PHASE3_EVIDENCE_ACCUMULATING" if rows else "V4_PHASE3_WAITING_FOR_FUTURE_BATCHES")
        print("="*120)
    finally: c.close()


if __name__ == "__main__":
    main()
