from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from intelligence.core import (
    LIVE_DB,
    ROOT,
    canonical_json,
    connect_ro,
    parse_utc,
    sha256_text,
)

V3_POLICY = (
    ROOT
    / "intelligence"
    / "models"
    / "vfa_intelligence_v3_policy.json"
)

V3_SHADOW_SCHEMA = (
    ROOT
    / "intelligence"
    / "shadow_schema_v3.sql"
)

V3_SHADOW_DB = (
    ROOT
    / "intelligence"
    / "shadow"
    / "vfa_intelligence_v3_shadow.sqlite"
)

LINES = (1.5, 2.5, 3.5)
EPS = 1e-12


def load_v3_policy() -> dict:
    policy = json.loads(
        V3_POLICY.read_text(encoding="utf-8")
    )

    payload = dict(policy)
    expected = payload.pop("modelSha256", None)

    calculated = sha256_text(
        canonical_json(payload)
    )

    if not expected or calculated != expected:
        raise RuntimeError(
            "V3 model policy SHA mismatch"
        )

    if policy["authorization"] != "SHADOW_ONLY":
        raise RuntimeError(
            "Unsafe V3 authorization"
        )

    if policy["decisionAuthorization"] != "PASS_ONLY":
        raise RuntimeError(
            "Unsafe V3 decision authorization"
        )

    return policy


def ensure_v3_shadow_db() -> sqlite3.Connection:
    V3_SHADOW_DB.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    connection = sqlite3.connect(V3_SHADOW_DB)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")

    connection.executescript(
        V3_SHADOW_SCHEMA.read_text(
            encoding="utf-8"
        )
    )

    return connection


def ev_bin(value: float) -> str:
    if value < 0.0:
        return "NEGATIVE"
    if value < 0.01:
        return "ZERO_TO_ONE"
    if value < 0.02:
        return "ONE_TO_TWO"
    if value < 0.03:
        return "TWO_TO_THREE"
    if value < 0.05:
        return "THREE_TO_FIVE"
    return "FIVE_PLUS"


def _finalize_events(raw_events) -> list[dict]:
    events = []

    for event in raw_events.values():
        quotes = event["quotes"]

        complete = all(
            line in quotes
            and "OVER" in quotes[line]
            and "UNDER" in quotes[line]
            for line in LINES
        )

        if not complete:
            continue

        source = {}
        source_under = {}
        devig = {}
        overround = {}

        for line in LINES:
            over = quotes[line]["OVER"]
            under = quotes[line]["UNDER"]

            source[line] = float(
                over["source_probability"]
            )

            source_under[line] = float(
                under["source_probability"]
            )

            raw_over = 1.0 / float(
                over["odds_decimal"]
            )
            raw_under = 1.0 / float(
                under["odds_decimal"]
            )

            raw_sum = raw_over + raw_under

            devig[line] = raw_over / raw_sum
            overround[line] = raw_sum - 1.0

        source_bucket = np.asarray([
            1.0 - source[1.5],
            source[1.5] - source[2.5],
            source[2.5] - source[3.5],
            source[3.5],
        ], dtype=float)

        devig_bucket = np.asarray([
            1.0 - devig[1.5],
            devig[1.5] - devig[2.5],
            devig[2.5] - devig[3.5],
            devig[3.5],
        ], dtype=float)

        if min(source_bucket) < -1e-10:
            raise RuntimeError(
                "Invalid native totals ladder for "
                f"{event['event_id']}"
            )

        if min(devig_bucket) < -1e-10:
            raise RuntimeError(
                "Invalid de-vig totals ladder for "
                f"{event['event_id']}"
            )

        event["source"] = source
        event["source_under"] = source_under
        event["devig"] = devig
        event["overround"] = overround
        event["source_bucket"] = source_bucket
        event["devig_bucket"] = devig_bucket

        events.append(event)

    return events


def add_round_features(
    events: list[dict],
) -> None:
    groups = defaultdict(list)

    for event in events:
        groups[(
            event["batch"],
            event["league_key"],
            event["kickoff"],
        )].append(event)

    for group_events in groups.values():
        for line in LINES:
            values = [
                event["source"][line]
                for event in group_events
            ]

            mean_value = float(np.mean(values))

            for event in group_events:
                value = event["source"][line]

                less = sum(
                    other < value
                    for other in values
                )

                equal = sum(
                    other == value
                    for other in values
                )

                percentile = (
                    less + 0.5 * equal
                ) / len(values)

                event.setdefault(
                    "round_mean", {}
                )[line] = mean_value

                event.setdefault(
                    "round_delta", {}
                )[line] = value - mean_value

                event.setdefault(
                    "round_percentile", {}
                )[line] = percentile


