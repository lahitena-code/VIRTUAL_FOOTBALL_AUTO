from __future__ import annotations

import sys
from pathlib import Path
ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

import math

from intelligence.core import LIVE_DB, connect_ro, utc_now
from intelligence.v2_core import ensure_v2_shadow_db


def loss(y: int, p: float):
    p = max(1e-8, min(1 - 1e-8, float(p)))
    return -math.log(p if y else 1 - p), (p - y) ** 2


def outcome_correct(key: str, hg: int, ag: int) -> int:
    total = hg + ag
    if key == "HOME": return int(hg > ag)
    if key == "DRAW": return int(hg == ag)
    if key == "AWAY": return int(hg < ag)
    if key == "GG": return int(hg > 0 and ag > 0)
    if key == "NG": return int(not (hg > 0 and ag > 0))
    if key.startswith("O"):
        line = float(key[1:])
        return int(total > line)
    if key.startswith("U"):
        line = float(key[1:])
        return int(total < line)
    raise ValueError(key)


def main():
    live = connect_ro(LIVE_DB)
    shadow = ensure_v2_shadow_db()
    settled = 0
    try:
        rows = shadow.execute("SELECT * FROM v2_predictions WHERE settled=0 ORDER BY prediction_id").fetchall()
        shadow.execute("BEGIN IMMEDIATE")
        for p in rows:
            r = live.execute(
                """
                SELECT ro.home_goals,ro.away_goals
                FROM verified_results vr
                JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id
                WHERE vr.event_id=?
                """,
                (p["event_id"],),
            ).fetchone()
            if not r:
                continue
            hg, ag = int(r[0]), int(r[1])
            for m in shadow.execute("SELECT * FROM v2_market_predictions WHERE prediction_id=?", (p["prediction_id"],)).fetchall():
                y = outcome_correct(m["outcome"], hg, ag)
                ll, br = loss(y, m["probability"])
                shadow.execute(
                    """
                    UPDATE v2_market_predictions SET correct=?,log_loss=?,brier=?
                    WHERE prediction_id=? AND market=? AND outcome=?
                    """,
                    (y, ll, br, p["prediction_id"], m["market"], m["outcome"]),
                )
            d = shadow.execute("SELECT * FROM v2_decisions WHERE prediction_id=?", (p["prediction_id"],)).fetchone()
            if d and d["action"] == "PLAY" and d["selected_market"]:
                good = outcome_correct(d["selected_market"], hg, ag)
                shadow.execute("UPDATE v2_decisions SET selected_correct=? WHERE prediction_id=?", (good, p["prediction_id"]))
            ts = utc_now()
            shadow.execute(
                "UPDATE v2_predictions SET settled=1,actual_home_goals=?,actual_away_goals=?,settled_at_utc=? WHERE prediction_id=?",
                (hg, ag, ts, p["prediction_id"]),
            )
            shadow.execute(
                "INSERT INTO v2_settlement_audit(prediction_id,event_id,settled_at_utc,home_goals,away_goals,result_source) VALUES(?,?,?,?,?,?)",
                (p["prediction_id"], p["event_id"], ts, hg, ag, "MAIN_DB_VERIFIED_RESULT_READ_ONLY"),
            )
            settled += 1
        shadow.commit()
    except Exception:
        shadow.rollback()
        raise
    finally:
        live.close(); shadow.close()
    print("VFA Intelligence V2 settlements:", settled)
    print("Main DB writes: 0")
    print("Phase-2 changed: NO")
    print("STATUS:", "V2_SETTLEMENTS_UPDATED" if settled else "NO_NEW_RESULTS")


if __name__ == "__main__":
    main()
