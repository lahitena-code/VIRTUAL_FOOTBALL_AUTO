from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

from intelligence.core import LIVE_DB, connect_ro, parse_utc, utc_now
from intelligence.v3_core import ensure_v3_shadow_db, load_v3_policy


def outcome_correct(outcome, hg, ag):
    total = hg + ag
    if outcome.startswith("O"):
        return int(total > float(outcome[1:]))
    if outcome.startswith("U"):
        return int(total < float(outcome[1:]))
    raise ValueError(f"Unsupported V3 outcome: {outcome}")


def metrics(y, probability):
    p = max(1e-12, min(1.0 - 1e-12, float(probability)))
    return -math.log(p if y else 1.0 - p), (p - y) ** 2


def main():
    policy = load_v3_policy()
    if (
        policy["authorization"] != "SHADOW_ONLY"
        or policy["decisionAuthorization"] != "PASS_ONLY"
    ):
        raise RuntimeError("Unsafe V3 policy authorization")

    live = connect_ro(LIVE_DB)
    shadow = ensure_v3_shadow_db()
    settled_now = awaiting = 0

    try:
        metadata = dict(shadow.execute(
            "SELECT key,value FROM v3_metadata"
        ))

        expected = {
            "model_version": policy["modelVersion"],
            "model_sha256": policy["modelSha256"],
            "authorization": "SHADOW_ONLY",
            "decision_authorization": "PASS_ONLY",
        }

        if any(metadata.get(k) != v for k, v in expected.items()):
            raise RuntimeError("V3 policy/shadow metadata mismatch")

        unauthorized = shadow.execute(
            "SELECT COUNT(*) FROM v3_decisions WHERE action<>'PASS'"
        ).fetchone()[0]

        if unauthorized:
            raise RuntimeError("PASS-only firewall violated")

        pending = shadow.execute("""
            SELECT *
            FROM v3_predictions
            WHERE settled=0
            ORDER BY prediction_id
        """).fetchall()

        ready = []
        violations = []

        for prediction in pending:
            pid = prediction["prediction_id"]

            decision = shadow.execute(
                """
                SELECT *
                FROM v3_decisions
                WHERE prediction_id=?
                """,
                (pid,),
            ).fetchone()

            market_count = shadow.execute(
                """
                SELECT COUNT(*)
                FROM v3_market_predictions
                WHERE prediction_id=?
                """,
                (pid,),
            ).fetchone()[0]

            if (
                decision is None
                or decision["action"] != "PASS"
                or market_count != 6
            ):
                raise RuntimeError(
                    f"Incomplete/unsafe prediction contract: "
                    f"prediction_id={pid}"
                )

            result = live.execute("""
                SELECT
                    ro.home_goals,
                    ro.away_goals,
                    ro.observed_at_utc,
                    vr.verified_at_utc
                FROM verified_results vr
                JOIN result_observations ro
                  ON ro.result_observation_id=vr.result_observation_id
                WHERE vr.event_id=?
            """, (prediction["event_id"],)).fetchone()

            if result is None:
                awaiting += 1
                continue

            available_at = max(
                parse_utc(result["observed_at_utc"]),
                parse_utc(result["verified_at_utc"]),
            )

            if available_at <= parse_utc(
                prediction["information_cutoff_utc"]
            ):
                violations.append(
                    (pid, prediction["event_id"])
                )
            else:
                ready.append(
                    (prediction, result, decision)
                )

        if violations:
            raise RuntimeError(
                f"RESULT-TIMING FIREWALL VIOLATION: {violations}"
            )

        if ready:
            settled_at = utc_now()
            shadow.execute("BEGIN IMMEDIATE")

            try:
                for prediction, result, decision in ready:
                    pid = prediction["prediction_id"]
                    hg = int(result["home_goals"])
                    ag = int(result["away_goals"])

                    markets = shadow.execute(
                        """
                        SELECT *
                        FROM v3_market_predictions
                        WHERE prediction_id=?
                        """,
                        (pid,),
                    ).fetchall()

                    for market in markets:
                        y = outcome_correct(
                            market["outcome"], hg, ag
                        )

                        log_loss, brier = metrics(
                            y, market["probability"]
                        )

                        profit = (
                            float(market["odds_decimal"]) - 1.0
                            if y else -1.0
                        )

                        shadow.execute("""
                            UPDATE v3_market_predictions
                            SET correct=?,
                                log_loss=?,
                                brier=?,
                                profit_at_1u=?
                            WHERE prediction_id=?
                              AND market=?
                              AND outcome=?
                        """, (
                            y,
                            log_loss,
                            brier,
                            profit,
                            pid,
                            market["market"],
                            market["outcome"],
                        ))

                    candidate_y = outcome_correct(
                        decision["candidate_outcome"], hg, ag
                    )

                    candidate_profit = (
                        float(decision["candidate_odds"]) - 1.0
                        if candidate_y else -1.0
                    )

                    shadow.execute("""
                        UPDATE v3_decisions
                        SET candidate_correct=?,
                            candidate_profit_at_1u=?
                        WHERE prediction_id=?
                    """, (
                        candidate_y,
                        candidate_profit,
                        pid,
                    ))

                    shadow.execute("""
                        UPDATE v3_predictions
                        SET settled=1,
                            actual_home_goals=?,
                            actual_away_goals=?,
                            settled_at_utc=?
                        WHERE prediction_id=?
                          AND settled=0
                    """, (
                        hg,
                        ag,
                        settled_at,
                        pid,
                    ))

                    shadow.execute("""
                        INSERT INTO v3_settlement_audit(
                            prediction_id,
                            event_id,
                            settled_at_utc,
                            home_goals,
                            away_goals,
                            result_source
                        ) VALUES(?,?,?,?,?,?)
                    """, (
                        pid,
                        prediction["event_id"],
                        settled_at,
                        hg,
                        ag,
                        "MAIN_DB_VERIFIED_RESULT_READ_ONLY",
                    ))

                    settled_now += 1

                shadow.commit()

            except Exception:
                shadow.rollback()
                raise

        integrity = shadow.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk_errors = shadow.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if integrity != "ok" or fk_errors:
            raise RuntimeError(
                "V3 shadow integrity failure"
            )

    finally:
        live.close()
        shadow.close()

    print("=" * 100)
    print("VFA V3 — SHADOW SETTLEMENT")
    print("=" * 100)
    print("Settled now        :", settled_now)
    print("Awaiting results   :", awaiting)
    print("Temporal violations:", 0)
    print("Main DB writes     :", 0)
    print("Decision authority : PASS_ONLY")
    print(
        "STATUS             :",
        "V3_SETTLEMENTS_UPDATED"
        if settled_now else
        "NO_NEW_V3_RESULTS",
    )
    print("=" * 100)


if __name__ == "__main__":
    main()
