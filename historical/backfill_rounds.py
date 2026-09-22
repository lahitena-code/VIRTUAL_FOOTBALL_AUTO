from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"

POLICY_PATH = (
    ROOT / "config" / "virtual_round_policy.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"


def canonical_json(obj) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def stable_round_key(
    league_key: str,
    kickoff_utc: str,
) -> str:
    digest = sha256_text(
        f"{league_key}\x1f{kickoff_utc}"
    )[:32]

    return f"ROUND::{digest}"


def load_policy():
    policy = json.loads(
        POLICY_PATH.read_text(
            encoding="utf-8"
        )
    )

    if (
        policy.get("project_id")
        != EXPECTED_PROJECT
    ):
        raise RuntimeError(
            "Round policy belongs to wrong project."
        )

    return policy


def load_history(con):
    return con.execute(
        """
        SELECT
            f.event_id,
            f.league_key,
            f.kickoff_utc,
            f.home_team_key,
            f.away_team_key

        FROM fixtures f

        WHERE
            f.origin='HISTORICAL_RESULT_ONLY'

        ORDER BY
            f.league_key,
            f.kickoff_utc,
            f.event_id
        """
    ).fetchall()


def build_rounds(rows, policy):
    groups = defaultdict(list)

    for row in rows:
        event_id = row[0]
        league_key = row[1]
        kickoff_utc = row[2]
        home_team_key = row[3]
        away_team_key = row[4]

        groups[
            (league_key, kickoff_utc)
        ].append({
            "event_id":
                event_id,

            "home_team_key":
                home_team_key,

            "away_team_key":
                away_team_key,
        })

    league_groups = defaultdict(list)

    for (
        league_key,
        kickoff_utc,
    ), fixtures in groups.items():

        league_groups[
            league_key
        ].append(
            (
                kickoff_utc,
                fixtures,
            )
        )

    built = []

    for league_key in sorted(
        league_groups
    ):
        if (
            league_key
            not in policy["leagues"]
        ):
            raise RuntimeError(
                "Historical fixture exists for "
                f"league not in round policy: "
                f"{league_key}"
            )

        cfg = policy[
            "leagues"
        ][league_key]

        expected_fixtures = int(
            cfg["expected_fixture_count"]
        )

        expected_participants = int(
            cfg[
                "expected_participant_count"
            ]
        )

        ordered = sorted(
            league_groups[league_key],
            key=lambda x: x[0],
        )

        complete_sequence = 0

        for observed_sequence, (
            kickoff_utc,
            fixtures,
        ) in enumerate(
            ordered,
            start=1,
        ):
            participants = []

            for fixture in fixtures:
                participants.append(
                    fixture["home_team_key"]
                )

                participants.append(
                    fixture["away_team_key"]
                )

            unique_participants = set(
                participants
            )

            no_team_clash = (
                len(participants)
                == len(unique_participants)
            )

            actual_fixture_count = len(
                fixtures
            )

            actual_participant_count = len(
                unique_participants
            )

            is_complete = (
                actual_fixture_count
                == expected_fixtures
                and
                actual_participant_count
                == expected_participants
                and
                no_team_clash
            )

            if is_complete:
                complete_sequence += 1
                current_complete_sequence = (
                    complete_sequence
                )
                round_status = "COMPLETE"
            else:
                current_complete_sequence = None
                round_status = "PARTIAL"

            round_key = stable_round_key(
                league_key,
                kickoff_utc,
            )

            roster_signature = sha256_text(
                canonical_json(
                    sorted(
                        unique_participants
                    )
                )
            )

            fixture_signature = sha256_text(
                canonical_json(
                    sorted(
                        [
                            {
                                "event_id":
                                    f["event_id"],

                                "home_team_key":
                                    f["home_team_key"],

                                "away_team_key":
                                    f["away_team_key"],
                            }
                            for f in fixtures
                        ],
                        key=lambda x: (
                            x["event_id"]
                        ),
                    )
                )
            )

            built.append({
                "round_key":
                    round_key,

                "league_key":
                    league_key,

                "league_name":
                    cfg["league_name"],

                "kickoff_utc":
                    kickoff_utc,

                "observed_sequence":
                    observed_sequence,

                "complete_sequence":
                    current_complete_sequence,

                "expected_fixture_count":
                    expected_fixtures,

                "actual_fixture_count":
                    actual_fixture_count,

                "expected_participant_count":
                    expected_participants,

                "actual_participant_count":
                    actual_participant_count,

                "round_status":
                    round_status,

                "roster_signature":
                    roster_signature,

                "fixture_signature":
                    fixture_signature,

                "no_team_clash":
                    no_team_clash,

                "fixtures":
                    sorted(
                        fixtures,
                        key=lambda x:
                            x["event_id"],
                    ),
            })

    return built


def validate_expected(rounds):
    complete = [
        r
        for r in rounds
        if r["round_status"]
        == "COMPLETE"
    ]

    partial = [
        r
        for r in rounds
        if r["round_status"]
        == "PARTIAL"
    ]

    complete_fixtures = sum(
        r["actual_fixture_count"]
        for r in complete
    )

    partial_fixtures = sum(
        r["actual_fixture_count"]
        for r in partial
    )

    total_fixtures = (
        complete_fixtures
        + partial_fixtures
    )

    # These are audited invariants from
    # the current historical corpus.
    expected = {
        "round_groups": 966,
        "complete_rounds": 937,
        "partial_rounds": 29,
        "complete_fixtures": 9023,
        "partial_fixtures": 29,
        "total_fixtures": 9052,
    }

    actual = {
        "round_groups":
            len(rounds),

        "complete_rounds":
            len(complete),

        "partial_rounds":
            len(partial),

        "complete_fixtures":
            complete_fixtures,

        "partial_fixtures":
            partial_fixtures,

        "total_fixtures":
            total_fixtures,
    }

    if actual != expected:
        raise RuntimeError(
            "ROUND BACKFILL INVARIANT FAILURE\n"
            f"Expected: {expected}\n"
            f"Actual  : {actual}"
        )

    return actual


def print_preflight(
    rounds,
    summary,
):
    by_league = defaultdict(
        lambda: {
            "complete": 0,
            "partial": 0,
            "fixtures_complete": 0,
            "fixtures_partial": 0,
        }
    )

    for row in rounds:
        bucket = by_league[
            row["league_key"]
        ]

        if (
            row["round_status"]
            == "COMPLETE"
        ):
            bucket[
                "complete"
            ] += 1

            bucket[
                "fixtures_complete"
            ] += row[
                "actual_fixture_count"
            ]

        else:
            bucket[
                "partial"
            ] += 1

            bucket[
                "fixtures_partial"
            ] += row[
                "actual_fixture_count"
            ]

    print("=" * 94)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "HISTORICAL ROUND BACKFILL PREFLIGHT"
    )
    print("=" * 94)

    print(
        f"Observed round groups    : "
        f"{summary['round_groups']}"
    )

    print(
        f"Complete rounds          : "
        f"{summary['complete_rounds']}"
    )

    print(
        f"Partial rounds           : "
        f"{summary['partial_rounds']}"
    )

    print(
        f"Fixtures complete rounds : "
        f"{summary['complete_fixtures']}"
    )

    print(
        f"Fixtures partial rounds  : "
        f"{summary['partial_fixtures']}"
    )

    print(
        f"Fixtures total           : "
        f"{summary['total_fixtures']}"
    )

    print()
    print("BY LEAGUE")
    print("-" * 94)

    for league_key in sorted(
        by_league
    ):
        row = by_league[
            league_key
        ]

        league_name = next(
            x["league_name"]
            for x in rounds
            if x["league_key"]
            == league_key
        )

        print(
            f"{league_key:<28} "
            f"{league_name:<10} "
            f"complete={row['complete']:<4} "
            f"partial={row['partial']:<3} "
            f"complete_fx="
            f"{row['fixtures_complete']:<5} "
            f"partial_fx="
            f"{row['fixtures_partial']}"
        )

    print()
    print("DRY-RUN ONLY")
    print(
        "No virtual_rounds rows written."
    )
    print(
        "No fixture round assignments written."
    )
    print(
        "STATUS : PREFLIGHT_PASS"
    )
    print("=" * 94)


