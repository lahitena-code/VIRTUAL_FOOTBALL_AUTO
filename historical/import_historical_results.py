from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"

SOURCE_DIR = ROOT / "raw_data" / "historical_results"

MANIFEST_PATH = SOURCE_DIR / "SOURCE_MANIFEST.json"

WHITELIST_PATH = ROOT / "config" / "approved_virtual_leagues.json"

REPORT_PATH = ROOT / "reports" / "historical_import_report.json"

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"

PARSER_VERSION = "historical_results_v1.0"

SCORE_RE = re.compile(r"^\s*(\d+)\s*:\s*(\d+)\s*$")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)

            if not chunk:
                break

            h.update(chunk)

    return h.hexdigest()


def canonical_json(obj) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def parse_score(value):
    if not isinstance(value, str):
        return None

    match = SCORE_RE.fullmatch(value)

    if not match:
        return None

    return int(match.group(1)), int(match.group(2))


def ms_to_utc(value):
    try:
        ts = int(value) / 1000

        return (
            datetime.fromtimestamp(
                ts,
                tz=timezone.utc,
            )
            .isoformat()
            .replace("+00:00", "Z")
        )

    except Exception:
        return None


def iso_to_utc(value):
    if not isinstance(value, str):
        return None

    text = value.strip()

    if not text:
        return None

    try:
        if text.endswith("Z"):
            dt = datetime.fromisoformat(
                text[:-1] + "+00:00"
            )
        else:
            dt = datetime.fromisoformat(text)

        if dt.tzinfo is None:
            return None

        dt = dt.astimezone(timezone.utc)

        return (
            dt.isoformat()
            .replace("+00:00", "Z")
        )

    except Exception:
        return None


def stable_id(prefix: str, *parts) -> str:
    payload = "\x1f".join(
        str(x) for x in parts
    )

    digest = sha256_text(payload)[:32]

    return f"{prefix}::{digest}"


def load_json(path: Path):
    return json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )


def load_configuration():
    manifest = load_json(MANIFEST_PATH)
    whitelist = load_json(WHITELIST_PATH)

    if whitelist.get("project_id") != EXPECTED_PROJECT:
        raise RuntimeError(
            "Whitelist belongs to wrong project."
        )

    approved = {
        row["league_key"]: row["league_name"]
        for row in whitelist["approved"]
    }

    excluded = {
        row["league_key"]: row
        for row in whitelist.get(
            "excluded",
            [],
        )
    }

    return manifest, approved, excluded


def verify_manifest(manifest):
    rows = manifest.get("files", [])

    if not rows:
        raise RuntimeError(
            "SOURCE_MANIFEST contains no source files."
        )

    seen = set()

    for row in rows:
        filename = row["filename"]

        if filename in seen:
            raise RuntimeError(
                f"Duplicate manifest filename: {filename}"
            )

        seen.add(filename)

        path = SOURCE_DIR / filename

        if not path.exists():
            raise RuntimeError(
                f"Missing staged HAR: {path}"
            )

        actual_sha = sha256_file(path)
        expected_sha = row["sha256"]

        if actual_sha != expected_sha:
            raise RuntimeError(
                "SOURCE HASH FAILURE\n"
                f"File     : {filename}\n"
                f"Expected : {expected_sha}\n"
                f"Actual   : {actual_sha}"
            )

    return rows


