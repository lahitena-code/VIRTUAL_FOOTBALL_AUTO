from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from intelligence.v6_1_selective_tournament import Config, pick_batch


DB = ROOT / "database" / "virtual_football_auto.db"

POLICY = (
    ROOT
    / "intelligence"
    / "models"
    / "vfa_intelligence_v6_1_top10_split_policy.json"
)

FREEZE_DIR = (
    ROOT
    / "intelligence"
    / "v6_1_shadow"
    / "freezes"
)

EXPERIMENT_ID = "V6_1_TOP10_SPLIT_RESEARCH_20260920"

MODEL_VERSION = "VFA_V6_1_SELECTIVE_TOPN_RESEARCH_20260920"

CONFIG = Config(
    family="O15_ONLY",
    min_odds=1.35,
    max_odds=3.0,
    max_per_league=3,
)

COMBINED_TOP_N = 10
GROUP_SIZE = 5


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_utc(value: str) -> datetime:
    if not value:
        raise ValueError("missing UTC timestamp")

    dt = datetime.fromisoformat(
        str(value).replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        raise ValueError(
            f"timestamp is not timezone aware: {value}"
        )

    return dt.astimezone(timezone.utc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def connect_ro(path: Path = DB) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{path}?mode=ro",
        uri=True,
    )

    connection.row_factory = sqlite3.Row

    connection.execute(
        "PRAGMA query_only=ON"
    )

    return connection


def load_policy() -> dict:
    data = json.loads(
        POLICY.read_text(
            encoding="utf-8"
        )
    )

    if data.get("experimentId") != EXPERIMENT_ID:
        raise RuntimeError(
            "Top-10 split policy identity mismatch"
        )

    if data.get("modelVersion") != MODEL_VERSION:
        raise RuntimeError(
            "model version mismatch"
        )

    if data.get("automaticStaking") is not False:
        raise RuntimeError(
            "automaticStaking must remain false"
        )

    if data.get("decisionAuthority") != "PASS_ONLY":
        raise RuntimeError(
            "decisionAuthority must remain PASS_ONLY"
        )

    return data


def load_prematch_json(
    path: Path,
) -> tuple[dict, dict[str, dict]]:
    document = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(document, dict):
        raise RuntimeError(
            "prematch JSON must be an object"
        )

    canonical = document.get(
        "canonicalEvents"
    )

    if not isinstance(
        canonical,
        list,
    ):
        raise RuntimeError(
            "prematch JSON has no canonicalEvents list"
        )

    by_event: dict[str, dict] = {}

    for index, event in enumerate(
        canonical,
        1,
    ):
        if not isinstance(
            event,
            dict,
        ):
            raise RuntimeError(
                f"canonical event #{index} is not an object"
            )

        event_id = str(
            event.get(
                "eventId",
                "",
            )
        ).strip()

        game_id = str(
            event.get(
                "gameId",
                "",
            )
        ).strip()

        if not event_id:
            raise RuntimeError(
                f"canonical event #{index} missing eventId"
            )

        if not game_id:
            raise RuntimeError(
                f"canonical event {event_id} missing gameId"
            )

        if event_id in by_event:
            raise RuntimeError(
                f"duplicate canonical eventId: {event_id}"
            )

        by_event[event_id] = event

    return document, by_event


def source_capture_time(
    document: dict,
) -> str:
    for key in (
        "capturedAtUTC",
        "captured_at_utc",
        "capturedUtc",
        "capturedUTC",
    ):
        value = document.get(key)

        if value:
            parse_utc(
                str(value)
            )

            return str(value)

    raise RuntimeError(
        "prematch JSON is missing capturedAtUTC"
    )


def lookup_import_batch(
    connection: sqlite3.Connection,
    prematch_path: Path,
    source_sha256: str,
) -> sqlite3.Row:
    row = connection.execute(
        """
        SELECT
            batch_id,
            source_filename,
            file_sha256,
            status,
            rows_seen,
            rows_accepted,
            rows_rejected,
            parser_version
        FROM import_batches
        WHERE batch_type='PREMATCH_HAR'
          AND file_sha256=?
        ORDER BY imported_at_utc DESC
        LIMIT 1
        """,
        (
            source_sha256,
        ),
    ).fetchone()

    if row is None:
        raise RuntimeError(
            "prematch file has not been imported into "
            "VIRTUAL_FOOTBALL_AUTO"
        )

    if row["status"] != "COMPLETED":
        raise RuntimeError(
            f"prematch batch status={row['status']!r}"
        )

    if (
        str(row["source_filename"])
        !=
        prematch_path.name
    ):
        raise RuntimeError(
            "prematch filename does not match imported batch"
        )

    if int(row["rows_accepted"]) <= 0:
        raise RuntimeError(
            "prematch batch accepted no events"
        )

    if int(row["rows_rejected"]) != 0:
        raise RuntimeError(
            "prematch batch contains rejected events"
        )

    return row


def load_prospective_events(
    connection: sqlite3.Connection,
    source_batch_id: str,
) -> list[dict]:
    duplicates = connection.execute(
        """
        SELECT
            event_id,
            COUNT(*) AS n
        FROM prematch_freezes
        WHERE source_batch_id=?
        GROUP BY event_id
        HAVING COUNT(*) != 1
        """,
        (
            source_batch_id,
        ),
    ).fetchall()

    if duplicates:
        raise RuntimeError(
            "ambiguous prematch freeze count in source batch: "
            +
            repr(
                [
                    (
                        row["event_id"],
                        row["n"],
                    )
                    for row in duplicates
                ]
            )
        )

    rows = connection.execute(
        """
        SELECT
            pf.event_id,
            pf.freeze_id,
            pf.source_batch_id,
            pf.captured_at_utc,
            f.kickoff_utc,
            vl.league_name AS league,
            ht.display_name AS home_team,
            at.display_name AS away_team,
            UPPER(mq.market_code) AS market_code,
            COALESCE(
                mq.line_key,
                ''
            ) AS line_key,
            UPPER(
                COALESCE(
                    mq.outcome_code,
                    mq.outcome_name
                )
            ) AS outcome_code,
            mq.odds_decimal,
            COALESCE(
                mq.source_probability,
                mq.raw_implied_prob
            ) AS source_probability
        FROM prematch_freezes pf
        JOIN fixtures f
          ON f.event_id=pf.event_id
        JOIN virtual_leagues vl
          ON vl.league_key=f.league_key
        JOIN teams ht
          ON ht.team_key=f.home_team_key
        JOIN teams at
          ON at.team_key=f.away_team_key
        JOIN market_quotes mq
          ON mq.freeze_id=pf.freeze_id
        WHERE pf.source_batch_id=?
          AND f.origin='PROSPECTIVE_PREMATCH'
        ORDER BY
            pf.event_id,
            mq.market_code,
            mq.line_key,
            mq.outcome_code
        """,
        (
            source_batch_id,
        ),
    ).fetchall()

    events: dict[str, dict] = {}

    for row in rows:
        event_id = str(
            row["event_id"]
        )

        event = events.setdefault(
            event_id,
            {
                "eventId": event_id,
                "freezeId": str(
                    row["freeze_id"]
                ),
                "sourceBatchId": str(
                    row["source_batch_id"]
                ),
                "capturedAtUTC": str(
                    row["captured_at_utc"]
                ),
                "kickoffUTC": str(
                    row["kickoff_utc"]
                ),
                "league": str(
                    row["league"]
                ),
                "homeTeam": str(
                    row["home_team"]
                ),
                "awayTeam": str(
                    row["away_team"]
                ),
                "candidates": [],
            },
        )

        try:
            odds = float(
                row["odds_decimal"]
            )

            probability = float(
                row["source_probability"]
            )

        except (
            TypeError,
            ValueError,
        ):
            continue

        if not (
            math.isfinite(
                odds
            )
            and odds > 1
            and math.isfinite(
                probability
            )
        ):
            continue

        event["candidates"].append(
            {
                "market": str(
                    row["market_code"]
                ),
                "line": str(
                    row["line_key"]
                ),
                "selection": str(
                    row["outcome_code"]
                ),
                "odds": odds,
                "sourceProbability": probability,
            }
        )

    return sorted(
        events.values(),
        key=lambda item: (
            item["kickoffUTC"],
            item["eventId"],
        ),
    )


def select_ranked(
    events: list[dict],
    top_n: int = COMBINED_TOP_N,
) -> list[dict]:
    selected = pick_batch(
        events,
        CONFIG,
        top_n,
    )

    output = []

    for rank, item in enumerate(
        selected,
        1,
    ):
        output.append(
            {
                **item,
                "overallRank": rank,
            }
        )

    return output


def split_groups(
    ranked: list[dict],
    group_size: int = GROUP_SIZE,
) -> dict[str, list[dict]]:
    group_a = []
    group_b = []

    for item in ranked:
        rank = int(
            item["overallRank"]
        )

        if rank <= group_size:
            enriched = {
                **item,
                "group": "TOP5_A",
                "groupRank": rank,
            }

            group_a.append(
                enriched
            )

        elif rank <= group_size * 2:
            enriched = {
                **item,
                "group": "TOP5_B",
                "groupRank": rank - group_size,
            }

            group_b.append(
                enriched
            )

    return {
        "TOP5_A": group_a,
        "TOP5_B": group_b,
    }


def validate_ranked(
    ranked: list[dict],
) -> None:
    event_ids = [
        item["eventId"]
        for item in ranked
    ]

    if len(
        event_ids
    ) != len(
        set(
            event_ids
        )
    ):
        raise RuntimeError(
            "duplicate event selected"
        )

    if len(
        ranked
    ) > COMBINED_TOP_N:
        raise RuntimeError(
            "more than 10 selections created"
        )

    league_counts: dict[str, int] = defaultdict(
        int
    )

    for expected_rank, item in enumerate(
        ranked,
        1,
    ):
        if int(
            item["overallRank"]
        ) != expected_rank:
            raise RuntimeError(
                "non-contiguous ranking"
            )

        if item["market"] != "TOTALS":
            raise RuntimeError(
                "non-TOTALS selection entered Top-10"
            )

        if str(
            item["line"]
        ) != "1.5":
            raise RuntimeError(
                "non-1.5 total entered Top-10"
            )

        if item["selection"] != "OVER":
            raise RuntimeError(
                "non-OVER selection entered Top-10"
            )

        if not (
            CONFIG.min_odds
            <=
            float(
                item["odds"]
            )
            <=
            CONFIG.max_odds
        ):
            raise RuntimeError(
                "selection outside odds bounds"
            )

        league_counts[
            item["league"]
        ] += 1

    violations = {
        league: count
        for league, count in league_counts.items()
        if count > CONFIG.max_per_league
    }

    if violations:
        raise RuntimeError(
            "league-cap violation: "
            +
            repr(
                violations
            )
        )


def enrich_with_source_identity(
    ranked: list[dict],
    prematch_by_event: dict[str, dict],
) -> list[dict]:
    enriched = []

    for item in ranked:
        event_id = str(
            item["eventId"]
        )

        source = prematch_by_event.get(
            event_id
        )

        if source is None:
            raise RuntimeError(
                f"selected event missing from source JSON: {event_id}"
            )

        game_id = str(
            source.get(
                "gameId",
                "",
            )
        ).strip()

        if not game_id:
            raise RuntimeError(
                f"selected event has no gameId: {event_id}"
            )

        source_home = str(
            source.get(
                "homeTeamName",
                "",
            )
        ).strip()

        source_away = str(
            source.get(
                "awayTeamName",
                "",
            )
        ).strip()

        if (
            source_home
            and
            source_home.upper()
            !=
            str(
                item["homeTeam"]
            ).upper()
        ):
            raise RuntimeError(
                f"home-team identity conflict: {event_id}"
            )

        if (
            source_away
            and
            source_away.upper()
            !=
            str(
                item["awayTeam"]
            ).upper()
        ):
            raise RuntimeError(
                f"away-team identity conflict: {event_id}"
            )

        enriched.append(
            {
                "overallRank": int(
                    item["overallRank"]
                ),
                "eventId": event_id,
                "gameId": game_id,
                "league": str(
                    item["league"]
                ),
                "homeTeam": str(
                    item["homeTeam"]
                ),
                "awayTeam": str(
                    item["awayTeam"]
                ),
                "kickoffUTC": str(
                    item["kickoffUTC"]
                ),
                "market": "TOTALS",
                "line": "1.5",
                "selection": "OVER",
                "pick": "OVER_1.5",
                "odds": float(
                    item["odds"]
                ),
                "sourceProbability": float(
                    item["sourceProbability"]
                ),
            }
        )

    return enriched


def validate_prospective_time(
    events: list[dict],
    source_capture: str,
    freeze_created: str,
) -> str:
    if not events:
        raise RuntimeError(
            "source batch contains no prospective events"
        )

    kickoffs = [
        parse_utc(
            str(
                event["kickoffUTC"]
            )
        )
        for event in events
    ]

    first_kickoff = min(
        kickoffs
    )

    source_dt = parse_utc(
        source_capture
    )

    freeze_dt = parse_utc(
        freeze_created
    )

    if source_dt >= first_kickoff:
        raise RuntimeError(
            "prematch source capture is not before first kickoff"
        )

    if freeze_dt >= first_kickoff:
        raise RuntimeError(
            "TOP-10 freeze attempted after first kickoff; "
            "prospective freeze refused"
        )

    for event in events:
        db_capture = parse_utc(
            str(
                event["capturedAtUTC"]
            )
        )

        if db_capture >= first_kickoff:
            raise RuntimeError(
                "database prematch freeze is not before first kickoff: "
                +
                event["eventId"]
            )

    return (
        first_kickoff
        .isoformat()
        .replace(
            "+00:00",
            "Z",
        )
    )


def freeze_filename(
    prematch_path: Path,
) -> str:
    stem = prematch_path.stem

    prefix = "VFA_prematch_api_"

    suffix = (
        stem[len(prefix):]
        if stem.startswith(
            prefix
        )
        else stem
    )

    return (
        "V6_1_TOP10_SPLIT_"
        +
        suffix
        +
        ".json"
    )


def exclusive_write(
    path: Path,
    text: str,
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "x",
        encoding="utf-8",
    ) as handle:
        handle.write(
            text
        )


def build_freeze(
    prematch_path: Path,
) -> dict:
    policy = load_policy()

    source_sha = sha256_file(
        prematch_path
    )

    document, source_events = load_prematch_json(
        prematch_path
    )

    source_capture = source_capture_time(
        document
    )

    connection = connect_ro()

    try:
        meta = dict(
            connection.execute(
                """
                SELECT key, value
                FROM project_meta
                """
            ).fetchall()
        )

        if (
            meta.get(
                "project_id"
            )
            !=
            "VIRTUAL_FOOTBALL_AUTO"
        ):
            raise RuntimeError(
                "database project identity mismatch"
            )

        batch = lookup_import_batch(
            connection,
            prematch_path,
            source_sha,
        )

        events = load_prospective_events(
            connection,
            str(
                batch["batch_id"]
            ),
        )

        before = connection.total_changes

        freeze_created = utc_now()

        first_kickoff = validate_prospective_time(
            events,
            source_capture,
            freeze_created,
        )

        ranked = select_ranked(
            events,
            COMBINED_TOP_N,
        )

        validate_ranked(
            ranked
        )

        ranked = enrich_with_source_identity(
            ranked,
            source_events,
        )

        # Reapply ranking fields after normalization.
        for index, item in enumerate(
            ranked,
            1,
        ):
            item["overallRank"] = index

        groups = split_groups(
            ranked,
            GROUP_SIZE,
        )

        writes = (
            connection.total_changes
            -
            before
        )

        if writes != 0:
            raise RuntimeError(
                "read-only selector unexpectedly changed database"
            )

    finally:
        connection.close()

    for item in groups["TOP5_A"]:
        item["group"] = "TOP5_A"

        item["groupRank"] = int(
            item["overallRank"]
        )

    for item in groups["TOP5_B"]:
        item["group"] = "TOP5_B"

        item["groupRank"] = (
            int(
                item["overallRank"]
            )
            -
            GROUP_SIZE
        )

    return {
        "project": "VIRTUAL_FOOTBALL_AUTO",
        "reportVersion":
            "VFA_V6_1_PROSPECTIVE_TOP10_SPLIT_FREEZE_1.0",
        "experimentId": EXPERIMENT_ID,
        "modelVersion": MODEL_VERSION,
        "lifecycle": "RESEARCH_ONLY",
        "authorization": "SHADOW_ONLY",
        "decisionAuthority": "PASS_ONLY",
        "automaticStaking": False,
        "mainDatabaseMode": "READ_ONLY_QUERY_ONLY",
        "mainDatabaseWrites": 0,

        "sourceFilename":
            prematch_path.name,

        "sourceSHA256":
            source_sha,

        "sourceBatchId":
            str(
                batch["batch_id"]
            ),

        "sourceCapturedAtUTC":
            source_capture,

        "freezeCreatedAtUTC":
            freeze_created,

        "firstKickoffUTC":
            first_kickoff,

        "selector": {
            "family":
                CONFIG.family,
            "minimumOdds":
                CONFIG.min_odds,
            "maximumOdds":
                CONFIG.max_odds,
            "maximumPerLeague":
                CONFIG.max_per_league,
            "combinedTopN":
                COMBINED_TOP_N,
            "groupSize":
                GROUP_SIZE,
            "ranking":
                "SOURCE_PROBABILITY_DESC_ODDS_ASC_EVENT_ID_ASC",
        },

        "eligibleSelectionCount":
            len(
                ranked
            ),

        "groups": {
            "TOP5_A": {
                "role": "PRIMARY",
                "overallRankStart": 1,
                "overallRankEnd": 5,
                "selectionCount":
                    len(
                        groups["TOP5_A"]
                    ),
                "selections":
                    groups["TOP5_A"],
            },

            "TOP5_B": {
                "role": "SECONDARY",
                "overallRankStart": 6,
                "overallRankEnd": 10,
                "selectionCount":
                    len(
                        groups["TOP5_B"]
                    ),
                "selections":
                    groups["TOP5_B"],
            },
        },

        "combinedSelections":
            ranked,

        "scorecardStatus":
            "PENDING_RESULTS",

        "status":
            (
                "V6_1_PROSPECTIVE_TOP10_SPLIT_FREEZE_PASS"
                if len(ranked) == 10
                else
                "V6_1_PROSPECTIVE_TOP10_SPLIT_PARTIAL_FREEZE_PASS"
            ),

        "policySnapshot":
            policy,
    }


def print_summary(
    freeze: dict,
) -> None:
    print(
        "=" * 118
    )

    print(
        "VIRTUAL_FOOTBALL_AUTO — V6.1 TOP-10 SPLIT"
    )

    print(
        "=" * 118
    )

    print(
        "Experiment             :",
        freeze["experimentId"],
    )

    print(
        "Source batch           :",
        freeze["sourceBatchId"],
    )

    print(
        "Source captured        :",
        freeze["sourceCapturedAtUTC"],
    )

    print(
        "First kickoff          :",
        freeze["firstKickoffUTC"],
    )

    print(
        "Freeze created         :",
        freeze["freezeCreatedAtUTC"],
    )

    print(
        "Combined selections    :",
        freeze["eligibleSelectionCount"],
    )

    print(
        "TOP5_A selections      :",
        freeze["groups"]["TOP5_A"]["selectionCount"],
    )

    print(
        "TOP5_B selections      :",
        freeze["groups"]["TOP5_B"]["selectionCount"],
    )

    print(
        "Main DB writes         :",
        freeze["mainDatabaseWrites"],
    )

    print(
        "Decision authority     : PASS_ONLY"
    )

    print(
        "Automatic staking      : DISABLED"
    )

    print(
        "-" * 118
    )

    print(
        f'{"RANK":<6}'
        f'{"GROUP":<9}'
        f'{"FIXTURE":<16}'
        f'{"LEAGUE":<12}'
        f'{"MARKET":<10}'
        f'{"ODDS":<8}'
        f'{"SOURCE P":<12}'
        f'{"KICKOFF"}'
    )

    print(
        "-" * 118
    )

    group_by_event = {}

    for group_name in (
        "TOP5_A",
        "TOP5_B",
    ):
        for item in freeze[
            "groups"
        ][group_name][
            "selections"
        ]:
            group_by_event[
                item["eventId"]
            ] = group_name

    for item in freeze[
        "combinedSelections"
    ]:
        fixture = (
            f'{item["homeTeam"]}'
            f'-'
            f'{item["awayTeam"]}'
        )

        print(
            f'{item["overallRank"]:<6}'
            f'{group_by_event[item["eventId"]]:<9}'
            f'{fixture:<16}'
            f'{item["league"]:<12}'
            f'{"O1.5":<10}'
            f'{item["odds"]:<8.2f}'
            f'{item["sourceProbability"]:<12.9f}'
            f'{item["kickoffUTC"]}'
        )

    print(
        "-" * 118
    )

    print(
        "STATUS                 :",
        freeze["status"],
    )

    print(
        "=" * 118
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Prospectively rank VFA V6.1 Top-10 "
            "and freeze ranks 1-5 as TOP5_A and "
            "6-10 as TOP5_B."
        )
    )

    parser.add_argument(
        "prematch_json",
        type=Path,
    )

    parser.add_argument(
        "--freeze",
        action="store_true",
        help=(
            "Write immutable prospective freeze. "
            "Without this option the command is dry-run only."
        ),
    )

    args = parser.parse_args()

    path = args.prematch_json.resolve()

    if not path.is_file():
        raise SystemExit(
            f"Prematch file not found: {path}"
        )

    freeze = build_freeze(
        path
    )

    print_summary(
        freeze
    )

    if not args.freeze:
        print()

        print(
            "ACTION                 : DRY RUN ONLY"
        )

        print(
            "No freeze file written."
        )

        return

    FREEZE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    output = (
        FREEZE_DIR
        /
        freeze_filename(
            path
        )
    )

    payload = (
        json.dumps(
            freeze,
            indent=2,
            sort_keys=True,
        )
        +
        "\n"
    )

    exclusive_write(
        output,
        payload,
    )

    digest = sha256_file(
        output
    )

    sidecar = output.with_suffix(
        ".sha256"
    )

    exclusive_write(
        sidecar,
        f"{digest}  {output.name}\n",
    )

    os.chmod(
        output,
        0o444,
    )

    os.chmod(
        sidecar,
        0o444,
    )

    print()

    print(
        "ACTION                 : IMMUTABLE FREEZE WRITTEN"
    )

    print(
        "Freeze                 :",
        output.relative_to(
            ROOT
        ),
    )

    print(
        "SHA256                 :",
        digest,
    )

    print(
        "SHA sidecar            :",
        sidecar.relative_to(
            ROOT
        ),
    )

    print(
        "File mode              : READ ONLY"
    )


if __name__ == "__main__":
    main()