def commit_backfill(
    con,
    rounds,
):
    existing_rounds = con.execute(
        """
        SELECT COUNT(*)
        FROM virtual_rounds
        """
    ).fetchone()[0]

    existing_assignments = con.execute(
        """
        SELECT COUNT(*)
        FROM fixtures
        WHERE round_key IS NOT NULL
        """
    ).fetchone()[0]

    if (
        existing_rounds != 0
        or existing_assignments != 0
    ):
        raise RuntimeError(
            "Round backfill requires empty "
            "round registry and unassigned fixtures."
        )

    con.execute("BEGIN IMMEDIATE")

    try:
        for row in rounds:
            con.execute(
                """
                INSERT INTO virtual_rounds
                (
                    round_key,
                    league_key,
                    kickoff_utc,
                    observed_sequence,
                    complete_sequence,
                    expected_fixture_count,
                    actual_fixture_count,
                    expected_participant_count,
                    actual_participant_count,
                    round_status,
                    roster_signature,
                    fixture_signature
                )
                VALUES
                (
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    row["round_key"],
                    row["league_key"],
                    row["kickoff_utc"],
                    row[
                        "observed_sequence"
                    ],
                    row[
                        "complete_sequence"
                    ],
                    row[
                        "expected_fixture_count"
                    ],
                    row[
                        "actual_fixture_count"
                    ],
                    row[
                        "expected_participant_count"
                    ],
                    row[
                        "actual_participant_count"
                    ],
                    row[
                        "round_status"
                    ],
                    row[
                        "roster_signature"
                    ],
                    row[
                        "fixture_signature"
                    ],
                ),
            )

            for fixture in row[
                "fixtures"
            ]:
                con.execute(
                    """
                    UPDATE fixtures

                    SET
                        round_key=?,
                        round_sequence=?

                    WHERE event_id=?
                    """,
                    (
                        row["round_key"],
                        row[
                            "observed_sequence"
                        ],
                        fixture["event_id"],
                    ),
                )

        round_count = con.execute(
            """
            SELECT COUNT(*)
            FROM virtual_rounds
            """
        ).fetchone()[0]

        assigned = con.execute(
            """
            SELECT COUNT(*)
            FROM fixtures
            WHERE round_key IS NOT NULL
            """
        ).fetchone()[0]

        complete = con.execute(
            """
            SELECT COUNT(*)
            FROM v_complete_historical_rounds
            """
        ).fetchone()[0]

        partial = con.execute(
            """
            SELECT COUNT(*)
            FROM v_partial_historical_rounds
            """
        ).fetchone()[0]

        complete_fixture_count = (
            con.execute(
                """
                SELECT COUNT(*)

                FROM fixtures f

                JOIN virtual_rounds vr
                  ON vr.round_key=f.round_key

                WHERE
                    f.origin=
                        'HISTORICAL_RESULT_ONLY'
                    AND
                    vr.round_status=
                        'COMPLETE'
                """
            ).fetchone()[0]
        )

        partial_fixture_count = (
            con.execute(
                """
                SELECT COUNT(*)

                FROM fixtures f

                JOIN virtual_rounds vr
                  ON vr.round_key=f.round_key

                WHERE
                    f.origin=
                        'HISTORICAL_RESULT_ONLY'
                    AND
                    vr.round_status=
                        'PARTIAL'
                """
            ).fetchone()[0]
        )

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

        if round_count != 966:
            raise RuntimeError(
                f"Expected 966 rounds, "
                f"got {round_count}"
            )

        if assigned != 9052:
            raise RuntimeError(
                f"Expected 9052 assigned fixtures, "
                f"got {assigned}"
            )

        if complete != 937:
            raise RuntimeError(
                f"Expected 937 complete rounds, "
                f"got {complete}"
            )

        if partial != 29:
            raise RuntimeError(
                f"Expected 29 partial rounds, "
                f"got {partial}"
            )

        if complete_fixture_count != 9023:
            raise RuntimeError(
                "Complete fixture count mismatch: "
                f"{complete_fixture_count}"
            )

        if partial_fixture_count != 29:
            raise RuntimeError(
                "Partial fixture count mismatch: "
                f"{partial_fixture_count}"
            )

        if freezes != 0:
            raise RuntimeError(
                "Historical round backfill "
                "unexpectedly touched prematch freezes."
            )

        if similarity != 0:
            raise RuntimeError(
                "Historical round backfill "
                "created similarity-eligible data."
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
        print("=" * 94)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "HISTORICAL ROUND BACKFILL COMPLETE"
        )
        print("=" * 94)

        print(
            f"Round registry          : "
            f"{round_count}"
        )

        print(
            f"Complete rounds         : "
            f"{complete}"
        )

        print(
            f"Partial rounds          : "
            f"{partial}"
        )

        print(
            f"Assigned fixtures       : "
            f"{assigned}"
        )

        print(
            f"Complete-round fixtures : "
            f"{complete_fixture_count}"
        )

        print(
            f"Partial-round fixtures  : "
            f"{partial_fixture_count}"
        )

        print(
            f"Prematch freezes        : "
            f"{freezes}"
        )

        print(
            f"Similarity eligible     : "
            f"{similarity}"
        )

        print(
            f"Integrity check         : "
            f"{integrity}"
        )

        print(
            f"Foreign-key errors      : "
            f"{len(fk)}"
        )

        print(
            "STATUS                  : PASS"
        )

        print("=" * 94)

    except Exception:
        con.rollback()
        raise


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
    )

    args = parser.parse_args()

    policy = load_policy()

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
            or int(version[0]) < 4
        ):
            raise RuntimeError(
                "Schema version 4+ required."
            )

        rows = load_history(con)

        rounds = build_rounds(
            rows,
            policy,
        )

        summary = validate_expected(
            rounds
        )

        print_preflight(
            rounds,
            summary,
        )

        if not args.commit:
            return

        print()
        print(
            "COMMIT MODE ENABLED — "
            "writing canonical historical rounds."
        )

        commit_backfill(
            con,
            rounds,
        )

    finally:
        con.close()


if __name__ == "__main__":
    main()
