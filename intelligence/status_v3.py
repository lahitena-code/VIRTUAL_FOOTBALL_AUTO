from __future__ import annotations

import math
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

from intelligence.core import ROOT
from intelligence.v3_core import load_v3_policy

DB = (
    ROOT
    / "intelligence"
    / "shadow"
    / "vfa_intelligence_v3_shadow.sqlite"
)


def loss(y, value):
    p = max(1e-12, min(1.0 - 1e-12, float(value)))
    return -math.log(p if y else 1.0 - p)


def summarize(rows):
    if not rows:
        return None

    n = len(rows)

    model_ll = sum(
        loss(int(r["correct"]), r["probability"])
        for r in rows
    ) / n

    source_ll = sum(
        loss(int(r["correct"]), r["bookmaker_probability"])
        for r in rows
    ) / n

    model_br = sum(
        (
            float(r["probability"])
            - int(r["correct"])
        ) ** 2
        for r in rows
    ) / n

    source_br = sum(
        (
            float(r["bookmaker_probability"])
            - int(r["correct"])
        ) ** 2
        for r in rows
    ) / n

    return n, model_ll, source_ll, model_br, source_br


def main():
    policy = load_v3_policy()

    if (
        policy["authorization"] != "SHADOW_ONLY"
        or policy["decisionAuthorization"] != "PASS_ONLY"
    ):
        raise RuntimeError("Unsafe V3 policy authorization")

    c = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )
    c.row_factory = sqlite3.Row

    try:
        if c.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0] != "ok":
            raise RuntimeError(
                "V3 shadow integrity failure"
            )

        if c.execute(
            "PRAGMA foreign_key_check"
        ).fetchall():
            raise RuntimeError(
                "V3 shadow foreign-key failure"
            )

        metadata = dict(c.execute(
            "SELECT key,value FROM v3_metadata"
        ))

        if (
            metadata.get("model_sha256")
            != policy["modelSha256"]
        ):
            raise RuntimeError(
                "V3 policy/shadow metadata mismatch"
            )

        unauthorized = c.execute("""
            SELECT COUNT(*)
            FROM v3_decisions
            WHERE action<>'PASS'
        """).fetchone()[0]

        if unauthorized:
            raise RuntimeError(
                "PASS-only firewall violated"
            )

        runs = c.execute(
            "SELECT COUNT(*) FROM v3_runs"
        ).fetchone()[0]

        predictions = c.execute(
            "SELECT COUNT(*) FROM v3_predictions"
        ).fetchone()[0]

        settled = c.execute("""
            SELECT COUNT(*)
            FROM v3_predictions
            WHERE settled=1
        """).fetchone()[0]

        fallbacks = c.execute("""
            SELECT COUNT(*)
            FROM v3_predictions
            WHERE ladder_fallback_used=1
        """).fetchone()[0]

        complete = c.execute("""
            SELECT
                source_batch_id,
                MIN(information_cutoff_utc) AS first_cutoff
            FROM v3_predictions
            GROUP BY source_batch_id
            HAVING COUNT(*)=SUM(settled)
            ORDER BY first_cutoff,source_batch_id
        """).fetchall()

        complete_ids = [
            r["source_batch_id"]
            for r in complete
        ]

        rows = c.execute("""
            SELECT
                mp.probability,
                mp.bookmaker_probability,
                mp.correct,
                p.source_batch_id
            FROM v3_market_predictions mp
            JOIN v3_predictions p
              ON p.prediction_id=mp.prediction_id
            WHERE p.settled=1
              AND mp.outcome='O1.5'
              AND mp.correct IS NOT NULL
            ORDER BY
                p.information_cutoff_utc,
                p.event_id
        """).fetchall()

        overall = summarize(rows)

        grouped = defaultdict(list)
        for row in rows:
            grouped[row["source_batch_id"]].append(row)

        record = []

        # This locks the probability batch gate to the
        # chronologically first 12 complete future batches.
        for batch_id in complete_ids[:12]:
            result = summarize(
                grouped.get(batch_id, [])
            )

            if result:
                gain = result[2] - result[1]

                if gain > 1e-12:
                    record.append("W")
                elif gain < -1e-12:
                    record.append("L")
                else:
                    record.append("T")

        wins = record.count("W")
        losses = record.count("L")
        ties = record.count("T")

        candidates = c.execute("""
            SELECT
                COUNT(*) AS n,
                COALESCE(
                    SUM(d.candidate_correct),0
                ) AS wins,
                AVG(
                    d.candidate_expected_value
                ) AS forecast_ev,
                AVG(
                    d.candidate_profit_at_1u
                ) AS roi,
                SUM(
                    d.candidate_profit_at_1u
                ) AS profit
            FROM v3_decisions d
            JOIN v3_predictions p
              USING(prediction_id)
            WHERE p.settled=1
              AND d.candidate_positive_ev=1
              AND d.candidate_profit_at_1u
                  IS NOT NULL
        """).fetchone()

        candidate_n = int(candidates["n"])

        roi = (
            float(candidates["roi"])
            if candidates["roi"] is not None
            else None
        )

        gate = policy["futurePromotionGate"]

        min_batches = int(
            gate["minimumFutureSourceBatches"]
        )
        min_events = int(
            gate["minimumFutureSettledEvents"]
        )
        min_candidates = int(
            gate["minimumPositiveEVCandidates"]
        )

        ll_gain = (
            overall[2] - overall[1]
            if overall else None
        )

        br_gain = (
            overall[4] - overall[3]
            if overall else None
        )

        ll_pass = (
            ll_gain is not None
            and ll_gain > 0
        )

        br_pass = (
            br_gain is not None
            and br_gain > 0
        )

        batch_pass = (
            len(record) == 12
            and wins >= 8
        )

        roi_pass = (
            candidate_n >= min_candidates
            and roi is not None
            and roi > 0
        )

        minimums = (
            len(complete) >= min_batches
            and settled >= min_events
            and candidate_n >= min_candidates
        )

        print("=" * 116)
        print(
            "VFA INTELLIGENCE V3 — "
            "FROZEN SHADOW STATUS"
        )
        print("=" * 116)

        print(
            "Model version              :",
            policy["modelVersion"],
        )
        print(
            "Authorization              : "
            "SHADOW_ONLY"
        )
        print(
            "Decision authority         : "
            "PASS_ONLY"
        )
        print(
            "Runs / predictions         :",
            runs,
            "/",
            predictions,
        )
        print(
            "Settled / pending          :",
            settled,
            "/",
            predictions - settled,
        )
        print(
            "Complete settled batches   :",
            len(complete),
        )
        print(
            "Ladder fallbacks           :",
            fallbacks,
        )
        print(
            "Unauthorized PLAY decisions:",
            unauthorized,
        )

        print("-" * 116)
        print(
            "O1.5 CHALLENGER VS "
            "SPORTYBET SOURCE"
        )

        if overall:
            (
                n,
                model_ll,
                source_ll,
                model_br,
                source_br,
            ) = overall

            print(
                f"N={n}  "
                f"V3_LL={model_ll:.6f}  "
                f"SOURCE_LL={source_ll:.6f}  "
                f"LL_GAIN={source_ll-model_ll:+.6f}"
            )

            print(
                f"N={n}  "
                f"V3_BR={model_br:.6f}  "
                f"SOURCE_BR={source_br:.6f}  "
                f"BR_GAIN={source_br-model_br:+.6f}"
            )

        else:
            print(
                "No settled future predictions."
            )

        print(
            "Locked first-12 record     : "
            f"{wins}W/{losses}L/{ties}T "
            f"({len(record)}/12 complete)"
        )

        print("-" * 116)
        print(
            "POSITIVE-EV CANDIDATES — "
            "OBSERVATION ONLY, NEVER PLAYS"
        )

        print(
            "Settled candidates         :",
            candidate_n,
        )

        if candidate_n:
            print(
                "Wins                       :",
                candidates["wins"],
            )
            print(
                "Average forecast EV        :",
                f"{candidates['forecast_ev']:+.4f}",
            )
            print(
                "Realized profit / ROI      :",
                f"{candidates['profit']:+.3f} "
                f"/ {roi:+.4f}",
            )
        else:
            print(
                "Realized ROI               : "
                "unavailable"
            )

        print("EV bins:")

        bin_order = [
            "NEGATIVE",
            "ZERO_TO_ONE",
            "ONE_TO_TWO",
            "TWO_TO_THREE",
            "THREE_TO_FIVE",
            "FIVE_PLUS",
        ]

        bin_rows = {
            r["ev_bin"]: r
            for r in c.execute("""
                SELECT
                    d.candidate_ev_bin AS ev_bin,
                    COUNT(*) AS n,
                    SUM(
                        d.candidate_correct
                    ) AS wins,
                    AVG(
                        d.candidate_expected_value
                    ) AS forecast_ev,
                    AVG(
                        d.candidate_profit_at_1u
                    ) AS roi
                FROM v3_decisions d
                JOIN v3_predictions p
                  USING(prediction_id)
                WHERE p.settled=1
                  AND d.candidate_profit_at_1u
                      IS NOT NULL
                GROUP BY d.candidate_ev_bin
            """)
        }

        if not bin_rows:
            print("  none")

        for name in bin_order:
            if name not in bin_rows:
                continue

            row = bin_rows[name]

            print(
                f"  {name:14} "
                f"N={row['n']:4d} "
                f"wins={row['wins']:4d} "
                f"forecast_EV="
                f"{row['forecast_ev']:+.4f} "
                f"ROI={row['roi']:+.4f}"
            )

        print("-" * 116)
        print(
            "FUTURE PROMOTION GATE — "
            "AUTOMATIC PROMOTION DISABLED"
        )

        print(
            "Complete batches           : "
            f"{len(complete)}/{min_batches}"
        )
        print(
            "Settled events             : "
            f"{settled}/{min_events}"
        )
        print(
            "Settled positive-EV        : "
            f"{candidate_n}/{min_candidates}"
        )
        print(
            "O1.5 LL beats source       :",
            "PASS" if ll_pass else "NOT YET",
        )
        print(
            "O1.5 Brier beats source    :",
            "PASS" if br_pass else "NOT YET",
        )
        print(
            "First-12 batch wins >=8    :",
            "PASS" if batch_pass else "NOT YET",
        )
        print(
            "Positive candidate ROI     :",
            "PASS" if roi_pass else "NOT YET",
        )
        print(
            "EV-bin/league dependence   : "
            "MANUAL REVIEW REQUIRED"
        )
        print(
            "Production ready           : NO"
        )
        print(
            "Automatic staking          : NO"
        )
        print(
            "Main DB writes             : 0"
        )

        if predictions == 0:
            status = (
                "V3_WAITING_FOR_"
                "FUTURE_SHADOW_BATCHES"
            )
        elif settled == 0:
            status = (
                "V3_SHADOW_RESULTS_PENDING"
            )
        elif not minimums:
            status = (
                "V3_SHADOW_EVIDENCE_"
                "ACCUMULATING"
            )
        elif (
            ll_pass
            and br_pass
            and batch_pass
            and roi_pass
        ):
            status = (
                "V3_MANUAL_REVIEW_ELIGIBLE"
            )
        else:
            status = (
                "V3_PROMOTION_TESTS_"
                "NOT_PASSED"
            )

        print(
            "STATUS                     :",
            status,
        )
        print("=" * 116)

    finally:
        c.close()


if __name__ == "__main__":
    main()
