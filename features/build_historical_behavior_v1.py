import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from statistics import mean, pstdev

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"

FEATURE_VERSION = "HBV1"
BUILDER_VERSION = "behavior_builder_v1.0"
CUTOFF_RULE = "STRICTLY_BEFORE_KICKOFF"


def canonical_json(obj):
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_text(text):
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def stable_snapshot_id(event_id):
    digest = sha256_text(
        f"{event_id}\x1f{FEATURE_VERSION}"
    )[:32]

    return f"BEHAV::{digest}"


def safe_mean(values):
    return (
        round(mean(values), 6)
        if values
        else None
    )


def rate(num, den):
    if not den:
        return None

    return round(num / den, 6)


# ============================================================
# TEAM HISTORY SUMMARY
# ============================================================

def summarize_team(rows, window=None):
    if window is not None:
        rows = rows[-window:]

    n = len(rows)

    if not n:
        return {
            "n": 0,
            "gf_avg": None,
            "ga_avg": None,
            "total_avg": None,
            "win_rate": None,
            "draw_rate": None,
            "loss_rate": None,
            "scored_rate": None,
            "conceded_rate": None,
            "clean_sheet_rate": None,
            "btts_rate": None,
            "over15_rate": None,
            "over25_rate": None,
            "over35_rate": None,
        }

    gf = [r["gf"] for r in rows]
    ga = [r["ga"] for r in rows]

    return {
        "n": n,

        "gf_avg":
            safe_mean(gf),

        "ga_avg":
            safe_mean(ga),

        "total_avg":
            safe_mean([
                r["gf"] + r["ga"]
                for r in rows
            ]),

        "win_rate":
            rate(
                sum(r["win"] for r in rows),
                n,
            ),

        "draw_rate":
            rate(
                sum(r["draw"] for r in rows),
                n,
            ),

        "loss_rate":
            rate(
                sum(r["loss"] for r in rows),
                n,
            ),

        "scored_rate":
            rate(
                sum(
                    r["gf"] > 0
                    for r in rows
                ),
                n,
            ),

        "conceded_rate":
            rate(
                sum(
                    r["ga"] > 0
                    for r in rows
                ),
                n,
            ),

        "clean_sheet_rate":
            rate(
                sum(
                    r["ga"] == 0
                    for r in rows
                ),
                n,
            ),

        "btts_rate":
            rate(
                sum(
                    r["gf"] > 0
                    and r["ga"] > 0
                    for r in rows
                ),
                n,
            ),

        "over15_rate":
            rate(
                sum(
                    r["gf"] + r["ga"] >= 2
                    for r in rows
                ),
                n,
            ),

        "over25_rate":
            rate(
                sum(
                    r["gf"] + r["ga"] >= 3
                    for r in rows
                ),
                n,
            ),

        "over35_rate":
            rate(
                sum(
                    r["gf"] + r["ga"] >= 4
                    for r in rows
                ),
                n,
            ),
    }


def team_pack(all_rows, role_rows):
    all_5 = summarize_team(all_rows, 5)
    all_10 = summarize_team(all_rows, 10)
    all_20 = summarize_team(all_rows, 20)

    role_5 = summarize_team(role_rows, 5)
    role_10 = summarize_team(role_rows, 10)
    role_20 = summarize_team(role_rows, 20)

    def delta(a, b, key):
        x = a.get(key)
        y = b.get(key)

        if x is None or y is None:
            return None

        return round(x - y, 6)

    return {
        "history_count":
            len(all_rows),

        "role_history_count":
            len(role_rows),

        "all_history":
            summarize_team(all_rows),

        "last5":
            all_5,

        "last10":
            all_10,

        "last20":
            all_20,

        "role_last5":
            role_5,

        "role_last10":
            role_10,

        "role_last20":
            role_20,

        "trend_5_vs_20": {
            "gf_avg":
                delta(
                    all_5,
                    all_20,
                    "gf_avg",
                ),

            "ga_avg":
                delta(
                    all_5,
                    all_20,
                    "ga_avg",
                ),

            "btts_rate":
                delta(
                    all_5,
                    all_20,
                    "btts_rate",
                ),

            "over25_rate":
                delta(
                    all_5,
                    all_20,
                    "over25_rate",
                ),
        },
    }