def parse_source_file(path: Path):
    har = json.loads(
        path.read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    # ---------------------------------------------------------
    # Exact-result collector JSON support
    # ---------------------------------------------------------
    # New prospective result collectors store one exact SportyBet
    # vFootball event per recovered[] item instead of HAR log.entries.
    # Preserve the existing HAR parser below unchanged.
    if (
        isinstance(har, dict)
        and isinstance(har.get("recovered"), list)
    ):
        recovered = har.get("recovered", [])
        raw_requests = har.get("rawRequests", [])

        # Per-event observation timestamps from the actual API request.
        request_observed_at = {}

        if isinstance(raw_requests, list):
            for req in raw_requests:
                if not isinstance(req, dict):
                    continue

                eid = req.get("targetEventId")
                observed = iso_to_utc(
                    req.get("finishedAt")
                    or req.get("startedAt")
                )

                if eid and observed:
                    request_observed_at[str(eid)] = observed

        fallback_observed_at = iso_to_utc(
            har.get("capturedAtUTC")
        )

        occurrences = []

        for event_index, recovered_item in enumerate(
            recovered,
            start=1,
        ):
            if not isinstance(recovered_item, dict):
                continue

            target = recovered_item.get("target")
            event = recovered_item.get("exactEvent")

            if not isinstance(target, dict):
                continue

            if not isinstance(event, dict):
                continue

            event_id = event.get("eventId")
            target_event_id = target.get("eventId")

            # Exact-identity firewall.
            if (
                not event_id
                or not target_event_id
                or str(event_id) != str(target_event_id)
            ):
                raise RuntimeError(
                    "Collector target/result eventId mismatch: "
                    f"target={target_event_id} "
                    f"result={event_id}"
                )

            target_game_id = target.get("gameId")
            event_game_id = event.get("gameId")

            if (
                target_game_id is not None
                and event_game_id is not None
                and str(target_game_id) != str(event_game_id)
            ):
                raise RuntimeError(
                    "Collector target/result gameId mismatch: "
                    f"event={event_id} "
                    f"target_gameId={target_game_id} "
                    f"result_gameId={event_game_id}"
                )

            sport = event.get("sport")
            if not isinstance(sport, dict):
                continue

            # Hard vFootball firewall.
            if sport.get("id") != "sr:sport:202120001":
                continue

            category = sport.get("category")
            if not isinstance(category, dict):
                continue

            category_id = category.get("id")
            category_name = category.get("name")

            if not (
                isinstance(category_id, str)
                and category_id.startswith("sv:category:")
            ):
                continue

            score = parse_score(
                event.get("setScore")
            )

            raw_event_json = canonical_json(
                event
            )

            observed_at_utc = (
                request_observed_at.get(
                    str(event_id)
                )
                or fallback_observed_at
            )

            occurrences.append({
                "source_filename":
                    path.name,

                "entry_index":
                    event_index,

                "tournament_index":
                    0,

                "event_index":
                    event_index,

                "observed_at_utc":
                    observed_at_utc,

                "category_id":
                    category_id,

                "category_name":
                    category_name,

                "event_id":
                    event_id,

                "kickoff_utc":
                    ms_to_utc(
                        event.get(
                            "estimateStartTime"
                        )
                    ),

                "status_id":
                    event.get("status"),

                "match_status":
                    str(
                        event.get(
                            "matchStatus"
                        )
                        or ""
                    ).strip(),

                "home_team":
                    event.get(
                        "homeTeamName"
                    ),

                "away_team":
                    event.get(
                        "awayTeamName"
                    ),

                "home_goals":
                    score[0]
                    if score
                    else None,

                "away_goals":
                    score[1]
                    if score
                    else None,

                "raw_event_json":
                    raw_event_json,

                "source_event_sha256":
                    sha256_text(
                        raw_event_json
                    ),
            })

        return occurrences

    # ---------------------------------------------------------
    # Existing HAR support
    # ---------------------------------------------------------

    entries = har.get(
        "log",
        {},
    ).get(
        "entries",
        [],
    )

    occurrences = []

    for entry_index, entry in enumerate(
        entries,
        start=1,
    ):
        request = entry.get(
            "request",
            {},
        )

        response = entry.get(
            "response",
            {},
        )

        url = request.get(
            "url",
            "",
        )

        endpoint = urlparse(url).path

        if not endpoint.endswith(
            "/factsCenter/eventResultList"
        ):
            continue

        observed_at_utc = iso_to_utc(
            entry.get("startedDateTime")
        )

        content = response.get(
            "content",
            {},
        )

        text = content.get("text")

        if not isinstance(text, str):
            continue

        try:
            payload = json.loads(text)
        except Exception:
            continue

        data = payload.get("data")

        if not isinstance(data, dict):
            continue

        tournaments = data.get(
            "tournaments",
            [],
        )

        if not isinstance(
            tournaments,
            list,
        ):
            continue

        for tournament_index, tournament in enumerate(
            tournaments
        ):
            if not isinstance(
                tournament,
                dict,
            ):
                continue

            category_id = tournament.get(
                "categoryId"
            )

            category_name = tournament.get(
                "categoryName"
            )

            if not (
                isinstance(category_id, str)
                and category_id.startswith(
                    "sv:category:"
                )
            ):
                continue

            events = tournament.get(
                "events",
                [],
            )

            if not isinstance(events, list):
                continue

            for event_index, event in enumerate(events):
                if not isinstance(
                    event,
                    dict,
                ):
                    continue

                score = parse_score(
                    event.get("setScore")
                )

                raw_event_json = canonical_json(
                    event
                )

                occurrences.append({
                    "source_filename":
                        path.name,

                    "entry_index":
                        entry_index,

                    "tournament_index":
                        tournament_index,

                    "event_index":
                        event_index,

                    "observed_at_utc":
                        observed_at_utc,

                    "category_id":
                        category_id,

                    "category_name":
                        category_name,

                    "event_id":
                        event.get("eventId"),

                    "kickoff_utc":
                        ms_to_utc(
                            event.get(
                                "estimateStartTime"
                            )
                        ),

                    "status_id":
                        event.get("status"),

                    "match_status":
                        str(
                            event.get(
                                "matchStatus"
                            )
                            or ""
                        ).strip(),

                    "home_team":
                        event.get(
                            "homeTeamName"
                        ),

                    "away_team":
                        event.get(
                            "awayTeamName"
                        ),

                    "home_goals":
                        score[0]
                        if score
                        else None,

                    "away_goals":
                        score[1]
                        if score
                        else None,

                    "raw_event_json":
                        raw_event_json,

                    "source_event_sha256":
                        sha256_text(
                            raw_event_json
                        ),
                })

    return occurrences


def validate_occurrence(row):
    problems = []

    if not row["event_id"]:
        problems.append(
            "MISSING_EVENT_ID"
        )

    if not row["kickoff_utc"]:
        problems.append(
            "INVALID_KICKOFF"
        )

    if not row["observed_at_utc"]:
        problems.append(
            "MISSING_HAR_OBSERVATION_TIME"
        )

    if not row["home_team"]:
        problems.append(
            "MISSING_HOME_TEAM"
        )

    if not row["away_team"]:
        problems.append(
            "MISSING_AWAY_TEAM"
        )

    if row["home_team"] == row["away_team"]:
        problems.append(
            "SAME_HOME_AWAY_TEAM"
        )

    if row["home_goals"] is None:
        problems.append(
            "INVALID_HOME_GOALS"
        )

    if row["away_goals"] is None:
        problems.append(
            "INVALID_AWAY_GOALS"
        )

    if row["status_id"] != 3:
        problems.append(
            f"UNEXPECTED_STATUS_{row['status_id']}"
        )

    if row["match_status"].lower() != "end":
        problems.append(
            "UNEXPECTED_MATCH_STATUS"
        )

    return problems


def prepare_dataset():
    manifest, approved, excluded = (
        load_configuration()
    )

    manifest_rows = verify_manifest(
        manifest
    )

    manifest_by_file = {
        row["filename"]: row
        for row in manifest_rows
    }

    all_occurrences = []

    for filename in sorted(
        manifest_by_file
    ):
        path = SOURCE_DIR / filename

        rows = parse_source_file(path)

        all_occurrences.extend(rows)

    approved_occurrences = []
    excluded_occurrences = []
    unknown_occurrences = []
    malformed = []

    for row in all_occurrences:
        category_id = row["category_id"]

        if category_id in approved:
            problems = validate_occurrence(
                row
            )

            if problems:
                malformed.append({
                    "row": row,
                    "problems": problems,
                })
            else:
                approved_occurrences.append(
                    row
                )

        elif category_id in excluded:
            excluded_occurrences.append(
                row
            )

        else:
            unknown_occurrences.append(
                row
            )

    if unknown_occurrences:
        categories = Counter(
            row["category_id"]
            for row in unknown_occurrences
        )

        raise RuntimeError(
            "UNKNOWN VIRTUAL CATEGORY DETECTED: "
            f"{dict(categories)}"
        )

    if malformed:
        preview = [
            {
                "event_id":
                    x["row"]["event_id"],
                "source":
                    x["row"]["source_filename"],
                "problems":
                    x["problems"],
            }
            for x in malformed[:10]
        ]

        raise RuntimeError(
            "Malformed approved historical results "
            f"detected: {len(malformed)}\n"
            f"Preview: {preview}"
        )

    by_event = defaultdict(list)

    for row in approved_occurrences:
        by_event[
            row["event_id"]
        ].append(row)

    conflicts = []

    canonical = {}

    for event_id, rows in by_event.items():
        signatures = {
            (
                row["category_id"],
                row["kickoff_utc"],
                row["home_team"],
                row["away_team"],
                row["home_goals"],
                row["away_goals"],
            )
            for row in rows
        }

        if len(signatures) != 1:
            conflicts.append({
                "event_id":
                    event_id,
                "signatures":
                    sorted(
                        [
                            list(x)
                            for x in signatures
                        ],
                        key=str,
                    ),
            })
            continue

        # Earliest genuine HAR observation becomes
        # canonical result observation provenance.
        best = min(
            rows,
            key=lambda row: (
                row["observed_at_utc"],
                row["source_filename"],
                row["entry_index"],
                row["tournament_index"],
                row["event_index"],
            ),
        )

        canonical[event_id] = best

    if conflicts:
        raise RuntimeError(
            "Historical identity conflicts detected: "
            f"{len(conflicts)}"
        )

    return {
        "manifest":
            manifest,

        "manifest_rows":
            manifest_rows,

        "approved":
            approved,

        "excluded":
            excluded,

        "all_virtual_occurrences":
            all_occurrences,

        "approved_occurrences":
            approved_occurrences,

        "excluded_occurrences":
            excluded_occurrences,

        "canonical":
            canonical,
    }


def database_precheck():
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
            or int(version[0]) < 3
        ):
            raise RuntimeError(
                "Database schema version 3+ required."
            )

        counts = {}

        for table in [
            "fixtures",
            "result_observations",
            "verified_results",
            "result_observation_sources",
            "prematch_freezes",
            "market_quotes",
            "odds_result_pairs",
        ]:
            counts[table] = con.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

        return counts

    finally:
        con.close()


