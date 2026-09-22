from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
REPORT = ROOT / "reports" / "round_integrity_audit.json"


def dt(value):
    return datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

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
          ON l.league_key=f.league_key

        JOIN teams ht
          ON ht.team_key=f.home_team_key

        JOIN teams at
          ON at.team_key=f.away_team_key

        JOIN verified_results vr
          ON vr.event_id=f.event_id

        JOIN result_observations ro
          ON ro.result_observation_id=
             vr.result_observation_id

        WHERE
            f.origin='HISTORICAL_RESULT_ONLY'

        ORDER BY
            f.league_key,
            f.kickoff_utc,
            f.event_id
        """
    ).fetchall()

    leagues = defaultdict(list)

    for row in rows:
        leagues[row["league_key"]].append(row)

    report = {}

    print("=" * 104)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "ROUND / ROSTER INTEGRITY AUDIT"
    )
    print("=" * 104)

    for league_key in sorted(leagues):
        lr = leagues[league_key]

        league_name = lr[0]["league_name"]

        groups = defaultdict(list)

        team_rows = defaultdict(list)

        for row in lr:
            groups[row["kickoff_utc"]].append(row)

            team_rows[
                row["home_team_key"]
            ].append(row)

            team_rows[
                row["away_team_key"]
            ].append(row)

        size_counts = Counter(
            len(g)
            for g in groups.values()
        )

        dominant_size = size_counts.most_common(1)[0][0]

        full_groups = {
            kickoff: group
            for kickoff, group in groups.items()
            if len(group) == dominant_size
        }

        partial_groups = {
            kickoff: group
            for kickoff, group in groups.items()
            if len(group) != dominant_size
        }

        # ----------------------------------------------------
        # TEAM COVERAGE
        # ----------------------------------------------------

        team_summary = []

        for team_key, matches in team_rows.items():
            name = None

            times = []

            for row in matches:
                times.append(row["kickoff_utc"])

                if row["home_team_key"] == team_key:
                    name = row["home_team"]

                if row["away_team_key"] == team_key:
                    name = row["away_team"]

            team_summary.append({
                "team_key": team_key,
                "name": name,
                "matches": len(matches),
                "first": min(times),
                "last": max(times),
            })

        team_summary.sort(
            key=lambda x: (
                x["matches"],
                x["name"],
            )
        )

        match_counts = [
            x["matches"]
            for x in team_summary
        ]

        med = median(match_counts)

        low_threshold = max(
            5,
            int(med * 0.10),
        )

        low_coverage = [
            row
            for row in team_summary
            if row["matches"] <= low_threshold
        ]

        # ----------------------------------------------------
        # FULL-ROUND ROSTER SETS
        # ----------------------------------------------------

        roster_counter = Counter()

        roster_examples = {}

        for kickoff, group in full_groups.items():
            roster = tuple(
                sorted(
                    {
                        team
                        for row in group
                        for team in (
                            row["home_team_key"],
                            row["away_team_key"],
                        )
                    }
                )
            )

            roster_counter[roster] += 1

            roster_examples.setdefault(
                roster,
                kickoff,
            )

        modal_roster = None
        modal_roster_count = 0

        if roster_counter:
            modal_roster, modal_roster_count = (
                roster_counter.most_common(1)[0]
            )

        key_to_name = {
            row["team_key"]: row["name"]
            for row in team_summary
        }

        # ----------------------------------------------------
        # PARTIAL ROUND DETAILS
        # ----------------------------------------------------

        sorted_kickoffs = sorted(
            groups,
            key=dt,
        )

        partial_details = []

        for kickoff, group in sorted(
            partial_groups.items(),
            key=lambda x: dt(x[0]),
        ):
            idx = sorted_kickoffs.index(kickoff)

            prev_time = (
                sorted_kickoffs[idx - 1]
                if idx > 0
                else None
            )

            next_time = (
                sorted_kickoffs[idx + 1]
                if idx + 1 < len(sorted_kickoffs)
                else None
            )

            prev_gap = (
                (
                    dt(kickoff)
                    - dt(prev_time)
                ).total_seconds()
                if prev_time
                else None
            )

            next_gap = (
                (
                    dt(next_time)
                    - dt(kickoff)
                ).total_seconds()
                if next_time
                else None
            )

            participants = sorted(
                {
                    name
                    for row in group
                    for name in (
                        row["home_team"],
                        row["away_team"],
                    )
                }
            )

            fixtures = [
                {
                    "event_id":
                        row["event_id"],

                    "home":
                        row["home_team"],

                    "away":
                        row["away_team"],

                    "score":
                        (
                            f"{row['home_goals']}"
                            f"-"
                            f"{row['away_goals']}"
                        ),
                }
                for row in group
            ]

            partial_details.append({
                "kickoff_utc":
                    kickoff,

                "fixture_count":
                    len(group),

                "participants":
                    participants,

                "previous_gap_seconds":
                    prev_gap,

                "next_gap_seconds":
                    next_gap,

                "fixtures":
                    fixtures,
            })

        # ----------------------------------------------------
        # FULL ROUNDS DIFFERING FROM MODAL ROSTER
        # ----------------------------------------------------

        roster_variants = []

        if modal_roster:
            modal_set = set(modal_roster)

            for roster, count in roster_counter.most_common():
                if roster == modal_roster:
                    continue

                current = set(roster)

                roster_variants.append({
                    "round_count":
                        count,

                    "example_kickoff":
                        roster_examples[roster],

                    "missing_vs_modal":
                        sorted(
                            key_to_name.get(
                                x,
                                x,
                            )
                            for x in (
                                modal_set - current
                            )
                        ),

                    "added_vs_modal":
                        sorted(
                            key_to_name.get(
                                x,
                                x,
                            )
                            for x in (
                                current - modal_set
                            )
                        ),
                })

        print()
        print("=" * 104)
        print(
            f"{league_name.upper()} | "
            f"{league_key}"
        )
        print("=" * 104)

        print(
            f"Historical fixtures      : {len(lr)}"
        )

        print(
            f"Distinct teams           : {len(team_summary)}"
        )

        print(
            f"Dominant round size      : "
            f"{dominant_size} fixtures"
        )

        print(
            f"Full rounds              : "
            f"{len(full_groups)}"
        )

        print(
            f"Partial/anomalous groups : "
            f"{len(partial_groups)}"
        )

        print(
            f"Distinct full rosters    : "
            f"{len(roster_counter)}"
        )

        print(
            f"Modal roster rounds      : "
            f"{modal_roster_count}"
        )

        print()
        print("LOW-COVERAGE TEAMS")
        print("-" * 104)

        if low_coverage:
            for team in low_coverage:
                print(
                    f"{team['name']:<18} "
                    f"matches={team['matches']:<5} "
                    f"first={team['first']} "
                    f"last={team['last']}"
                )
        else:
            print("None")

        print()
        print("PARTIAL / ANOMALOUS KICKOFF GROUPS")
        print("-" * 104)

        if partial_details:
            for item in partial_details:
                print(
                    f"{item['kickoff_utc']} "
                    f"| fixtures={item['fixture_count']} "
                    f"| prev_gap={item['previous_gap_seconds']} "
                    f"| next_gap={item['next_gap_seconds']}"
                )

                for f in item["fixtures"]:
                    print(
                        f"    "
                        f"{f['home']:<8} - "
                        f"{f['away']:<8} "
                        f"{f['score']}"
                    )
        else:
            print("None")

        print()
        print("FULL-ROUND ROSTER VARIANTS")
        print("-" * 104)

        if roster_variants:
            for variant in roster_variants[:20]:
                print(
                    f"rounds={variant['round_count']:<4} "
                    f"example={variant['example_kickoff']}"
                )

                print(
                    f"    missing: "
                    f"{variant['missing_vs_modal']}"
                )

                print(
                    f"    added  : "
                    f"{variant['added_vs_modal']}"
                )
        else:
            print("None")

        report[league_key] = {
            "league_name":
                league_name,

            "historical_fixtures":
                len(lr),

            "distinct_teams":
                len(team_summary),

            "dominant_round_size":
                dominant_size,

            "full_rounds":
                len(full_groups),

            "partial_groups":
                partial_details,

            "team_summary":
                team_summary,

            "low_coverage_teams":
                low_coverage,

            "distinct_full_rosters":
                len(roster_counter),

            "modal_roster_round_count":
                modal_roster_count,

            "roster_variants":
                roster_variants,
        }

    REPORT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print()
    print("=" * 104)
    print("SAFETY")
    print("=" * 104)

    freezes = con.execute(
        "SELECT COUNT(*) FROM prematch_freezes"
    ).fetchone()[0]

    similarity = con.execute(
        "SELECT COUNT(*) FROM v_similarity_eligible"
    ).fetchone()[0]

    print(f"Prematch freezes    : {freezes}")
    print(f"Similarity eligible : {similarity}")
    print(f"Report              : {REPORT}")
    print("READ ONLY           : YES")
    print("STATUS              : AUDIT_COMPLETE")
    print("=" * 104)

    con.close()


if __name__ == "__main__":
    main()