# ============================================================
# LEAGUE HISTORY SUMMARY
# ============================================================

def summarize_league(rows, window=None):
    if window is not None:
        rows = rows[-window:]

    n = len(rows)

    if not n:
        return {
            "n": 0,
            "home_goals_avg": None,
            "away_goals_avg": None,
            "total_goals_avg": None,
            "total_goals_std": None,
            "home_win_rate": None,
            "draw_rate": None,
            "away_win_rate": None,
            "btts_rate": None,
            "over15_rate": None,
            "over25_rate": None,
            "over35_rate": None,
        }

    totals = [
        r["home_goals"]
        + r["away_goals"]
        for r in rows
    ]

    return {
        "n": n,

        "home_goals_avg":
            safe_mean([
                r["home_goals"]
                for r in rows
            ]),

        "away_goals_avg":
            safe_mean([
                r["away_goals"]
                for r in rows
            ]),

        "total_goals_avg":
            safe_mean(totals),

        "total_goals_std":
            round(
                pstdev(totals),
                6,
            )
            if len(totals) > 1
            else 0.0,

        "home_win_rate":
            rate(
                sum(
                    r["home_goals"]
                    > r["away_goals"]
                    for r in rows
                ),
                n,
            ),

        "draw_rate":
            rate(
                sum(
                    r["home_goals"]
                    == r["away_goals"]
                    for r in rows
                ),
                n,
            ),

        "away_win_rate":
            rate(
                sum(
                    r["home_goals"]
                    < r["away_goals"]
                    for r in rows
                ),
                n,
            ),

        "btts_rate":
            rate(
                sum(
                    r["home_goals"] > 0
                    and r["away_goals"] > 0
                    for r in rows
                ),
                n,
            ),

        "over15_rate":
            rate(
                sum(
                    r["home_goals"]
                    + r["away_goals"]
                    >= 2
                    for r in rows
                ),
                n,
            ),

        "over25_rate":
            rate(
                sum(
                    r["home_goals"]
                    + r["away_goals"]
                    >= 3
                    for r in rows
                ),
                n,
            ),

        "over35_rate":
            rate(
                sum(
                    r["home_goals"]
                    + r["away_goals"]
                    >= 4
                    for r in rows
                ),
                n,
            ),
    }


def league_pack(rows):
    all_summary = summarize_league(rows)

    last50 = summarize_league(
        rows,
        50,
    )

    last100 = summarize_league(
        rows,
        100,
    )

    last200 = summarize_league(
        rows,
        200,
    )

    def delta(a, b, key):
        x = a.get(key)
        y = b.get(key)

        if x is None or y is None:
            return None

        return round(
            x - y,
            6,
        )

    return {
        "history_count":
            len(rows),

        "all_history":
            all_summary,

        "last50":
            last50,

        "last100":
            last100,

        "last200":
            last200,

        "trend_50_vs_200": {
            "total_goals_avg":
                delta(
                    last50,
                    last200,
                    "total_goals_avg",
                ),

            "btts_rate":
                delta(
                    last50,
                    last200,
                    "btts_rate",
                ),

            "over25_rate":
                delta(
                    last50,
                    last200,
                    "over25_rate",
                ),
        },
    }


# ============================================================
# HEAD TO HEAD
# ============================================================

