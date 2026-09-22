from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/Archivedhar"
)

REPORT_DIR = Path(__file__).resolve().parents[1] / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

REPORT_PATH = REPORT_DIR / "historical_virtual_result_audit.json"

SCORE_RE = re.compile(r"^\s*(\d+)\s*:\s*(\d+)\s*$")

FINAL_MATCH_STATUSES = {
    "end",
    "ended",
    "finished",
    "completed",
}

# Observed SportyBet result states.
# We audit these; importer rules will be finalized afterward.
FINAL_STATUS_IDS = {3, 4}


def ms_to_utc(value):
    try:
        value = int(value)
        return datetime.fromtimestamp(
            value / 1000,
            tz=timezone.utc,
        ).isoformat().replace("+00:00", "Z")
    except Exception:
        return None


def parse_score(value):
    if not isinstance(value, str):
        return None

    m = SCORE_RE.fullmatch(value)

    if not m:
        return None

    return int(m.group(1)), int(m.group(2))


def load_har(path):
    try:
        return json.loads(
            path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        )
    except Exception:
        return None


def extract_virtual_results(path):
    har = load_har(path)

    if not isinstance(har, dict):
        return [], "UNREADABLE"

    entries = har.get("log", {}).get("entries", [])

    rows = []

    for entry_index, entry in enumerate(entries, start=1):
        request = entry.get("request", {})
        response = entry.get("response", {})

        url = request.get("url", "")
        endpoint = urlparse(url).path

        if not endpoint.endswith(
            "/factsCenter/eventResultList"
        ):
            continue

        content = response.get("content", {})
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

        tournaments = data.get("tournaments", [])

        if not isinstance(tournaments, list):
            continue

        for tournament_index, tournament in enumerate(tournaments):
            if not isinstance(tournament, dict):
                continue

            category_id = tournament.get("categoryId")
            category_name = tournament.get("categoryName")

            # HARD POPULATION FILTER
            if not (
                isinstance(category_id, str)
                and category_id.startswith("sv:category:")
            ):
                continue

            events = tournament.get("events", [])

            if not isinstance(events, list):
                continue

            for event_index, event in enumerate(events):
                if not isinstance(event, dict):
                    continue

                score_raw = event.get("setScore")
                score = parse_score(score_raw)

                status_id = event.get("status")

                match_status = str(
                    event.get("matchStatus") or ""
                ).strip()

                final_by_name = (
                    match_status.lower()
                    in FINAL_MATCH_STATUSES
                )

                final_by_id = status_id in FINAL_STATUS_IDS

                rows.append({
                    "source_file": path.name,
                    "entry_index": entry_index,
                    "tournament_index": tournament_index,
                    "event_index": event_index,

                    "category_id": category_id,
                    "category_name": category_name,

                    "event_id": event.get("eventId"),
                    "game_id": event.get("gameId"),

                    "estimate_start_time_ms":
                        event.get("estimateStartTime"),

                    "kickoff_utc":
                        ms_to_utc(
                            event.get("estimateStartTime")
                        ),

                    "status_id": status_id,
                    "match_status": match_status,

                    "final_by_name": final_by_name,
                    "final_by_id": final_by_id,

                    "home_team":
                        event.get("homeTeamName"),

                    "away_team":
                        event.get("awayTeamName"),

                    "set_score_raw": score_raw,

                    "home_goals":
                        score[0] if score else None,

                    "away_goals":
                        score[1] if score else None,

                    "score_parse_ok":
                        score is not None,
                })

    return rows, "OK"


