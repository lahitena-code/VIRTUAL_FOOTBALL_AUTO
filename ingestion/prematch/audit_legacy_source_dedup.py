from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

MANIFEST = (
    ROOT
    / "raw_data"
    / "prematch_har"
    / "legacy_audited"
    / "SOURCE_MANIFEST.json"
)

AUDIT = (
    ROOT
    / "reports"
    / "legacy_prematch_evidence_audit_v2.json"
)

STRUCTURE = (
    ROOT
    / "reports"
    / "legacy_core_structure_audit.json"
)


def main():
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

    structure = json.loads(
        STRUCTURE.read_text(
            encoding="utf-8"
        )
    )

    # --------------------------------------------------------
    # DUPLICATE RAW HAR GROUPS
    # --------------------------------------------------------

    by_sha = defaultdict(list)

    for row in manifest["files"]:
        by_sha[
            row["sha256"]
        ].append(
            row["filename"]
        )

    duplicate_groups = {
        sha: sorted(names)
        for sha, names
        in by_sha.items()
        if len(names) > 1
    }

    # --------------------------------------------------------
    # CORE OBSERVATIONS
    # --------------------------------------------------------

    core = [
        row
        for row in audit[
            "observations"
        ]
        if row[
            "legacy_core_candidate"
        ]
    ]

    # --------------------------------------------------------
    # UNIQUE CAPTURE IDENTITY
    #
    # Correct field:
    # response_completed_utc
    #
    # Duplicate copies of an identical HAR carry the same
    # event and same response-completion timestamp, so they
    # collapse to one genuine capture.
    # --------------------------------------------------------

    capture_groups = defaultdict(list)

    for row in core:
        key = (
            row["event_id"],
            row[
                "response_completed_utc"
            ],
        )

        capture_groups[
            key
        ].append(row)

    unique_captures = []

    for rows in capture_groups.values():
        chosen = min(
            rows,
            key=lambda r: (
                r["file"],
                r["entry_index"],
                r["block_index"],
                r["event_index"],
            ),
        )

        unique_captures.append(
            chosen
        )

    duplicates_removed = (
        len(core)
        - len(unique_captures)
    )

    # --------------------------------------------------------
    # UNIQUE CAPTURES PER EVENT
    # --------------------------------------------------------

    by_event = defaultdict(list)

    for row in unique_captures:
        by_event[
            row["event_id"]
        ].append(row)

    unique_capture_distribution = Counter(
        len(rows)
        for rows in by_event.values()
    )

    # --------------------------------------------------------
    # CANONICAL SNAPSHOT AFTER DEDUPLICATION
    # --------------------------------------------------------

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
                r["file"],
                r["entry_index"],
                r["block_index"],
                r["event_index"],
            ),
        )

    prior_canonical = structure[
        "canonical_snapshots"
    ]

    canonical_timing_disagreements = []

    for event_id, row in canonical.items():
        old = prior_canonical.get(
            event_id
        )

        if old is None:
            canonical_timing_disagreements.append(
                (
                    event_id,
                    "MISSING_PRIOR",
                )
            )
            continue

        old_margin = float(
            old[
                "seconds_before_kickoff"
            ]
        )

        new_margin = float(
            row[
                "seconds_before_kickoff"
            ]
        )

        if abs(
            old_margin
            - new_margin
        ) > 1e-6:
            canonical_timing_disagreements.append(
                (
                    event_id,
                    old_margin,
                    new_margin,
                )
            )

    # --------------------------------------------------------
    # OUTPUT
    # --------------------------------------------------------

    print("=" * 104)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "LEGACY SOURCE DEDUPLICATION AUDIT"
    )
    print("=" * 104)

    print(
        f"Staged filenames                 : "
        f"{len(manifest['files'])}"
    )

    print(
        f"Unique HAR SHA256                : "
        f"{len(by_sha)}"
    )

    print(
        f"Duplicate SHA256 groups          : "
        f"{len(duplicate_groups)}"
    )

    print()
    print("DUPLICATE RAW HAR GROUPS")
    print("-" * 104)

    if not duplicate_groups:
        print("NONE")

    else:
        for i, (
            sha,
            names,
        ) in enumerate(
            sorted(
                duplicate_groups.items()
            ),
            start=1,
        ):
            print(
                f"\nGROUP {i} "
                f"| sha256={sha}"
            )

            for name in names:
                print(
                    f"  {name}"
                )

    print()
    print("=" * 104)
    print("CORE CAPTURE DEDUPLICATION")
    print("=" * 104)

    print(
        f"File-level CORE observations     : "
        f"{len(core)}"
    )

    print(
        f"Exact duplicate rows removed     : "
        f"{duplicates_removed}"
    )

    print(
        f"Unique genuine captures          : "
        f"{len(unique_captures)}"
    )

    print(
        f"Unique events                    : "
        f"{len(by_event)}"
    )

    print(
        f"Canonical event snapshots        : "
        f"{len(canonical)}"
    )

    print()
    print("UNIQUE CAPTURE COUNT PER EVENT")
    print("-" * 104)

    for count, events in sorted(
        unique_capture_distribution.items()
    ):
        print(
            f"{count:2} unique capture(s) : "
            f"{events:5} events"
        )

    noncanonical = (
        len(unique_captures)
        - len(canonical)
    )

    print()
    print(
        f"Non-canonical genuine captures   : "
        f"{noncanonical}"
    )

    print(
        f"Expected unique market quotes    : "
        f"{len(unique_captures) * 23}"
    )

    print(
        f"Expected PREMATCH_HAR batches    : "
        f"{len(by_sha)}"
    )

    print(
        f"Canonical timing disagreements   : "
        f"{len(canonical_timing_disagreements)}"
    )

    print()
    print("=" * 104)
    print("SAFETY")
    print("=" * 104)

    print(
        "SQLite writes                    : 0"
    )

    print(
        "Prematch freezes written         : 0"
    )

    print(
        "Market quotes written            : 0"
    )

    print(
        "STATUS                           : AUDIT_COMPLETE"
    )

    print("=" * 104)


if __name__ == "__main__":
    main()