def h2h_summary(
    rows,
    home_team_key,
    away_team_key,
    window=None,
):
    if window is not None:
        rows = rows[-window:]

    perspective = []

    for row in rows:
        if (
            row["home_team_key"]
            == home_team_key
        ):
            gf = row["home_goals"]
            ga = row["away_goals"]

        elif (
            row["away_team_key"]
            == home_team_key
        ):
            gf = row["away_goals"]
            ga = row["home_goals"]

        else:
            continue

        perspective.append({
            "gf": gf,
            "ga": ga,
            "win": int(gf > ga),
            "draw": int(gf == ga),
            "loss": int(gf < ga),
        })

    return summarize_team(
        perspective
    )


def h2h_pack(
    pair_rows,
    orientation_rows,
    home_team_key,
    away_team_key,
):
    return {
        "all_pair":
            h2h_summary(
                pair_rows,
                home_team_key,
                away_team_key,
            ),

        "last5_pair":
            h2h_summary(
                pair_rows,
                home_team_key,
                away_team_key,
                5,
            ),

        "same_orientation":
            h2h_summary(
                orientation_rows,
                home_team_key,
                away_team_key,
            ),

        "last5_same_orientation":
            h2h_summary(
                orientation_rows,
                home_team_key,
                away_team_key,
                5,
            ),
    }


# ============================================================
# COMPLETE ROUND HISTORY
# ============================================================

def summarize_finished_round(
    fixture_rows,
):
    n = len(fixture_rows)

    totals = [
        r["home_goals"]
        + r["away_goals"]
        for r in fixture_rows
    ]

    return {
        "fixture_count":
            n,

        "avg_total_goals":
            safe_mean(totals),

        "total_goals_std":
            round(
                pstdev(totals),
                6,
            )
            if len(totals) > 1
            else 0.0,

        "home_win_rate":
            rate(
                sum(
                    r["home_goals"]
                    > r["away_goals"]
                    for r in fixture_rows
                ),
                n,
            ),

        "draw_rate":
            rate(
                sum(
                    r["home_goals"]
                    == r["away_goals"]
                    for r in fixture_rows
                ),
                n,
            ),

        "away_win_rate":
            rate(
                sum(
                    r["home_goals"]
                    < r["away_goals"]
                    for r in fixture_rows
                ),
                n,
            ),

        "btts_rate":
            rate(
                sum(
                    r["home_goals"] > 0
                    and r["away_goals"] > 0
                    for r in fixture_rows
                ),
                n,
            ),

        "over15_rate":
            rate(
                sum(t >= 2 for t in totals),
                n,
            ),

        "over25_rate":
            rate(
                sum(t >= 3 for t in totals),
                n,
            ),

        "over35_rate":
            rate(
                sum(t >= 4 for t in totals),
                n,
            ),

        "low_total_rate":
            rate(
                sum(t <= 2 for t in totals),
                n,
            ),

        "max_total_goals":
            max(totals)
            if totals
            else None,
    }


ROUND_FIELDS = [
    "avg_total_goals",
    "total_goals_std",
    "home_win_rate",
    "draw_rate",
    "away_win_rate",
    "btts_rate",
    "over15_rate",
    "over25_rate",
    "over35_rate",
    "low_total_rate",
]


def summarize_round_history(
    rows,
    window=None,
):
    if window is not None:
        rows = rows[-window:]

    if not rows:
        return {
            "n": 0,
            **{
                key: None
                for key in ROUND_FIELDS
            },
        }

    out = {
        "n": len(rows),
    }

    for key in ROUND_FIELDS:
        values = [
            r[key]
            for r in rows
            if r[key] is not None
        ]

        out[key] = safe_mean(
            values
        )

    return out


def round_pack(rows):
    last5 = summarize_round_history(
        rows,
        5,
    )

    last10 = summarize_round_history(
        rows,
        10,
    )

    last20 = summarize_round_history(
        rows,
        20,
    )

    previous = (
        rows[-1]
        if rows
        else None
    )

    def delta(key):
        a = last5.get(key)
        b = last20.get(key)

        if a is None or b is None:
            return None

        return round(
            a - b,
            6,
        )

    return {
        "complete_round_history_count":
            len(rows),

        "previous_complete_round":
            previous,

        "rolling5":
            last5,

        "rolling10":
            last10,

        "rolling20":
            last20,

        "trend_5_vs_20": {
            "avg_total_goals":
                delta(
                    "avg_total_goals"
                ),

            "btts_rate":
                delta(
                    "btts_rate"
                ),

            "over25_rate":
                delta(
                    "over25_rate"
                ),
        },
    }


