from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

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

PREFLIGHT_MODULE = (
    ROOT
    / "ingestion"
    / "prematch"
    / "preflight_legacy_prematch_import.py"
)


def load_preflight_module():
    spec = importlib.util.spec_from_file_location(
        "vf_preflight",
        PREFLIGHT_MODULE,
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            "Could not load preflight parser."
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

    dt = datetime.fromisoformat(text)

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

    entry = har[
        "log"
    ][
        "entries"
    ][
        row["entry_index"] - 1
    ]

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
        ][
            "tournaments"
        ]

    else:
        raise RuntimeError(
            "Unsupported endpoint."
        )

    event = blocks[
        row["block_index"]
    ][
        "events"
    ][
        row["event_index"]
    ]

    if (
        event.get("eventId")
        != row["event_id"]
    ):
        raise RuntimeError(
            "Event identity mismatch."
        )

    return event


def quote_map(parsed):
    result = {}

    for q in parsed[
        "quote_hash_rows"
    ]:
        key = (
            q["market_code"],
            q["line_key"],
            q["outcome_code"],
        )

        result[key] = {
            "odds":
                float(
                    q["odds_decimal"]
                ),

            "source_probability":
                (
                    float(
                        q[
                            "source_probability"
                        ]
                    )
                    if q[
                        "source_probability"
                    ] is not None
                    else None
                ),
        }

    return result