def load_training_events(
    cutoff_utc: str,
    excluded_batch_id: str | None = None,
) -> list[dict]:
    connection = connect_ro(LIVE_DB)

    try:
        rows = connection.execute("""
            SELECT
                cf.freeze_id,
                pf.source_batch_id,
                pf.captured_at_utc,

                f.event_id,
                f.kickoff_utc,
                f.league_key,

                vl.league_name AS league,

                ht.display_name AS home_team,
                at.display_name AS away_team,

                ro.observed_at_utc,
                vr.verified_at_utc,
                ro.home_goals,
                ro.away_goals,

                mq.line_value,
                UPPER(mq.outcome_name) AS outcome,
                mq.odds_decimal,
                mq.source_probability

            FROM canonical_similarity_freezes cf

            JOIN prematch_freezes pf
              ON pf.freeze_id=cf.freeze_id

            JOIN fixtures f
              ON f.event_id=cf.event_id

            JOIN virtual_leagues vl
              ON vl.league_key=f.league_key

            JOIN teams ht
              ON ht.team_key=f.home_team_key

            JOIN teams at
              ON at.team_key=f.away_team_key

            LEFT JOIN verified_results vr
              ON vr.event_id=f.event_id

            LEFT JOIN result_observations ro
              ON ro.result_observation_id=
                 vr.result_observation_id

            JOIN market_quotes mq
              ON mq.freeze_id=cf.freeze_id

            WHERE mq.market_code='TOTALS'
              AND mq.line_value IN (1.5,2.5,3.5)
              AND mq.odds_decimal IS NOT NULL
              AND mq.source_probability IS NOT NULL

            ORDER BY
                pf.captured_at_utc,
                f.event_id,
                mq.line_value,
                mq.outcome_name
        """).fetchall()

    finally:
        connection.close()

    raw = {}

    for row in rows:
        event_id = row["event_id"]

        if event_id not in raw:
            raw[event_id] = {
                "event_id": event_id,
                "freeze_id": row["freeze_id"],
                "batch": row["source_batch_id"],
                "capture": row["captured_at_utc"],
                "kickoff": row["kickoff_utc"],
                "league_key": row["league_key"],
                "league": row["league"],
                "home_team": row["home_team"],
                "away_team": row["away_team"],
                "observed": row["observed_at_utc"],
                "verified": row["verified_at_utc"],
                "home_goals": row["home_goals"],
                "away_goals": row["away_goals"],
                "quotes": defaultdict(dict),
            }

        outcome = str(row["outcome"])

        if outcome.startswith("OVER"):
            side = "OVER"
        elif outcome.startswith("UNDER"):
            side = "UNDER"
        else:
            continue

        raw[event_id]["quotes"][
            float(row["line_value"])
        ][side] = {
            "odds_decimal":
                float(row["odds_decimal"]),
            "source_probability":
                float(row["source_probability"]),
        }

    all_events = _finalize_events(raw)
    add_round_features(all_events)

    cutoff = parse_utc(cutoff_utc)
    training = []

    for event in all_events:
        if (
            excluded_batch_id is not None
            and event["batch"] == excluded_batch_id
        ):
            continue

        if (
            event["observed"] is None
            or event["verified"] is None
            or event["home_goals"] is None
            or event["away_goals"] is None
        ):
            continue

        available = max(
            parse_utc(event["observed"]),
            parse_utc(event["verified"]),
        )

        if available >= cutoff:
            continue

        if parse_utc(event["capture"]) >= cutoff:
            continue

        event["total"] = (
            int(event["home_goals"])
            + int(event["away_goals"])
        )

        event["available"] = (
            available.isoformat()
            .replace("+00:00", "Z")
        )

        training.append(event)

    return training


def build_target_events(
    targets: list[dict],
) -> list[dict]:
    raw = {}

    for target in targets:
        event = {
            "event_id": target["event_id"],
            "freeze_id": target["freeze_id"],
            "batch": target["source_batch_id"],
            "capture": target["captured_at_utc"],
            "kickoff": target["kickoff_utc"],
            "league_key": target["league_key"],
            "league": target["league"],
            "home_team": target["home"],
            "away_team": target["away"],
            "quotes": defaultdict(dict),
        }

        for line, code in (
            (1.5, 15),
            (2.5, 25),
            (3.5, 35),
        ):
            over_p = target.get(f"p_o{code:02d}")
            under_p = target.get(f"p_u{code:02d}")
            over_odds = target.get(
                f"odds_o{code:02d}"
            )
            under_odds = target.get(
                f"odds_u{code:02d}"
            )

            if None in (
                over_p,
                under_p,
                over_odds,
                under_odds,
            ):
                continue

            event["quotes"][line]["OVER"] = {
                "source_probability":
                    float(over_p),
                "odds_decimal":
                    float(over_odds),
            }

            event["quotes"][line]["UNDER"] = {
                "source_probability":
                    float(under_p),
                "odds_decimal":
                    float(under_odds),
            }

        raw[event["event_id"]] = event

    events = _finalize_events(raw)
    add_round_features(events)

    return events


