from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"

SCORE_DIR = (
    ROOT
    / "intelligence"
    / "v6_1_shadow"
    / "scorecards"
)

EXPECTED_EXPERIMENT = (
    "V6_1_TOP10_SPLIT_RESEARCH_20260920"
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256_file(
    path: Path,
) -> str:
    h = hashlib.sha256()

    with path.open(
        "rb"
    ) as handle:
        for chunk in iter(
            lambda: handle.read(
                1024 * 1024
            ),
            b"",
        ):
            h.update(
                chunk
            )

    return h.hexdigest()


def connect_ro() -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{DB}?mode=ro",
        uri=True,
    )

    connection.row_factory = sqlite3.Row

    connection.execute(
        "PRAGMA query_only=ON"
    )

    return connection


def load_freeze(
    path: Path,
) -> dict:
    data = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if (
        data.get(
            "project"
        )
        !=
        "VIRTUAL_FOOTBALL_AUTO"
    ):
        raise RuntimeError(
            "wrong project identity"
        )

    if (
        data.get(
            "experimentId"
        )
        !=
        EXPECTED_EXPERIMENT
    ):
        raise RuntimeError(
            "wrong experiment identity"
        )

    if (
        data.get(
            "decisionAuthority"
        )
        !=
        "PASS_ONLY"
    ):
        raise RuntimeError(
            "freeze authority is not PASS_ONLY"
        )

    if (
        data.get(
            "automaticStaking"
        )
        is not False
    ):
        raise RuntimeError(
            "automaticStaking must be false"
        )

    return data


def query_results(
    selections: list[dict],
) -> dict[str, tuple[int, int]]:
    ids = [
        str(
            item["eventId"]
        )
        for item in selections
    ]

    if not ids:
        return {}

    marks = ",".join(
        "?"
        for _ in ids
    )

    connection = connect_ro()

    try:
        rows = connection.execute(
            f"""
            SELECT
                vr.event_id,
                ro.home_goals,
                ro.away_goals
            FROM verified_results vr
            JOIN result_observations ro
              ON ro.result_observation_id =
                 vr.result_observation_id
            WHERE vr.event_id IN ({marks})
            """,
            ids,
        ).fetchall()

    finally:
        connection.close()

    return {
        str(
            row["event_id"]
        ):
        (
            int(
                row["home_goals"]
            ),
            int(
                row["away_goals"]
            ),
        )
        for row in rows
    }


def score_group(
    selections: list[dict],
    result_map: dict[
        str,
        tuple[int, int],
    ],
) -> dict:
    rows = []

    wins = 0
    losses = 0
    pending = 0
    profit = 0.0

    for item in selections:
        if (
            item.get(
                "market"
            )
            !=
            "TOTALS"
            or
            str(
                item.get(
                    "line"
                )
            )
            !=
            "1.5"
            or
            item.get(
                "selection"
            )
            !=
            "OVER"
        ):
            raise RuntimeError(
                "freeze contains unsupported selection"
            )

        event_id = str(
            item["eventId"]
        )

        result = result_map.get(
            event_id
        )

        if result is None:
            pending += 1

            rows.append(
                {
                    **item,
                    "status": "PENDING",
                    "finalScore": None,
                    "totalGoals": None,
                    "result": None,
                    "profitUnits": None,
                }
            )

            continue

        home_goals, away_goals = result

        total_goals = (
            home_goals
            +
            away_goals
        )

        won = (
            total_goals >= 2
        )

        if won:
            wins += 1

            pnl = (
                float(
                    item["odds"]
                )
                -
                1.0
            )

        else:
            losses += 1
            pnl = -1.0

        profit += pnl

        rows.append(
            {
                **item,
                "status": "SETTLED",
                "finalScore":
                    f"{home_goals}-{away_goals}",
                "totalGoals":
                    total_goals,
                "result":
                    (
                        "WIN"
                        if won
                        else
                        "LOSS"
                    ),
                "profitUnits":
                    round(
                        pnl,
                        10,
                    ),
            }
        )

    settled = (
        wins
        +
        losses
    )

    accuracy = (
        wins / settled
        if settled
        else None
    )

    roi = (
        profit / settled
        if settled
        else None
    )

    return {
        "selections":
            len(
                selections
            ),
        "settled":
            settled,
        "pending":
            pending,
        "wins":
            wins,
        "losses":
            losses,
        "accuracy":
            accuracy,
        "profitUnits":
            profit,
        "roi":
            roi,
        "rows":
            rows,
    }