def print_preflight(dataset, db_counts):
    approved_occurrences = (
        dataset["approved_occurrences"]
    )

    excluded_occurrences = (
        dataset["excluded_occurrences"]
    )

    canonical = dataset["canonical"]

    league_unique = Counter(
        row["category_id"]
        for row in canonical.values()
    )

    league_occurrences = Counter(
        row["category_id"]
        for row in approved_occurrences
    )

    print("=" * 92)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "HISTORICAL IMPORT PREFLIGHT"
    )
    print("=" * 92)

    print(
        f"Staged source HARs        : "
        f"{len(dataset['manifest_rows'])}"
    )

    print(
        f"All virtual occurrences   : "
        f"{len(dataset['all_virtual_occurrences'])}"
    )

    print(
        f"Approved occurrences      : "
        f"{len(approved_occurrences)}"
    )

    print(
        f"Explicitly excluded       : "
        f"{len(excluded_occurrences)}"
    )

    print(
        f"Unique approved events    : "
        f"{len(canonical)}"
    )

    print(
        f"Duplicate approved obs    : "
        f"{len(approved_occurrences) - len(canonical)}"
    )

    print()
    print("APPROVED LEAGUES")
    print("-" * 92)

    for league_key in sorted(
        dataset["approved"]
    ):
        print(
            f"{league_key:<28} "
            f"{dataset['approved'][league_key]:<10} "
            f"occurrences="
            f"{league_occurrences[league_key]:<6} "
            f"unique="
            f"{league_unique[league_key]}"
        )

    print()
    print("EXCLUDED")
    print("-" * 92)

    excluded_counter = Counter(
        row["category_id"]
        for row in excluded_occurrences
    )

    if excluded_counter:
        for key, count in sorted(
            excluded_counter.items()
        ):
            name = dataset[
                "excluded"
            ].get(
                key,
                {},
            ).get(
                "league_name",
                "UNKNOWN",
            )

            print(
                f"{key:<28} "
                f"{name:<12} "
                f"occurrences={count}"
            )
    else:
        print("None")

    print()
    print("CURRENT DATABASE STATE")
    print("-" * 92)

    for table, count in db_counts.items():
        print(
            f"{table:<30} : {count}"
        )

    print()
    print("DRY-RUN ONLY")
    print("No SQLite rows have been written.")
    print("No odds have been reconstructed.")
    print("No similarity observations created.")
    print("STATUS : PREFLIGHT_PASS")
    print("=" * 92)