def main():
    print("=" * 100)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "FULL HISTORICAL VIRTUAL RESULT AUDIT"
    )
    print("=" * 100)

    files = sorted(SOURCE.glob("*.har"))

    print(f"Source directory : {SOURCE}")
    print(f"HAR files        : {len(files)}")
    print("-" * 100)

    all_rows = []
    unreadable = []

    file_virtual_counts = Counter()

    for path in files:
        rows, status = extract_virtual_results(path)

        if status != "OK":
            unreadable.append(path.name)
            print(f"[FAIL] {path.name}")
            continue

        all_rows.extend(rows)

        if rows:
            file_virtual_counts[path.name] = len(rows)
            print(
                f"[VIRTUAL RESULTS] "
                f"{path.name:<28} "
                f"rows={len(rows)}"
            )

    print()
    print("=" * 100)
    print("RAW VIRTUAL RESULT OBSERVATIONS")
    print("=" * 100)

    print(f"Rows extracted      : {len(all_rows)}")
    print(f"Files contributing  : {len(file_virtual_counts)}")
    print(f"Unreadable files    : {len(unreadable)}")

    # ------------------------------------------------------------------
    # CATEGORY AUDIT
    # ------------------------------------------------------------------

    category_counts = Counter()
    category_names = defaultdict(Counter)

    for row in all_rows:
        cid = row["category_id"]
        category_counts[cid] += 1

        if row["category_name"]:
            category_names[cid][
                row["category_name"]
            ] += 1

    print()
    print("=" * 100)
    print("VIRTUAL CATEGORIES")
    print("=" * 100)

    for cid, count in sorted(category_counts.items()):
        names = category_names[cid]

        if names:
            best_name, best_count = names.most_common(1)[0]
        else:
            best_name, best_count = "UNKNOWN", 0

        print(
            f"{cid:<28} "
            f"rows={count:<7} "
            f"name={best_name:<18} "
            f"name_hits={best_count}"
        )

    # ------------------------------------------------------------------
    # STATUS / SCORE AUDIT
    # ------------------------------------------------------------------

    status_pairs = Counter(
        (
            row["status_id"],
            row["match_status"],
        )
        for row in all_rows
    )

    score_ok = sum(
        1
        for row in all_rows
        if row["score_parse_ok"]
    )

    final_both = sum(
        1
        for row in all_rows
        if (
            row["final_by_name"]
            and row["final_by_id"]
        )
    )

    print()
    print("=" * 100)
    print("STATUS / SCORE QUALITY")
    print("=" * 100)

    for (status_id, match_status), count in sorted(
        status_pairs.items(),
        key=lambda x: (
            str(x[0][0]),
            str(x[0][1]),
        ),
    ):
        print(
            f"status={status_id!r:<6} "
            f"matchStatus={match_status!r:<14} "
            f"rows={count}"
        )

    print()
    print(
        f"Score parse success : "
        f"{score_ok}/{len(all_rows)}"
    )

    print(
        f"Final by ID+name    : "
        f"{final_both}/{len(all_rows)}"
    )

    # ------------------------------------------------------------------
    # UNIQUE EVENT AUDIT
    # ------------------------------------------------------------------

    by_event = defaultdict(list)

    missing_event_id = 0

    for row in all_rows:
        event_id = row["event_id"]

        if not event_id:
            missing_event_id += 1
            continue

        by_event[event_id].append(row)

    unique_events = len(by_event)

    duplicate_observations = (
        len(all_rows)
        - unique_events
        - missing_event_id
    )

    conflicts = []

    for event_id, rows in by_event.items():
        signatures = {
            (
                r["category_id"],
                r["home_team"],
                r["away_team"],
                r["home_goals"],
                r["away_goals"],
            )
            for r in rows
        }

        if len(signatures) > 1:
            conflicts.append({
                "event_id": event_id,
                "signatures": [
                    list(x)
                    for x in sorted(
                        signatures,
                        key=lambda v: str(v),
                    )
                ],
                "sources": sorted({
                    r["source_file"]
                    for r in rows
                }),
            })

    print()
    print("=" * 100)
    print("IDENTITY / DUPLICATION")
    print("=" * 100)

    print(f"Unique event IDs      : {unique_events}")
    print(f"Duplicate observations: {duplicate_observations}")
    print(f"Missing event IDs     : {missing_event_id}")
    print(f"Conflicting events    : {len(conflicts)}")

    # ------------------------------------------------------------------
    # DATE RANGE
    # ------------------------------------------------------------------

    dated_rows = [
        row
        for row in all_rows
        if row["kickoff_utc"]
    ]

    if dated_rows:
        first = min(
            dated_rows,
            key=lambda r: r["kickoff_utc"],
        )

        last = max(
            dated_rows,
            key=lambda r: r["kickoff_utc"],
        )

        print()
        print("=" * 100)
        print("TIME COVERAGE")
        print("=" * 100)

        print(
            f"First kickoff : "
            f"{first['kickoff_utc']} "
            f"| {first['category_id']} "
            f"| {first['home_team']} - "
            f"{first['away_team']}"
        )

        print(
            f"Last kickoff  : "
            f"{last['kickoff_utc']} "
            f"| {last['category_id']} "
            f"| {last['home_team']} - "
            f"{last['away_team']}"
        )

    # ------------------------------------------------------------------
    # UNIQUE CLEAN CANDIDATES
    # ------------------------------------------------------------------

    clean_candidates = []

    for event_id, rows in by_event.items():
        if any(
            c["event_id"] == event_id
            for c in conflicts
        ):
            continue

        # Prefer an observation that has:
        # valid score + final-by-both indicators.
        ranked = sorted(
            rows,
            key=lambda r: (
                r["score_parse_ok"],
                r["final_by_name"],
                r["final_by_id"],
            ),
            reverse=True,
        )

        best = ranked[0]

        if not best["score_parse_ok"]:
            continue

        if not (
            best["final_by_name"]
            or best["final_by_id"]
        ):
            continue

        clean_candidates.append(best)

    print()
    print("=" * 100)
    print("IMPORT CANDIDATE SUMMARY")
    print("=" * 100)

    print(
        f"Clean unique final-score candidates: "
        f"{len(clean_candidates)}"
    )

    clean_category_counts = Counter(
        row["category_id"]
        for row in clean_candidates
    )

    for cid, count in sorted(
        clean_category_counts.items()
    ):
        name = (
            category_names[cid].most_common(1)[0][0]
            if category_names[cid]
            else "UNKNOWN"
        )

        print(
            f"{cid:<28} "
            f"{name:<18} "
            f"unique={count}"
        )

    report = {
        "source_directory": str(SOURCE),

        "har_files_scanned": len(files),

        "files_contributing_virtual_results":
            dict(sorted(file_virtual_counts.items())),

        "unreadable_files": unreadable,

        "raw_virtual_rows": len(all_rows),

        "unique_event_ids": unique_events,

        "duplicate_observations":
            duplicate_observations,

        "missing_event_ids":
            missing_event_id,

        "conflicting_events":
            conflicts,

        "category_counts_raw":
            dict(sorted(category_counts.items())),

        "category_names": {
            cid: dict(names)
            for cid, names
            in sorted(category_names.items())
        },

        "score_parse_success": score_ok,

        "final_by_both":
            final_both,

        "clean_unique_candidates":
            clean_candidates,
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
    print(f"Audit report saved : {REPORT_PATH}")

    print()
    print("IMPORTANT")
    print("-" * 100)
    print("READ-ONLY source audit.")
    print("Nothing imported into SQLite.")
    print("No league approved automatically.")
    print("No historical odds created.")
    print("No old database used.")

    print()
    print("STATUS : AUDIT_COMPLETE")
    print("=" * 100)


if __name__ == "__main__":
    main()
