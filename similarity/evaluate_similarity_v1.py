from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"

REPORT = (
    ROOT
    / "reports"
    / "similarity_v1_walk_forward.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SCHEMA = "7"
EXPECTED_EVENTS = 769

MIN_HISTORY = 120

EPS = 1e-12

CORE_FEATURES = (
    "p_home",
    "p_draw",
    "p_away",
    "p_o15",
    "p_o25",
    "p_o35",
)


def clip_binary(p):
    return min(
        max(
            float(p),
            0.01,
        ),
        0.99,
    )


def normalize_1x2(values):
    arr = np.asarray(
        values,
        dtype=float,
    )

    arr = np.clip(
        arr,
        0.01,
        None,
    )

    total = float(
        arr.sum()
    )

    if total <= 0:
        raise RuntimeError(
            "Invalid 1X2 probability vector."
        )

    return arr / total


def binary_logloss(p, y):
    p = clip_binary(p)

    return -(
        y * math.log(p)
        + (1 - y)
        * math.log(1 - p)
    )


def multiclass_logloss(
    probs,
    actual_index,
):
    p = float(
        probs[
            actual_index
        ]
    )

    p = min(
        max(
            p,
            0.01,
        ),
        0.99,
    )

    return -math.log(p)


def multiclass_brier(
    probs,
    actual_index,
):
    y = np.zeros(
        3,
        dtype=float,
    )

    y[
        actual_index
    ] = 1.0

    return float(
        np.sum(
            (
                np.asarray(
                    probs
                )
                - y
            )
            ** 2
        )
    )


def weighted_average(
    values,
    weights,
):
    values = np.asarray(
        values,
        dtype=float,
    )

    weights = np.asarray(
        weights,
        dtype=float,
    )

    total = float(
        weights.sum()
    )

    if total <= 0:
        return np.mean(
            values,
            axis=0,
        )

    return np.average(
        values,
        axis=0,
        weights=weights,
    )


def build_event_rows(con):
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
            q.outcome_code,
            q.source_probability

        FROM v_similarity_eligible s

        JOIN market_quotes q
          ON q.freeze_id =
             s.freeze_id

        WHERE s.evidence_class =
              'LEGACY_AUDITED'

        ORDER BY
            s.kickoff_utc,
            s.event_id
        """
    ).fetchall()

    events = {}

    for (
        event_id,
        league_key,
        kickoff_utc,
        hg,
        ag,
        freeze_id,
        market_code,
        line_key,
        outcome_code,
        source_probability,
    ) in rows:

        if event_id not in events:
            events[
                event_id
            ] = {
                "event_id":
                    event_id,

                "league_key":
                    league_key,

                "kickoff_utc":
                    kickoff_utc,

                "home_goals":
                    int(hg),

                "away_goals":
                    int(ag),

                "freeze_id":
                    freeze_id,

                "q":
                    {},
            }

        events[
            event_id
        ][
            "q"
        ][
            (
                market_code,
                line_key,
                outcome_code,
            )
        ] = float(
            source_probability
        )

    output = []

    for event in events.values():
        q = event[
            "q"
        ]

        p_home = q[
            (
                "1X2",
                "",
                "HOME",
            )
        ]

        p_draw = q[
            (
                "1X2",
                "",
                "DRAW",
            )
        ]

        p_away = q[
            (
                "1X2",
                "",
                "AWAY",
            )
        ]

        p_o15 = q[
            (
                "TOTALS",
                "1.5",
                "OVER",
            )
        ]

        p_o25 = q[
            (
                "TOTALS",
                "2.5",
                "OVER",
            )
        ]

        p_o35 = q[
            (
                "TOTALS",
                "3.5",
                "OVER",
            )
        ]

        total_goals = (
            event[
                "home_goals"
            ]
            + event[
                "away_goals"
            ]
        )

        if (
            event["home_goals"]
            > event["away_goals"]
        ):
            y_1x2 = 0

        elif (
            event["home_goals"]
            == event["away_goals"]
        ):
            y_1x2 = 1

        else:
            y_1x2 = 2

        output.append({
            "event_id":
                event[
                    "event_id"
                ],

            "league_key":
                event[
                    "league_key"
                ],

            "kickoff_utc":
                event[
                    "kickoff_utc"
                ],

            "features":
                np.array(
                    [
                        p_home,
                        p_draw,
                        p_away,
                        p_o15,
                        p_o25,
                        p_o35,
                    ],
                    dtype=float,
                ),

            "baseline_1x2":
                np.array(
                    [
                        p_home,
                        p_draw,
                        p_away,
                    ],
                    dtype=float,
                ),

            "baseline_binary":
                {
                    "O1.5":
                        p_o15,

                    "O2.5":
                        p_o25,

                    "O3.5":
                        p_o35,
                },

            "y_1x2":
                y_1x2,

            "y_binary":
                {
                    "O1.5":
                        int(
                            total_goals
                            > 1.5
                        ),

                    "O2.5":
                        int(
                            total_goals
                            > 2.5
                        ),

                    "O3.5":
                        int(
                            total_goals
                            > 3.5
                        ),
                },
        })

    output.sort(
        key=lambda x: (
            x[
                "kickoff_utc"
            ],
            x[
                "event_id"
            ],
        )
    )

    return output


def neighbor_set(
    target,
    history,
    k,
):
    if len(history) < k:
        return None

    matrix = np.stack(
        [
            row[
                "features"
            ]
            for row in history
        ]
    )

    # --------------------------------------------------------
    # STRICTLY HISTORICAL STANDARDIZATION
    #
    # Mean/std are calculated only from matches that occurred
    # before the target kickoff.
    # --------------------------------------------------------

    mu = matrix.mean(
        axis=0
    )

    sigma = matrix.std(
        axis=0
    )

    # Probability dimensions with tiny historical variance
    # must not explode the distance metric.
    sigma = np.maximum(
        sigma,
        0.02,
    )

    z_history = (
        matrix - mu
    ) / sigma

    z_target = (
        target[
            "features"
        ]
        - mu
    ) / sigma

    distances = np.sqrt(
        np.mean(
            (
                z_history
                - z_target
            )
            ** 2,
            axis=1,
        )
    )

    order = np.argsort(
        distances
    )[:k]

    selected = [
        history[
            int(i)
        ]
        for i in order
    ]

    selected_distances = np.array(
        [
            distances[
                int(i)
            ]
            for i in order
        ],
        dtype=float,
    )

    # Inverse-distance weighting.
    weights = 1.0 / (
        selected_distances
        + 0.25
    )

    # League awareness without starving the small leagues.
    #
    # Same-league examples get 50% additional weight,
    # but cross-league examples remain available.
    same_league = np.array(
        [
            1.0
            if row[
                "league_key"
            ]
            == target[
                "league_key"
            ]
            else 0.0
            for row in selected
        ]
    )

    weights *= (
        1.0
        + 0.50
        * same_league
    )

    return {
        "rows":
            selected,

        "weights":
            weights,

        "distances":
            selected_distances,

        "same_league_count":
            int(
                same_league.sum()
            ),
    }


def predict_knn(
    target,
    neighbors,
):
    rows = neighbors[
        "rows"
    ]

    weights = neighbors[
        "weights"
    ]

    onehot = []

    for row in rows:
        y = np.zeros(
            3,
            dtype=float,
        )

        y[
            row[
                "y_1x2"
            ]
        ] = 1.0

        onehot.append(
            y
        )

    p_1x2 = normalize_1x2(
        weighted_average(
            onehot,
            weights,
        )
    )

    binary = {}

    for market in (
        "O1.5",
        "O2.5",
        "O3.5",
    ):
        binary[
            market
        ] = clip_binary(
            weighted_average(
                [
                    row[
                        "y_binary"
                    ][
                        market
                    ]
                    for row in rows
                ],
                weights,
            )
        )

    return (
        p_1x2,
        binary,
    )


def predict_hybrid(
    target,
    neighbors,
    alpha=0.50,
):
    rows = neighbors[
        "rows"
    ]

    weights = neighbors[
        "weights"
    ]

    # --------------------------------------------------------
    # 1X2 LOCAL RESIDUAL
    # --------------------------------------------------------

    actual_vectors = []

    baseline_vectors = []

    for row in rows:
        y = np.zeros(
            3,
            dtype=float,
        )

        y[
            row[
                "y_1x2"
            ]
        ] = 1.0

        actual_vectors.append(
            y
        )

        baseline_vectors.append(
            row[
                "baseline_1x2"
            ]
        )

    neighbor_actual = weighted_average(
        actual_vectors,
        weights,
    )

    neighbor_book = weighted_average(
        baseline_vectors,
        weights,
    )

    residual = (
        neighbor_actual
        - neighbor_book
    )

    hybrid_1x2 = normalize_1x2(
        target[
            "baseline_1x2"
        ]
        + alpha
        * residual
    )

    # --------------------------------------------------------
    # TOTALS LOCAL RESIDUAL
    # --------------------------------------------------------

    hybrid_binary = {}

    for market in (
        "O1.5",
        "O2.5",
        "O3.5",
    ):
        neighbor_actual = weighted_average(
            [
                row[
                    "y_binary"
                ][
                    market
                ]
                for row in rows
            ],
            weights,
        )

        neighbor_book = weighted_average(
            [
                row[
                    "baseline_binary"
                ][
                    market
                ]
                for row in rows
            ],
            weights,
        )

        residual = (
            neighbor_actual
            - neighbor_book
        )

        hybrid_binary[
            market
        ] = clip_binary(
            target[
                "baseline_binary"
            ][
                market
            ]
            + alpha
            * residual
        )

    return (
        hybrid_1x2,
        hybrid_binary,
    )


def empty_metrics():
    return {
        "1x2_logloss": [],
        "1x2_brier": [],
        "1x2_accuracy": [],

        "O1.5_logloss": [],
        "O1.5_brier": [],

        "O2.5_logloss": [],
        "O2.5_brier": [],

        "O3.5_logloss": [],
        "O3.5_brier": [],
    }


def add_metrics(
    store,
    target,
    p_1x2,
    p_binary,
):
    y_1x2 = target[
        "y_1x2"
    ]

    store[
        "1x2_logloss"
    ].append(
        multiclass_logloss(
            p_1x2,
            y_1x2,
        )
    )

    store[
        "1x2_brier"
    ].append(
        multiclass_brier(
            p_1x2,
            y_1x2,
        )
    )

    store[
        "1x2_accuracy"
    ].append(
        int(
            int(
                np.argmax(
                    p_1x2
                )
            )
            == y_1x2
        )
    )

    for market in (
        "O1.5",
        "O2.5",
        "O3.5",
    ):
        y = target[
            "y_binary"
        ][
            market
        ]

        p = p_binary[
            market
        ]

        store[
            f"{market}_logloss"
        ].append(
            binary_logloss(
                p,
                y,
            )
        )

        store[
            f"{market}_brier"
        ].append(
            (
                p - y
            )
            ** 2
        )


def summarize(store):
    return {
        key:
            float(
                np.mean(
                    values
                )
            )
        for key, values
        in store.items()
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
                "Expected schema 7."
            )

        events = build_event_rows(
            con
        )

    finally:
        con.close()

    if len(events) != EXPECTED_EVENTS:
        raise RuntimeError(
            f"Expected {EXPECTED_EVENTS} "
            f"events, got {len(events)}"
        )

    # ========================================================
    # KICKOFF GROUPS
    #
    # All events sharing a kickoff are evaluated before any
    # of them are appended to history.
    # ========================================================

    groups = defaultdict(
        list
    )

    for event in events:
        groups[
            event[
                "kickoff_utc"
            ]
        ].append(event)

    ordered_kickoffs = sorted(
        groups
    )

    history = []

    models = {
        "BOOKMAKER":
            empty_metrics(),

        "KNN40":
            empty_metrics(),

        "HYBRID40":
            empty_metrics(),

        "HYBRID80":
            empty_metrics(),
    }

    by_league = defaultdict(
        lambda: {
            name:
                empty_metrics()
            for name in models
        }
    )

    evaluated = 0

    skipped_history = 0

    temporal_violations = 0

    same_league_k40 = []

    same_league_k80 = []

    nearest_distances = []

    target_records = []

    for kickoff in ordered_kickoffs:
        current = groups[
            kickoff
        ]

        # ----------------------------------------------
        # EVALUATE CURRENT GROUP USING PRIOR HISTORY ONLY
        # ----------------------------------------------

        for target in current:
            if len(history) < MIN_HISTORY:
                skipped_history += 1
                continue

            for row in history:
                if (
                    row[
                        "kickoff_utc"
                    ]
                    >= target[
                        "kickoff_utc"
                    ]
                ):
                    temporal_violations += 1

            n40 = neighbor_set(
                target,
                history,
                40,
            )

            n80 = neighbor_set(
                target,
                history,
                80,
            )

            if (
                n40 is None
                or n80 is None
            ):
                skipped_history += 1
                continue

            # BOOKMAKER
            book_1x2 = normalize_1x2(
                target[
                    "baseline_1x2"
                ]
            )

            book_binary = {
                key:
                    clip_binary(
                        value
                    )
                for key, value
                in target[
                    "baseline_binary"
                ].items()
            }

            # PURE KNN
            knn_1x2, knn_binary = (
                predict_knn(
                    target,
                    n40,
                )
            )

            # HYBRIDS
            h40_1x2, h40_binary = (
                predict_hybrid(
                    target,
                    n40,
                    alpha=0.50,
                )
            )

            h80_1x2, h80_binary = (
                predict_hybrid(
                    target,
                    n80,
                    alpha=0.50,
                )
            )

            predictions = {
                "BOOKMAKER":
                    (
                        book_1x2,
                        book_binary,
                    ),

                "KNN40":
                    (
                        knn_1x2,
                        knn_binary,
                    ),

                "HYBRID40":
                    (
                        h40_1x2,
                        h40_binary,
                    ),

                "HYBRID80":
                    (
                        h80_1x2,
                        h80_binary,
                    ),
            }

            for (
                name,
                (
                    p1,
                    pb,
                ),
            ) in predictions.items():

                add_metrics(
                    models[
                        name
                    ],
                    target,
                    p1,
                    pb,
                )

                add_metrics(
                    by_league[
                        target[
                            "league_key"
                        ]
                    ][
                        name
                    ],
                    target,
                    p1,
                    pb,
                )

            same_league_k40.append(
                n40[
                    "same_league_count"
                ]
            )

            same_league_k80.append(
                n80[
                    "same_league_count"
                ]
            )

            nearest_distances.append(
                float(
                    n40[
                        "distances"
                    ][0]
                )
            )

            target_records.append({
                "event_id":
                    target[
                        "event_id"
                    ],

                "league_key":
                    target[
                        "league_key"
                    ],

                "kickoff_utc":
                    target[
                        "kickoff_utc"
                    ],

                "history_size":
                    len(
                        history
                    ),

                "k40_same_league":
                    n40[
                        "same_league_count"
                    ],

                "k80_same_league":
                    n80[
                        "same_league_count"
                    ],

                "nearest_distance":
                    float(
                        n40[
                            "distances"
                        ][0]
                    ),
            })

            evaluated += 1

        # ----------------------------------------------
        # ONLY NOW MAY CURRENT ROUND ENTER HISTORY
        # ----------------------------------------------

        history.extend(
            current
        )

    if temporal_violations:
        raise RuntimeError(
            "Temporal leakage detected: "
            f"{temporal_violations}"
        )

    summary = {
        name:
            summarize(
                metrics
            )
        for name, metrics
        in models.items()
    }

    league_summary = {}

    for league, model_map in sorted(
        by_league.items()
    ):
        league_summary[
            league
        ] = {}

        for name, metrics in model_map.items():
            if not metrics[
                "1x2_logloss"
            ]:
                continue

            league_summary[
                league
            ][
                name
            ] = summarize(
                metrics
            )

    # ========================================================
    # GAINS VS BOOKMAKER
    # Positive gain = model is better.
    # ========================================================

    gains = {}

    baseline = summary[
        "BOOKMAKER"
    ]

    for name in (
        "KNN40",
        "HYBRID40",
        "HYBRID80",
    ):
        current = summary[
            name
        ]

        gains[
            name
        ] = {
            "1x2_logloss_gain":
                baseline[
                    "1x2_logloss"
                ]
                - current[
                    "1x2_logloss"
                ],

            "1x2_brier_gain":
                baseline[
                    "1x2_brier"
                ]
                - current[
                    "1x2_brier"
                ],

            "O1.5_logloss_gain":
                baseline[
                    "O1.5_logloss"
                ]
                - current[
                    "O1.5_logloss"
                ],

            "O2.5_logloss_gain":
                baseline[
                    "O2.5_logloss"
                ]
                - current[
                    "O2.5_logloss"
                ],

            "O3.5_logloss_gain":
                baseline[
                    "O3.5_logloss"
                ]
                - current[
                    "O3.5_logloss"
                ],
        }

    report = {
        "project_id":
            EXPECTED_PROJECT,

        "evaluation_version":
            "SIMILARITY_V1_WALK_FORWARD",

        "feature_set":
            list(
                CORE_FEATURES
            ),

        "min_history":
            MIN_HISTORY,

        "canonical_events":
            len(events),

        "kickoff_groups":
            len(
                ordered_kickoffs
            ),

        "evaluated_targets":
            evaluated,

        "skipped_targets":
            skipped_history,

        "temporal_violations":
            temporal_violations,

        "mean_same_league_neighbors_k40":
            float(
                np.mean(
                    same_league_k40
                )
            ),

        "mean_same_league_neighbors_k80":
            float(
                np.mean(
                    same_league_k80
                )
            ),

        "median_nearest_distance":
            float(
                np.median(
                    nearest_distances
                )
            ),

        "models":
            summary,

        "gains_vs_bookmaker":
            gains,

        "by_league":
            league_summary,

        "targets":
            target_records,
    }

    REPORT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 112)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "SIMILARITY ENGINE V1 WALK-FORWARD"
    )
    print("=" * 112)

    print(
        f"Canonical corpus                 : "
        f"{len(events)}"
    )

    print(
        f"Kickoff groups                   : "
        f"{len(ordered_kickoffs)}"
    )

    print(
        f"Minimum prior history            : "
        f"{MIN_HISTORY}"
    )

    print(
        f"Evaluated targets                : "
        f"{evaluated}"
    )

    print(
        f"Skipped early targets            : "
        f"{skipped_history}"
    )

    print(
        f"Temporal violations              : "
        f"{temporal_violations}"
    )

    print(
        f"Mean same-league neighbours K40  : "
        f"{np.mean(same_league_k40):.2f}"
    )

    print(
        f"Mean same-league neighbours K80  : "
        f"{np.mean(same_league_k80):.2f}"
    )

    print(
        f"Median nearest distance          : "
        f"{np.median(nearest_distances):.4f}"
    )

    print()
    print("OVERALL PERFORMANCE")
    print("-" * 112)

    print(
        f"{'MODEL':<12}"
        f"{'1X2_ACC':>10}"
        f"{'1X2_LL':>10}"
        f"{'1X2_BR':>10}"
        f"{'O15_LL':>10}"
        f"{'O25_LL':>10}"
        f"{'O35_LL':>10}"
    )

    for name in (
        "BOOKMAKER",
        "KNN40",
        "HYBRID40",
        "HYBRID80",
    ):
        s = summary[
            name
        ]

        print(
            f"{name:<12}"
            f"{s['1x2_accuracy']:>10.4f}"
            f"{s['1x2_logloss']:>10.4f}"
            f"{s['1x2_brier']:>10.4f}"
            f"{s['O1.5_logloss']:>10.4f}"
            f"{s['O2.5_logloss']:>10.4f}"
            f"{s['O3.5_logloss']:>10.4f}"
        )

    print()
    print("GAIN VS BOOKMAKER — POSITIVE IS BETTER")
    print("-" * 112)

    for name in (
        "KNN40",
        "HYBRID40",
        "HYBRID80",
    ):
        g = gains[
            name
        ]

        print(
            f"{name:<12} "
            f"1X2_LL={g['1x2_logloss_gain']:+.5f} "
            f"1X2_BR={g['1x2_brier_gain']:+.5f} "
            f"O15_LL={g['O1.5_logloss_gain']:+.5f} "
            f"O25_LL={g['O2.5_logloss_gain']:+.5f} "
            f"O35_LL={g['O3.5_logloss_gain']:+.5f}"
        )

    print()
    print("EVALUATED TARGETS BY LEAGUE")
    print("-" * 112)

    for league in sorted(
        league_summary
    ):
        book = league_summary[
            league
        ].get(
            "BOOKMAKER"
        )

        if book is None:
            continue

        n = len(
            by_league[
                league
            ][
                "BOOKMAKER"
            ][
                "1x2_logloss"
            ]
        )

        print(
            f"{league:<28} "
            f"n={n}"
        )

    print()
    print(
        f"Report                           : "
        f"{REPORT}"
    )

    print(
        "SQLite opened                    : READ ONLY"
    )

    print(
        "SQLite writes                    : 0"
    )

    print(
        "STATUS                           : EVALUATION_PASS"
    )

    print("=" * 112)


if __name__ == "__main__":
    main()
