from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )


def pct(n, d):
    if not d:
        return 0.0
    return 100.0 * n / d


def quantile(values, q):
    if not values:
        return None

    data = sorted(values)

    if len(data) == 1:
        return data[0]

    pos = (len(data) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(data) - 1)

    frac = pos - lo

    return (
        data[lo] * (1 - frac)
        + data[hi] * frac
    )


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")

    project = con.execute(
        """
        SELECT value
        FROM project_meta
        WHERE key='project_id'
        """
    ).fetchone()

    if not project or project[0] != "VIRTUAL_FOOTBALL_AUTO":
        raise RuntimeError(
            "Wrong database project identity."
        )

    rows = con.execute(
        """
        SELECT
            f.event_id,
            f.league_key,
            l.league_name,
            f.kickoff_utc,
            f.home_team_key,
            ht.display_name AS home_team,
            f.away_team_key,
            at.display_name AS away_team,
            ro.home_goals,
            ro.away_goals

        FROM fixtures f

        JOIN virtual_leagues l
          ON l.league_key = f.league_key

        JOIN teams ht
          ON ht.team_key = f.home_team_key

        JOIN teams at
          ON at.team_key = f.away_team_key

        JOIN verified_results vr
          ON vr.event_id = f.event_id

        JOIN result_observations ro
          ON ro.result_observation_id =
             vr.result_observation_id

        WHERE
            f.origin='HISTORICAL_RESULT_ONLY'

        ORDER BY
            f.league_key,
            f.kickoff_utc,
            f.event_id
        """
    ).fetchall()

    print("=" * 100)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "HISTORICAL BEHAVIOUR / ROUND STRUCTURE AUDIT"
    )
    print("=" * 100)

    print(f"Historical fixtures : {len(rows)}")

    leagues = defaultdict(list)

    for row in rows:
        leagues[row["league_key"]].append(row)

    for league_key in sorted(leagues):
        league_rows = leagues[league_key]

        league_name = league_rows[0][
            "league_name"
        ]

        n = len(league_rows)

        teams = {
            r["home_team_key"]
            for r in league_rows
        } | {
            r["away_team_key"]
            for r in league_rows
        }

        totals = [
            r["home_goals"] + r["away_goals"]
            for r in league_rows
        ]

        home_wins = sum(
            1
            for r in league_rows
            if r["home_goals"] > r["away_goals"]
        )

        draws = sum(
            1
            for r in league_rows
            if r["home_goals"] == r["away_goals"]
        )

        away_wins = n - home_wins - draws

        btts = sum(
            1
            for r in league_rows
            if (
                r["home_goals"] > 0
                and r["away_goals"] > 0
            )
        )

        over15 = sum(
            1 for t in totals if t >= 2
        )

        over25 = sum(
            1 for t in totals if t >= 3
        )

        over35 = sum(
            1 for t in totals if t >= 4
        )

        score_counts = Counter(
            (
                r["home_goals"],
                r["away_goals"],
            )
            for r in league_rows
        )

        # ----------------------------------------------------
        # TEAM MATCH COUNTS
        # ----------------------------------------------------

        team_matches = Counter()

        for r in league_rows:
            team_matches[
                r["home_team_key"]
            ] += 1

            team_matches[
                r["away_team_key"]
            ] += 1

        match_counts = list(
            team_matches.values()
        )

        # ----------------------------------------------------
        # EXACT KICKOFF GROUPS
        # ----------------------------------------------------

        kickoff_groups = defaultdict(list)

        for r in league_rows:
            kickoff_groups[
                r["kickoff_utc"]
            ].append(r)

        group_sizes = Counter(
            len(group)
            for group in kickoff_groups.values()
        )

        duplicate_team_groups = 0

        for group in kickoff_groups.values():
            seen = []

            for r in group:
                seen.append(
                    r["home_team_key"]
                )
                seen.append(
                    r["away_team_key"]
                )

            if len(seen) != len(set(seen)):
                duplicate_team_groups += 1

        # ----------------------------------------------------
        # DISTINCT KICKOFF GAPS
        # ----------------------------------------------------

        distinct_times = sorted(
            parse_dt(x)
            for x in kickoff_groups
        )

        gaps = []

        for a, b in zip(
            distinct_times,
            distinct_times[1:],
        ):
            gaps.append(
                (b - a).total_seconds()
            )

        gap_counter = Counter(
            int(x)
            for x in gaps
        )

        common_gaps = gap_counter.most_common(
            12
        )

        # ----------------------------------------------------
        # FIXTURE PAIR REPETITION
        # ----------------------------------------------------

        ordered_pairs = Counter(
            (
                r["home_team_key"],
                r["away_team_key"],
            )
            for r in league_rows
        )

        unordered_pairs = Counter(
            tuple(
                sorted(
                    (
                        r["home_team_key"],
                        r["away_team_key"],
                    )
                )
            )
            for r in league_rows
        )

        # ----------------------------------------------------
        # DATE RANGE
        # ----------------------------------------------------

        first = league_rows[0]
        last = league_rows[-1]

        print()
        print("=" * 100)
        print(
            f"{league_name.upper()} | {league_key}"
        )
        print("=" * 100)

        print(
            f"Fixtures              : {n}"
        )
        print(
            f"Teams                 : {len(teams)}"
        )
        print(
            f"First kickoff         : "
            f"{first['kickoff_utc']}"
        )
        print(
            f"Last kickoff          : "
            f"{last['kickoff_utc']}"
        )

        print()
        print("SCORING PROFILE")
        print("-" * 100)

        print(
            f"Average total goals   : "
            f"{mean(totals):.4f}"
        )

        print(
            f"Median total goals    : "
            f"{median(totals):.2f}"
        )

        print(
            f"Home win              : "
            f"{home_wins:5} "
            f"({pct(home_wins, n):6.2f}%)"
        )

        print(
            f"Draw                  : "
            f"{draws:5} "
            f"({pct(draws, n):6.2f}%)"
        )

        print(
            f"Away win              : "
            f"{away_wins:5} "
            f"({pct(away_wins, n):6.2f}%)"
        )

        print(
            f"BTTS YES              : "
            f"{btts:5} "
            f"({pct(btts, n):6.2f}%)"
        )

        print(
            f"Over 1.5              : "
            f"{over15:5} "
            f"({pct(over15, n):6.2f}%)"
        )

        print(
            f"Over 2.5              : "
            f"{over25:5} "
            f"({pct(over25, n):6.2f}%)"
        )

        print(
            f"Over 3.5              : "
            f"{over35:5} "
            f"({pct(over35, n):6.2f}%)"
        )

        print()
        print("TOP SCORELINES")
        print("-" * 100)

        for (hg, ag), count in score_counts.most_common(
            12
        ):
            print(
                f"{hg}-{ag:<4} "
                f"{count:5} "
                f"({pct(count, n):6.2f}%)"
            )

        print()
        print("TEAM COVERAGE")
        print("-" * 100)

        print(
            f"Matches/team min      : "
            f"{min(match_counts)}"
        )

        print(
            f"Matches/team median   : "
            f"{median(match_counts):.1f}"
        )

        print(
            f"Matches/team max      : "
            f"{max(match_counts)}"
        )

        print()
        print("EXACT KICKOFF GROUP STRUCTURE")
        print("-" * 100)

        print(
            f"Distinct kickoff times: "
            f"{len(kickoff_groups)}"
        )

        for size, count in sorted(
            group_sizes.items()
        ):
            print(
                f"group size {size:2}       : "
                f"{count:5} kickoff timestamps"
            )

        print(
            f"Groups with team clash: "
            f"{duplicate_team_groups}"
        )

        print()
        print("DISTINCT KICKOFF GAP PROFILE")
        print("-" * 100)

        if gaps:
            print(
                f"Gap min seconds       : "
                f"{min(gaps):.0f}"
            )

            print(
                f"Gap p10 seconds       : "
                f"{quantile(gaps, 0.10):.1f}"
            )

            print(
                f"Gap p25 seconds       : "
                f"{quantile(gaps, 0.25):.1f}"
            )

            print(
                f"Gap median seconds    : "
                f"{median(gaps):.1f}"
            )

            print(
                f"Gap p75 seconds       : "
                f"{quantile(gaps, 0.75):.1f}"
            )

            print(
                f"Gap p90 seconds       : "
                f"{quantile(gaps, 0.90):.1f}"
            )

            print(
                f"Gap max seconds       : "
                f"{max(gaps):.0f}"
            )

            print()
            print("Most common exact gaps:")

            for seconds, count in common_gaps:
                print(
                    f"{seconds:8} sec : "
                    f"{count}"
                )

        print()
        print("PAIR REPETITION")
        print("-" * 100)

        print(
            f"Unique ordered pairs  : "
            f"{len(ordered_pairs)}"
        )

        print(
            f"Unique unordered pairs: "
            f"{len(unordered_pairs)}"
        )

        print(
            f"Max same H/A pairing  : "
            f"{max(ordered_pairs.values())}"
        )

        print(
            f"Max pair either side  : "
            f"{max(unordered_pairs.values())}"
        )

    print()
    print("=" * 100)
    print("GLOBAL SAFETY CHECK")
    print("=" * 100)

    similarity = con.execute(
        """
        SELECT COUNT(*)
        FROM v_similarity_eligible
        """
    ).fetchone()[0]

    freezes = con.execute(
        """
        SELECT COUNT(*)
        FROM prematch_freezes
        """
    ).fetchone()[0]

    quotes = con.execute(
        """
        SELECT COUNT(*)
        FROM market_quotes
        """
    ).fetchone()[0]

    print(
        f"Prematch freezes      : {freezes}"
    )

    print(
        f"Market quotes         : {quotes}"
    )

    print(
        f"Similarity eligible   : {similarity}"
    )

    print()
    print("READ ONLY.")
    print(
        "No round definition has been assumed."
    )
    print(
        "No model features have been created."
    )
    print(
        "No future information has been used."
    )
    print("STATUS : AUDIT_COMPLETE")
    print("=" * 100)

    con.close()


if __name__ == "__main__":
    main()
