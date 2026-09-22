from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median, pstdev

ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"

REPORT = (
    ROOT
    / "reports"
    / "odds_geometry_audit_v1.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SCHEMA = "7"
EXPECTED_EVENTS = 769
EXPECTED_QUOTES_PER_EVENT = 23

TOTAL_LINES = [
    0.5,
    1.5,
    2.5,
    3.5,
    4.5,
    5.5,
    6.5,
    7.5,
    8.5,
    9.5,
]


def safe_log(p):
    p = min(
        max(
            p,
            1e-12,
        ),
        1.0 - 1e-12,
    )

    return math.log(p)


def binary_metrics(rows):
    if not rows:
        return None

    probs = [
        p
        for p, y in rows
    ]

    ys = [
        y
        for p, y in rows
    ]

    brier = mean(
        (p - y) ** 2
        for p, y in rows
    )

    logloss = -mean(
        y * safe_log(p)
        + (1 - y)
        * safe_log(1 - p)
        for p, y in rows
    )

    return {
        "n":
            len(rows),

        "mean_probability":
            mean(probs),

        "actual_rate":
            mean(ys),

        "brier":
            brier,

        "logloss":
            logloss,
    }


def main():
    con = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    try:
        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        schema = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='schema_version'
            """
        ).fetchone()

        if (
            not project
            or project[0]
            != EXPECTED_PROJECT
        ):
            raise RuntimeError(
                "Wrong project database."
            )

        if (
            not schema
            or schema[0]
            != EXPECTED_SCHEMA
        ):
            raise RuntimeError(
                f"Expected schema {EXPECTED_SCHEMA}, "
                f"got {schema[0] if schema else None}"
            )

        rows = con.execute(
            """
            SELECT
                s.event_id,
                s.league_key,
                s.kickoff_utc,
                s.home_goals,
                s.away_goals,
                s.freeze_id,

                q.market_code,
                q.line_key,
                q.line_value,
                q.outcome_code,
                q.odds_decimal,
                q.raw_implied_prob,
                q.source_probability

            FROM v_similarity_eligible s

            JOIN market_quotes q
              ON q.freeze_id =
                 s.freeze_id

            WHERE s.evidence_class =
                  'LEGACY_AUDITED'

            ORDER BY
                s.kickoff_utc,
                s.event_id,
                q.market_code,
                q.line_value,
                q.outcome_code
            """
        ).fetchall()

        events = defaultdict(
            lambda: {
                "quotes": {},
            }
        )

        for row in rows:
            (
                event_id,
                league_key,
                kickoff_utc,
                home_goals,
                away_goals,
                freeze_id,
                market_code,
                line_key,
                line_value,
                outcome_code,
                odds_decimal,
                raw_implied_prob,
                source_probability,
            ) = row

            e = events[
                event_id
            ]

            e[
                "event_id"
            ] = event_id

            e[
                "league_key"
            ] = league_key

            e[
                "kickoff_utc"
            ] = kickoff_utc

            e[
                "home_goals"
            ] = home_goals

            e[
                "away_goals"
            ] = away_goals

            e[
                "freeze_id"
            ] = freeze_id

            key = (
                market_code,
                line_key,
                outcome_code,
            )

            if key in e[
                "quotes"
            ]:
                raise RuntimeError(
                    f"Duplicate quote key "
                    f"{event_id} {key}"
                )

            e[
                "quotes"
            ][
                key
            ] = {
                "line_value":
                    line_value,

                "odds":
                    float(
                        odds_decimal
                    ),

                "raw_implied":
                    float(
                        raw_implied_prob
                    ),

                "source_probability":
                    (
                        float(
                            source_probability
                        )
                        if source_probability
                        is not None
                        else None
                    ),
            }

        if (
            len(events)
            != EXPECTED_EVENTS
        ):
            raise RuntimeError(
                f"Expected {EXPECTED_EVENTS} events, "
                f"got {len(events)}"
            )

        # ====================================================
        # BASIC COVERAGE
        # ====================================================

        quote_counts = Counter(
            len(
                e["quotes"]
            )
            for e in events.values()
        )

        if quote_counts != Counter(
            {
                EXPECTED_QUOTES_PER_EVENT:
                    EXPECTED_EVENTS
            }
        ):
            raise RuntimeError(
                f"Quote coverage changed: "
                f"{quote_counts}"
            )

        league_counts = Counter(
            e[
                "league_key"
            ]
            for e in events.values()
        )

        kickoffs = sorted(
            e[
                "kickoff_utc"
            ]
            for e in events.values()
        )

        # ====================================================
        # MARKET INTERNAL CONSISTENCY
        # ====================================================

        source_sum_errors = []

        source_vs_normalized = []

        overrounds = defaultdict(
            list
        )

        monotonic_violations = []

        one_odds_count = 0

        feature_values = defaultdict(
            list
        )

        calibration = {
            "O1.5": [],
            "O2.5": [],
            "O3.5": [],
        }

        one_x_two_logloss = []

        one_x_two_brier = []

        one_x_two_accuracy = []

        for event_id, e in events.items():
            q = e[
                "quotes"
            ]

            # ----------------------------------------------
            # 1X2
            # ----------------------------------------------

            x_keys = [
                (
                    "1X2",
                    "",
                    "HOME",
                ),
                (
                    "1X2",
                    "",
                    "DRAW",
                ),
                (
                    "1X2",
                    "",
                    "AWAY",
                ),
            ]

            x_quotes = [
                q[key]
                for key in x_keys
            ]

            if any(
                x[
                    "source_probability"
                ]
                is None
                for x in x_quotes
            ):
                raise RuntimeError(
                    f"Missing 1X2 source probability: "
                    f"{event_id}"
                )

            x_source = [
                x[
                    "source_probability"
                ]
                for x in x_quotes
            ]

            x_raw = [
                x[
                    "raw_implied"
                ]
                for x in x_quotes
            ]

            x_raw_sum = sum(
                x_raw
            )

            source_sum_errors.append(
                abs(
                    sum(
                        x_source
                    )
                    - 1.0
                )
            )

            overrounds[
                "1X2"
            ].append(
                x_raw_sum - 1.0
            )

            x_normalized = [
                p / x_raw_sum
                for p in x_raw
            ]

            for a, b in zip(
                x_source,
                x_normalized,
            ):
                source_vs_normalized.append(
                    abs(
                        a - b
                    )
                )

            p_home, p_draw, p_away = (
                x_source
            )

            feature_values[
                "p_home"
            ].append(
                p_home
            )

            feature_values[
                "p_draw"
            ].append(
                p_draw
            )

            feature_values[
                "p_away"
            ].append(
                p_away
            )

            if (
                e["home_goals"]
                > e["away_goals"]
            ):
                actual_index = 0

            elif (
                e["home_goals"]
                == e["away_goals"]
            ):
                actual_index = 1

            else:
                actual_index = 2

            one_x_two_logloss.append(
                -safe_log(
                    x_source[
                        actual_index
                    ]
                )
            )

            y = [
                0.0,
                0.0,
                0.0,
            ]

            y[
                actual_index
            ] = 1.0

            one_x_two_brier.append(
                sum(
                    (
                        x_source[i]
                        - y[i]
                    ) ** 2
                    for i in range(3)
                )
            )

            predicted_index = max(
                range(3),
                key=lambda i:
                    x_source[i],
            )

            one_x_two_accuracy.append(
                1
                if predicted_index
                == actual_index
                else 0
            )

            # ----------------------------------------------
            # TOTALS LADDER
            # ----------------------------------------------

            p_over_ladder = []

            total_goals = (
                e["home_goals"]
                + e["away_goals"]
            )

            for line in TOTAL_LINES:
                lk = f"{line:.1f}"

                over_key = (
                    "TOTALS",
                    lk,
                    "OVER",
                )

                under_key = (
                    "TOTALS",
                    lk,
                    "UNDER",
                )

                over = q[
                    over_key
                ]

                under = q[
                    under_key
                ]

                if (
                    over[
                        "source_probability"
                    ]
                    is None
                    or under[
                        "source_probability"
                    ]
                    is None
                ):
                    raise RuntimeError(
                        "Missing totals "
                        f"probability: "
                        f"{event_id} {line}"
                    )

                source_sum_errors.append(
                    abs(
                        over[
                            "source_probability"
                        ]
                        + under[
                            "source_probability"
                        ]
                        - 1.0
                    )
                )

                raw_sum = (
                    over[
                        "raw_implied"
                    ]
                    + under[
                        "raw_implied"
                    ]
                )

                overrounds[
                    f"TOTAL_{lk}"
                ].append(
                    raw_sum - 1.0
                )

                norm_over = (
                    over[
                        "raw_implied"
                    ]
                    / raw_sum
                )

                norm_under = (
                    under[
                        "raw_implied"
                    ]
                    / raw_sum
                )

                source_vs_normalized.append(
                    abs(
                        over[
                            "source_probability"
                        ]
                        - norm_over
                    )
                )

                source_vs_normalized.append(
                    abs(
                        under[
                            "source_probability"
                        ]
                        - norm_under
                    )
                )

                p_over = over[
                    "source_probability"
                ]

                p_over_ladder.append(
                    (
                        line,
                        p_over,
                    )
                )

                feature_values[
                    f"p_over_{lk}"
                ].append(
                    p_over
                )

                if (
                    over[
                        "odds"
                    ] == 1.0
                ):
                    one_odds_count += 1

                if (
                    under[
                        "odds"
                    ] == 1.0
                ):
                    one_odds_count += 1

                if line in (
                    1.5,
                    2.5,
                    3.5,
                ):
                    label = (
                        f"O{line:.1f}"
                    )

                    calibration[
                        label
                    ].append(
                        (
                            p_over,
                            1
                            if total_goals
                            > line
                            else 0,
                        )
                    )

            for i in range(
                len(
                    p_over_ladder
                )
                - 1
            ):
                current_line, current_p = (
                    p_over_ladder[i]
                )

                next_line, next_p = (
                    p_over_ladder[
                        i + 1
                    ]
                )

                if (
                    next_p
                    > current_p
                    + 1e-12
                ):
                    monotonic_violations.append(
                        {
                            "event_id":
                                event_id,

                            "from_line":
                                current_line,

                            "from_probability":
                                current_p,

                            "to_line":
                                next_line,

                            "to_probability":
                                next_p,
                        }
                    )

        # ====================================================
        # FEATURE VARIABILITY
        # ====================================================

        feature_stats = {}

        selected_features = [
            "p_home",
            "p_draw",
            "p_away",
            "p_over_1.5",
            "p_over_2.5",
            "p_over_3.5",
        ]

        for name in selected_features:
            values = feature_values[
                name
            ]

            feature_stats[
                name
            ] = {
                "min":
                    min(values),

                "max":
                    max(values),

                "mean":
                    mean(values),

                "std":
                    pstdev(
                        values
                    ),
            }

        # ====================================================
        # OVERROUND SUMMARY
        # ====================================================

        overround_stats = {}

        for market, values in sorted(
            overrounds.items()
        ):
            overround_stats[
                market
            ] = {
                "min":
                    min(values),

                "median":
                    median(values),

                "mean":
                    mean(values),

                "max":
                    max(values),
            }

        # ====================================================
        # CALIBRATION SUMMARY
        # ====================================================

        calibration_summary = {
            key:
                binary_metrics(
                    values
                )
            for key, values
            in calibration.items()
        }

        x1x2 = {
            "n":
                len(events),

            "accuracy":
                mean(
                    one_x_two_accuracy
                ),

            "logloss":
                mean(
                    one_x_two_logloss
                ),

            "brier":
                mean(
                    one_x_two_brier
                ),
        }

        report = {
            "project_id":
                EXPECTED_PROJECT,

            "audit_version":
                "ODDS_GEOMETRY_V1",

            "canonical_events":
                len(events),

            "league_counts":
                dict(
                    sorted(
                        league_counts.items()
                    )
                ),

            "first_kickoff_utc":
                kickoffs[0],

            "last_kickoff_utc":
                kickoffs[-1],

            "quote_count_distribution":
                {
                    str(k): v
                    for k, v
                    in sorted(
                        quote_counts.items()
                    )
                },

            "source_probability_sum": {
                "max_absolute_error":
                    max(
                        source_sum_errors
                    ),

                "mean_absolute_error":
                    mean(
                        source_sum_errors
                    ),
            },

            "source_vs_normalized_inverse_odds": {
                "mean_absolute_difference":
                    mean(
                        source_vs_normalized
                    ),

                "max_absolute_difference":
                    max(
                        source_vs_normalized
                    ),
            },

            "totals_monotonicity_violations":
                len(
                    monotonic_violations
                ),

            "odds_equal_1_count":
                one_odds_count,

            "feature_stats":
                feature_stats,

            "overround":
                overround_stats,

            "bookmaker_baseline": {
                "1x2":
                    x1x2,

                **calibration_summary,
            },

            "monotonicity_examples":
                monotonic_violations[:20],
        }

        REPORT.write_text(
            json.dumps(
                report,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        print("=" * 104)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "ODDS GEOMETRY AUDIT V1"
        )
        print("=" * 104)

        print(
            f"Canonical events                : "
            f"{len(events)}"
        )

        print(
            f"First kickoff                   : "
            f"{kickoffs[0]}"
        )

        print(
            f"Last kickoff                    : "
            f"{kickoffs[-1]}"
        )

        print(
            f"Quote coverage                  : "
            f"{dict(quote_counts)}"
        )

        print()
        print("LEAGUE SAMPLE")
        print("-" * 104)

        for league, count in sorted(
            league_counts.items()
        ):
            print(
                f"{league:<28} "
                f"{count:>4}"
            )

        print()
        print("PROBABILITY / PRICE INTEGRITY")
        print("-" * 104)

        print(
            f"Max source probability sum error: "
            f"{max(source_sum_errors):.12f}"
        )

        print(
            f"Mean source-vs-normalized diff  : "
            f"{mean(source_vs_normalized):.8f}"
        )

        print(
            f"Max source-vs-normalized diff   : "
            f"{max(source_vs_normalized):.8f}"
        )

        print(
            f"Totals monotonicity violations  : "
            f"{len(monotonic_violations)}"
        )

        print(
            f"Odds exactly 1.00               : "
            f"{one_odds_count}"
        )

        print()
        print("CORE FEATURE VARIABILITY")
        print("-" * 104)

        for name in selected_features:
            s = feature_stats[
                name
            ]

            print(
                f"{name:<18} "
                f"min={s['min']:.4f} "
                f"max={s['max']:.4f} "
                f"mean={s['mean']:.4f} "
                f"std={s['std']:.4f}"
            )

        print()
        print("BOOKMAKER BASELINE")
        print("-" * 104)

        print(
            f"1X2 accuracy                    : "
            f"{x1x2['accuracy']:.4f}"
        )

        print(
            f"1X2 logloss                     : "
            f"{x1x2['logloss']:.4f}"
        )

        print(
            f"1X2 Brier                       : "
            f"{x1x2['brier']:.4f}"
        )

        for label in (
            "O1.5",
            "O2.5",
            "O3.5",
        ):
            m = calibration_summary[
                label
            ]

            print(
                f"{label:<4} "
                f"meanP={m['mean_probability']:.4f} "
                f"actual={m['actual_rate']:.4f} "
                f"Brier={m['brier']:.4f} "
                f"LL={m['logloss']:.4f}"
            )

        print()
        print(
            f"Report                          : "
            f"{REPORT}"
        )

        print(
            "SQLite opened                   : READ ONLY"
        )

        print(
            "SQLite writes                   : 0"
        )

        print(
            "STATUS                          : AUDIT_PASS"
        )

        print("=" * 104)

    finally:
        con.close()


if __name__ == "__main__":
    main()
