from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]

DB = ROOT / "database" / "virtual_football_auto.db"

SOURCE = (
    ROOT
    / "raw_data"
    / "prematch_har"
    / "legacy_audited"
)

MANIFEST = SOURCE / "SOURCE_MANIFEST.json"

AUDIT_V2 = (
    ROOT
    / "reports"
    / "legacy_prematch_evidence_audit_v2.json"
)

STRUCTURE_AUDIT = (
    ROOT
    / "reports"
    / "legacy_core_structure_audit.json"
)

REPORT = (
    ROOT
    / "reports"
    / "legacy_prematch_import_preflight.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SCHEMA = "7"

EXPECTED_HARS = 26
EXPECTED_APPROVED_OBS = 1622
EXPECTED_CORE_OBS = 1243
EXPECTED_CORE_EVENTS = 769

APPROVED = {
    "sv:category:202120001": "England",
    "sv:category:202120002": "Spain",
    "sv:category:202120003": "Italy",
    "sv:category:202120004": "Germany",
    "sv:category:202120005": "France",
}

SUPPORTED_ENDPOINTS = {
    "/api/ke/factsCenter/pcEvents",
    "/api/ke/factsCenter/pcUpcomingEvents",
}

TOTAL_RE = re.compile(
    r"(?:^|[;,\s])total=([0-9]+(?:\.[0-9]+)?)",
    re.I,
)

TOTAL_OUTCOME_RE = re.compile(
    r"^(Over|Under)\s+([0-9]+(?:\.[0-9]+)?)$",
    re.I,
)


def canonical_json(obj) -> str:
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(
        text.encode("utf-8")
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def parse_iso(value):
    if not isinstance(value, str):
        return None

    try:
        text = value.strip()

        if text.endswith("Z"):
            text = text[:-1] + "+00:00"

        dt = datetime.fromisoformat(text)

        if dt.tzinfo is None:
            return None

        return dt.astimezone(
            timezone.utc
        )

    except Exception:
        return None


def ms_to_dt(value):
    try:
        return datetime.fromtimestamp(
            int(value) / 1000,
            tz=timezone.utc,
        )
    except Exception:
        return None


def iso(dt):
    if dt is None:
        return None

    return (
        dt.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def norm_team(value):
    if not isinstance(value, str):
        return None

    return value.strip().upper()


def decode_content(content):
    if not isinstance(content, dict):
        return None

    text = content.get("text")

    if not isinstance(text, str):
        return None

    if content.get("encoding") == "base64":
        try:
            return (
                base64.b64decode(text)
                .decode(
                    "utf-8",
                    errors="replace",
                )
            )
        except Exception:
            return None

    return text


def parent_blocks(payload, endpoint):
    if not isinstance(payload, dict):
        return []

    data = payload.get("data")

    if endpoint.endswith("/pcEvents"):
        if isinstance(data, list):
            return [
                x
                for x in data
                if isinstance(x, dict)
            ]

        return []

    if endpoint.endswith(
        "/pcUpcomingEvents"
    ):
        if not isinstance(data, dict):
            return []

        tournaments = data.get(
            "tournaments",
            [],
        )

        if isinstance(tournaments, list):
            return [
                x
                for x in tournaments
                if isinstance(x, dict)
            ]

    return []


def embedded_category_id(event):
    try:
        value = (
            event.get("sport", {})
            .get("category", {})
            .get("id")
        )

        if isinstance(value, str):
            return value

    except Exception:
        pass

    return None


def parse_float(value):
    try:
        return float(value)
    except Exception:
        return None


def line_key(value: float) -> str:
    if float(value).is_integer():
        return f"{value:.1f}"

    return (
        f"{value:.6f}"
        .rstrip("0")
        .rstrip(".")
    )


def semantic_btts(market):
    parts = []

    for key in (
        "name",
        "title",
        "desc",
        "marketGuide",
        "group",
    ):
        value = market.get(key)

        if isinstance(value, str):
            parts.append(value)

    text = " ".join(parts).lower()

    return (
        "both teams to score" in text
        or "both team to score" in text
        or "both teams score" in text
        or re.search(
            r"\bbtts\b",
            text,
        )
        is not None
    )


def parse_markets(event):
    markets = event.get(
        "markets",
        [],
    )

    if not isinstance(markets, list):
        markets = []

    quotes = []

    seen_quote_keys = set()

    one_x_two = set()
    totals = defaultdict(set)

    btts_found = False
    unknown_markets = 0

    bad_odds = []
    bad_probability = []
    missing_probability = 0

    odds_equal_one = 0

    recognized_market_count = 0

    for market_index, market in enumerate(
        markets
    ):
        if not isinstance(
            market,
            dict,
        ):
            unknown_markets += 1
            continue

        if semantic_btts(market):
            btts_found = True

        market_id = (
            str(
                market.get("id")
            )
            if market.get("id")
            is not None
            else None
        )

        market_name = (
            market.get("name")
            if isinstance(
                market.get("name"),
                str,
            )
            else None
        )

        market_desc = str(
            market.get("desc", "")
            or ""
        ).strip()

        guide = str(
            market.get(
                "marketGuide",
                "",
            )
            or ""
        ).lower()

        specifier = str(
            market.get(
                "specifier",
                "",
            )
            or ""
        )

        outcomes = market.get(
            "outcomes",
            [],
        )

        if not isinstance(
            outcomes,
            list,
        ):
            outcomes = []

        is_1x2 = (
            market_desc.upper()
            == "1X2"
            or market_id == "1"
            or "which team will win the match"
            in guide
        )

        total_match = TOTAL_RE.search(
            specifier
        )

        if is_1x2:
            recognized_market_count += 1

            for outcome_index, outcome in enumerate(
                outcomes
            ):
                if not isinstance(
                    outcome,
                    dict,
                ):
                    continue

                desc = str(
                    outcome.get(
                        "desc",
                        "",
                    )
                    or ""
                ).strip()

                mapping = {
                    "HOME": "HOME",
                    "DRAW": "DRAW",
                    "AWAY": "AWAY",
                }

                outcome_code = mapping.get(
                    desc.upper()
                )

                if outcome_code is None:
                    continue

                odds = parse_float(
                    outcome.get("odds")
                )

                if (
                    odds is None
                    or odds < 1.0
                ):
                    bad_odds.append(
                        (
                            market_index,
                            outcome_index,
                            outcome.get(
                                "odds"
                            ),
                        )
                    )
                    continue

                if odds == 1.0:
                    odds_equal_one += 1

                source_probability = (
                    parse_float(
                        outcome.get(
                            "probability"
                        )
                    )
                )

                if (
                    outcome.get(
                        "probability"
                    )
                    is None
                ):
                    missing_probability += 1

                elif (
                    source_probability
                    is None
                    or source_probability < 0
                    or source_probability > 1
                ):
                    bad_probability.append(
                        (
                            market_index,
                            outcome_index,
                            outcome.get(
                                "probability"
                            ),
                        )
                    )

                key = (
                    "1X2",
                    "",
                    outcome_code,
                )

                if key in seen_quote_keys:
                    raise RuntimeError(
                        f"Duplicate quote key: {key}"
                    )

                seen_quote_keys.add(key)

                one_x_two.add(
                    outcome_code
                )

                quotes.append({
                    "market_code":
                        "1X2",

                    "market_name":
                        market_name,

                    "line_key":
                        "",

                    "line_value":
                        None,

                    "outcome_code":
                        outcome_code,

                    "outcome_name":
                        desc,

                    "odds_decimal":
                        odds,

                    "raw_implied_prob":
                        1.0 / odds,

                    "source_probability":
                        source_probability,

                    "raw_market_id":
                        market_id,

                    "raw_outcome_id":
                        (
                            str(
                                outcome.get(
                                    "id"
                                )
                            )
                            if outcome.get(
                                "id"
                            )
                            is not None
                            else None
                        ),

                    "raw_market_index":
                        market_index,

                    "raw_outcome_index":
                        outcome_index,

                    "raw_outcome":
                        outcome,
                })

            continue

        if total_match:
            recognized_market_count += 1

            total_value = float(
                total_match.group(1)
            )

            lk = line_key(
                total_value
            )

            for outcome_index, outcome in enumerate(
                outcomes
            ):
                if not isinstance(
                    outcome,
                    dict,
                ):
                    continue

                desc = str(
                    outcome.get(
                        "desc",
                        "",
                    )
                    or ""
                ).strip()

                match = TOTAL_OUTCOME_RE.match(
                    desc
                )

                if not match:
                    continue

                direction = (
                    match.group(1)
                    .upper()
                )

                desc_line = float(
                    match.group(2)
                )

                if abs(
                    desc_line
                    - total_value
                ) > 1e-9:
                    raise RuntimeError(
                        "Totals description/specifier "
                        "line mismatch."
                    )

                odds = parse_float(
                    outcome.get("odds")
                )

                if (
                    odds is None
                    or odds < 1.0
                ):
                    bad_odds.append(
                        (
                            market_index,
                            outcome_index,
                            outcome.get(
                                "odds"
                            ),
                        )
                    )
                    continue

                if odds == 1.0:
                    odds_equal_one += 1

                source_probability = (
                    parse_float(
                        outcome.get(
                            "probability"
                        )
                    )
                )

                if (
                    outcome.get(
                        "probability"
                    )
                    is None
                ):
                    missing_probability += 1

                elif (
                    source_probability
                    is None
                    or source_probability < 0
                    or source_probability > 1
                ):
                    bad_probability.append(
                        (
                            market_index,
                            outcome_index,
                            outcome.get(
                                "probability"
                            ),
                        )
                    )

                key = (
                    "TOTALS",
                    lk,
                    direction,
                )

                if key in seen_quote_keys:
                    raise RuntimeError(
                        f"Duplicate quote key: {key}"
                    )

                seen_quote_keys.add(
                    key
                )

                totals[
                    total_value
                ].add(
                    direction
                )

                quotes.append({
                    "market_code":
                        "TOTALS",

                    "market_name":
                        market_name,

                    "line_key":
                        lk,

                    "line_value":
                        total_value,

                    "outcome_code":
                        direction,

                    "outcome_name":
                        desc,

                    "odds_decimal":
                        odds,

                    "raw_implied_prob":
                        1.0 / odds,

                    "source_probability":
                        source_probability,

                    "raw_market_id":
                        market_id,

                    "raw_outcome_id":
                        (
                            str(
                                outcome.get(
                                    "id"
                                )
                            )
                            if outcome.get(
                                "id"
                            )
                            is not None
                            else None
                        ),

                    "raw_market_index":
                        market_index,

                    "raw_outcome_index":
                        outcome_index,

                    "raw_outcome":
                        outcome,
                })

            continue

        unknown_markets += 1

    core_complete = (
        one_x_two
        == {
            "HOME",
            "DRAW",
            "AWAY",
        }
        and totals.get(
            1.5,
            set(),
        )
        == {
            "OVER",
            "UNDER",
        }
        and totals.get(
            2.5,
            set(),
        )
        == {
            "OVER",
            "UNDER",
        }
        and totals.get(
            3.5,
            set(),
        )
        == {
            "OVER",
            "UNDER",
        }
    )

    quote_hash_rows = []

    for q in quotes:
        quote_hash_rows.append({
            "market_code":
                q["market_code"],

            "market_name":
                q["market_name"],

            "line_key":
                q["line_key"],

            "line_value":
                q["line_value"],

            "outcome_code":
                q["outcome_code"],

            "outcome_name":
                q["outcome_name"],

            "odds_decimal":
                q["odds_decimal"],

            "raw_implied_prob":
                q["raw_implied_prob"],

            "source_probability":
                q[
                    "source_probability"
                ],

            "raw_market_id":
                q["raw_market_id"],

            "raw_outcome_id":
                q["raw_outcome_id"],
        })

    quote_hash_rows.sort(
        key=lambda q: (
            q["market_code"],
            q["line_key"],
            q["outcome_code"],
        )
    )

    return {
        "market_count":
            len(markets),

        "recognized_market_count":
            recognized_market_count,

        "unknown_market_count":
            unknown_markets,

        "quote_count":
            len(quotes),

        "quotes":
            quotes,

        "quote_hash_rows":
            quote_hash_rows,

        "one_x_two":
            sorted(one_x_two),

        "total_lines":
            sorted(totals),

        "core_complete":
            core_complete,

        "btts_found":
            btts_found,

        "bad_odds":
            bad_odds,

        "bad_probability":
            bad_probability,

        "missing_probability":
            missing_probability,

        "odds_equal_one":
            odds_equal_one,
    }


def load_db_identity(con):
    rows = con.execute(
        """
        SELECT
            f.event_id,
            f.league_key,
            f.kickoff_utc,
            f.home_team_key,
            f.away_team_key,
            ht.display_name,
            at.display_name,
            ro.result_observation_id,
            ro.observed_at_utc

        FROM fixtures f

        JOIN teams ht
          ON ht.team_key =
             f.home_team_key

        JOIN teams at
          ON at.team_key =
             f.away_team_key

        JOIN verified_results vr
          ON vr.event_id =
             f.event_id

        JOIN result_observations ro
          ON ro.result_observation_id =
             vr.result_observation_id

        WHERE f.origin =
              'HISTORICAL_RESULT_ONLY'
        """
    ).fetchall()

    return {
        row[0]: {
            "event_id":
                row[0],

            "league_key":
                row[1],

            "kickoff_utc":
                row[2],

            "home_team_key":
                row[3],

            "away_team_key":
                row[4],

            "home":
                norm_team(row[5]),

            "away":
                norm_team(row[6]),

            "result_observation_id":
                row[7],

            "result_observed_at_utc":
                row[8],
        }
        for row in rows
    }


def main():
    for required in (
        DB,
        SOURCE,
        MANIFEST,
        AUDIT_V2,
        STRUCTURE_AUDIT,
    ):
        if not required.exists():
            raise RuntimeError(
                f"Required input missing: {required}"
            )

    manifest = json.loads(
        MANIFEST.read_text(
            encoding="utf-8"
        )
    )

    audit_v2 = json.loads(
        AUDIT_V2.read_text(
            encoding="utf-8"
        )
    )

    structure = json.loads(
        STRUCTURE_AUDIT.read_text(
            encoding="utf-8"
        )
    )

    # ========================================================
    # MANIFEST / FILE INTEGRITY
    # ========================================================

    manifest_files = {
        row["filename"]: row
        for row in manifest[
            "files"
        ]
    }

    staged_files = sorted(
        p
        for p in SOURCE.glob("*.har")
        if p.is_file()
    )

    if len(staged_files) != EXPECTED_HARS:
        raise RuntimeError(
            f"Expected {EXPECTED_HARS} staged HARs, "
            f"found {len(staged_files)}"
        )

    if len(
        manifest_files
    ) != EXPECTED_HARS:
        raise RuntimeError(
            "Manifest file count mismatch."
        )

    file_hashes = {}

    hash_failures = []

    for path in staged_files:
        actual = sha256_file(
            path
        )

        file_hashes[
            path.name
        ] = actual

        expected = (
            manifest_files
            .get(
                path.name,
                {},
            )
            .get("sha256")
        )

        if actual != expected:
            hash_failures.append(
                path.name
            )

    duplicate_file_hashes = {
        digest: names
        for digest, names
        in defaultdict(list).items()
    }

    hash_to_names = defaultdict(list)

    for name, digest in file_hashes.items():
        hash_to_names[
            digest
        ].append(name)

    duplicate_file_hashes = {
        digest: names
        for digest, names
        in hash_to_names.items()
        if len(names) > 1
    }

    if hash_failures:
        raise RuntimeError(
            "Staged HAR hash failure: "
            f"{hash_failures}"
        )

    # ========================================================
    # READ-ONLY DATABASE
    # ========================================================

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
            or version[0]
            != EXPECTED_SCHEMA
        ):
            raise RuntimeError(
                "Expected schema version "
                f"{EXPECTED_SCHEMA}, "
                f"got "
                f"{version[0] if version else None}"
            )

        existing_prematch = {}

        for table in (
            "legacy_prematch_authorizations",
            "prematch_freezes",
            "market_quotes",
            "freeze_seals",
            "odds_result_pairs",
            "canonical_similarity_freezes",
        ):
            existing_prematch[
                table
            ] = con.execute(
                f"""
                SELECT COUNT(*)
                FROM {table}
                """
            ).fetchone()[0]

        if any(
            existing_prematch.values()
        ):
            raise RuntimeError(
                "Prematch storage is not empty: "
                f"{existing_prematch}"
            )

        db_identity = load_db_identity(
            con
        )

        if len(
            db_identity
        ) != 9052:
            raise RuntimeError(
                "Expected 9052 historical "
                f"verified fixtures, got "
                f"{len(db_identity)}"
            )

        # ====================================================
        # REPARSE STAGED RAW HARS
        # ====================================================

        approved_observations = 0

        core_rows = []

        approved_by_league = Counter()
        core_by_league = Counter()

        endpoint_counts = Counter()

        category_mismatches = 0
        identity_mismatches = 0
        temporal_failures = 0
        result_temporal_failures = 0

        market_count_distribution = Counter()
        quote_count_distribution = Counter()
        total_line_distribution = Counter()

        semantic_btts_events = set()

        bad_odds_count = 0
        bad_probability_count = 0
        missing_probability_count = 0
        odds_equal_one_count = 0

        total_core_quotes = 0

        freeze_identity_keys = set()
        snapshot_identity_keys = set()

        deterministic_id_collisions = []

        freeze_ids = set()
        auth_ids = set()

        for path in staged_files:
            file_sha = file_hashes[
                path.name
            ]

            har = json.loads(
                path.read_text(
                    encoding="utf-8",
                    errors="replace",
                )
            )

            entries = (
                har.get("log", {})
                .get("entries", [])
            )

            for entry_index, entry in enumerate(
                entries,
                start=1,
            ):
                request = entry.get(
                    "request",
                    {},
                )

                endpoint = urlparse(
                    request.get(
                        "url",
                        "",
                    )
                ).path

                endpoint_counts[
                    endpoint
                ] += 1

                if (
                    endpoint
                    not in SUPPORTED_ENDPOINTS
                ):
                    continue

                started = parse_iso(
                    entry.get(
                        "startedDateTime"
                    )
                )

                duration_ms = parse_float(
                    entry.get("time")
                )

                completed = None

                if (
                    started is not None
                    and duration_ms
                    is not None
                    and duration_ms >= 0
                ):
                    completed = (
                        started
                        + timedelta(
                            milliseconds=
                                duration_ms
                        )
                    )

                content = (
                    entry.get(
                        "response",
                        {},
                    )
                    .get(
                        "content",
                        {},
                    )
                )

                body = decode_content(
                    content
                )

                if not body:
                    continue

                try:
                    payload = json.loads(
                        body
                    )
                except Exception:
                    continue

                blocks = parent_blocks(
                    payload,
                    endpoint,
                )

                for block_index, block in enumerate(
                    blocks
                ):
                    category_id = block.get(
                        "categoryId"
                    )

                    if category_id not in APPROVED:
                        continue

                    events = block.get(
                        "events",
                        [],
                    )

                    if not isinstance(
                        events,
                        list,
                    ):
                        continue

                    for event_index, event in enumerate(
                        events
                    ):
                        if not isinstance(
                            event,
                            dict,
                        ):
                            continue

                        event_id = event.get(
                            "eventId"
                        )

                        if not isinstance(
                            event_id,
                            str,
                        ):
                            continue

                        approved_observations += 1

                        approved_by_league[
                            category_id
                        ] += 1

                        embedded = (
                            embedded_category_id(
                                event
                            )
                        )

                        category_consistent = (
                            embedded is None
                            or embedded
                            == category_id
                        )

                        if not category_consistent:
                            category_mismatches += 1

                        kickoff = ms_to_dt(
                            event.get(
                                "estimateStartTime"
                            )
                        )

                        response_pre = (
                            completed is not None
                            and kickoff is not None
                            and completed < kickoff
                        )

                        if not response_pre:
                            temporal_failures += 1

                        db = db_identity.get(
                            event_id
                        )

                        home = norm_team(
                            event.get(
                                "homeTeamName"
                            )
                        )

                        away = norm_team(
                            event.get(
                                "awayTeamName"
                            )
                        )

                        kickoff_text = iso(
                            kickoff
                        )

                        exact_identity = (
                            db is not None
                            and category_consistent
                            and db[
                                "league_key"
                            ] == category_id
                            and db[
                                "kickoff_utc"
                            ] == kickoff_text
                            and db[
                                "home"
                            ] == home
                            and db[
                                "away"
                            ] == away
                        )

                        if (
                            db is not None
                            and not exact_identity
                        ):
                            identity_mismatches += 1

                        parsed = parse_markets(
                            event
                        )

                        if parsed[
                            "btts_found"
                        ]:
                            semantic_btts_events.add(
                                event_id
                            )

                        if not (
                            response_pre
                            and exact_identity
                            and parsed[
                                "core_complete"
                            ]
                        ):
                            continue

                        result_observed = parse_iso(
                            db[
                                "result_observed_at_utc"
                            ]
                        )

                        if (
                            result_observed
                            is None
                            or completed is None
                            or result_observed
                            <= completed
                        ):
                            result_temporal_failures += 1
                            continue

                        raw_event_json = (
                            canonical_json(
                                event
                            )
                        )

                        raw_event_sha = (
                            sha256_text(
                                raw_event_json
                            )
                        )

                        snapshot_payload = {
                            "event_id":
                                event_id,

                            "league_key":
                                category_id,

                            "kickoff_utc":
                                kickoff_text,

                            "captured_at_utc":
                                iso(completed),

                            "source_file_sha256":
                                file_sha,

                            "endpoint":
                                endpoint,

                            "raw_event_sha256":
                                raw_event_sha,

                            "quotes":
                                parsed[
                                    "quote_hash_rows"
                                ],
                        }

                        snapshot_sha = (
                            sha256_text(
                                canonical_json(
                                    snapshot_payload
                                )
                            )
                        )

                        freeze_seed = (
                            f"{event_id}|"
                            f"{file_sha}|"
                            f"{iso(completed)}|"
                            f"{snapshot_sha}"
                        )

                        freeze_id = (
                            "LEGACY_FREEZE_"
                            + sha256_text(
                                freeze_seed
                            )[:40]
                        )

                        auth_id = (
                            "LEGACY_AUTH_"
                            + sha256_text(
                                "AUTH|"
                                + freeze_seed
                            )[:40]
                        )

                        if (
                            freeze_id
                            in freeze_ids
                        ):
                            deterministic_id_collisions.append(
                                freeze_id
                            )

                        if (
                            auth_id
                            in auth_ids
                        ):
                            deterministic_id_collisions.append(
                                auth_id
                            )

                        freeze_ids.add(
                            freeze_id
                        )

                        auth_ids.add(
                            auth_id
                        )

                        freeze_identity_keys.add(
                            (
                                event_id,
                                iso(completed),
                            )
                        )

                        snapshot_identity_keys.add(
                            (
                                event_id,
                                snapshot_sha,
                            )
                        )

                        market_count_distribution[
                            parsed[
                                "market_count"
                            ]
                        ] += 1

                        quote_count_distribution[
                            parsed[
                                "quote_count"
                            ]
                        ] += 1

                        total_line_distribution[
                            tuple(
                                parsed[
                                    "total_lines"
                                ]
                            )
                        ] += 1

                        bad_odds_count += len(
                            parsed[
                                "bad_odds"
                            ]
                        )

                        bad_probability_count += len(
                            parsed[
                                "bad_probability"
                            ]
                        )

                        missing_probability_count += (
                            parsed[
                                "missing_probability"
                            ]
                        )

                        odds_equal_one_count += (
                            parsed[
                                "odds_equal_one"
                            ]
                        )

                        total_core_quotes += (
                            parsed[
                                "quote_count"
                            ]
                        )

                        core_by_league[
                            category_id
                        ] += 1

                        seconds_before = (
                            kickoff
                            - completed
                        ).total_seconds()

                        core_rows.append({
                            "event_id":
                                event_id,

                            "league_key":
                                category_id,

                            "home_team_key":
                                db[
                                    "home_team_key"
                                ],

                            "away_team_key":
                                db[
                                    "away_team_key"
                                ],

                            "home":
                                home,

                            "away":
                                away,

                            "kickoff_utc":
                                kickoff_text,

                            "result_observation_id":
                                db[
                                    "result_observation_id"
                                ],

                            "result_observed_at_utc":
                                db[
                                    "result_observed_at_utc"
                                ],

                            "source_filename":
                                path.name,

                            "source_file_sha256":
                                file_sha,

                            "endpoint":
                                endpoint,

                            "entry_index":
                                entry_index,

                            "block_index":
                                block_index,

                            "event_index":
                                event_index,

                            "request_started_at_utc":
                                iso(started),

                            "response_completed_at_utc":
                                iso(completed),

                            "seconds_before_kickoff":
                                seconds_before,

                            "raw_event_sha256":
                                raw_event_sha,

                            "snapshot_sha256":
                                snapshot_sha,

                            "freeze_id":
                                freeze_id,

                            "authorization_id":
                                auth_id,

                            "market_count":
                                parsed[
                                    "market_count"
                                ],

                            "quote_count":
                                parsed[
                                    "quote_count"
                                ],

                            "total_lines":
                                parsed[
                                    "total_lines"
                                ],
                        })

        # ====================================================
        # REPRODUCED CORPUS CONTRACT
        # ====================================================

        by_event = defaultdict(
            list
        )

        for row in core_rows:
            by_event[
                row["event_id"]
            ].append(row)

        capture_distribution = Counter(
            len(rows)
            for rows in by_event.values()
        )

        canonical = {}

        for event_id, rows in by_event.items():
            canonical[
                event_id
            ] = min(
                rows,
                key=lambda r: (
                    r[
                        "seconds_before_kickoff"
                    ],
                    r[
                        "source_filename"
                    ],
                    r[
                        "entry_index"
                    ],
                    r[
                        "block_index"
                    ],
                    r[
                        "event_index"
                    ],
                ),
            )

        # ====================================================
        # CROSS-CHECK PRIOR AUDITS
        # ====================================================

        expected_canonical = structure[
            "canonical_snapshots"
        ]

        canonical_disagreements = []

        for event_id, row in canonical.items():
            prior = expected_canonical.get(
                event_id
            )

            if prior is None:
                canonical_disagreements.append(
                    (
                        event_id,
                        "missing_prior",
                    )
                )
                continue

            for key in (
                "file",
                "entry_index",
                "block_index",
                "event_index",
            ):
                current_key = {
                    "file":
                        "source_filename",
                    "entry_index":
                        "entry_index",
                    "block_index":
                        "block_index",
                    "event_index":
                        "event_index",
                }[key]

                if (
                    prior.get(key)
                    != row.get(
                        current_key
                    )
                ):
                    canonical_disagreements.append(
                        (
                            event_id,
                            key,
                            prior.get(key),
                            row.get(
                                current_key
                            ),
                        )
                    )

        if (
            len(expected_canonical)
            != len(canonical)
        ):
            canonical_disagreements.append(
                (
                    "COUNT",
                    len(
                        expected_canonical
                    ),
                    len(canonical),
                )
            )

        prior_core_obs = (
            audit_v2[
                "legacy_candidates"
            ][
                "core_observations"
            ]
        )

        prior_core_events = (
            audit_v2[
                "legacy_candidates"
            ][
                "core_unique_events"
            ]
        )

        # ====================================================
        # UNIQUE-CONSTRAINT SIMULATION
        # ====================================================

        duplicate_capture_keys = (
            len(core_rows)
            - len(
                freeze_identity_keys
            )
        )

        duplicate_snapshot_keys = (
            len(core_rows)
            - len(
                snapshot_identity_keys
            )
        )

        # ====================================================
        # HARD PASS CONDITIONS
        # ====================================================

        failures = []

        checks = {
            "manifest_hash_failures":
                len(hash_failures),

            "duplicate_source_hash_groups":
                len(
                    duplicate_file_hashes
                ),

            "approved_observations":
                approved_observations,

            "core_observations":
                len(core_rows),

            "core_unique_events":
                len(by_event),

            "canonical_events":
                len(canonical),

            "category_mismatches":
                category_mismatches,

            "result_temporal_failures":
                result_temporal_failures,

            "bad_odds":
                bad_odds_count,

            "bad_probability":
                bad_probability_count,

            "duplicate_capture_keys":
                duplicate_capture_keys,

            "duplicate_snapshot_keys":
                duplicate_snapshot_keys,

            "deterministic_id_collisions":
                len(
                    deterministic_id_collisions
                ),

            "canonical_disagreements":
                len(
                    canonical_disagreements
                ),

            "semantic_btts_events":
                len(
                    semantic_btts_events
                ),
        }

        if approved_observations != EXPECTED_APPROVED_OBS:
            failures.append(
                "approved observation count"
            )

        if len(core_rows) != EXPECTED_CORE_OBS:
            failures.append(
                "CORE observation count"
            )

        if len(by_event) != EXPECTED_CORE_EVENTS:
            failures.append(
                "CORE event count"
            )

        if len(canonical) != EXPECTED_CORE_EVENTS:
            failures.append(
                "canonical event count"
            )

        if prior_core_obs != len(
            core_rows
        ):
            failures.append(
                "audit-v2 CORE observation mismatch"
            )

        if prior_core_events != len(
            by_event
        ):
            failures.append(
                "audit-v2 CORE event mismatch"
            )

        if capture_distribution != Counter(
            {
                1: 415,
                2: 294,
                4: 60,
            }
        ):
            failures.append(
                "capture distribution mismatch"
            )

        if hash_failures:
            failures.append(
                "staged file hash failure"
            )

        if duplicate_file_hashes:
            failures.append(
                "duplicate source HAR SHA256"
            )

        if category_mismatches:
            failures.append(
                "parent/child category mismatch"
            )

        if result_temporal_failures:
            failures.append(
                "result temporal violation"
            )

        if bad_odds_count:
            failures.append(
                "invalid odds"
            )

        if bad_probability_count:
            failures.append(
                "invalid source probability"
            )

        if duplicate_capture_keys:
            failures.append(
                "freeze capture unique-key collision"
            )

        if duplicate_snapshot_keys:
            failures.append(
                "freeze snapshot unique-key collision"
            )

        if deterministic_id_collisions:
            failures.append(
                "deterministic ID collision"
            )

        if canonical_disagreements:
            failures.append(
                "canonical audit disagreement"
            )

        if semantic_btts_events:
            failures.append(
                "unexpected semantic BTTS"
            )

        # Every accepted row should have SportyBet
        # probability for every parsed quote.
        if missing_probability_count:
            failures.append(
                "missing source probability"
            )

        # ====================================================
        # OUTPUT
        # ====================================================

        print("=" * 104)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "LEGACY PREMATCH IMPORT PREFLIGHT"
        )
        print("=" * 104)

        print(
            f"Schema version                  : "
            f"{version[0]}"
        )

        print(
            f"Staged HAR files                : "
            f"{len(staged_files)}"
        )

        print(
            f"Unique source SHA256            : "
            f"{len(set(file_hashes.values()))}"
        )

        print(
            f"Hash verification failures      : "
            f"{len(hash_failures)}"
        )

        print(
            f"Approved observations reproduced: "
            f"{approved_observations}"
        )

        print(
            f"CORE observations reproduced    : "
            f"{len(core_rows)}"
        )

        print(
            f"CORE unique events              : "
            f"{len(by_event)}"
        )

        print(
            f"Canonical event snapshots       : "
            f"{len(canonical)}"
        )

        print()
        print("CAPTURE DISTRIBUTION")
        print("-" * 104)

        for count, events in sorted(
            capture_distribution.items()
        ):
            print(
                f"{count:2} capture(s) : "
                f"{events:5} events"
            )

        print()
        print("MARKET / QUOTE STRUCTURE")
        print("-" * 104)

        print(
            "Market-count distribution       : "
            f"{dict(sorted(market_count_distribution.items()))}"
        )

        print(
            "Quote-count distribution        : "
            f"{dict(sorted(quote_count_distribution.items()))}"
        )

        print(
            f"Total quotes to import           : "
            f"{total_core_quotes}"
        )

        print(
            f"Odds exactly 1.00               : "
            f"{odds_equal_one_count}"
        )

        print(
            f"Invalid odds                    : "
            f"{bad_odds_count}"
        )

        print(
            f"Invalid SportyBet probability   : "
            f"{bad_probability_count}"
        )

        print(
            f"Missing SportyBet probability   : "
            f"{missing_probability_count}"
        )

        print(
            f"Semantic BTTS events            : "
            f"{len(semantic_btts_events)}"
        )

        print()
        print("TEMPORAL / IDENTITY FIREWALL")
        print("-" * 104)

        print(
            f"Parent/child category mismatches: "
            f"{category_mismatches}"
        )

        print(
            f"Result temporal violations      : "
            f"{result_temporal_failures}"
        )

        print(
            f"Freeze capture-key collisions   : "
            f"{duplicate_capture_keys}"
        )

        print(
            f"Snapshot-hash collisions        : "
            f"{duplicate_snapshot_keys}"
        )

        print(
            f"Deterministic ID collisions     : "
            f"{len(deterministic_id_collisions)}"
        )

        print(
            f"Canonical audit disagreements   : "
            f"{len(canonical_disagreements)}"
        )

        print()
        print("EXPECTED DATABASE INSERTS AFTER COMMIT")
        print("-" * 104)

        print(
            f"PREMATCH_HAR import batches     : "
            f"{len(staged_files)}"
        )

        print(
            f"Legacy authorizations           : "
            f"{len(core_rows)}"
        )

        print(
            f"Prematch freezes                : "
            f"{len(core_rows)}"
        )

        print(
            f"Market quotes                   : "
            f"{total_core_quotes}"
        )

        print(
            f"Freeze seals                    : "
            f"{len(core_rows)}"
        )

        print(
            f"Odds-result pairs               : "
            f"{len(core_rows)}"
        )

        print(
            f"Canonical similarity selections : "
            f"{len(canonical)}"
        )

        print(
            f"Similarity all-captures rows    : "
            f"{len(core_rows)}"
        )

        print(
            f"Similarity canonical rows       : "
            f"{len(canonical)}"
        )

        report = {
            "project_id":
                EXPECTED_PROJECT,

            "schema_version":
                version[0],

            "staged_har_files":
                len(staged_files),

            "unique_source_sha256":
                len(
                    set(
                        file_hashes.values()
                    )
                ),

            "approved_observations":
                approved_observations,

            "core_observations":
                len(core_rows),

            "core_unique_events":
                len(by_event),

            "canonical_events":
                len(canonical),

            "capture_distribution": {
                str(k): v
                for k, v
                in sorted(
                    capture_distribution.items()
                )
            },

            "market_count_distribution": {
                str(k): v
                for k, v
                in sorted(
                    market_count_distribution.items()
                )
            },

            "quote_count_distribution": {
                str(k): v
                for k, v
                in sorted(
                    quote_count_distribution.items()
                )
            },

            "total_quotes":
                total_core_quotes,

            "odds_equal_one":
                odds_equal_one_count,

            "checks":
                checks,

            "canonical_event_ids":
                sorted(
                    canonical
                ),

            "failures":
                failures,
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

        print(
            "SQLite opened                  : READ ONLY"
        )

        print(
            "Legacy project path read       : NO"
        )

        print(
            "Historical odds reconstructed  : NO"
        )

        print(
            "Prematch freezes written       : 0"
        )

        print(
            "Market quotes written          : 0"
        )

        print(
            "Odds-result pairs written      : 0"
        )

        print(
            f"Report                         : "
            f"{REPORT}"
        )

        if failures:
            print(
                "STATUS                         : "
                "REVIEW_REQUIRED"
            )

            print(
                f"Failures                       : "
                f"{failures}"
            )

        else:
            print(
                "STATUS                         : "
                "PREFLIGHT_PASS"
            )

        print("=" * 104)

    finally:
        con.close()


if __name__ == "__main__":
    main()
