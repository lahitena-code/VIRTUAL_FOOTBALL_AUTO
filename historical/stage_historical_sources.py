from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OLD_SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/Archivedhar"
)

DEST = ROOT / "raw_data" / "historical_results"

AUDIT = ROOT / "reports" / "historical_virtual_result_audit.json"

MANIFEST = DEST / "SOURCE_MANIFEST.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)

            if not chunk:
                break

            h.update(chunk)

    return h.hexdigest()


def main():
    print("=" * 88)
    print("VIRTUAL_FOOTBALL_AUTO — HISTORICAL SOURCE STAGING")
    print("=" * 88)

    if not AUDIT.exists():
        raise RuntimeError(
            f"Missing audit report: {AUDIT}"
        )

    report = json.loads(
        AUDIT.read_text(encoding="utf-8")
    )

    contributors = report.get(
        "files_contributing_virtual_results",
        {}
    )

    if not contributors:
        raise RuntimeError(
            "Audit report contains no contributing source files."
        )

    DEST.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest_rows = []

    copied = 0
    verified_existing = 0

    for filename in sorted(contributors):
        source = OLD_SOURCE / filename
        target = DEST / filename

        if not source.exists():
            raise RuntimeError(
                f"Missing audited source: {source}"
            )

        source_sha = sha256_file(source)

        if target.exists():
            target_sha = sha256_file(target)

            if target_sha != source_sha:
                raise RuntimeError(
                    "Existing staged file differs from "
                    f"audited source:\n{target}"
                )

            action = "VERIFIED_EXISTING"
            verified_existing += 1

        else:
            shutil.copy2(
                source,
                target,
            )

            target_sha = sha256_file(target)

            if target_sha != source_sha:
                raise RuntimeError(
                    f"Copy verification failed: {filename}"
                )

            action = "COPIED"
            copied += 1

        manifest_rows.append({
            "filename": filename,
            "sha256": source_sha,
            "audit_virtual_rows":
                contributors[filename],
            "original_source":
                str(source),
            "staged_path":
                str(target),
            "action":
                action,
        })

        print(
            f"[{action:<17}] "
            f"{filename:<30} "
            f"rows={contributors[filename]:<5} "
            f"sha={source_sha[:16]}"
        )

    manifest = {
        "project_id":
            "VIRTUAL_FOOTBALL_AUTO",

        "source_policy":
            "AUDITED_RAW_VIRTUAL_RESULT_HARS_ONLY",

        "staged_at_utc":
            datetime.now(
                timezone.utc
            ).isoformat().replace(
                "+00:00",
                "Z",
            ),

        "source_directory":
            str(OLD_SOURCE),

        "destination_directory":
            str(DEST),

        "files":
            manifest_rows,
    }

    MANIFEST.write_text(
        json.dumps(
            manifest,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print()
    print("=" * 88)
    print("STAGING SUMMARY")
    print("=" * 88)

    print(
        f"Audited source files : "
        f"{len(manifest_rows)}"
    )

    print(
        f"Copied               : "
        f"{copied}"
    )

    print(
        f"Already verified     : "
        f"{verified_existing}"
    )

    print(
        f"Manifest             : "
        f"{MANIFEST}"
    )

    print()
    print("No SQLite records were created.")
    print("No old database was copied.")
    print("No odds were reconstructed.")
    print("STATUS               : PASS")
    print("=" * 88)


if __name__ == "__main__":
    main()