# ============================================================
# DATABASE LOAD
# ============================================================

def load_rows(con):
    rows = con.execute(
        """
        SELECT
            f.event_id,
            f.league_key,
            f.kickoff_utc,
            f.home_team_key,
            f.away_team_key,

            ro.home_goals,
            ro.away_goals,

            vr.round_status

        FROM fixtures f

        JOIN verified_results vres
          ON vres.event_id=f.event_id

        JOIN result_observations ro
          ON ro.result_observation_id=
             vres.result_observation_id

        JOIN virtual_rounds vr
          ON vr.round_key=f.round_key

        WHERE
            f.origin='HISTORICAL_RESULT_ONLY'

        ORDER BY
            f.league_key,
            f.kickoff_utc,
            f.event_id
        """
    ).fetchall()

    return [
        {
            "event_id": r[0],
            "league_key": r[1],
            "kickoff_utc": r[2],
            "home_team_key": r[3],
            "away_team_key": r[4],
            "home_goals": r[5],
            "away_goals": r[6],
            "round_status": r[7],
        }
        for r in rows
    ]


# ============================================================
# FEATURE GENERATION
# ============================================================

def build_snapshots(rows):
    by_league = defaultdict(list)

    for row in rows:
        by_league[
            row["league_key"]
        ].append(row)

    snapshots = []

    leakage_violations = []

    coverage = defaultdict(
        lambda: {
            "fixtures": 0,
            "home_ge5": 0,
            "home_ge10": 0,
            "home_ge20": 0,
            "away_ge5": 0,
            "away_ge10": 0,
            "away_ge20": 0,
            "round_ge5": 0,
            "round_ge10": 0,
            "round_ge20": 0,
        }
    )

    for league_key in sorted(
        by_league
    ):
        league_rows = by_league[
            league_key
        ]

        kickoff_groups = defaultdict(
            list
        )

        for row in league_rows:
            kickoff_groups[
                row["kickoff_utc"]
            ].append(row)

        league_history = []

        team_all = defaultdict(list)
        team_home = defaultdict(list)
        team_away = defaultdict(list)

        pair_history = defaultdict(list)
        orientation_history = defaultdict(
            list
        )

        complete_round_history = []

        for kickoff_utc in sorted(
            kickoff_groups
        ):
            group = kickoff_groups[
                kickoff_utc
            ]

            # ------------------------------------------------
            # GENERATE ALL FEATURES FIRST.
            # DO NOT ADD CURRENT GROUP RESULTS TO STATE YET.
            # ------------------------------------------------

            max_history_kickoff = (
                league_history[-1][
                    "kickoff_utc"
                ]
                if league_history
                else None
            )

            max_round_kickoff = (
                complete_round_history[-1][
                    "kickoff_utc"
                ]
                if complete_round_history
                else None
            )

            if (
                max_history_kickoff
                is not None
                and max_history_kickoff
                >= kickoff_utc
            ):
                leakage_violations.append(
                    (
                        league_key,
                        kickoff_utc,
                        "fixture_history",
                        max_history_kickoff,
                    )
                )

            if (
                max_round_kickoff
                is not None
                and max_round_kickoff
                >= kickoff_utc
            ):
                leakage_violations.append(
                    (
                        league_key,
                        kickoff_utc,
                        "round_history",
                        max_round_kickoff,
                    )
                )

            for row in group:
                home = row[
                    "home_team_key"
                ]

                away = row[
                    "away_team_key"
                ]

                pair_key = tuple(
                    sorted(
                        (
                            home,
                            away,
                        )
                    )
                )

                orientation_key = (
                    home,
                    away,
                )

                home_pack = team_pack(
                    team_all[home],
                    team_home[home],
                )

                away_pack = team_pack(
                    team_all[away],
                    team_away[away],
                )

                round_features = round_pack(
                    complete_round_history
                )

                feature = {
                    "feature_version":
                        FEATURE_VERSION,

                    "league_key":
                        league_key,

                    "history_policy":
                        CUTOFF_RULE,

                    "league":
                        league_pack(
                            league_history
                        ),

                    "home_team":
                        home_pack,

                    "away_team":
                        away_pack,

                    "h2h":
                        h2h_pack(
                            pair_history[
                                pair_key
                            ],
                            orientation_history[
                                orientation_key
                            ],
                            home,
                            away,
                        ),

                    "round_history":
                        round_features,
                }

                feature_json = canonical_json(
                    feature
                )

                snapshots.append({
                    "snapshot_id":
                        stable_snapshot_id(
                            row["event_id"]
                        ),

                    "event_id":
                        row["event_id"],

                    "snapshot_mode":
                        "HISTORICAL_REPLAY",

                    "feature_version":
                        FEATURE_VERSION,

                    "builder_version":
                        BUILDER_VERSION,

                    "as_of_utc":
                        kickoff_utc,

                    "history_cutoff_rule":
                        CUTOFF_RULE,

                    "history_fixture_count":
                        len(
                            league_history
                        ),

                    "history_complete_round_count":
                        len(
                            complete_round_history
                        ),

                    "max_history_kickoff_utc":
                        max_history_kickoff,

                    "max_complete_round_kickoff_utc":
                        max_round_kickoff,

                    "feature_json":
                        feature_json,

                    "feature_sha256":
                        sha256_text(
                            feature_json
                        ),
                })

                cov = coverage[
                    league_key
                ]

                cov["fixtures"] += 1

                for threshold in (
                    5,
                    10,
                    20,
                ):
                    if (
                        home_pack[
                            "history_count"
                        ]
                        >= threshold
                    ):
                        cov[
                            f"home_ge{threshold}"
                        ] += 1

                    if (
                        away_pack[
                            "history_count"
                        ]
                        >= threshold
                    ):
                        cov[
                            f"away_ge{threshold}"
                        ] += 1

                    if (
                        round_features[
                            "complete_round_history_count"
                        ]
                        >= threshold
                    ):
                        cov[
                            f"round_ge{threshold}"
                        ] += 1

            # ------------------------------------------------
            # ONLY NOW MAY CURRENT RESULTS ENTER HISTORY.
            # ------------------------------------------------

            for row in group:
                home = row[
                    "home_team_key"
                ]

                away = row[
                    "away_team_key"
                ]

                hg = row[
                    "home_goals"
                ]

                ag = row[
                    "away_goals"
                ]

                historical_row = {
                    **row,
                }

                league_history.append(
                    historical_row
                )

                home_view = {
                    "kickoff_utc":
                        kickoff_utc,

                    "gf": hg,
                    "ga": ag,

                    "win":
                        int(hg > ag),

                    "draw":
                        int(hg == ag),

                    "loss":
                        int(hg < ag),
                }

                away_view = {
                    "kickoff_utc":
                        kickoff_utc,

                    "gf": ag,
                    "ga": hg,

                    "win":
                        int(ag > hg),

                    "draw":
                        int(ag == hg),

                    "loss":
                        int(ag < hg),
                }

                team_all[
                    home
                ].append(
                    home_view
                )

                team_home[
                    home
                ].append(
                    home_view
                )

                team_all[
                    away
                ].append(
                    away_view
                )

                team_away[
                    away
                ].append(
                    away_view
                )

                pair_key = tuple(
                    sorted(
                        (
                            home,
                            away,
                        )
                    )
                )

                pair_history[
                    pair_key
                ].append(
                    historical_row
                )

                orientation_history[
                    (
                        home,
                        away,
                    )
                ].append(
                    historical_row
                )

            # ------------------------------------------------
            # ROUND-WIDE STATE ONLY ACCEPTS COMPLETE ROUNDS.
            # ------------------------------------------------

            if (
                group[0][
                    "round_status"
                ]
                == "COMPLETE"
            ):
                round_summary = (
                    summarize_finished_round(
                        group
                    )
                )

                round_summary[
                    "kickoff_utc"
                ] = kickoff_utc

                complete_round_history.append(
                    round_summary
                )

    return (
        snapshots,
        leakage_violations,
        coverage,
    )


