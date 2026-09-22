from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT_BOOT = Path(__file__).resolve().parents[1]

if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

from intelligence.core import (
    ROOT,
    batch_prediction_targets,
    canonical_json,
    latest_eligible_source_batch,
    parse_utc,
    sha256_text,
    utc_now,
)

from intelligence.v3_core import (
    build_target_events,
    ensure_v3_shadow_db,
    ev_bin,
    evidence_digest,
    fit_o15_model,
    load_training_events,
    load_v3_policy,
    predict_o15,
)

REPORT_DIR = (
    ROOT
    / "intelligence"
    / "v3_reports"
)


def self_test(policy):
    created = utc_now()

    training = load_training_events(
        created
    )

    fitted = fit_o15_model(
        training,
        policy,
    )

    print("=" * 100)
    print("VFA V3 — ANCHORED ENGINE SELF-TEST")
    print("=" * 100)
    print("Training rows    :", fitted["training_n"])
    print("Feature count    :", len(fitted["beta"]))
    print("Penalty          :", fitted["penalty"])
    print("Iterations       :", fitted["iterations"])
    print("Objective        :", round(fitted["objective"], 8))
    print("Coefficient norm :", round(
        float(np.linalg.norm(fitted["beta"])),
        8,
    ))
    print("Main DB writes   : 0")
    print("Shadow DB writes : 0")
    print("STATUS           : V3_ENGINE_SELF_TEST_PASS")
    print("=" * 100)


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Freeze VFA V3 anchored O1.5 "
            "shadow predictions."
        )
    )

    parser.add_argument(
        "--latest",
        action="store_true",
    )

    parser.add_argument(
        "--source-file",
    )

    parser.add_argument(
        "--self-test",
        action="store_true",
    )

    args = parser.parse_args()

    policy = load_v3_policy()

    if args.self_test:
        self_test(policy)
        return

    if not args.latest and not args.source_file:
        parser.error(
            "Use --latest, --source-file, "
            "or --self-test"
        )

    batch = latest_eligible_source_batch(
        args.source_file
    )

    if not batch:
        raise RuntimeError(
            "No matching committed prematch batch found"
        )

    created = utc_now()
    created_dt = parse_utc(created)

    development_cutoff = parse_utc(
        policy["developmentEvidence"][
            "developmentLastKickoffUtc"
        ]
    )

    if created_dt <= development_cutoff:
        raise RuntimeError(
            "V3 prediction time is not after "
            "the frozen development cutoff"
        )

    targets = batch_prediction_targets(
        batch["batch_id"],
        now=created_dt,
    )

    if not targets:
        print(
            "No still-prekickoff, result-unknown "
            "fixtures in selected source batch."
        )
        print("Main DB writes: 0")
        print("Shadow DB writes: 0")
        print("STATUS: NO_ELIGIBLE_V3_TARGETS")
        return

    target_events = build_target_events(
        targets
    )

    if len(target_events) != len(targets):
        raise RuntimeError(
            "One or more targets lacks the complete "
            "O1.5/O2.5/O3.5 ladder"
        )

    shadow = ensure_v3_shadow_db()

    try:
        existing = shadow.execute(
            """
            SELECT run_id
            FROM v3_runs
            WHERE source_batch_id=?
              AND model_version=?
            """,
            (
                batch["batch_id"],
                policy["modelVersion"],
            ),
        ).fetchone()

        if existing:
            print(
                "V3 source batch already frozen safely:",
                batch["batch_id"],
            )
            print("Main DB writes: 0")
            print("Shadow DB writes: 0")
            print("STATUS: V3_RESTART_SAFE_NOOP")
            return

    finally:
        shadow.close()

    training = load_training_events(
        created,
        excluded_batch_id=batch["batch_id"],
    )

    fitted = fit_o15_model(
        training,
        policy,
    )

    calibrated = predict_o15(
        target_events,
        fitted,
        policy,
    )

    prepared = []

    for event, raw_o15 in zip(
        target_events,
        calibrated,
    ):
        source_o15 = float(
            event["source"][1.5]
        )

        source_o25 = float(
            event["source"][2.5]
        )

        fallback = False
        final_o15 = float(raw_o15)

        if final_o15 < source_o25:
            final_o15 = source_o15
            fallback = True

        probabilities = {
            "O1.5": final_o15,
            "U1.5": 1.0 - final_o15,
            "O2.5": float(event["source"][2.5]),
            "U2.5": float(event["source_under"][2.5]),
            "O3.5": float(event["source"][3.5]),
            "U3.5": float(event["source_under"][3.5]),
        }

        bookmaker = {
            "O1.5": float(event["source"][1.5]),
            "U1.5": float(event["source_under"][1.5]),
            "O2.5": float(event["source"][2.5]),
            "U2.5": float(event["source_under"][2.5]),
            "O3.5": float(event["source"][3.5]),
            "U3.5": float(event["source_under"][3.5]),
        }

        odds = {
            "O1.5": float(
                event["quotes"][1.5]["OVER"][
                    "odds_decimal"
                ]
            ),
            "U1.5": float(
                event["quotes"][1.5]["UNDER"][
                    "odds_decimal"
                ]
            ),
            "O2.5": float(
                event["quotes"][2.5]["OVER"][
                    "odds_decimal"
                ]
            ),
            "U2.5": float(
                event["quotes"][2.5]["UNDER"][
                    "odds_decimal"
                ]
            ),
            "O3.5": float(
                event["quotes"][3.5]["OVER"][
                    "odds_decimal"
                ]
            ),
            "U3.5": float(
                event["quotes"][3.5]["UNDER"][
                    "odds_decimal"
                ]
            ),
        }

        expected_value = {
            outcome: (
                probabilities[outcome]
                * odds[outcome]
                - 1.0
            )
            for outcome in probabilities
        }

        candidate_outcome = max(
            ("O1.5", "U1.5"),
            key=lambda outcome: (
                expected_value[outcome],
                outcome,
            ),
        )

        prepared.append({
            "event": event,
            "probabilities": probabilities,
            "bookmaker": bookmaker,
            "odds": odds,
            "expected_value": expected_value,
            "candidate_outcome": candidate_outcome,
            "candidate_ev":
                expected_value[candidate_outcome],
            "fallback": fallback,
        })

    ranked = sorted(
        prepared,
        key=lambda item: (
            -item["candidate_ev"],
            item["event"]["event_id"],
        ),
    )

    rank_by_event = {
        item["event"]["event_id"]: rank
        for rank, item in enumerate(
            ranked,
            start=1,
        )
    }

    run_uuid = (
        "VFA_V3_RUN::"
        + sha256_text("\x1f".join([
            batch["batch_id"],
            policy["modelVersion"],
        ]))[:32]
    )

    shadow = ensure_v3_shadow_db()
    report_events = []

    try:
        shadow.execute("BEGIN IMMEDIATE")

        cursor = shadow.execute(
            """
            INSERT INTO v3_runs(
                run_uuid,
                created_at_utc,
                information_cutoff_utc,
                source_batch_id,
                model_version,
                model_sha256,
                training_row_count,
                feature_count,
                o15_penalty,
                scaler_mean_json,
                scaler_scale_json,
                coefficients_json,
                event_count,
                authorization
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_uuid,
                created,
                created,
                batch["batch_id"],
                policy["modelVersion"],
                policy["modelSha256"],
                fitted["training_n"],
                len(fitted["beta"]),
                fitted["penalty"],
                canonical_json([
                    float(x)
                    for x in fitted["mean"]
                ]),
                canonical_json([
                    float(x)
                    for x in fitted["scale"]
                ]),
                canonical_json([
                    float(x)
                    for x in fitted["beta"]
                ]),
                len(prepared),
                "SHADOW_ONLY",
            ),
        )

        run_id = cursor.lastrowid

        for item in prepared:
            event = item["event"]

            digest = evidence_digest(
                event,
                fitted,
                policy,
                item["probabilities"]["O1.5"],
                item["fallback"],
            )

            prediction_uuid = (
                "VFA_V3_PRED::"
                + sha256_text("\x1f".join([
                    event["event_id"],
                    event["freeze_id"],
                    policy["modelVersion"],
                ]))[:32]
            )

            cursor = shadow.execute(
                """
                INSERT INTO v3_predictions(
                    run_id,
                    prediction_uuid,
                    created_at_utc,
                    information_cutoff_utc,
                    event_id,
                    freeze_id,
                    source_batch_id,
                    league,
                    kickoff_utc,
                    home_team,
                    away_team,
                    model_version,
                    model_sha256,
                    evidence_state_sha256,
                    training_row_count,
                    result_known_at_prediction,
                    authorization,
                    ladder_fallback_used
                )
                VALUES(
                    ?,?,?,?,?,?,?,?,?,?,
                    ?,?,?,?,?,?,?,?
                )
                """,
                (
                    run_id,
                    prediction_uuid,
                    created,
                    created,
                    event["event_id"],
                    event["freeze_id"],
                    event["batch"],
                    event["league"],
                    event["kickoff"],
                    event["home_team"],
                    event["away_team"],
                    policy["modelVersion"],
                    policy["modelSha256"],
                    digest,
                    fitted["training_n"],
                    0,
                    "SHADOW_ONLY",
                    int(item["fallback"]),
                ),
            )

            prediction_id = cursor.lastrowid

            for outcome in (
                "O1.5",
                "U1.5",
                "O2.5",
                "U2.5",
                "O3.5",
                "U3.5",
            ):
                line = outcome[1:]

                component = (
                    "ANCHORED_O15_L1"
                    if line == "1.5"
                    else "SPORTYBET_NATIVE"
                )

                shadow.execute(
                    """
                    INSERT INTO v3_market_predictions(
                        prediction_id,
                        market,
                        outcome,
                        model_component,
                        probability,
                        bookmaker_probability,
                        odds_decimal,
                        expected_value
                    )
                    VALUES(?,?,?,?,?,?,?,?)
                    """,
                    (
                        prediction_id,
                        line,
                        outcome,
                        component,
                        item["probabilities"][outcome],
                        item["bookmaker"][outcome],
                        item["odds"][outcome],
                        item["expected_value"][outcome],
                    ),
                )

            candidate = item["candidate_outcome"]

            shadow.execute(
                """
                INSERT INTO v3_decisions(
                    prediction_id,
                    action,
                    reason,
                    candidate_market,
                    candidate_outcome,
                    candidate_probability,
                    candidate_odds,
                    candidate_expected_value,
                    candidate_ev_bin,
                    candidate_batch_rank,
                    candidate_positive_ev
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    prediction_id,
                    "PASS",
                    "EV_POLICY_NOT_VALIDATED",
                    "1.5",
                    candidate,
                    item["probabilities"][candidate],
                    item["odds"][candidate],
                    item["candidate_ev"],
                    ev_bin(item["candidate_ev"]),
                    rank_by_event[event["event_id"]],
                    int(item["candidate_ev"] > 0.0),
                ),
            )

            report_events.append({
                "eventId": event["event_id"],
                "freezeId": event["freeze_id"],
                "league": event["league"],
                "kickoffUtc": event["kickoff"],
                "home": event["home_team"],
                "away": event["away_team"],
                "sourceO15":
                    event["source"][1.5],
                "anchoredO15":
                    item["probabilities"]["O1.5"],
                "ladderFallbackUsed":
                    item["fallback"],
                "candidateOutcome":
                    candidate,
                "candidateProbability":
                    item["probabilities"][candidate],
                "candidateOdds":
                    item["odds"][candidate],
                "candidateExpectedValue":
                    item["candidate_ev"],
                "candidateEVBin":
                    ev_bin(item["candidate_ev"]),
                "candidateBatchRank":
                    rank_by_event[event["event_id"]],
                "action":
                    "PASS",
                "reason":
                    "EV_POLICY_NOT_VALIDATED",
                "evidenceStateSha256":
                    digest,
            })

        shadow.commit()

    except Exception:
        shadow.rollback()
        raise

    finally:
        shadow.close()

    report = {
        "reportVersion":
            "VFA_INTELLIGENCE_PREDICTION_MATRIX_V3",
        "createdAtUtc":
            created,
        "sourceBatch":
            batch,
        "modelVersion":
            policy["modelVersion"],
        "modelSha256":
            policy["modelSha256"],
        "authorization":
            "SHADOW_ONLY",
        "decisionAuthorization":
            "PASS_ONLY",
        "mainDatabaseWrites":
            0,
        "trainingRows":
            fitted["training_n"],
        "featureCount":
            len(fitted["beta"]),
        "o15Penalty":
            fitted["penalty"],
        "optimizerIterations":
            fitted["iterations"],
        "insertedPredictions":
            len(report_events),
        "events":
            report_events,
    }

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    stamp = (
        created
        .replace(":", "-")
        .replace(".", "-")
    )

    output = (
        REPORT_DIR
        / f"prediction_matrix_v3_{stamp}.json"
    )

    latest = (
        REPORT_DIR
        / "latest_prediction_matrix_v3.json"
    )

    output.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ) + "\n",
        encoding="utf-8",
    )

    latest.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ) + "\n",
        encoding="utf-8",
    )

    print("=" * 124)
    print(
        "VFA INTELLIGENCE V3 — "
        "ANCHORED O1.5 SHADOW"
    )
    print("=" * 124)
    print("Source file       :", batch["source_filename"])
    print("Eligible targets  :", len(target_events))
    print("Training rows     :", fitted["training_n"])
    print("Feature count     :", len(fitted["beta"]))
    print("Penalty           :", fitted["penalty"])
    print("Authorization     : SHADOW_ONLY")
    print("Decision authority: PASS_ONLY")
    print("Main DB writes    : 0")
    print("-" * 124)

    for event in sorted(
        report_events,
        key=lambda item: (
            item["candidateBatchRank"],
            item["eventId"],
        ),
    ):
        print(
            f"{event['candidateBatchRank']:>3} "
            f"{event['league']:9} "
            f"{event['home']}-{event['away']} "
            f"SRC_O15={event['sourceO15']:.3f} "
            f"V3_O15={event['anchoredO15']:.3f} "
            f"CAND={event['candidateOutcome']} "
            f"@{event['candidateOdds']:.2f} "
            f"EV={event['candidateExpectedValue']:+.3f} "
            f"BIN={event['candidateEVBin']} "
            f"ACTION=PASS"
        )

    print("-" * 124)
    print(
        "Report            :",
        output.relative_to(ROOT),
    )
    print(
        "STATUS            : "
        "V3_SHADOW_PREDICTIONS_FROZEN"
    )
    print("=" * 124)


if __name__ == "__main__":
    main()
