from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/"
    "raw_data/prematch/pc_events"
)

DEST = (
    ROOT
    / "raw_data"
    / "prematch_har"
    / "legacy_audited"
)

AUDIT = (
    ROOT
    / "reports"
    / "legacy_prematch_evidence_audit_v2.json"
)

STRUCTURE_AUDIT = (
    ROOT
    / "reports"
    / "legacy_core_structure_audit.json"
)

MANIFEST = (
    DEST
    / "SOURCE_MANIFEST.json"
)

EXPECTED_FILES = 26
EXPECTED_APPROVED_OBS = 1622
EXPECTED_CORE_OBS = 1243
EXPECTED_CORE_EVENTS = 769


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
    )

    args = parser.parse_args()

    if not SOURCE.exists():
        raise RuntimeError(
            f"Source directory missing: {SOURCE}"
        )

    if not AUDIT.exists():
        raise RuntimeError(
            f"Audit report missing: {AUDIT}"
        )

    if not STRUCTURE_AUDIT.exists():
        raise RuntimeError(
            f"Structure audit missing: "
            f"{STRUCTURE_AUDIT}"
        )

    audit = json.loads(
        AUDIT.read_text(
            encoding="utf-8"
        )
    )

    structure = json.loads(
        STRUCTURE_AUDIT.read_text(
            encoding="utf-8"
        )
    )

    observations = audit[
        "observations"
    ]

    files = sorted(
        p
        for p in SOURCE.glob("*.har")
        if p.is_file()
    )

    approved_by_file = Counter()
    core_by_file = Counter()
    core_events_by_file = {}

    for row in observations:
        approved_by_file[
            row["file"]
        ] += 1

        if row[
            "legacy_core_candidate"
        ]:
            core_by_file[
                row["file"]
            ] += 1

    canonical = structure[
        "canonical_snapshots"
    ]

    for event_id, row in canonical.items():
        core_events_by_file.setdefault(
            row["file"],
            set(),
        ).add(
            event_id
        )

    approved_total = len(
        observations
    )

    core_obs_total = sum(
        1
        for row in observations
        if row[
            "legacy_core_candidate"
        ]
    )

    core_event_total = len(
        canonical
    )

    if len(files) != EXPECTED_FILES:
        raise RuntimeError(
            f"Expected {EXPECTED_FILES} HARs, "
            f"found {len(files)}"
        )

    if (
        approved_total
        != EXPECTED_APPROVED_OBS
    ):
        raise RuntimeError(
            "Approved observation count mismatch: "
            f"{approved_total}"
        )

    if (
        core_obs_total
        != EXPECTED_CORE_OBS
    ):
        raise RuntimeError(
            "CORE observation count mismatch: "
            f"{core_obs_total}"
        )

    if (
        core_event_total
        != EXPECTED_CORE_EVENTS
    ):
        raise RuntimeError(
            "CORE event count mismatch: "
            f"{core_event_total}"
        )

    records = []

    print("=" * 104)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "LEGACY PREMATCH SOURCE STAGING"
    )
    print("=" * 104)

    print(
        f"Source HAR files            : "
        f"{len(files)}"
    )

    print(
        f"Approved observations       : "
        f"{approved_total}"
    )

    print(
        f"CORE observations           : "
        f"{core_obs_total}"
    )

    print(
        f"Canonical CORE events       : "
        f"{core_event_total}"
    )

    print()
    print("FILES")
    print("-" * 104)

    for source in files:
        digest = sha256_file(
            source
        )

        size = source.stat().st_size

        destination = (
            DEST
            / source.name
        )

        status = "WOULD_COPY"

        if destination.exists():
            existing_hash = sha256_file(
                destination
            )

            if existing_hash != digest:
                raise RuntimeError(
                    "Destination hash conflict: "
                    f"{destination}"
                )

            status = "ALREADY_VERIFIED"

        if args.commit:
            DEST.mkdir(
                parents=True,
                exist_ok=True,
            )

            if not destination.exists():
                temp = destination.with_suffix(
                    destination.suffix
                    + ".tmp"
                )

                if temp.exists():
                    temp.unlink()

                shutil.copy2(
                    source,
                    temp,
                )

                copied_hash = sha256_file(
                    temp
                )

                if copied_hash != digest:
                    temp.unlink(
                        missing_ok=True
                    )

                    raise RuntimeError(
                        "Hash mismatch after copy: "
                        f"{source.name}"
                    )

                temp.replace(
                    destination
                )

                status = "COPIED"

            else:
                status = "ALREADY_VERIFIED"

        canonical_events = len(
            core_events_by_file.get(
                source.name,
                set(),
            )
        )

        record = {
            "filename":
                source.name,

            "sha256":
                digest,

            "size_bytes":
                size,

            "approved_observations":
                approved_by_file[
                    source.name
                ],

            "core_observations":
                core_by_file[
                    source.name
                ],

            "canonical_core_events":
                canonical_events,

            "source_path":
                str(source),

            "staged_path":
                str(destination),
        }

        records.append(
            record
        )

        print(
            f"{status:<18} "
            f"{source.name:<55} "
            f"approved="
            f"{record['approved_observations']:<4} "
            f"core="
            f"{record['core_observations']:<4} "
            f"canonical="
            f"{canonical_events:<4}"
        )

    manifest = {
        "project_id":
            "VIRTUAL_FOOTBALL_AUTO",

        "source_class":
            "AUDITED_LEGACY_PREMATCH_HAR",

        "source_directory":
            str(SOURCE),

        "staged_directory":
            str(DEST),

        "safety_policy": {
            "old_database_used":
                False,

            "old_code_imported":
                False,

            "historical_odds_reconstructed":
                False,

            "raw_har_evidence_only":
                True,

            "sqlite_writes":
                False,
        },

        "audit_contract": {
            "har_files":
                EXPECTED_FILES,

            "approved_observations":
                EXPECTED_APPROVED_OBS,

            "core_observations":
                EXPECTED_CORE_OBS,

            "canonical_core_events":
                EXPECTED_CORE_EVENTS,

            "semantic_btts_events":
                0,
        },

        "files":
            records,
    }

    print()
    print("=" * 104)

    if not args.commit:
        print("DRY-RUN ONLY")
        print(
            "No HAR files copied."
        )
        print(
            "No manifest written."
        )
        print(
            "SQLite writes : 0"
        )
        print(
            "STATUS        : PREFLIGHT_PASS"
        )
        print("=" * 104)
        return

    DEST.mkdir(
        parents=True,
        exist_ok=True,
    )

    MANIFEST.write_text(
        json.dumps(
            manifest,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # --------------------------------------------------------
    # FINAL STAGED HASH VERIFICATION
    # --------------------------------------------------------

    staged = sorted(
        p
        for p in DEST.glob("*.har")
        if p.is_file()
    )

    if len(staged) != EXPECTED_FILES:
        raise RuntimeError(
            f"Expected {EXPECTED_FILES} staged HARs, "
            f"found {len(staged)}"
        )

    failures = []

    expected_hash = {
        row["filename"]:
            row["sha256"]
        for row in records
    }

    for path in staged:
        actual = sha256_file(
            path
        )

        if (
            expected_hash.get(
                path.name
            )
            != actual
        ):
            failures.append(
                path.name
            )

    if failures:
        raise RuntimeError(
            "Final staged hash verification "
            f"failed: {failures}"
        )

    print(
        f"Staged HAR files            : "
        f"{len(staged)}"
    )

    print(
        f"Hash verification failures  : "
        f"{len(failures)}"
    )

    print(
        f"Manifest                    : "
        f"{MANIFEST}"
    )

    print(
        "Old SQLite database copied  : NO"
    )

    print(
        "Historical odds reconstructed: NO"
    )

    print(
        "SQLite writes               : 0"
    )

    print(
        "STATUS                      : PASS"
    )

    print("=" * 104)


if __name__ == "__main__":
    main()