def commit_import(dataset):
    manifest_rows = dataset[
        "manifest_rows"
    ]

    approved = dataset[
        "approved"
    ]

    canonical = dataset[
        "canonical"
    ]

    approved_occurrences = dataset[
        "approved_occurrences"
    ]

    manifest_by_file = {
        row["filename"]: row
        for row in manifest_rows
    }

    # --------------------------------------------------------
    # Protect prospective corpus from historical importer
    # --------------------------------------------------------

    con = sqlite3.connect(DB)

    try:
        con.execute(
            "PRAGMA foreign_keys = ON"
        )

        con.execute(
            "PRAGMA busy_timeout = 5000"
        )

        protected_before = {
            table:
                con.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            for table in [
                "prematch_freezes",
                "market_quotes",
                "freeze_seals",
                "odds_result_pairs",
            ]
        }

        con.execute("BEGIN IMMEDIATE")

        # ----------------------------------------------------
        # APPROVED LEAGUES
        # ----------------------------------------------------

        for league_key, league_name in approved.items():
            con.execute(
                """
                INSERT INTO virtual_leagues
                (
                    league_key,
                    league_name,
                    approved,
                    enabled
                )
                VALUES (?, ?, 1, 1)

                ON CONFLICT(league_key)
                DO UPDATE SET
                    league_name=excluded.league_name,
                    approved=1,
                    enabled=1,
                    last_seen_at_utc=
                        strftime(
                            '%Y-%m-%dT%H:%M:%fZ',
                            'now'
                        )
                """,
                (
                    league_key,
                    league_name,
                ),
            )

        # ----------------------------------------------------
        # IMPORT BATCHES
        # ----------------------------------------------------

        batch_ids = {}

        for row in manifest_rows:
            filename = row["filename"]
            file_sha = row["sha256"]

            batch_id = stable_id(
                "HISTBATCH",
                file_sha,
            )

            batch_ids[
                filename
            ] = batch_id

            file_occurrences = [
                r
                for r in dataset[
                    "all_virtual_occurrences"
                ]
                if r["source_filename"]
                == filename
            ]

            accepted = sum(
                1
                for r in file_occurrences
                if r["category_id"]
                in approved
            )

            rejected = (
                len(file_occurrences)
                - accepted
            )

            observed_times = [
                r["observed_at_utc"]
                for r in file_occurrences
                if r["observed_at_utc"]
            ]

            source_captured = (
                min(observed_times)
                if observed_times
                else None
            )

            con.execute(
                """
                INSERT INTO import_batches
                (
                    batch_id,
                    batch_type,
                    source_filename,
                    file_sha256,
                    source_captured_at_utc,
                    status,
                    rows_seen,
                    rows_accepted,
                    rows_rejected,
                    parser_version,
                    notes
                )
                VALUES
                (
                    ?,
                    'HISTORICAL_RESULTS',
                    ?,
                    ?,
                    ?,
                    'COMPLETED',
                    ?,
                    ?,
                    ?,
                    ?,
                    ?
                )

                ON CONFLICT(
                    batch_type,
                    file_sha256
                )
                DO UPDATE SET
                    status='COMPLETED',
                    rows_seen=excluded.rows_seen,
                    rows_accepted=
                        excluded.rows_accepted,
                    rows_rejected=
                        excluded.rows_rejected,
                    parser_version=
                        excluded.parser_version,
                    notes=excluded.notes
                """,
                (
                    batch_id,
                    filename,
                    file_sha,
                    source_captured,
                    len(file_occurrences),
                    accepted,
                    rejected,
                    PARSER_VERSION,
                    "Audited virtual historical "
                    "result HAR; odds unavailable "
                    "and not reconstructed.",
                ),
            )

        # ----------------------------------------------------
        # CANONICAL EVENTS
        # ----------------------------------------------------

        result_ids = {}

        for event_id in sorted(canonical):
            row = canonical[event_id]

            league_key = row[
                "category_id"
            ]

            home_name = row[
                "home_team"
            ].strip()

            away_name = row[
                "away_team"
            ].strip()

            home_key = stable_id(
                "TEAM",
                league_key,
                home_name,
            )

            away_key = stable_id(
                "TEAM",
                league_key,
                away_name,
            )

            con.execute(
                """
                INSERT OR IGNORE INTO teams
                (
                    team_key,
                    league_key,
                    display_name
                )
                VALUES (?, ?, ?)
                """,
                (
                    home_key,
                    league_key,
                    home_name,
                ),
            )

            con.execute(
                """
                INSERT OR IGNORE INTO teams
                (
                    team_key,
                    league_key,
                    display_name
                )
                VALUES (?, ?, ?)
                """,
                (
                    away_key,
                    league_key,
                    away_name,
                ),
            )

            existing_fixture = con.execute(
                """
                SELECT
                    league_key,
                    kickoff_utc,
                    home_team_key,
                    away_team_key,
                    origin
                FROM fixtures
                WHERE event_id=?
                """,
                (event_id,),
            ).fetchone()

            fixture_signature = (
                league_key,
                row["kickoff_utc"],
                home_key,
                away_key,
                "HISTORICAL_RESULT_ONLY",
            )

            if existing_fixture:
                if tuple(
                    existing_fixture
                ) != fixture_signature:
                    raise RuntimeError(
                        "Existing fixture identity "
                        f"conflict: {event_id}"
                    )
            else:
                con.execute(
                    """
                    INSERT INTO fixtures
                    (
                        event_id,
                        league_key,
                        kickoff_utc,
                        home_team_key,
                        away_team_key,
                        origin
                    )
                    VALUES
                    (
                        ?, ?, ?, ?, ?,
                        'HISTORICAL_RESULT_ONLY'
                    )
                    """,
                    (
                        event_id,
                        league_key,
                        row["kickoff_utc"],
                        home_key,
                        away_key,
                    ),
                )

            canonical_result = {
                "event_id":
                    event_id,

                "league_key":
                    league_key,

                "kickoff_utc":
                    row["kickoff_utc"],

                "home_team":
                    home_name,

                "away_team":
                    away_name,

                "home_goals":
                    row["home_goals"],

                "away_goals":
                    row["away_goals"],

                "status_id":
                    row["status_id"],

                "match_status":
                    row["match_status"],
            }

            canonical_payload = canonical_json(
                canonical_result
            )

            payload_sha = sha256_text(
                canonical_payload
            )

            result_id = stable_id(
                "RESULTOBS",
                event_id,
                payload_sha,
            )

            result_ids[
                event_id
            ] = result_id

            batch_id = batch_ids[
                row["source_filename"]
            ]

            con.execute(
                """
                INSERT OR IGNORE INTO
                    result_observations
                (
                    result_observation_id,
                    event_id,
                    source_batch_id,
                    observed_at_utc,
                    home_goals,
                    away_goals,
                    payload_sha256,
                    raw_result_json
                )
                VALUES
                (
                    ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    result_id,
                    event_id,
                    batch_id,
                    row["observed_at_utc"],
                    row["home_goals"],
                    row["away_goals"],
                    payload_sha,
                    canonical_payload,
                ),
            )

            result_signature = sha256_text(
                canonical_json({
                    "event_id":
                        event_id,
                    "home_goals":
                        row["home_goals"],
                    "away_goals":
                        row["away_goals"],
                })
            )

            con.execute(
                """
                INSERT OR IGNORE INTO verified_results
                (
                    event_id,
                    result_observation_id,
                    verified_at_utc,
                    verification_method,
                    result_signature
                )
                VALUES
                (
                    ?, ?, ?, ?, ?
                )
                """,
                (
                    event_id,
                    result_id,
                    row["observed_at_utc"],
                    "SPORTYBET_EVENT_RESULT_LIST_"
                    "STATUS_3_END",
                    result_signature,
                ),
            )

        # ----------------------------------------------------
        # EVERY RAW SOURCE OCCURRENCE
        # ----------------------------------------------------

        for row in approved_occurrences:
            result_id = result_ids[
                row["event_id"]
            ]

            batch_id = batch_ids[
                row["source_filename"]
            ]

            occurrence_id = stable_id(
                "RESULTSOURCE",
                batch_id,
                row["entry_index"],
                row["tournament_index"],
                row["event_index"],
                row["event_id"],
            )

            con.execute(
                """
                INSERT OR IGNORE INTO
                    result_observation_sources
                (
                    source_occurrence_id,
                    result_observation_id,
                    source_batch_id,
                    source_filename,
                    har_entry_index,
                    tournament_index,
                    event_index,
                    source_event_sha256
                )
                VALUES
                (
                    ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    occurrence_id,
                    result_id,
                    batch_id,
                    row["source_filename"],
                    row["entry_index"],
                    row["tournament_index"],
                    row["event_index"],
                    row["source_event_sha256"],
                ),
            )

        # ----------------------------------------------------
        # FINAL SAFETY CHECKS BEFORE COMMIT
        # ----------------------------------------------------

        protected_after = {
            table:
                con.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            for table in [
                "prematch_freezes",
                "market_quotes",
                "freeze_seals",
                "odds_result_pairs",
            ]
        }

        if (
            protected_before
            != protected_after
        ):
            raise RuntimeError(
                "CRITICAL: historical importer "
                "modified prospective odds tables."
            )

        similarity_count = con.execute(
            """
            SELECT COUNT(*)
            FROM v_similarity_eligible
            """
        ).fetchone()[0]

        if similarity_count != protected_after[
            "odds_result_pairs"
        ]:
            raise RuntimeError(
                "Similarity view integrity mismatch."
            )

        fk = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if fk:
            raise RuntimeError(
                f"Foreign-key failures: {fk}"
            )

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: {integrity}"
            )

        con.commit()

        # ----------------------------------------------------
        # POST-COMMIT REPORT
        # ----------------------------------------------------

        counts = {}

        for table in [
            "virtual_leagues",
            "teams",
            "fixtures",
            "result_observations",
            "verified_results",
            "result_observation_sources",
            "prematch_freezes",
            "market_quotes",
            "freeze_seals",
            "odds_result_pairs",
        ]:
            counts[
                table
            ] = con.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

        result_only_count = con.execute(
            """
            SELECT COUNT(*)
            FROM v_result_only_history
            """
        ).fetchone()[0]

        similarity_count = con.execute(
            """
            SELECT COUNT(*)
            FROM v_similarity_eligible
            """
        ).fetchone()[0]

        league_counts = con.execute(
            """
            SELECT
                f.league_key,
                COUNT(*)
            FROM fixtures f
            WHERE
                f.origin='HISTORICAL_RESULT_ONLY'
            GROUP BY f.league_key
            ORDER BY f.league_key
            """
        ).fetchall()

        report = {
            "project_id":
                EXPECTED_PROJECT,

            "parser_version":
                PARSER_VERSION,

            "database_counts":
                counts,

            "result_only_history":
                result_only_count,

            "similarity_eligible":
                similarity_count,

            "historical_by_league":
                dict(league_counts),
        }

        REPORT_PATH.write_text(
            json.dumps(
                report,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        print()
        print("=" * 92)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "HISTORICAL IMPORT COMPLETE"
        )
        print("=" * 92)

        for table, count in counts.items():
            print(
                f"{table:<30} : {count}"
            )

        print(
            f"{'v_result_only_history':<30} : "
            f"{result_only_count}"
        )

        print(
            f"{'v_similarity_eligible':<30} : "
            f"{similarity_count}"
        )

        print()
        print("HISTORICAL BY LEAGUE")

        for key, count in league_counts:
            print(
                f"{key:<28} : {count}"
            )

        print()
        print(
            f"Report : {REPORT_PATH}"
        )

        print("STATUS : PASS")
        print("=" * 92)

    except Exception:
        con.rollback()
        raise

    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
        help=(
            "Actually write the validated "
            "historical corpus to SQLite."
        ),
    )

    args = parser.parse_args()

    dataset = prepare_dataset()

    db_counts = database_precheck()

    print_preflight(
        dataset,
        db_counts,
    )

    if not args.commit:
        return

    print()
    print(
        "COMMIT MODE ENABLED — "
        "writing validated historical corpus."
    )

    commit_import(dataset)


if __name__ == "__main__":
    main()