# ============================================================
# COMMIT
# ============================================================

def commit_snapshots(
    con,
    snapshots,
):
    inserted = 0
    verified_existing = 0

    con.execute(
        "BEGIN IMMEDIATE"
    )

    try:
        for row in snapshots:
            existing = con.execute(
                """
                SELECT feature_sha256
                FROM behavior_feature_snapshots
                WHERE event_id=?
                  AND feature_version=?
                """,
                (
                    row["event_id"],
                    FEATURE_VERSION,
                ),
            ).fetchone()

            if existing:
                if (
                    existing[0]
                    != row[
                        "feature_sha256"
                    ]
                ):
                    raise RuntimeError(
                        "Existing feature snapshot "
                        "hash mismatch for event "
                        f"{row['event_id']}"
                    )

                verified_existing += 1
                continue

            con.execute(
                """
                INSERT INTO behavior_feature_snapshots
                (
                    snapshot_id,
                    event_id,
                    snapshot_mode,
                    feature_version,
                    builder_version,
                    as_of_utc,
                    history_cutoff_rule,
                    history_fixture_count,
                    history_complete_round_count,
                    max_history_kickoff_utc,
                    max_complete_round_kickoff_utc,
                    feature_json,
                    feature_sha256
                )
                VALUES
                (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    row["snapshot_id"],
                    row["event_id"],
                    row["snapshot_mode"],
                    row["feature_version"],
                    row["builder_version"],
                    row["as_of_utc"],
                    row[
                        "history_cutoff_rule"
                    ],
                    row[
                        "history_fixture_count"
                    ],
                    row[
                        "history_complete_round_count"
                    ],
                    row[
                        "max_history_kickoff_utc"
                    ],
                    row[
                        "max_complete_round_kickoff_utc"
                    ],
                    row["feature_json"],
                    row["feature_sha256"],
                ),
            )

            inserted += 1

        total = con.execute(
            """
            SELECT COUNT(*)
            FROM behavior_feature_snapshots
            WHERE feature_version=?
            """,
            (FEATURE_VERSION,),
        ).fetchone()[0]

        if total != 9052:
            raise RuntimeError(
                f"Expected 9052 {FEATURE_VERSION} "
                f"snapshots, found {total}"
            )

        violations = con.execute(
            """
            SELECT COUNT(*)

            FROM behavior_feature_snapshots bfs

            JOIN fixtures f
              ON f.event_id=bfs.event_id

            WHERE
                bfs.feature_version=?

                AND (
                    (
                        bfs.max_history_kickoff_utc
                        IS NOT NULL

                        AND julianday(
                            bfs.max_history_kickoff_utc
                        ) >= julianday(
                            f.kickoff_utc
                        )
                    )

                    OR

                    (
                        bfs.max_complete_round_kickoff_utc
                        IS NOT NULL

                        AND julianday(
                            bfs.max_complete_round_kickoff_utc
                        ) >= julianday(
                            f.kickoff_utc
                        )
                    )
                )
            """,
            (FEATURE_VERSION,),
        ).fetchone()[0]

        if violations:
            raise RuntimeError(
                "Temporal leakage detected in "
                f"{violations} stored snapshots."
            )

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: {integrity}"
            )

        if fk:
            raise RuntimeError(
                f"Foreign-key failures: {fk}"
            )

        con.commit()

        print()
        print("=" * 92)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "HBV1 FEATURE COMMIT"
        )
        print("=" * 92)

        print(
            f"Inserted            : {inserted}"
        )

        print(
            f"Verified existing   : {verified_existing}"
        )

        print(
            f"HBV1 total          : {total}"
        )

        print(
            f"Temporal violations : {violations}"
        )

        print(
            f"Integrity check     : {integrity}"
        )

        print(
            f"Foreign-key errors  : {len(fk)}"
        )

        print(
            "STATUS              : PASS"
        )

        print("=" * 92)

    except Exception:
        con.rollback()
        raise


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
    )

    args = parser.parse_args()

    con = sqlite3.connect(DB)

    try:
        con.execute(
            "PRAGMA foreign_keys = ON"
        )

        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        version = con.execute(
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
                "Wrong database project identity."
            )

        if (
            not version
            or int(version[0]) < 5
        ):
            raise RuntimeError(
                "Schema version 5+ required."
            )

        rows = load_rows(con)

        if len(rows) != 9052:
            raise RuntimeError(
                f"Expected 9052 historical fixtures, "
                f"found {len(rows)}"
            )

        (
            snapshots,
            leakage_violations,
            coverage,
        ) = build_snapshots(rows)

        if len(snapshots) != 9052:
            raise RuntimeError(
                f"Expected 9052 snapshots, "
                f"built {len(snapshots)}"
            )

        if leakage_violations:
            raise RuntimeError(
                "LEAKAGE DETECTED DURING BUILD:\n"
                + "\n".join(
                    str(x)
                    for x in leakage_violations[:20]
                )
            )

        existing = con.execute(
            """
            SELECT COUNT(*)
            FROM behavior_feature_snapshots
            WHERE feature_version=?
            """,
            (FEATURE_VERSION,),
        ).fetchone()[0]

        print("=" * 92)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "HBV1 HISTORICAL FEATURE PREFLIGHT"
        )
        print("=" * 92)

        print(
            f"Historical fixtures     : {len(rows)}"
        )

        print(
            f"Snapshots generated     : {len(snapshots)}"
        )

        print(
            f"Leakage violations      : {len(leakage_violations)}"
        )

        print(
            f"Existing HBV1 snapshots : {existing}"
        )

        print()
        print("COVERAGE BY LEAGUE")
        print("-" * 92)

        for league_key in sorted(
            coverage
        ):
            c = coverage[
                league_key
            ]

            print()
            print(league_key)

            print(
                f"  fixtures     : "
                f"{c['fixtures']}"
            )

            print(
                f"  home >=5/10/20 : "
                f"{c['home_ge5']}/"
                f"{c['home_ge10']}/"
                f"{c['home_ge20']}"
            )

            print(
                f"  away >=5/10/20 : "
                f"{c['away_ge5']}/"
                f"{c['away_ge10']}/"
                f"{c['away_ge20']}"
            )

            print(
                f"  rounds >=5/10/20: "
                f"{c['round_ge5']}/"
                f"{c['round_ge10']}/"
                f"{c['round_ge20']}"
            )

        print()
        print("TEMPORAL CONTRACT")
        print("-" * 92)

        print(
            "Same-kickoff results used as history : 0"
        )

        print(
            "Future results used as history       : 0"
        )

        print(
            "Partial rounds used in round history : 0"
        )

        print(
            "Cutoff rule                          : "
            "STRICTLY_BEFORE_KICKOFF"
        )

        if not args.commit:
            print()
            print("DRY-RUN ONLY")
            print(
                "No behavior feature snapshots written."
            )
            print(
                "STATUS : PREFLIGHT_PASS"
            )
            print("=" * 92)
            return

        print()
        print(
            "COMMIT MODE ENABLED — "
            "writing immutable HBV1 snapshots."
        )

        commit_snapshots(
            con,
            snapshots,
        )

    finally:
        con.close()


if __name__ == "__main__":
    main()
