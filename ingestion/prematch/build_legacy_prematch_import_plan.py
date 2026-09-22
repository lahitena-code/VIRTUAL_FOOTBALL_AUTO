from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DB = ROOT / "database" / "virtual_football_auto.db"

SOURCE = (
    ROOT
    / "raw_data"
    / "prematch_har"
    / "legacy_audited"
)

MANIFEST = SOURCE / "SOURCE_MANIFEST.json"

AUDIT = (
    ROOT
    / "reports"
    / "legacy_prematch_evidence_audit_v2.json"
)

PREFLIGHT = (
    ROOT
    / "ingestion"
    / "prematch"
    / "preflight_legacy_prematch_import.py"
)

PLAN = (
    ROOT
    / "reports"
    / "legacy_prematch_import_plan_v1.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SCHEMA = "7"

EXPECTED_SOURCE_FILES = 26
EXPECTED_SOURCE_BLOBS = 19
EXPECTED_FILE_LEVEL_CORE = 1243
EXPECTED_CAPTURES = 789
EXPECTED_EVENTS = 769
EXPECTED_QUOTES = 18147
EXPECTED_MULTI_EVENTS = 20

PLAN_VERSION = "LEGACY_PREMATCH_PLAN_V1"


def load_parser():
    spec = importlib.util.spec_from_file_location(
        "vf_preflight",
        PREFLIGHT,
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            "Could not load prematch parser."
        )

    module = importlib.util.module_from_spec(
        spec
    )

    spec.loader.exec_module(
        module
    )

    return module


def canonical_json(obj):
    return json.dumps(
        obj,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def sha256_text(text):
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def parse_iso(value):
    text = value

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    dt = datetime.fromisoformat(
        text
    )

    if dt.tzinfo is None:
        dt = dt.replace(
            tzinfo=timezone.utc
        )

    return dt.astimezone(
        timezone.utc
    )


def load_event(path, row):
    har = json.loads(
        path.read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    entry = (
        har["log"]["entries"][
            row["entry_index"] - 1
        ]
    )

    content = entry[
        "response"
    ][
        "content"
    ]

    text = content.get("text")

    if content.get("encoding") == "base64":
        import base64

        text = (
            base64.b64decode(text)
            .decode(
                "utf-8",
                errors="replace",
            )
        )

    payload = json.loads(text)

    if row["endpoint"].endswith(
        "/pcEvents"
    ):
        blocks = payload["data"]

    elif row["endpoint"].endswith(
        "/pcUpcomingEvents"
    ):
        blocks = payload[
            "data"
        ]["tournaments"]

    else:
        raise RuntimeError(
            f"Unsupported endpoint: "
            f"{row['endpoint']}"
        )

    event = (
        blocks[
            row["block_index"]
        ]["events"][
            row["event_index"]
        ]
    )

    if (
        event.get("eventId")
        != row["event_id"]
    ):
        raise RuntimeError(
            "Raw event identity mismatch."
        )

    return event


def main():
    pf = load_parser()

    manifest = json.loads(
        MANIFEST.read_text(
            encoding="utf-8"
        )
    )

    audit = json.loads(
        AUDIT.read_text(
            encoding="utf-8"
        )
    )

    manifest_rows = manifest[
        "files"
    ]

    if len(
        manifest_rows
    ) != EXPECTED_SOURCE_FILES:
        raise RuntimeError(
            "Manifest source-file count mismatch."
        )

    # ========================================================
    # SOURCE ALIAS / SHA256 MAP
    # ========================================================

    aliases_by_sha = defaultdict(list)

    for row in manifest_rows:
        aliases_by_sha[
            row["sha256"]
        ].append(
            row["filename"]
        )

    aliases_by_sha = {
        sha: sorted(names)
        for sha, names
        in aliases_by_sha.items()
    }

    if (
        len(aliases_by_sha)
        != EXPECTED_SOURCE_BLOBS
    ):
        raise RuntimeError(
            "Unique source SHA256 count mismatch."
        )

    file_sha = {
        row["filename"]:
            row["sha256"]
        for row in manifest_rows
    }

    approved_by_file = Counter(
        row["file"]
        for row in audit[
            "observations"
        ]
    )

    # Same SHA means exact same HAR bytes.
    # Therefore audit row counts must agree
    # across every alias of that blob.

    for sha, aliases in aliases_by_sha.items():
        counts = {
            approved_by_file[
                name
            ]
            for name in aliases
        }

        if len(counts) != 1:
            raise RuntimeError(
                "Duplicate-HAR aliases have "
                "different observation counts: "
                f"{aliases}"
            )

    # ========================================================
    # DATABASE IDENTITY — READ ONLY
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
                "Wrong project identity."
            )

        if (
            not version
            or version[0]
            != EXPECTED_SCHEMA
        ):
            raise RuntimeError(
                f"Expected schema "
                f"{EXPECTED_SCHEMA}, got "
                f"{version[0] if version else None}"
            )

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

        identity = {
            row[0]: {
                "league_key":
                    row[1],

                "kickoff_utc":
                    row[2],

                "home_team_key":
                    row[3],

                "away_team_key":
                    row[4],

                "home":
                    str(
                        row[5]
                    ).strip().upper(),

                "away":
                    str(
                        row[6]
                    ).strip().upper(),

                "result_observation_id":
                    row[7],

                "result_observed_at_utc":
                    row[8],
            }
            for row in rows
        }

        if len(identity) != 9052:
            raise RuntimeError(
                "Historical fixture population "
                f"mismatch: {len(identity)}"
            )

    finally:
        con.close()

    # ========================================================
    # REBUILD ALL FILE-LEVEL CORE OCCURRENCES
    # ========================================================

    core = [
        row
        for row in audit[
            "observations"
        ]
        if row[
            "legacy_core_candidate"
        ]
    ]

    if (
        len(core)
        != EXPECTED_FILE_LEVEL_CORE
    ):
        raise RuntimeError(
            "File-level CORE count mismatch."
        )

    occurrences = []

    for row in core:
        path = (
            SOURCE
            / row["file"]
        )

        event = load_event(
            path,
            row,
        )

        parsed = pf.parse_markets(
            event
        )

        if not parsed[
            "core_complete"
        ]:
            raise RuntimeError(
                f"CORE market reconstruction "
                f"failed: {row['event_id']}"
            )

        if parsed[
            "quote_count"
        ] != 23:
            raise RuntimeError(
                f"Unexpected quote count "
                f"for {row['event_id']}: "
                f"{parsed['quote_count']}"
            )

        if parsed[
            "btts_found"
        ]:
            raise RuntimeError(
                "Unexpected BTTS market."
            )

        db = identity.get(
            row["event_id"]
        )

        if db is None:
            raise RuntimeError(
                "Historical result identity "
                f"missing: {row['event_id']}"
            )

        if (
            db["league_key"]
            != row["category_id"]
        ):
            raise RuntimeError(
                "League identity mismatch."
            )

        if (
            db["kickoff_utc"]
            != row["kickoff_utc"]
        ):
            raise RuntimeError(
                "Kickoff identity mismatch."
            )

        if (
            db["home"]
            != row["home"]
            or db["away"]
            != row["away"]
        ):
            raise RuntimeError(
                "Team identity mismatch."
            )

        capture_dt = parse_iso(
            row[
                "response_completed_utc"
            ]
        )

        kickoff_dt = parse_iso(
            row[
                "kickoff_utc"
            ]
        )

        result_dt = parse_iso(
            db[
                "result_observed_at_utc"
            ]
        )

        if not (
            capture_dt
            < kickoff_dt
            < result_dt
        ):
            raise RuntimeError(
                "Temporal ordering failure."
            )

        raw_event_sha = sha256_text(
            canonical_json(
                event
            )
        )

        market_state_sha = (
            sha256_text(
                canonical_json(
                    parsed[
                        "quote_hash_rows"
                    ]
                )
            )
        )

        occurrences.append({
            "event_id":
                row["event_id"],

            "league_key":
                row["category_id"],

            "kickoff_utc":
                row["kickoff_utc"],

            "home_team_key":
                db[
                    "home_team_key"
                ],

            "away_team_key":
                db[
                    "away_team_key"
                ],

            "result_observation_id":
                db[
                    "result_observation_id"
                ],

            "result_observed_at_utc":
                db[
                    "result_observed_at_utc"
                ],

            "source_filename":
                row["file"],

            "source_file_sha256":
                file_sha[
                    row["file"]
                ],

            "endpoint":
                row["endpoint"],

            "entry_index":
                row["entry_index"],

            "block_index":
                row["block_index"],

            "event_index":
                row["event_index"],

            "request_started_at_utc":
                row[
                    "request_started_utc"
                ],

            "captured_at_utc":
                row[
                    "response_completed_utc"
                ],

            "seconds_before_kickoff":
                float(
                    row[
                        "seconds_before_kickoff"
                    ]
                ),

            "raw_event_sha256":
                raw_event_sha,

            "market_state_sha256":
                market_state_sha,

            "quote_count":
                parsed[
                    "quote_count"
                ],
        })

    # ========================================================
    # COLLAPSE DUPLICATE SOURCE COPIES
    #
    # One event + one response completion time =
    # one capture.
    #
    # If multiple files claim that capture, the actual
    # event payload and market state MUST agree.
    # ========================================================

    capture_groups = defaultdict(
        list
    )

    for row in occurrences:
        key = (
            row["event_id"],
            row[
                "captured_at_utc"
            ],
        )

        capture_groups[
            key
        ].append(row)

    captures = []

    conflicts = []

    for (
        event_id,
        captured_at,
    ), rows in sorted(
        capture_groups.items()
    ):
        raw_hashes = {
            row[
                "raw_event_sha256"
            ]
            for row in rows
        }

        market_hashes = {
            row[
                "market_state_sha256"
            ]
            for row in rows
        }

        if (
            len(raw_hashes) != 1
            or len(market_hashes) != 1
        ):
            conflicts.append(
                (
                    event_id,
                    captured_at,
                )
            )
            continue

        chosen = min(
            rows,
            key=lambda r: (
                r[
                    "source_file_sha256"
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

        sha = chosen[
            "source_file_sha256"
        ]

        canonical_source_filename = (
            aliases_by_sha[
                sha
            ][0]
        )

        snapshot_payload = {
            "event_id":
                event_id,

            "captured_at_utc":
                captured_at,

            "raw_event_sha256":
                chosen[
                    "raw_event_sha256"
                ],

            "market_state_sha256":
                chosen[
                    "market_state_sha256"
                ],
        }

        snapshot_sha = sha256_text(
            canonical_json(
                snapshot_payload
            )
        )

        freeze_seed = (
            f"{event_id}|"
            f"{captured_at}|"
            f"{snapshot_sha}"
        )

        freeze_id = (
            "LEGACY_FREEZE_"
            + sha256_text(
                freeze_seed
            )[:40]
        )

        authorization_id = (
            "LEGACY_AUTH_"
            + sha256_text(
                "AUTH|"
                + freeze_seed
            )[:40]
        )

        pair_id = (
            "LEGACY_PAIR_"
            + sha256_text(
                "PAIR|"
                + freeze_seed
                + "|"
                + chosen[
                    "result_observation_id"
                ]
            )[:40]
        )

        source_batch_id = (
            "LEGACY_PREMATCH_BATCH_"
            + sha[:40]
        )

        captures.append({
            **chosen,

            "source_filename":
                canonical_source_filename,

            "source_aliases":
                aliases_by_sha[
                    sha
                ],

            "source_batch_id":
                source_batch_id,

            "snapshot_sha256":
                snapshot_sha,

            "freeze_id":
                freeze_id,

            "authorization_id":
                authorization_id,

            "pair_id":
                pair_id,

            "seal_sha256":
                chosen[
                    "market_state_sha256"
                ],
        })

    if conflicts:
        raise RuntimeError(
            f"Capture conflicts detected: "
            f"{conflicts[:10]}"
        )

    if (
        len(captures)
        != EXPECTED_CAPTURES
    ):
        raise RuntimeError(
            f"Expected {EXPECTED_CAPTURES} "
            f"captures, got {len(captures)}"
        )

    # ========================================================
    # EVENT GROUPING / CANONICAL SELECTION
    # ========================================================

    by_event = defaultdict(
        list
    )

    for row in captures:
        by_event[
            row["event_id"]
        ].append(row)

    if (
        len(by_event)
        != EXPECTED_EVENTS
    ):
        raise RuntimeError(
            "Unique-event count mismatch."
        )

    distribution = Counter(
        len(rows)
        for rows in by_event.values()
    )

    if distribution != Counter(
        {
            1: 749,
            2: 20,
        }
    ):
        raise RuntimeError(
            "Unique capture distribution "
            f"mismatch: {distribution}"
        )

    canonical_freezes = {}

    changed_multi_events = 0
    unchanged_multi_events = 0

    for event_id, rows in by_event.items():
        ordered = sorted(
            rows,
            key=lambda r: parse_iso(
                r[
                    "captured_at_utc"
                ]
            ),
        )

        latest = ordered[-1]

        canonical_freezes[
            event_id
        ] = latest[
            "freeze_id"
        ]

        if len(ordered) == 2:
            if (
                ordered[0][
                    "market_state_sha256"
                ]
                !=
                ordered[1][
                    "market_state_sha256"
                ]
            ):
                changed_multi_events += 1

            else:
                unchanged_multi_events += 1

    if (
        changed_multi_events != 0
        or
        unchanged_multi_events
        != EXPECTED_MULTI_EVENTS
    ):
        raise RuntimeError(
            "Historical market-state "
            "movement contract changed."
        )

    # Mark canonical capture.
    for row in captures:
        row[
            "is_canonical"
        ] = (
            canonical_freezes[
                row["event_id"]
            ]
            == row["freeze_id"]
        )

    # ========================================================
    # BATCH PLAN — 19 UNIQUE HAR BLOBS
    # ========================================================

    accepted_by_sha = Counter(
        row[
            "source_file_sha256"
        ]
        for row in captures
    )

    batch_plan = []

    for sha, aliases in sorted(
        aliases_by_sha.items()
    ):
        canonical_filename = (
            aliases[0]
        )

        rows_seen = (
            approved_by_file[
                canonical_filename
            ]
        )

        rows_accepted = (
            accepted_by_sha[
                sha
            ]
        )

        if rows_accepted > rows_seen:
            raise RuntimeError(
                "Batch accepted rows exceed "
                "rows seen."
            )

        batch_plan.append({
            "batch_id":
                "LEGACY_PREMATCH_BATCH_"
                + sha[:40],

            "file_sha256":
                sha,

            "canonical_filename":
                canonical_filename,

            "aliases":
                aliases,

            "rows_seen":
                rows_seen,

            "rows_accepted":
                rows_accepted,

            "rows_rejected":
                rows_seen
                - rows_accepted,
        })

    # ========================================================
    # FINAL ID COLLISION AUDIT
    # ========================================================

    for field in (
        "freeze_id",
        "authorization_id",
        "pair_id",
    ):
        values = [
            row[field]
            for row in captures
        ]

        if (
            len(values)
            != len(set(values))
        ):
            raise RuntimeError(
                f"ID collision: {field}"
            )

    total_quotes = sum(
        row[
            "quote_count"
        ]
        for row in captures
    )

    if total_quotes != EXPECTED_QUOTES:
        raise RuntimeError(
            f"Expected {EXPECTED_QUOTES} "
            f"quotes, got {total_quotes}"
        )

    canonical_count = sum(
        1
        for row in captures
        if row[
            "is_canonical"
        ]
    )

    if (
        canonical_count
        != EXPECTED_EVENTS
    ):
        raise RuntimeError(
            "Canonical-count mismatch."
        )

    # ========================================================
    # PLAN HASH
    # ========================================================

    plan_body = {
        "project_id":
            EXPECTED_PROJECT,

        "schema_version":
            EXPECTED_SCHEMA,

        "plan_version":
            PLAN_VERSION,

        "source_file_aliases":
            EXPECTED_SOURCE_FILES,

        "unique_source_blobs":
            EXPECTED_SOURCE_BLOBS,

        "file_level_core_observations":
            EXPECTED_FILE_LEVEL_CORE,

        "unique_captures":
            len(captures),

        "unique_events":
            len(by_event),

        "canonical_freezes":
            canonical_count,

        "noncanonical_captures":
            len(captures)
            - canonical_count,

        "total_market_quotes":
            total_quotes,

        "changed_multi_capture_events":
            changed_multi_events,

        "unchanged_multi_capture_events":
            unchanged_multi_events,

        "capture_distribution": {
            str(k): v
            for k, v in sorted(
                distribution.items()
            )
        },

        "batches":
            batch_plan,

        "captures":
            sorted(
                captures,
                key=lambda r: (
                    r[
                        "captured_at_utc"
                    ],
                    r[
                        "event_id"
                    ],
                ),
            ),
    }

    plan_hash = sha256_text(
        canonical_json(
            plan_body
        )
    )

    final_plan = {
        **plan_body,
        "plan_sha256":
            plan_hash,
    }

    PLAN.write_text(
        json.dumps(
            final_plan,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 104)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "LEGACY PREMATCH IMPORT PLAN V1"
    )
    print("=" * 104)

    print(
        f"Schema version                  : "
        f"{EXPECTED_SCHEMA}"
    )

    print(
        f"Staged filename aliases         : "
        f"{EXPECTED_SOURCE_FILES}"
    )

    print(
        f"Unique PREMATCH_HAR blobs       : "
        f"{len(batch_plan)}"
    )

    print(
        f"File-level CORE observations    : "
        f"{len(core)}"
    )

    print(
        f"Duplicate source rows removed   : "
        f"{len(core) - len(captures)}"
    )

    print(
        f"Unique genuine captures         : "
        f"{len(captures)}"
    )

    print(
        f"Unique settled events           : "
        f"{len(by_event)}"
    )

    print(
        f"Canonical supervised freezes    : "
        f"{canonical_count}"
    )

    print(
        f"Non-canonical captures          : "
        f"{len(captures) - canonical_count}"
    )

    print(
        f"Market quotes planned           : "
        f"{total_quotes}"
    )

    print(
        f"Changed multi-capture events    : "
        f"{changed_multi_events}"
    )

    print(
        f"Unchanged multi-capture events  : "
        f"{unchanged_multi_events}"
    )

    print()
    print("CAPTURE DISTRIBUTION")
    print("-" * 104)

    for count, events in sorted(
        distribution.items()
    ):
        print(
            f"{count} capture(s) : "
            f"{events} events"
        )

    print()
    print(
        f"Plan SHA256                     : "
        f"{plan_hash}"
    )

    print(
        f"Plan                            : "
        f"{PLAN}"
    )

    print()
    print("SQLite opened                   : READ ONLY")
    print("SQLite writes                   : 0")
    print("Prematch freezes written        : 0")
    print("Market quotes written           : 0")
    print("STATUS                          : PLAN_PASS")
    print("=" * 104)


if __name__ == "__main__":
    main()
