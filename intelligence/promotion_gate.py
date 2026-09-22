from __future__ import annotations

from collections import defaultdict

from intelligence.core import ensure_shadow_db

MIN_SETTLED = 500
MIN_LEAGUES = 4


def main():
    c = ensure_shadow_db()
    try:
        settled = int(c.execute("SELECT COUNT(*) FROM intelligence_predictions WHERE settled=1").fetchone()[0])
        print("=" * 108)
        print("VFA INTELLIGENCE — CHALLENGER PROMOTION GATE (ADVISORY ONLY)")
        print("=" * 108)
        print("Prospective shadow settled :", settled)
        print("Minimum before review      :", MIN_SETTLED)
        print("Automatic promotion        : NO")
        print("Phase-2 modification       : NO")
        print("-" * 108)

        any_eligible = False
        for market in ("O1.5", "O2.5"):
            roles = c.execute(
                """
                SELECT mp.model_role,COUNT(*) n,AVG(mp.log_loss) ll,AVG(mp.brier) br
                FROM intelligence_market_predictions mp
                JOIN intelligence_predictions p ON p.prediction_id=mp.prediction_id
                WHERE p.settled=1 AND mp.market=? AND mp.correct IS NOT NULL
                  AND mp.model_role IN ('CHAMPION_BOOKMAKER','CHALLENGER_ODDS_HISTORY_STACK')
                GROUP BY mp.model_role
                """,
                (market,),
            ).fetchall()
            stats = {r["model_role"]: dict(r) for r in roles}
            champ = stats.get("CHAMPION_BOOKMAKER")
            chall = stats.get("CHALLENGER_ODDS_HISTORY_STACK")
            if not champ or not chall:
                print(f"{market:6} : INSUFFICIENT SHADOW COMPARISON")
                continue

            league_rows = c.execute(
                """
                SELECT p.league,mp.model_role,COUNT(*) n,AVG(mp.log_loss) ll,AVG(mp.brier) br
                FROM intelligence_market_predictions mp
                JOIN intelligence_predictions p ON p.prediction_id=mp.prediction_id
                WHERE p.settled=1 AND mp.market=? AND mp.correct IS NOT NULL
                  AND mp.model_role IN ('CHAMPION_BOOKMAKER','CHALLENGER_ODDS_HISTORY_STACK')
                GROUP BY p.league,mp.model_role
                """,
                (market,),
            ).fetchall()
            per = defaultdict(dict)
            for r in league_rows:
                per[r["league"]][r["model_role"]] = r
            improving_leagues = 0
            for league, d in per.items():
                a = d.get("CHAMPION_BOOKMAKER")
                b = d.get("CHALLENGER_ODDS_HISTORY_STACK")
                if a and b and b["ll"] < a["ll"] and b["br"] < a["br"]:
                    improving_leagues += 1

            overall_better = chall["ll"] < champ["ll"] and chall["br"] < champ["br"]
            enough = min(int(champ["n"]), int(chall["n"])) >= MIN_SETTLED
            eligible = enough and overall_better and improving_leagues >= MIN_LEAGUES
            any_eligible = any_eligible or eligible
            print(
                f"{market:6} N={min(int(champ['n']),int(chall['n'])):4d} "
                f"champLL={champ['ll']:.5f} challLL={chall['ll']:.5f} "
                f"champBr={champ['br']:.5f} challBr={chall['br']:.5f} "
                f"betterLeagues={improving_leagues}/5 "
                f"REVIEW_ELIGIBLE={'YES' if eligible else 'NO'}"
            )

        print("-" * 108)
        print("Gate interpretation        : eligibility only; a new immutable model version and explicit review are still required")
        print("Production authorization   : NO")
        print("STATUS                     :", "MANUAL_REVIEW_ALLOWED" if any_eligible else "KEEP_CHAMPION")
        print("=" * 108)
    finally:
        c.close()


if __name__ == "__main__":
    main()
