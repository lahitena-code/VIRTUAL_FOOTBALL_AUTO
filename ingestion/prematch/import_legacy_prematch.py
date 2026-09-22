from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import sqlite3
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

PLAN_PATH = (
    ROOT
    / "reports"
    / "legacy_prematch_import_plan_v1.json"
)

PARSER_PATH = (
    ROOT
    / "ingestion"
    / "prematch"
    / "preflight_legacy_prematch_import.py"
)

REPORT = (
    ROOT
    / "reports"
    / "legacy_prematch_import_report.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_SCHEMA = "7"
EXPECTED_PLAN_VERSION = "LEGACY_PREMATCH_PLAN_V1"

EXPECTED_BATCHES = 19
EXPECTED_CAPTURES = 789
EXPECTED_EVENTS = 769
EXPECTED_QUOTES = 18147


def canonical_json(obj):
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_text(text):
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def utc_now():
    return (
        datetime.now(timezone.utc)
        .isoformat(
            timespec="milliseconds"
        )
        .replace(
            "+00:00",
            "Z",
        )
    )


def load_parser():
    spec = importlib.util.spec_from_file_location(
        "legacy_prematch_parser",
        PARSER_PATH,
    )

    if (
        spec is None
        or spec.loader is None
    ):
        raise RuntimeError(
            "Cannot load prematch parser."
        )

    module = importlib.util.module_from_spec(
        spec
    )

    spec.loader.exec_module(
        module
    )

    return module


def load_raw_event(capture):
    path = (
        SOURCE
        / capture[
            "source_filename"
        ]
    )

    if not path.exists():
        raise RuntimeError(
            f"Missing staged HAR: {path}"
        )

    actual_sha = sha256_file(
        path
    )

    if (
        actual_sha
        != capture[
            "source_file_sha256"
        ]
    ):
        raise RuntimeError(
            "Source HAR hash mismatch: "
            f"{path.name}"
        )

    har = json.loads(
        path.read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    entry = (
        har["log"]["entries"][
            capture[
                "entry_index"
            ] - 1
        ]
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

    text = content.get(
        "text"
    )

    if not isinstance(
        text,
        str,
    ):
        raise RuntimeError(
            "HAR response body missing."
        )

    if (
        content.get(
            "encoding"
        )
        == "base64"
    ):
        text = (
            base64.b64decode(
                text
            )
            .decode(
                "utf-8",
                errors="replace",
            )
        )

    payload = json.loads(
        text
    )

    endpoint = capture[
        "endpoint"
    ]

    if endpoint.endswith(
        "/pcEvents"
    ):
        blocks = payload[
            "data"
        ]

    elif endpoint.endswith(
        "/pcUpcomingEvents"
    ):
        blocks = payload[
            "data"
        ][
            "tournaments"
        ]

    else:
        raise RuntimeError(
            "Unsupported endpoint: "
            f"{endpoint}"
        )

    event = (
        blocks[
            capture[
                "block_index"
            ]
        ][
            "events"
        ][
            capture[
                "event_index"
            ]
        ]
    )

    if (
        event.get(
            "eventId"
        )
        != capture[
            "event_id"
        ]
    ):
        raise RuntimeError(
            "Raw HAR event identity "
            "mismatch."
        )

    return event


def verify_plan(plan):
    declared = plan.get(
        "plan_sha256"
    )

    if not declared:
        raise RuntimeError(
            "Plan SHA256 missing."
        )

    body = dict(
        plan
    )

    body.pop(
        "plan_sha256",
        None,
    )

    actual = sha256_text(
        canonical_json(
            body
        )
    )

    if actual != declared:
        raise RuntimeError(
            "Import plan SHA256 mismatch."
        )

    if (
        plan.get(
            "project_id"
        )
        != EXPECTED_PROJECT
    ):
        raise RuntimeError(
            "Wrong plan project."
        )

    if (
        plan.get(
            "schema_version"
        )
        != EXPECTED_SCHEMA
    ):
        raise RuntimeError(
            "Wrong plan schema."
        )

    if (
        plan.get(
            "plan_version"
        )
        != EXPECTED_PLAN_VERSION
    ):
        raise RuntimeError(
            "Wrong plan version."
        )

    checks = {
        "batches":
            len(
                plan[
                    "batches"
                ]
            ),

        "captures":
            len(
                plan[
                    "captures"
                ]
            ),

        "events":
            plan[
                "unique_events"
            ],

        "quotes":
            plan[
                "total_market_quotes"
            ],
    }

    expected = {
        "batches":
            EXPECTED_BATCHES,

        "captures":
            EXPECTED_CAPTURES,

        "events":
            EXPECTED_EVENTS,

        "quotes":
            EXPECTED_QUOTES,
    }

    if checks != expected:
        raise RuntimeError(
            "Plan count contract changed: "
            f"{checks}"
        )

    if (
        plan[
            "changed_multi_capture_events"
        ]
        != 0
    ):
        raise RuntimeError(
            "Unexpected historical "
            "odds movement."
        )

    if (
        plan[
            "unchanged_multi_capture_events"
        ]
        != 20
    ):
        raise RuntimeError(
            "Stable multi-capture "
            "contract changed."
        )

    return declared


def verify_source_aliases(
    plan,
):
    checked = 0

    for batch in plan[
        "batches"
    ]:
        expected_sha = batch[
            "file_sha256"
        ]

        for alias in batch[
            "aliases"
        ]:
            path = (
                SOURCE
                / alias
            )

            if not path.exists():
                raise RuntimeError(
                    "Missing staged alias: "
                    f"{alias}"
                )

            actual = sha256_file(
                path
            )

            if (
                actual
                != expected_sha
            ):
                raise RuntimeError(
                    "Alias hash mismatch: "
                    f"{alias}"
                )

            checked += 1

    if checked != 26:
        raise RuntimeError(
            "Expected 26 staged aliases, "
            f"verified {checked}"
        )

    return checked


def ensure_batch(
    con,
    batch,
    parser_version,
):
    existing = con.execute(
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

        WHERE batch_type =
              'PREMATCH_HAR'
          AND file_sha256 = ?
        """,
        (
            batch[
                "file_sha256"
            ],
        ),
    ).fetchone()

    if existing:
        if (
            existing[0]
            != batch[
                "batch_id"
            ]
            or existing[1]
            != batch[
                "canonical_filename"
            ]
            or existing[2]
            != batch[
                "file_sha256"
            ]
            or existing[3]
            != "COMPLETED"
            or existing[4]
            != batch[
                "rows_seen"
            ]
            or existing[5]
            != batch[
                "rows_accepted"
            ]
            or existing[6]
            != batch[
                "rows_rejected"
            ]
        ):
            raise RuntimeError(
                "Existing PREMATCH_HAR "
                "batch mismatch: "
                f"{batch['batch_id']}"
            )

        return False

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
            'PREMATCH_HAR',
            ?,
            ?,
            NULL,
            'COMPLETED',
            ?,
            ?,
            ?,
            ?,
            ?
        )
        """,
        (
            batch[
                "batch_id"
            ],

            batch[
                "canonical_filename"
            ],

            batch[
                "file_sha256"
            ],

            batch[
                "rows_seen"
            ],

            batch[
                "rows_accepted"
            ],

            batch[
                "rows_rejected"
            ],

            parser_version,

            canonical_json({
                "source_class":
                    "AUDITED_LEGACY_PREMATCH_HAR",

                "aliases":
                    batch[
                        "aliases"
                    ],
            }),
        ),
    )

    return True


def ensure_authorization(
    con,
    capture,
):
    row = con.execute(
        """
        SELECT
            event_id,
            source_file_sha256,
            response_completed_at_utc,
            snapshot_sha256,
            raw_event_sha256

        FROM legacy_prematch_authorizations

        WHERE authorization_id=?
        """,
        (
            capture[
                "authorization_id"
            ],
        ),
    ).fetchone()

    expected = (
        capture[
            "event_id"
        ],

        capture[
            "source_file_sha256"
        ],

        capture[
            "captured_at_utc"
        ],

        capture[
            "snapshot_sha256"
        ],

        capture[
            "raw_event_sha256"
        ],
    )

    if row:
        if tuple(
            row
        ) != expected:
            raise RuntimeError(
                "Authorization mismatch: "
                f"{capture['authorization_id']}"
            )

        return False

    con.execute(
        """
        INSERT INTO
        legacy_prematch_authorizations
        (
            authorization_id,
            event_id,
            league_key,
            home_team_key,
            away_team_key,
            source_filename,
            source_file_sha256,
            endpoint,
            request_started_at_utc,
            response_completed_at_utc,
            kickoff_utc,
            snapshot_sha256,
            raw_event_sha256,
            market_scope,
            audit_version
        )
        VALUES
        (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?,
            'CORE_1X2_TOTALS',
            ?
        )
        """,
        (
            capture[
                "authorization_id"
            ],

            capture[
                "event_id"
            ],

            capture[
                "league_key"
            ],

            capture[
                "home_team_key"
            ],

            capture[
                "away_team_key"
            ],

            capture[
                "source_filename"
            ],

            capture[
                "source_file_sha256"
            ],

            capture[
                "endpoint"
            ],

            capture[
                "request_started_at_utc"
            ],

            capture[
                "captured_at_utc"
            ],

            capture[
                "kickoff_utc"
            ],

            capture[
                "snapshot_sha256"
            ],

            capture[
                "raw_event_sha256"
            ],

            EXPECTED_PLAN_VERSION,
        ),
    )

    return True


def db_market_state_sha(
    con,
    freeze_id,
):
    rows = con.execute(
        """
        SELECT
            market_code,
            market_name,
            line_key,
            line_value,
            outcome_code,
            outcome_name,
            odds_decimal,
            raw_implied_prob,
            source_probability,
            raw_market_id,
            raw_outcome_id

        FROM market_quotes

        WHERE freeze_id=?

        ORDER BY
            market_code,
            line_key,
            outcome_code
        """,
        (
            freeze_id,
        ),
    ).fetchall()

    payload = []

    for row in rows:
        payload.append({
            "market_code":
                row[0],

            "market_name":
                row[1],

            "line_key":
                row[2],

            "line_value":
                row[3],

            "outcome_code":
                row[4],

            "outcome_name":
                row[5],

            "odds_decimal":
                row[6],

            "raw_implied_prob":
                row[7],

            "source_probability":
                row[8],

            "raw_market_id":
                row[9],

            "raw_outcome_id":
                row[10],
        })

    return (
        sha256_text(
            canonical_json(
                payload
            )
        ),
        len(rows),
    )


def ensure_capture(
    con,
    capture,
    parsed,
    event,
    action_utc,
    parser_version,
):
    freeze = con.execute(
        """
        SELECT
            event_id,
            source_batch_id,
            captured_at_utc,
            snapshot_sha256

        FROM prematch_freezes

        WHERE freeze_id=?
        """,
        (
            capture[
                "freeze_id"
            ],
        ),
    ).fetchone()

    expected_freeze = (
        capture[
            "event_id"
        ],

        capture[
            "source_batch_id"
        ],

        capture[
            "captured_at_utc"
        ],

        capture[
            "snapshot_sha256"
        ],
    )

    inserted_freeze = False

    if freeze:
        if tuple(
            freeze
        ) != expected_freeze:
            raise RuntimeError(
                "Existing freeze mismatch: "
                f"{capture['freeze_id']}"
            )

        state_sha, quote_count = (
            db_market_state_sha(
                con,
                capture[
                    "freeze_id"
                ],
            )
        )

        if (
            quote_count
            != 23
            or state_sha
            != capture[
                "market_state_sha256"
            ]
        ):
            raise RuntimeError(
                "Existing market quote state "
                "mismatch: "
                f"{capture['freeze_id']}"
            )

    else:
        con.execute(
            """
            INSERT INTO prematch_freezes
            (
                freeze_id,
                event_id,
                source_batch_id,
                captured_at_utc,
                parser_version,
                snapshot_sha256,
                raw_market_json
            )
            VALUES
            (
                ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                capture[
                    "freeze_id"
                ],

                capture[
                    "event_id"
                ],

                capture[
                    "source_batch_id"
                ],

                capture[
                    "captured_at_utc"
                ],

                parser_version,

                capture[
                    "snapshot_sha256"
                ],

                canonical_json(
                    event.get(
                        "markets",
                        [],
                    )
                ),
            ),
        )

        for q in parsed[
            "quotes"
        ]:
            quote_payload = {
                "market_index":
                    q[
                        "raw_market_index"
                    ],

                "outcome_index":
                    q[
                        "raw_outcome_index"
                    ],

                "raw_outcome":
                    q[
                        "raw_outcome"
                    ],
            }

            con.execute(
                """
                INSERT INTO market_quotes
                (
                    freeze_id,
                    market_code,
                    market_name,
                    line_key,
                    line_value,
                    outcome_code,
                    outcome_name,
                    odds_decimal,
                    raw_implied_prob,
                    raw_market_id,
                    raw_outcome_id,
                    quote_payload_json,
                    source_probability
                )
                VALUES
                (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?
                )
                """,
                (
                    capture[
                        "freeze_id"
                    ],

                    q[
                        "market_code"
                    ],

                    q[
                        "market_name"
                    ],

                    q[
                        "line_key"
                    ],

                    q[
                        "line_value"
                    ],

                    q[
                        "outcome_code"
                    ],

                    q[
                        "outcome_name"
                    ],

                    q[
                        "odds_decimal"
                    ],

                    q[
                        "raw_implied_prob"
                    ],

                    q[
                        "raw_market_id"
                    ],

                    q[
                        "raw_outcome_id"
                    ],

                    canonical_json(
                        quote_payload
                    ),

                    q[
                        "source_probability"
                    ],
                ),
            )

        state_sha, quote_count = (
            db_market_state_sha(
                con,
                capture[
                    "freeze_id"
                ],
            )
        )

        if (
            quote_count != 23
            or state_sha
            != capture[
                "market_state_sha256"
            ]
        ):
            raise RuntimeError(
                "Inserted market state hash "
                "mismatch."
            )

        con.execute(
            """
            INSERT INTO freeze_seals
            (
                freeze_id,
                sealed_at_utc,
                quote_count,
                canonical_sha256
            )
            VALUES
            (
                ?, ?, ?, ?
            )
            """,
            (
                capture[
                    "freeze_id"
                ],

                action_utc,

                23,

                capture[
                    "seal_sha256"
                ],
            ),
        )

        con.execute(
            """
            INSERT INTO odds_result_pairs
            (
                pair_id,
                freeze_id,
                result_observation_id,
                paired_at_utc,
                eligibility_reason
            )
            VALUES
            (
                ?, ?, ?, ?,
                'GENUINE_FROZEN_ODDS_PLUS_LATER_VERIFIED_RESULT'
            )
            """,
            (
                capture[
                    "pair_id"
                ],

                capture[
                    "freeze_id"
                ],

                capture[
                    "result_observation_id"
                ],

                action_utc,
            ),
        )

        inserted_freeze = True

    # Verify seal even when row already existed.
    seal = con.execute(
        """
        SELECT
            quote_count,
            canonical_sha256

        FROM freeze_seals

        WHERE freeze_id=?
        """,
        (
            capture[
                "freeze_id"
            ],
        ),
    ).fetchone()

    if (
        not seal
        or seal[0] != 23
        or seal[1]
        != capture[
            "seal_sha256"
        ]
    ):
        raise RuntimeError(
            "Freeze seal mismatch: "
            f"{capture['freeze_id']}"
        )

    pair = con.execute(
        """
        SELECT
            pair_id,
            result_observation_id

        FROM odds_result_pairs

        WHERE freeze_id=?
        """,
        (
            capture[
                "freeze_id"
            ],
        ),
    ).fetchone()

    if (
        not pair
        or pair[0]
        != capture[
            "pair_id"
        ]
        or pair[1]
        != capture[
            "result_observation_id"
        ]
    ):
        raise RuntimeError(
            "Odds-result pair mismatch: "
            f"{capture['freeze_id']}"
        )

    return inserted_freeze


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
    )

    args = parser.parse_args()

    pf = load_parser()

    plan = json.loads(
        PLAN_PATH.read_text(
            encoding="utf-8"
        )
    )

    plan_sha = verify_plan(
        plan
    )

    aliases_verified = (
        verify_source_aliases(
            plan
        )
    )

    con = sqlite3.connect(
        DB
    )

    try:
        con.execute(
            "PRAGMA foreign_keys = ON"
        )

        con.execute(
            "PRAGMA busy_timeout = 10000"
        )

        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        schema = con.execute(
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
                "Wrong database project."
            )

        if (
            not schema
            or schema[0]
            != EXPECTED_SCHEMA
        ):
            raise RuntimeError(
                "Expected schema 7."
            )

        action_utc = utc_now()

        parser_version = (
            "legacy_prematch_importer_v1.0"
        )

        con.execute(
            "BEGIN IMMEDIATE"
        )

        inserted_batches = 0

        inserted_authorizations = 0

        inserted_freezes = 0

        verified_existing_freezes = 0

        # ----------------------------------------------------
        # 19 UNIQUE SOURCE BLOBS
        # ----------------------------------------------------

        for batch in plan[
            "batches"
        ]:
            if ensure_batch(
                con,
                batch,
                parser_version,
            ):
                inserted_batches += 1

        # ----------------------------------------------------
        # 789 UNIQUE GENUINE CAPTURES
        # ----------------------------------------------------

        for capture in plan[
            "captures"
        ]:
            event = load_raw_event(
                capture
            )

            raw_event_sha = (
                sha256_text(
                    canonical_json(
                        event
                    )
                )
            )

            if (
                raw_event_sha
                != capture[
                    "raw_event_sha256"
                ]
            ):
                raise RuntimeError(
                    "Raw event hash changed: "
                    f"{capture['event_id']}"
                )

            parsed = pf.parse_markets(
                event
            )

            if (
                not parsed[
                    "core_complete"
                ]
                or parsed[
                    "quote_count"
                ] != 23
                or parsed[
                    "btts_found"
                ]
            ):
                raise RuntimeError(
                    "Market contract changed: "
                    f"{capture['event_id']}"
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

            if (
                market_state_sha
                != capture[
                    "market_state_sha256"
                ]
            ):
                raise RuntimeError(
                    "Market-state hash changed: "
                    f"{capture['event_id']}"
                )

            snapshot_payload = {
                "event_id":
                    capture[
                        "event_id"
                    ],

                "captured_at_utc":
                    capture[
                        "captured_at_utc"
                    ],

                "raw_event_sha256":
                    raw_event_sha,

                "market_state_sha256":
                    market_state_sha,
            }

            snapshot_sha = (
                sha256_text(
                    canonical_json(
                        snapshot_payload
                    )
                )
            )

            if (
                snapshot_sha
                != capture[
                    "snapshot_sha256"
                ]
            ):
                raise RuntimeError(
                    "Snapshot hash changed: "
                    f"{capture['event_id']}"
                )

            if ensure_authorization(
                con,
                capture,
            ):
                inserted_authorizations += 1

            inserted = ensure_capture(
                con,
                capture,
                parsed,
                event,
                action_utc,
                parser_version,
            )

            if inserted:
                inserted_freezes += 1
            else:
                verified_existing_freezes += 1

        # ----------------------------------------------------
        # 769 CANONICAL SUPERVISED SELECTIONS
        # ----------------------------------------------------

        inserted_canonical = 0

        verified_canonical = 0

        for capture in plan[
            "captures"
        ]:
            if not capture[
                "is_canonical"
            ]:
                continue

            existing = con.execute(
                """
                SELECT
                    freeze_id,
                    selection_policy

                FROM canonical_similarity_freezes

                WHERE event_id=?
                """,
                (
                    capture[
                        "event_id"
                    ],
                ),
            ).fetchone()

            if existing:
                if (
                    existing[0]
                    != capture[
                        "freeze_id"
                    ]
                    or existing[1]
                    !=
                    'LATEST_RESPONSE_COMPLETE_BEFORE_KICKOFF'
                ):
                    raise RuntimeError(
                        "Canonical selection mismatch: "
                        f"{capture['event_id']}"
                    )

                verified_canonical += 1

            else:
                con.execute(
                    """
                    INSERT INTO
                    canonical_similarity_freezes
                    (
                        event_id,
                        freeze_id,
                        selection_policy
                    )
                    VALUES
                    (
                        ?,
                        ?,
                        'LATEST_RESPONSE_COMPLETE_BEFORE_KICKOFF'
                    )
                    """,
                    (
                        capture[
                            "event_id"
                        ],

                        capture[
                            "freeze_id"
                        ],
                    ),
                )

                inserted_canonical += 1

        # ====================================================
        # DATABASE CONTRACT
        # ====================================================

        counts = {}

        counts[
            "batches"
        ] = con.execute(
            """
            SELECT COUNT(*)
            FROM import_batches
            WHERE batch_id LIKE
                  'LEGACY_PREMATCH_BATCH_%'
            """
        ).fetchone()[0]

        counts[
            "authorizations"
        ] = con.execute(
            """
            SELECT COUNT(*)
            FROM legacy_prematch_authorizations
            """
        ).fetchone()[0]

        counts[
            "freezes"
        ] = con.execute(
            """
            SELECT COUNT(*)
            FROM prematch_freezes
            WHERE freeze_id LIKE
                  'LEGACY_FREEZE_%'
            """
        ).fetchone()[0]

        counts[
            "quotes"
        ] = con.execute(
            """
            SELECT COUNT(*)

            FROM market_quotes q

            JOIN prematch_freezes pf
              ON pf.freeze_id =
                 q.freeze_id

            WHERE pf.freeze_id LIKE
                  'LEGACY_FREEZE_%'
            """
        ).fetchone()[0]

        counts[
            "seals"
        ] = con.execute(
            """
            SELECT COUNT(*)

            FROM freeze_seals s

            WHERE s.freeze_id LIKE
                  'LEGACY_FREEZE_%'
            """
        ).fetchone()[0]

        counts[
            "pairs"
        ] = con.execute(
            """
            SELECT COUNT(*)
            FROM odds_result_pairs
            WHERE pair_id LIKE
                  'LEGACY_PAIR_%'
            """
        ).fetchone()[0]

        counts[
            "canonical"
        ] = con.execute(
            """
            SELECT COUNT(*)

            FROM canonical_similarity_freezes cs

            JOIN fixtures f
              ON f.event_id =
                 cs.event_id

            WHERE f.origin =
                  'HISTORICAL_RESULT_ONLY'
            """
        ).fetchone()[0]

        counts[
            "similarity_all"
        ] = con.execute(
            """
            SELECT COUNT(*)
            FROM v_similarity_all_captures
            WHERE evidence_class =
                  'LEGACY_AUDITED'
            """
        ).fetchone()[0]

        counts[
            "similarity_canonical"
        ] = con.execute(
            """
            SELECT COUNT(*)
            FROM v_similarity_eligible
            WHERE evidence_class =
                  'LEGACY_AUDITED'
            """
        ).fetchone()[0]

        counts[
            "distinct_similarity_events"
        ] = con.execute(
            """
            SELECT COUNT(
                DISTINCT event_id
            )
            FROM v_similarity_eligible
            WHERE evidence_class =
                  'LEGACY_AUDITED'
            """
        ).fetchone()[0]

        expected_counts = {
            "batches":
                EXPECTED_BATCHES,

            "authorizations":
                EXPECTED_CAPTURES,

            "freezes":
                EXPECTED_CAPTURES,

            "quotes":
                EXPECTED_QUOTES,

            "seals":
                EXPECTED_CAPTURES,

            "pairs":
                EXPECTED_CAPTURES,

            "canonical":
                EXPECTED_EVENTS,

            "similarity_all":
                EXPECTED_CAPTURES,

            "similarity_canonical":
                EXPECTED_EVENTS,

            "distinct_similarity_events":
                EXPECTED_EVENTS,
        }

        if (
            counts
            != expected_counts
        ):
            raise RuntimeError(
                "Database count contract "
                "failed:\n"
                f"actual={counts}\n"
                f"expected={expected_counts}"
            )

        bad_quote_counts = con.execute(
            """
            SELECT COUNT(*)
            FROM (
                SELECT
                    pf.freeze_id,
                    COUNT(q.quote_id)
                        AS n

                FROM prematch_freezes pf

                JOIN market_quotes q
                  ON q.freeze_id =
                     pf.freeze_id

                WHERE pf.freeze_id LIKE
                      'LEGACY_FREEZE_%'

                GROUP BY pf.freeze_id

                HAVING n <> 23
            )
            """
        ).fetchone()[0]

        if bad_quote_counts:
            raise RuntimeError(
                "Legacy freeze with "
                "non-23 quote count."
            )

        duplicate_canonical = con.execute(
            """
            SELECT COUNT(*)
            FROM (
                SELECT
                    event_id,
                    COUNT(*) AS n

                FROM v_similarity_eligible

                WHERE evidence_class =
                      'LEGACY_AUDITED'

                GROUP BY event_id

                HAVING n <> 1
            )
            """
        ).fetchone()[0]

        if duplicate_canonical:
            raise RuntimeError(
                "Canonical similarity "
                "duplication detected."
            )

        integrity = con.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        fk = con.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if integrity != "ok":
            raise RuntimeError(
                f"Integrity failure: "
                f"{integrity}"
            )

        if fk:
            raise RuntimeError(
                f"Foreign-key failures: "
                f"{fk}"
            )

        report = {
            "project_id":
                EXPECTED_PROJECT,

            "plan_sha256":
                plan_sha,

            "mode":
                (
                    "COMMIT"
                    if args.commit
                    else "DRY_RUN"
                ),

            "aliases_verified":
                aliases_verified,

            "inserted_batches":
                inserted_batches,

            "inserted_authorizations":
                inserted_authorizations,

            "inserted_freezes":
                inserted_freezes,

            "verified_existing_freezes":
                verified_existing_freezes,

            "inserted_canonical":
                inserted_canonical,

            "verified_canonical":
                verified_canonical,

            "counts":
                counts,

            "integrity_check":
                integrity,

            "foreign_key_errors":
                len(fk),
        }

        print("=" * 104)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "LEGACY PREMATCH IMPORTER V1"
        )
        print("=" * 104)

        print(
            f"Mode                           : "
            f"{'COMMIT' if args.commit else 'DRY_RUN'}"
        )

        print(
            f"Plan SHA256                    : "
            f"{plan_sha}"
        )

        print(
            f"Staged aliases verified        : "
            f"{aliases_verified}"
        )

        print(
            f"PREMATCH_HAR batches           : "
            f"{counts['batches']}"
        )

        print(
            f"Legacy authorizations          : "
            f"{counts['authorizations']}"
        )

        print(
            f"Prematch freezes               : "
            f"{counts['freezes']}"
        )

        print(
            f"Market quotes                  : "
            f"{counts['quotes']}"
        )

        print(
            f"Freeze seals                   : "
            f"{counts['seals']}"
        )

        print(
            f"Odds-result pairs              : "
            f"{counts['pairs']}"
        )

        print(
            f"Canonical selections           : "
            f"{counts['canonical']}"
        )

        print(
            f"Similarity all captures        : "
            f"{counts['similarity_all']}"
        )

        print(
            f"Similarity canonical           : "
            f"{counts['similarity_canonical']}"
        )

        print(
            f"Distinct canonical events      : "
            f"{counts['distinct_similarity_events']}"
        )

        print(
            f"Bad per-freeze quote counts    : "
            f"{bad_quote_counts}"
        )

        print(
            f"Duplicate canonical events     : "
            f"{duplicate_canonical}"
        )

        print(
            f"Integrity check                : "
            f"{integrity}"
        )

        print(
            f"Foreign-key errors             : "
            f"{len(fk)}"
        )

        if args.commit:
            con.commit()

            REPORT.write_text(
                json.dumps(
                    report,
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            print()
            print(
                "DATABASE ACTION                : "
                "COMMITTED"
            )

            print(
                f"Report                         : "
                f"{REPORT}"
            )

            print(
                "STATUS                         : "
                "IMPORT_PASS"
            )

        else:
            con.rollback()

            print()
            print(
                "DATABASE ACTION                : "
                "ROLLED BACK"
            )

            print(
                "Persisted prematch writes      : 0"
            )

            print(
                "STATUS                         : "
                "DRY_RUN_PASS"
            )

        print("=" * 104)

    except Exception:
        try:
            con.rollback()
        except Exception:
            pass

        raise

    finally:
        con.close()


if __name__ == "__main__":
    main()
