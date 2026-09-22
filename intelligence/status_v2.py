from __future__ import annotations

import sys
from pathlib import Path
ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

import math
from collections import defaultdict

from intelligence.v2_core import ensure_v2_shadow_db, load_v2_policy


def main():
    p = load_v2_policy()
    c = ensure_v2_shadow_db()
    try:
        total = c.execute("SELECT COUNT(*) FROM v2_predictions").fetchone()[0]
        settled = c.execute("SELECT COUNT(*) FROM v2_predictions WHERE settled=1").fetchone()[0]
        plays = c.execute("SELECT COUNT(*) FROM v2_decisions WHERE action='PLAY'").fetchone()[0]
        settled_plays = c.execute(
            "SELECT COUNT(*),COALESCE(SUM(selected_correct),0) FROM v2_decisions d JOIN v2_predictions p ON p.prediction_id=d.prediction_id WHERE p.settled=1 AND d.action='PLAY' AND d.selected_correct IS NOT NULL"
        ).fetchone()
        print("="*116)
        print("VFA INTELLIGENCE V2 — STATUS")
        print("="*116)
        print("Model version       :", p["modelVersion"])
        print("Authorization       :", p["authorization"])
        print("Predictions frozen  :", total)
        print("Predictions settled :", settled)
        print("PLAY decisions      :", plays)
        if settled_plays[0]:
            print("Settled PLAYS       :", settled_plays[0])
            print("PLAY hit rate       :", f"{settled_plays[1]/settled_plays[0]:.4f}")
        else:
            print("Settled PLAYS       : 0")
        print("-"*116)
        for market, outcome in (("1.5","O1.5"),("2.5","O2.5"),("3.5","O3.5")):
            rows = c.execute(
                """
                SELECT mp.probability,mp.bookmaker_probability,mp.correct
                FROM v2_market_predictions mp
                JOIN v2_predictions p ON p.prediction_id=mp.prediction_id
                WHERE p.settled=1 AND mp.market=? AND mp.outcome=? AND mp.correct IS NOT NULL
                """,
                (market,outcome),
            ).fetchall()
            if not rows: continue
            ll=br=bll=bbr=0.0; n=0
            for r in rows:
                y=int(r[2]); pm=max(1e-8,min(1-1e-8,float(r[0]))); pb=max(1e-8,min(1-1e-8,float(r[1])))
                ll += -math.log(pm if y else 1-pm); br += (pm-y)**2
                bll += -math.log(pb if y else 1-pb); bbr += (pb-y)**2; n+=1
            print(f"O{market} N={n:4d} V2_LL={ll/n:.5f} BOOK_LL={bll/n:.5f} V2_BR={br/n:.5f} BOOK_BR={bbr/n:.5f}")
        print("-"*116)
        for r in c.execute(
            """
            SELECT rg.regime_state,COUNT(*) n,AVG(d.uncertainty_index) unc,
                   SUM(CASE WHEN d.action='PLAY' THEN 1 ELSE 0 END) plays
            FROM v2_regime rg JOIN v2_decisions d ON d.prediction_id=rg.prediction_id
            GROUP BY rg.regime_state ORDER BY rg.regime_state
            """
        ):
            print(f"Regime {r['regime_state']:12} N={r['n']:4d} avg_unc={r['unc']:.3f} plays={r['plays']}")
        print("Production ready    : NO")
        print("Automatic staking   : NO")
        print("Phase-2 changed     : NO")
        print("STATUS              : V2_SHADOW_MONITORING")
        print("="*116)
    finally:
        c.close()

if __name__ == "__main__": main()