def continuous_features(
    event: dict,
) -> np.ndarray:
    values = []

    values.extend(
        event["source_bucket"].tolist()
    )

    values.extend(
        (
            event["source_bucket"]
            - event["devig_bucket"]
        ).tolist()
    )

    values.extend(
        event["overround"][line]
        for line in LINES
    )

    values.extend(
        event["round_mean"][line]
        for line in LINES
    )

    values.extend(
        event["round_delta"][line]
        for line in LINES
    )

    values.extend(
        event["round_percentile"][line]
        for line in LINES
    )

    result = np.asarray(
        values,
        dtype=float,
    )

    if len(result) != 20:
        raise RuntimeError(
            f"Unexpected continuous feature count: "
            f"{len(result)}"
        )

    return result


def make_design(
    events: list[dict],
    policy: dict,
    mean: np.ndarray | None = None,
    scale: np.ndarray | None = None,
):
    continuous = np.vstack([
        continuous_features(event)
        for event in events
    ])

    if mean is None:
        mean = continuous.mean(axis=0)
        scale = continuous.std(axis=0)
        scale[scale < 1e-12] = 1.0

    standardized = (
        continuous - mean
    ) / scale

    league_order = policy[
        "featureContract"
    ]["leagueOrder"]

    reference = policy[
        "featureContract"
    ]["referenceLeague"]

    league_columns = [
        league
        for league in league_order
        if league != reference
    ]

    unknown = sorted({
        event["league"]
        for event in events
        if event["league"] not in league_order
    })

    if unknown:
        raise RuntimeError(
            f"Unknown V3 leagues: {unknown}"
        )

    league_part = np.asarray([
        [
            float(event["league"] == league)
            for league in league_columns
        ]
        for event in events
    ])

    design = np.column_stack([
        np.ones(len(events)),
        league_part,
        standardized,
    ])

    expected = int(
        policy["probabilityPolicy"][
            "O1.5"
        ]["featureCount"]
    )

    if design.shape[1] != expected:
        raise RuntimeError(
            f"Feature count mismatch: "
            f"{design.shape[1]} != {expected}"
        )

    return design, mean, scale


def _logit(values):
    values = np.clip(
        values,
        EPS,
        1.0 - EPS,
    )

    return np.log(
        values / (1.0 - values)
    )


def fit_o15_model(
    training: list[dict],
    policy: dict,
) -> dict:
    minimum = int(
        policy["temporalFirewall"][
            "minimumTrainingRows"
        ]
    )

    if len(training) < minimum:
        raise RuntimeError(
            f"Insufficient V3 training rows: "
            f"{len(training)} < {minimum}"
        )

    design, mean, scale = make_design(
        training,
        policy,
    )

    source = np.asarray([
        event["source"][1.5]
        for event in training
    ])

    outcomes = np.asarray([
        int(event["total"] > 1.5)
        for event in training
    ], dtype=float)

    offset = _logit(source)

    penalty = float(
        policy["probabilityPolicy"][
            "O1.5"
        ]["penalty"]
    )

    beta0 = np.zeros(
        design.shape[1],
        dtype=float,
    )

    def objective(beta):
        eta = offset + design @ beta
        probability = expit(eta)

        value = np.mean(
            np.logaddexp(0.0, eta)
            - outcomes * eta
        )

        value += (
            0.5
            * penalty
            * np.dot(beta, beta)
        )

        gradient = (
            design.T
            @ (probability - outcomes)
        ) / len(outcomes)

        gradient += penalty * beta

        return value, gradient

    result = minimize(
        fun=lambda beta: objective(beta)[0],
        x0=beta0,
        jac=lambda beta: objective(beta)[1],
        method="L-BFGS-B",
        options={"maxiter": 1000},
    )

    if not result.success:
        raise RuntimeError(
            f"V3 optimizer failure: "
            f"{result.message}"
        )

    return {
        "beta": result.x,
        "mean": mean,
        "scale": scale,
        "penalty": penalty,
        "training_n": len(training),
        "iterations": int(result.nit),
        "objective": float(result.fun),
    }


def predict_o15(
    events: list[dict],
    fitted: dict,
    policy: dict,
) -> np.ndarray:
    design, _, _ = make_design(
        events,
        policy,
        fitted["mean"],
        fitted["scale"],
    )

    source = np.asarray([
        event["source"][1.5]
        for event in events
    ])

    return expit(
        _logit(source)
        + design @ fitted["beta"]
    )


def evidence_digest(
    event: dict,
    fitted: dict,
    policy: dict,
    calibrated_o15: float,
    fallback_used: bool,
) -> str:
    payload = {
        "eventId": event["event_id"],
        "freezeId": event["freeze_id"],
        "sourceBatchId": event["batch"],
        "modelVersion": policy["modelVersion"],
        "modelSha256": policy["modelSha256"],
        "trainingRows": fitted["training_n"],
        "penalty": fitted["penalty"],
        "sourceBucket": [
            float(x)
            for x in event["source_bucket"]
        ],
        "devigBucket": [
            float(x)
            for x in event["devig_bucket"]
        ],
        "continuousFeatures": [
            float(x)
            for x in continuous_features(event)
        ],
        "calibratedO15": float(calibrated_o15),
        "ladderFallbackUsed":
            bool(fallback_used),
    }

    return sha256_text(
        canonical_json(payload)
    )
