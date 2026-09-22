from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(cmd: list[str], label: str) -> str:
    print()
    print("=" * 110)
    print(label)
    print("=" * 110)
    print("$", " ".join(cmd))
    print("-" * 110)

    p = subprocess.run(
        cmd,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    print(p.stdout, end="")

    if p.returncode != 0:
        raise RuntimeError(
            f"{label} failed with exit code {p.returncode}"
        )

    return p.stdout


def prepare(batch: int, snapshot: Path) -> None:
    if batch < 1:
        raise RuntimeError("Batch number must be positive.")

    snapshot = snapshot.resolve()

    if not snapshot.exists():
        raise RuntimeError(
            f"Snapshot does not exist: {snapshot}"
        )

    if snapshot.suffix.lower() != ".json":
        raise RuntimeError(
            f"Expected JSON snapshot, got: {snapshot.name}"
        )

    har_rel = Path(
        f"raw_data/prematch_har/v{batch}.har"
    )

    har = ROOT / har_rel

    if har.exists():
        raise RuntimeError(
            f"Refusing to overwrite existing batch HAR: {har_rel}"
        )

    py = sys.executable

    print("=" * 110)
    print(
        f"VIRTUAL_FOOTBALL_AUTO — "
        f"BATCH{batch} AUTOMATED PREMATCH PREPARATION"
    )
    print("=" * 110)
    print("Snapshot :", snapshot)
    print("HAR      :", har_rel)
    print("Rule     : NO CHANGE")
    print("Results  : NOT QUERIED")
    print("=" * 110)

    # 1. Browser API snapshot -> importer HAR.
    run(
        [
            py,
            "ingestion/prematch/convert_browser_api_snapshot.py",
            str(snapshot),
            str(har_rel),
        ],
        f"BATCH{batch} STEP 1 — SNAPSHOT -> HAR",
    )

    if not har.exists():
        raise RuntimeError(
            f"Converter did not create: {har_rel}"
        )

    # 2. Importer dry-run first.
    dry = run(
        [
            py,
            "ingestion/prematch/import_live_prematch.py",
            str(har_rel),
            "--dry-run",
        ],
        f"BATCH{batch} STEP 2 — PREMATCH IMPORT DRY RUN",
    )

    if "DRY_RUN_PASS" not in dry:
        raise RuntimeError(
            "Prematch dry-run did not report DRY_RUN_PASS."
        )

    # 3. Real commit. There is deliberately NO --commit flag.
    committed = run(
        [
            py,
            "ingestion/prematch/import_live_prematch.py",
            str(har_rel),
        ],
        f"BATCH{batch} STEP 3 — PREMATCH IMPORT COMMIT",
    )

    if "IMPORT_PASS" not in committed:
        raise RuntimeError(
            "Prematch importer did not report IMPORT_PASS."
        )

    # 4. Immutable strict shadow predictions.
    shadow = run(
        [
            py,
            "decision/freeze_shadow_predictions.py",
        ],
        f"BATCH{batch} STEP 4 — STRICT SHADOW FREEZE",
    )

    if "PASS" not in shadow:
        raise RuntimeError(
            "Shadow freeze did not report PASS."
        )

    # 5. Full integrity after writes.
    integrity = run(
        [
            py,
            "audit/full_integrity.py",
        ],
        f"BATCH{batch} STEP 5 — FULL INTEGRITY AUDIT",
    )

    if "STATUS: PASS" not in integrity:
        raise RuntimeError(
            "Full integrity audit did not report STATUS: PASS."
        )

    print()
    print("=" * 110)
    print(
        f"VIRTUAL_FOOTBALL_AUTO — "
        f"BATCH{batch} PREMATCH PREPARATION COMPLETE"
    )
    print("=" * 110)
    print("HAR created        :", har_rel)
    print("Dry run            : PASS")
    print("Prematch committed : YES")
    print("Shadow frozen      : YES")
    print("Integrity          : PASS")
    print("Results queried    : NO")
    print("Rule changed       : NO")
    print(
        "Next               : inspect strict/late "
        "round structure before cohort freeze"
    )
    print(
        "STATUS             : "
        f"BATCH{batch}_PREMATCH_PREPARED"
    )
    print("=" * 110)


def main() -> None:
    ap = argparse.ArgumentParser()

    sub = ap.add_subparsers(
        dest="command",
        required=True,
    )

    p = sub.add_parser("prepare")

    p.add_argument(
        "--batch",
        type=int,
        required=True,
    )

    p.add_argument(
        "--snapshot",
        type=Path,
        required=True,
    )

    args = ap.parse_args()

    if args.command == "prepare":
        prepare(
            args.batch,
            args.snapshot,
        )


if __name__ == "__main__":
    main()
