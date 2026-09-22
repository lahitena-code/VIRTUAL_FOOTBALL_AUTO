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
    policy=load_v2_policy(); cfg=policy["promotion"]; c=ensure_v2_shadow_db()
    try:
        settled=int(c.execute("SELECT COUNT(*) FROM v2_predictions WHERE settled=1").fetchone()[0])
        playrow=c.execute("SELECT COUNT(*),COALESCE(SUM(d.selected_correct),0) FROM v2_decisions d JOIN v2_predictions p ON p.prediction_id=d.prediction_id WHERE p.settled=1 AND d.action='PLAY' AND d.selected_correct IS NOT NULL").fetchone()
        nplays,wins=int(playrow[0]),int(playrow[1])
        leagues=int(c.execute("SELECT COUNT(DISTINCT league) FROM v2_predictions WHERE settled=1").fetchone()[0])
        market_better=[]
        for market,outcome in (("1.5","O1.5"),("2.5","O2.5"),("3.5","O3.5")):
            rows=c.execute("SELECT probability,bookmaker_probability,correct FROM v2_market_predictions mp JOIN v2_predictions p USING(prediction_id) WHERE p.settled=1 AND mp.market=? AND mp.outcome=? AND correct IS NOT NULL",(market,outcome)).fetchall()
            if not rows: continue
            vals=[]
            for model_col in (0,1):
                ll=br=0
                for r in rows:
                    y=int(r[2]); pp=max(1e-8,min(1-1e-8,float(r[model_col]))); ll+=-math.log(pp if y else 1-pp); br+=(pp-y)**2
                vals.append((ll/len(rows),br/len(rows)))
            market_better.append(vals[0][0] < vals[1][0] and vals[0][1] < vals[1][1])
        eligible=(settled>=int(cfg["minimumSettledPredictions"]) and nplays>=int(cfg["minimumPlays"]) and leagues>=int(cfg["minimumLeagues"]) and market_better and all(market_better))
        print("="*112)
        print("VFA INTELLIGENCE V2 — PROMOTION GATE (ADVISORY ONLY)")
        print("="*112)
        print("Settled predictions :",settled,"/",cfg["minimumSettledPredictions"])
        print("Settled PLAYS       :",nplays,"/",cfg["minimumPlays"])
        print("PLAY hit rate       :",f"{wins/nplays:.4f}" if nplays else "-")
        print("Leagues             :",leagues,"/",cfg["minimumLeagues"])
        print("Core totals beat book on LL+Brier:",market_better)
        print("Automatic promotion : NO")
        print("Production staking  : NO")
        print("Phase-2 modification: NO")
        print("STATUS              :", "MANUAL_REVIEW_ALLOWED" if eligible else "KEEP_SHADOW")
        print("="*112)
    finally:c.close()

if __name__ == "__main__": main()
