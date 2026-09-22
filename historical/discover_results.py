from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "raw_data" / "historical_results"

SV_PATTERN = re.compile(r"sv:category:\d+")


def walk_json(obj, found_ids, names_by_id):
    if isinstance(obj, dict):
        category_id = None
        category_name = None

        for key, value in obj.items():
            k = str(key).lower()

            if isinstance(value, str):
                matches = SV_PATTERN.findall(value)

                for match in matches:
                    found_ids[match] += 1

                if (
                    k in {
                        "categoryid",
                        "category_id",
                        "category",
                    }
                    and SV_PATTERN.fullmatch(value)
                ):
                    category_id = value

                if k in {
                    "categoryname",
                    "category_name",
                    "leaguename",
                    "league_name",
                    "name",
                }:
                    category_name = value

        if category_id and category_name:
            names_by_id[category_id][category_name] += 1

        for value in obj.values():
            walk_json(value, found_ids, names_by_id)

    elif isinstance(obj, list):
        for item in obj:
            walk_json(item, found_ids, names_by_id)

    elif isinstance(obj, str):
        for match in SV_PATTERN.findall(obj):
            found_ids[match] += 1


def scan_json_file(path, found_ids, names_by_id):
    try:
        data = json.loads(
            path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        )
    except Exception:
        return False

    walk_json(data, found_ids, names_by_id)
    return True


def scan_har_file(path, found_ids, names_by_id):
    try:
        data = json.loads(
            path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        )
    except Exception:
        return False

    walk_json(data, found_ids, names_by_id)
    return True


def main():
    print("=" * 78)
    print("VIRTUAL_FOOTBALL_AUTO — HISTORICAL SOURCE DISCOVERY")
    print("=" * 78)

    if not SOURCE_DIR.exists():
        raise RuntimeError(
            f"Missing source directory: {SOURCE_DIR}"
        )

    files = sorted(
        p
        for p in SOURCE_DIR.rglob("*")
        if p.is_file()
    )

    print(f"Source directory : {SOURCE_DIR}")
    print(f"Files found      : {len(files)}")
    print("-" * 78)

    if not files:
        print("No historical result files found.")
        print()
        print("STATUS           : WAITING_FOR_FILES")
        return

    found_ids = Counter()
    names_by_id = defaultdict(Counter)

    parsed = 0
    unsupported = []

    for path in files:
        suffix = path.suffix.lower()

        ok = False

        if suffix == ".har":
            ok = scan_har_file(
                path,
                found_ids,
                names_by_id,
            )

        elif suffix == ".json":
            ok = scan_json_file(
                path,
                found_ids,
                names_by_id,
            )

        else:
            unsupported.append(path.name)
            continue

        if ok:
            parsed += 1
            print(f"[READ] {path.name}")
        else:
            print(f"[FAIL] {path.name}")

    print()
    print("========== FILE SUMMARY ==========")
    print(f"Files discovered : {len(files)}")
    print(f"Files parsed     : {parsed}")
    print(f"Unsupported      : {len(unsupported)}")

    if unsupported:
        for name in unsupported:
            print(f"  unsupported: {name}")

    print()
    print("========== VIRTUAL CATEGORY DISCOVERY ==========")

    if not found_ids:
        print("No sv:category:* identities discovered.")
    else:
        for category_id, hits in sorted(
            found_ids.items()
        ):
            names = names_by_id.get(
                category_id,
                Counter(),
            )

            if names:
                best_name, name_hits = names.most_common(1)[0]
            else:
                best_name = "UNKNOWN"
                name_hits = 0

            print(
                f"{category_id:28} "
                f"hits={hits:<8} "
                f"name={best_name} "
                f"name_hits={name_hits}"
            )

    print()
    print("IMPORTANT")
    print("-" * 78)
    print("This was DISCOVERY ONLY.")
    print("Nothing was written to SQLite.")
    print("No league has been approved automatically.")
    print("No odds were reconstructed.")
    print("No historical result was imported.")

    print()
    print("STATUS           : DISCOVERY_COMPLETE")
    print("=" * 78)


if __name__ == "__main__":
    main()