def print_group(
    title: str,
    score: dict,
) -> None:
    print()

    print(
        "=" * 104
    )

    print(
        title
    )

    print(
        "=" * 104
    )

    print(
        f'{"RANK":<6}'
        f'{"FIXTURE":<16}'
        f'{"ODDS":<8}'
        f'{"SCORE":<9}'
        f'{"RESULT":<10}'
        f'{"PROFIT":>10}'
    )

    print(
        "-" * 104
    )

    for item in score[
        "rows"
    ]:
        fixture = (
            f'{item["homeTeam"]}'
            f'-'
            f'{item["awayTeam"]}'
        )

        result = (
            item["result"]
            if item["result"]
            is not None
            else
            "PENDING"
        )

        profit = item[
            "profitUnits"
        ]

        profit_text = (
            f"{profit:+.3f}"
            if profit
            is not None
            else
            "-"
        )

        print(
            f'{item["overallRank"]:<6}'
            f'{fixture:<16}'
            f'{float(item["odds"]):<8.2f}'
            f'{str(item["finalScore"] or "-"):<9}'
            f'{result:<10}'
            f'{profit_text:>10}'
        )

    print(
        "-" * 104
    )

    print(
        "Selections :",
        score["selections"],
    )

    print(
        "Settled    :",
        score["settled"],
    )

    print(
        "Pending    :",
        score["pending"],
    )

    print(
        "Wins       :",
        score["wins"],
    )

    print(
        "Losses     :",
        score["losses"],
    )

    if score[
        "accuracy"
    ] is None:
        print(
            "Accuracy   : N/A"
        )

        print(
            "ROI        : N/A"
        )

    else:
        print(
            "Accuracy   :",
            f'{score["accuracy"]:.2%}',
        )

        print(
            "Profit     :",
            f'{score["profitUnits"]:+.3f} units',
        )

        print(
            "ROI        :",
            f'{score["roi"]:+.2%}',
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Score a prospectively frozen "
            "V6.1 Top-10 split cohort."
        )
    )

    parser.add_argument(
        "freeze_json",
        type=Path,
    )

    parser.add_argument(
        "--write-report",
        action="store_true",
    )

    args = parser.parse_args()

    freeze_path = (
        args.freeze_json.resolve()
    )

    if not freeze_path.is_file():
        raise SystemExit(
            f"Freeze file not found: {freeze_path}"
        )

    freeze = load_freeze(
        freeze_path
    )

    group_a = freeze[
        "groups"
    ][
        "TOP5_A"
    ][
        "selections"
    ]

    group_b = freeze[
        "groups"
    ][
        "TOP5_B"
    ][
        "selections"
    ]

    combined = (
        group_a
        +
        group_b
    )

    result_map = query_results(
        combined
    )

    score_a = score_group(
        group_a,
        result_map,
    )

    score_b = score_group(
        group_b,
        result_map,
    )

    score_combined = score_group(
        combined,
        result_map,
    )

    print_group(
        "TOP5_A — PRIMARY — OVERALL RANKS 1-5",
        score_a,
    )

    print_group(
        "TOP5_B — SECONDARY — OVERALL RANKS 6-10",
        score_b,
    )

    print_group(
        "COMBINED TOP-10 — RESEARCH SUMMARY",
        score_combined,
    )

    report = {
        "project":
            "VIRTUAL_FOOTBALL_AUTO",

        "reportVersion":
            "VFA_V6_1_TOP10_SPLIT_SCORECARD_1.0",

        "experimentId":
            EXPECTED_EXPERIMENT,

        "modelVersion":
            freeze[
                "modelVersion"
            ],

        "decisionAuthority":
            "PASS_ONLY",

        "automaticStaking":
            False,

        "freezeFilename":
            freeze_path.name,

        "freezeSHA256":
            sha256_file(
                freeze_path
            ),

        "scoredAtUTC":
            utc_now(),

        "groups": {
            "TOP5_A":
                score_a,

            "TOP5_B":
                score_b,

            "COMBINED_TOP10":
                score_combined,
        },

        "status":
            (
                "COMPLETE"
                if score_combined[
                    "pending"
                ] == 0
                else
                "PENDING_RESULTS"
            ),
    }

    if not args.write_report:
        print()

        print(
            "ACTION      : DISPLAY ONLY"
        )

        print(
            "Scorecard file not written."
        )

        return

    SCORE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    stamp = (
        utc_now()
        .replace(
            ":",
            "-",
        )
        .replace(
            ".",
            "-",
        )
    )

    output = (
        SCORE_DIR
        /
        (
            freeze_path.stem
            +
            "_scorecard_"
            +
            stamp
            +
            ".json"
        )
    )

    with output.open(
        "x",
        encoding="utf-8",
    ) as handle:
        json.dump(
            report,
            handle,
            indent=2,
            sort_keys=True,
        )

        handle.write(
            "\n"
        )

    print()

    print(
        "Scorecard written:",
        output.relative_to(
            ROOT
        ),
    )

    print(
        "SHA256:",
        sha256_file(
            output
        ),
    )


if __name__ == "__main__":
    main()
