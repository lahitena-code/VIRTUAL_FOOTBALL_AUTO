from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

from intelligence.core import SHADOW_DB, STACK_MODEL, ensure_shadow_db, load_stack_model, sha256_file


def main():
    model = load_stack_model()
    c = ensure_shadow_db()
    try:
        pred = c.execute("SELECT COUNT(*) FROM intelligence_predictions").fetchone()[0]
        settled = c.execute("SELECT COUNT(*) FROM intelligence_predictions WHERE settled=1").fetchone()[0]
        print("=" * 100)
        print("VFA INTELLIGENCE LAB — STATUS")
        print("=" * 100)
        print("Model version        :", model["modelVersion"])
        print("Model SHA256         :", sha256_file(STACK_MODEL))
        print("Authorization        : SHADOW_ONLY")
        print("Predictions          :", pred)
        print("Settled              :", settled)
        print("Unsettled            :", pred - settled)
        print("Phase-2 modified     : NO")
        print("Main DB writes       : 0")

        print("-" * 100)
        print("BINARY MARKET PERFORMANCE")
        rows = c.execute(
            """
            SELECT market,model_role,COUNT(*) n,AVG(log_loss) ll,AVG(brier) br,AVG(correct) hit
            FROM intelligence_market_predictions
            WHERE correct IS NOT NULL AND market<>'1X2'
            GROUP BY market,model_role
            ORDER BY market,model_role
            """
        ).fetchall()
        for r in rows:
            print(
                f"{r['market']:6} {r['model_role']:34} "
                f"N={r['n']:4} hit={r['hit']:.3f} LL={r['ll']:.4f} Brier={r['br']:.4f}"
            )

        print("-" * 100)
        print("CONSENSUS PERFORMANCE")
        for r in c.execute(
            """
            SELECT COALESCE(tier,'PASS') tier,COUNT(*) n,
                   SUM(CASE WHEN selected_correct=1 THEN 1 ELSE 0 END) wins,
                   SUM(CASE WHEN selected_correct=0 THEN 1 ELSE 0 END) losses,
                   AVG(consensus_confidence) confidence
            FROM intelligence_consensus
            WHERE selected_correct IS NOT NULL
            GROUP BY COALESCE(tier,'PASS')
            ORDER BY tier
            """
        ):
            hit = r["wins"] / (r["wins"] + r["losses"]) if (r["wins"] + r["losses"]) else 0
            print(
                f"Tier={r['tier']} N={r['n']} W={r['wins']} L={r['losses']} "
                f"hit={hit:.3f} meanConf={r['confidence']:.3f}"
            )
        print("=" * 100)
    finally:
        c.close()


if __name__ == "__main__":
    main()