def main():
    pf = load_preflight_module()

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

    file_sha = {
        row["filename"]:
            row["sha256"]
        for row in manifest["files"]
    }

    core = [
        row
        for row in audit[
            "observations"
        ]
        if row[
            "legacy_core_candidate"
        ]
    ]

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

        raw_event_sha = sha256_text(
            canonical_json(
                event
            )
        )

        parsed = pf.parse_markets(
            event
        )

        if not parsed[
            "core_complete"
        ]:
            raise RuntimeError(
                "CORE observation failed "
                "market reconstruction."
            )

        qmap = quote_map(
            parsed
        )

        state_payload = [
            {
                "market_code": key[0],
                "line_key": key[1],
                "outcome_code": key[2],
                "odds": value["odds"],
                "source_probability":
                    value["source_probability"],
            }
            for key, value in sorted(
                qmap.items()
            )
        ]

        state_sha = sha256_text(
            canonical_json(
                state_payload
            )
        )

        occurrences.append({
            "event_id":
                row["event_id"],

            "league_key":
                row["category_id"],

            "home":
                row["home"],

            "away":
                row["away"],

            "file":
                row["file"],

            "file_sha256":
                file_sha[
                    row["file"]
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
                state_sha,

            "quotes":
                qmap,
        })

    # Collapse byte-for-byte duplicate source copies.
    exact_groups = defaultdict(list)

    for row in occurrences:
        key = (
            row["event_id"],
            row["captured_at_utc"],
            row["raw_event_sha256"],
        )

        exact_groups[key].append(
            row
        )

    genuine = []

    for rows in exact_groups.values():
        genuine.append(
            min(
                rows,
                key=lambda r: (
                    r["file"],
                    r["file_sha256"],
                ),
            )
        )

    by_event = defaultdict(list)

    for row in genuine:
        by_event[
            row["event_id"]
        ].append(
            row
        )

    multi = {
        event_id: sorted(
            rows,
            key=lambda r: parse_iso(
                r["captured_at_utc"]
            ),
        )
        for event_id, rows
        in by_event.items()
        if len(rows) > 1
    }

    changed_state_events = 0
    unchanged_state_events = 0

    movement_rows = []

    for event_id, rows in sorted(
        multi.items()
    ):
        if len(rows) != 2:
            raise RuntimeError(
                f"Unexpected capture count "
                f"for {event_id}: {len(rows)}"
            )

        earlier = rows[0]
        later = rows[1]

        changed_keys = []

        all_keys = sorted(
            set(
                earlier["quotes"]
            )
            | set(
                later["quotes"]
            )
        )

        max_odds_change = 0.0

        for key in all_keys:
            a = earlier[
                "quotes"
            ].get(key)

            b = later[
                "quotes"
            ].get(key)

            if a is None or b is None:
                changed_keys.append(
                    key
                )
                continue

            odds_change = abs(
                a["odds"]
                - b["odds"]
            )

            max_odds_change = max(
                max_odds_change,
                odds_change,
            )

            prob_a = a[
                "source_probability"
            ]

            prob_b = b[
                "source_probability"
            ]

            prob_changed = (
                prob_a is None
                or prob_b is None
                or abs(
                    prob_a
                    - prob_b
                ) > 1e-12
            )

            if (
                odds_change > 1e-12
                or prob_changed
            ):
                changed_keys.append(
                    key
                )

        state_changed = (
            earlier[
                "market_state_sha256"
            ]
            != later[
                "market_state_sha256"
            ]
        )

        if state_changed:
            changed_state_events += 1
        else:
            unchanged_state_events += 1

        elapsed_seconds = (
            parse_iso(
                later[
                    "captured_at_utc"
                ]
            )
            - parse_iso(
                earlier[
                    "captured_at_utc"
                ]
            )
        ).total_seconds()

        movement_rows.append({
            "event_id":
                event_id,

            "home":
                later["home"],

            "away":
                later["away"],

            "elapsed_seconds":
                elapsed_seconds,

            "later_margin_seconds":
                later[
                    "seconds_before_kickoff"
                ],

            "market_state_changed":
                state_changed,

            "changed_quote_count":
                len(
                    changed_keys
                ),

            "max_absolute_odds_change":
                max_odds_change,
        })

    print("=" * 108)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "GENUINE MULTI-CAPTURE MOVEMENT AUDIT"
    )
    print("=" * 108)

    print(
        f"File-level CORE rows            : "
        f"{len(core)}"
    )

    print(
        f"Unique genuine captures         : "
        f"{len(genuine)}"
    )

    print(
        f"Unique events                   : "
        f"{len(by_event)}"
    )

    print(
        f"Events with 2 genuine captures  : "
        f"{len(multi)}"
    )

    print()
    print("MARKET-STATE RESULT")
    print("-" * 108)

    print(
        f"Events with changed market state: "
        f"{changed_state_events}"
    )

    print(
        f"Events with unchanged state     : "
        f"{unchanged_state_events}"
    )

    print()
    print("EVENT DETAIL")
    print("-" * 108)

    for row in movement_rows:
        status = (
            "CHANGED"
            if row[
                "market_state_changed"
            ]
            else "UNCHANGED"
        )

        print(
            f"{row['event_id']:<30} "
            f"{row['home']}-{row['away']:<9} "
            f"{status:<9} "
            f"quotes_changed="
            f"{row['changed_quote_count']:<2} "
            f"max_odds_move="
            f"{row['max_absolute_odds_change']:.4f} "
            f"capture_gap="
            f"{row['elapsed_seconds']:.1f}s "
            f"latest_margin="
            f"{row['later_margin_seconds']:.1f}s"
        )

    print()
    print("=" * 108)
    print("IMPORT CONTRACT")
    print("=" * 108)

    print(
        f"Unique freezes to preserve      : "
        f"{len(genuine)}"
    )

    print(
        f"Canonical supervised freezes    : "
        f"{len(by_event)}"
    )

    print(
        f"Non-canonical captures          : "
        f"{len(genuine) - len(by_event)}"
    )

    print(
        f"Expected market quotes          : "
        f"{len(genuine) * 23}"
    )

    print()
    print("SQLite writes                   : 0")
    print("Prematch freezes written        : 0")
    print("Market quotes written           : 0")
    print("STATUS                          : AUDIT_COMPLETE")
    print("=" * 108)


if __name__ == "__main__":
    main()
