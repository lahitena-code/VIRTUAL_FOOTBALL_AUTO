from __future__ import annotations

import math

from intelligence.core import LIVE_DB, connect_ro, ensure_shadow_db, utc_now


def binary_loss(y: int, p: float):
    p = max(1e-6, min(1 - 1e-6, float(p)))
    return -math.log(p if y else 1 - p), (p - y) ** 2


def main():
    live = connect_ro(LIVE_DB)
    shadow = ensure_shadow_db()
    settled = 0
    try:
        rows = shadow.execute(
            "SELECT * FROM intelligence_predictions WHERE settled=0 ORDER BY prediction_id"
        ).fetchall()
        shadow.execute("BEGIN IMMEDIATE")
        for p in rows:
            result = live.execute(
                """
                SELECT ro.home_goals,ro.away_goals
                FROM verified_results vr
                JOIN result_observations ro
                  ON ro.result_observation_id=vr.result_observation_id
                WHERE vr.event_id=?
                """,
                (p["event_id"],),
            ).fetchone()
            if not result:
                continue
            hg, ag = int(result[0]), int(result[1])
            total = hg + ag
            actual_1x2 = "HOME" if hg > ag else "DRAW" if hg == ag else "AWAY"
            actuals = {
                "O1.5": int(total >= 2),
                "O2.5": int(total >= 3),
                "O3.5": int(total >= 4),
                "GG": int(hg > 0 and ag > 0),
            }

            mrows = shadow.execute(
                "SELECT rowid,* FROM intelligence_market_predictions WHERE prediction_id=?",
                (p["prediction_id"],),
            ).fetchall()
            for m in mrows:
                if m["market"] == "1X2":
                    y = int(m["outcome"] == actual_1x2)
                elif m["market"] in ("O1.5", "O2.5", "O3.5"):
                    # V1 stores OVER probability for these markets.
                    y = actuals[m["market"]]
                elif m["market"] == "GG":
                    actual_gg = actuals["GG"]
                    y = actual_gg if m["outcome"] == "GG" else 1 - actual_gg
                else:
                    continue
                ll, br = binary_loss(y, m["probability"])
                shadow.execute(
                    """
                    UPDATE intelligence_market_predictions
                    SET correct=?,log_loss=?,brier=?
                    WHERE prediction_id=? AND market=? AND model_role=? AND outcome=?
                    """,
                    (y, ll, br, p["prediction_id"], m["market"], m["model_role"], m["outcome"]),
                )

            cons = shadow.execute(
                "SELECT * FROM intelligence_consensus WHERE prediction_id=?",
                (p["prediction_id"],),
            ).fetchone()
            if cons and cons["selected_direction"]:
                d = cons["selected_direction"]
                good = int((d == "OVER_1.5" and total >= 2) or (d == "UNDER_3.5" and total <= 3))
                shadow.execute(
                    "UPDATE intelligence_consensus SET selected_correct=? WHERE prediction_id=?",
                    (good, p["prediction_id"]),
                )

            ts = utc_now()
            shadow.execute(
                """
                UPDATE intelligence_predictions
                SET settled=1,actual_home_goals=?,actual_away_goals=?,settled_at_utc=?
                WHERE prediction_id=?
                """,
                (hg, ag, ts, p["prediction_id"]),
            )
            shadow.execute(
                """
                INSERT INTO intelligence_settlement_audit(
                    prediction_id,event_id,settled_at_utc,home_goals,away_goals,result_source
                ) VALUES(?,?,?,?,?,?)
                """,
                (p["prediction_id"], p["event_id"], ts, hg, ag, "MAIN_DB_VERIFIED_RESULT_READ_ONLY"),
            )
            settled += 1
        shadow.commit()
    except Exception:
        shadow.rollback()
        raise
    finally:
        live.close()
        shadow.close()

    print("VFA Intelligence settlements:", settled)
    print("Main DB writes: 0")
    print("STATUS:", "SETTLEMENTS_UPDATED" if settled else "NO_NEW_RESULTS")


if __name__ == "__main__":
    main()
