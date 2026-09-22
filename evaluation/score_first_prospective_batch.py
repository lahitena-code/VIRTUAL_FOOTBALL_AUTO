from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
OUT = ROOT / "reports" / "first_prospective_batch_scorecard.json"

POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"


def clip(p):
    return min(max(float(p), 1e-12), 1.0 - 1e-12)


def binary_ll(p, y):
    p = clip(p)
    return -(y * math.log(p) + (1-y) * math.log(1-p))


def pct(x, n):
    return 100.0 * x / n if n else 0.0


def main():
    con = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    rows = con.execute(
        """
        SELECT
            a.audit_id,
            a.created_at_utc,
            a.event_id,
            a.details_json,
            ro.home_goals,
            ro.away_goals,
            ro.observed_at_utc

        FROM audit_log a

        JOIN verified_results vr
          ON vr.event_id=a.event_id

        JOIN result_observations ro
          ON ro.result_observation_id=
             vr.result_observation_id

        WHERE
            a.component='decision.shadow'
            AND a.code=?

        ORDER BY
            json_extract(a.details_json,'$.kickoff_utc'),
            a.event_id
        """,
        (POLICY,),
    ).fetchall()

    con.close()

    if len(rows) != 29:
        raise RuntimeError(
            f"Expected 29 settled strict shadows, got {len(rows)}"
        )

    market_hits = {
        "1X2": 0,
        "O/U1.5": 0,
        "O/U2.5": 0,
        "O/U3.5": 0,
        "PRIMARY": 0,
    }

    ll = {
        "1X2": [],
        "O1.5": [],
        "O2.5": [],
        "O3.5": [],
    }

    brier = {
        "1X2": [],
        "O1.5": [],
        "O2.5": [],
        "O3.5": [],
    }

    confidence_bands = defaultdict(
        lambda: {
            "n": 0,
            "hits": 0,
        }
    )

    rounds = defaultdict(
        lambda: {
            "n": 0,
            "1X2": 0,
            "O/U1.5": 0,
            "O/U2.5": 0,
            "O/U3.5": 0,
            "PRIMARY": 0,
        }
    )

    scored = []

    for (
        audit_id,
        audit_created,
        event_id,
        details_json,
        hg,
        ag,
        observed_at,
    ) in rows:

        d = json.loads(details_json)

        p = d["probabilities"]
        p1 = p["1X2"]

        total = hg + ag

        if hg > ag:
            actual_1x2 = "HOME"
            actual_index = 0
        elif hg == ag:
            actual_1x2 = "DRAW"
            actual_index = 1
        else:
            actual_1x2 = "AWAY"
            actual_index = 2

        probs_1x2 = [
            float(p1["HOME"]),
            float(p1["DRAW"]),
            float(p1["AWAY"]),
        ]

        labels_1x2 = [
            "HOME",
            "DRAW",
            "AWAY",
        ]

        predicted_1x2 = labels_1x2[
            max(
                range(3),
                key=lambda i: probs_1x2[i],
            )
        ]

        hit_1x2 = (
            predicted_1x2 == actual_1x2
        )

        market_hits["1X2"] += int(hit_1x2)

        ll["1X2"].append(
            -math.log(
                clip(
                    probs_1x2[actual_index]
                )
            )
        )

        yvec = [0.0, 0.0, 0.0]
        yvec[actual_index] = 1.0

        brier["1X2"].append(
            sum(
                (
                    probs_1x2[i]
                    - yvec[i]
                ) ** 2
                for i in range(3)
            )
        )

        market_rows = []

        for line_label, line_value in (
            ("1.5", 1.5),
            ("2.5", 2.5),
            ("3.5", 3.5),
        ):
            key = f"O{line_label}"
            over_p = float(p[key])

            actual_over = int(
                total > line_value
            )

            if over_p >= 0.5:
                pick = f"O{line_label}"
                conf = over_p
                hit = bool(actual_over)
            else:
                pick = f"U{line_label}"
                conf = 1.0 - over_p
                hit = not bool(actual_over)

            metric_name = f"O/U{line_label}"

            market_hits[
                metric_name
            ] += int(hit)

            ll[key].append(
                binary_ll(
                    over_p,
                    actual_over,
                )
            )

            brier[key].append(
                (
                    over_p
                    - actual_over
                ) ** 2
            )

            band_low = int(
                conf * 10
            ) * 10

            if band_low >= 100:
                band_low = 90

            band = (
                f"{band_low:02d}-"
                f"{band_low+9:02d}%"
            )

            confidence_bands[band]["n"] += 1
            confidence_bands[band]["hits"] += int(hit)

            market_rows.append({
                "market":
                    metric_name,

                "pick":
                    pick,

                "confidence":
                    conf,

                "hit":
                    hit,
            })

        # Mechanical primary selector used in the first display.
        one_x_two_conf = max(
            probs_1x2
        )

        candidates = [
            (
                "1X2 " + predicted_1x2,
                one_x_two_conf,
                hit_1x2,
            )
        ]

        for mr in market_rows:
            candidates.append(
                (
                    mr["pick"],
                    mr["confidence"],
                    mr["hit"],
                )
            )

        primary = max(
            candidates,
            key=lambda x: x[1],
        )

        primary_hit = bool(
            primary[2]
        )

        market_hits[
            "PRIMARY"
        ] += int(
            primary_hit
        )

        kickoff = d[
            "kickoff_utc"
        ]

        round_key = kickoff

        rounds[
            round_key
        ]["n"] += 1

        rounds[
            round_key
        ]["1X2"] += int(
            hit_1x2
        )

        for mr in market_rows:
            rounds[
                round_key
            ][
                mr["market"]
            ] += int(
                mr["hit"]
            )

        rounds[
            round_key
        ][
            "PRIMARY"
        ] += int(
            primary_hit
        )

        scored.append({
            "audit_id":
                audit_id,

            "event_id":
                event_id,

            "kickoff_utc":
                kickoff,

            "home":
                d["home"],

            "away":
                d["away"],

            "score":
                f"{hg}-{ag}",

            "actual_1x2":
                actual_1x2,

            "predicted_1x2":
                predicted_1x2,

            "hit_1x2":
                hit_1x2,

            "markets":
                market_rows,

            "mechanical_primary":
                primary[0],

            "primary_confidence":
                primary[1],

            "primary_hit":
                primary_hit,

            "prediction_created_at":
                d[
                    "prediction_created_at_utc"
                ],

            "result_observed_at":
                observed_at,
        })

    n = len(scored)

    summary = {
        key: {
            "wins":
                wins,

            "losses":
                n - wins,

            "n":
                n,

            "accuracy":
                wins / n,
        }
        for key, wins
        in market_hits.items()
    }

    metrics = {
        "1X2": {
            "logloss":
                sum(ll["1X2"])
                / n,

            "brier":
                sum(brier["1X2"])
                / n,
        }
    }

    for key in (
        "O1.5",
        "O2.5",
        "O3.5",
    ):
        metrics[key] = {
            "logloss":
                sum(ll[key])
                / n,

            "brier":
                sum(brier[key])
                / n,
        }

    report = {
        "policy":
            POLICY,

        "settled_strict_shadows":
            n,

        "accuracy":
            summary,

        "probability_metrics":
            metrics,

        "confidence_bands":
            dict(
                sorted(
                    confidence_bands.items()
                )
            ),

        "rounds":
            dict(
                sorted(
                    rounds.items()
                )
            ),

        "matches":
            scored,
    }

    OUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 118)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "FIRST PROSPECTIVE BATCH SCORECARD"
    )
    print("=" * 118)

    print(
        f"Strict settled predictions : {n}"
    )

    print()
    print("MARKET ACCURACY")
    print("-" * 118)

    for key in (
        "PRIMARY",
        "O/U1.5",
        "O/U2.5",
        "O/U3.5",
        "1X2",
    ):
        s = summary[key]

        print(
            f"{key:<12} "
            f"{s['wins']:>2}/{s['n']:<2} "
            f"= {pct(s['wins'], s['n']):>6.2f}% "
            f"| losses={s['losses']}"
        )

    print()
    print("PROBABILITY QUALITY")
    print("-" * 118)

    for key in (
        "1X2",
        "O1.5",
        "O2.5",
        "O3.5",
    ):
        m = metrics[key]

        print(
            f"{key:<6} "
            f"LL={m['logloss']:.4f} "
            f"Brier={m['brier']:.4f}"
        )

    print()
    print("ROUND PERFORMANCE")
    print("-" * 118)

    for kickoff, r in sorted(
        rounds.items()
    ):
        print(
            f"{kickoff:<22} "
            f"n={r['n']:<2} "
            f"PRIMARY={r['PRIMARY']}/{r['n']} "
            f"O15={r['O/U1.5']}/{r['n']} "
            f"O25={r['O/U2.5']}/{r['n']} "
            f"O35={r['O/U3.5']}/{r['n']} "
            f"1X2={r['1X2']}/{r['n']}"
        )

    print()
    print("PRIMARY MISSES")
    print("-" * 118)

    misses = [
        x
        for x in scored
        if not x[
            "primary_hit"
        ]
    ]

    if not misses:
        print("None")
    else:
        for x in misses:
            print(
                f"{x['home']}-{x['away']:<18} "
                f"{x['score']:<5} "
                f"{x['mechanical_primary']:<10} "
                f"conf={x['primary_confidence']:.3f}"
            )

    print()
    print(
        f"Report                    : {OUT}"
    )

    print(
        "SQLite opened             : READ ONLY"
    )

    print(
        "Predictions modified      : NO"
    )

    print(
        "Results modified          : NO"
    )

    print(
        "STATUS                    : SCORECARD_PASS"
    )

    print("=" * 118)


if __name__ == "__main__":
    main()
