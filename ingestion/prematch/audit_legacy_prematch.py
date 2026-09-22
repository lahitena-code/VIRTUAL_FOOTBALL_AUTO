from __future__ import annotations

import base64
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/"
    "raw_data/prematch/pc_events"
)

REPORT = (
    ROOT
    / "reports"
    / "legacy_prematch_capture_audit.json"
)

APPROVED = {
    "sv:category:202120001": "England",
    "sv:category:202120002": "Spain",
    "sv:category:202120003": "Italy",
    "sv:category:202120004": "Germany",
    "sv:category:202120005": "France",
}

SV_RE = re.compile(r"sv:category:\d+")

MARKET_TERMS = {
    "1x2": (
        "1x2",
        "match result",
        "home",
        "draw",
        "away",
    ),
    "totals": (
        "over",
        "under",
        "total",
        "2.5",
        "1.5",
        "3.5",
    ),
    "btts": (
        "gg",
        "ng",
        "both teams",
        "btts",
    ),
}


def parse_iso(value):
    if not isinstance(value, str):
        return None

    try:
        text = value.strip()

        if text.endswith("Z"):
            dt = datetime.fromisoformat(
                text[:-1] + "+00:00"
            )
        else:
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


def decode_content(content):
    if not isinstance(content, dict):
        return None, "NO_CONTENT"

    text = content.get("text")

    if not isinstance(text, str):
        return None, "NO_TEXT"

    if content.get("encoding") == "base64":
        try:
            raw = base64.b64decode(text)

            return (
                raw.decode(
                    "utf-8",
                    errors="replace",
                ),
                "BASE64",
            )

        except Exception as exc:
            return None, f"BASE64_FAIL:{exc}"

    return text, "PLAIN"


def walk(obj, out):
    if isinstance(obj, dict):
        out.append(obj)

        for value in obj.values():
            walk(value, out)

    elif isinstance(obj, list):
        for value in obj:
            walk(value, out)


def find_event_candidates(payload):
    objects = []
    walk(payload, objects)

    found = []

    for obj in objects:
        event_id = (
            obj.get("eventId")
            or obj.get("event_id")
        )

        category_id = (
            obj.get("categoryId")
            or obj.get("category_id")
        )

        kickoff_raw = (
            obj.get("estimateStartTime")
            or obj.get("startTime")
            or obj.get("kickoff")
        )

        if (
            isinstance(event_id, str)
            and event_id
            and isinstance(category_id, str)
            and category_id.startswith(
                "sv:category:"
            )
        ):
            kickoff = None

            if isinstance(
                kickoff_raw,
                (int, float),
            ):
                kickoff = ms_to_dt(
                    kickoff_raw
                )

            found.append({
                "event_id": event_id,
                "category_id": category_id,
                "kickoff_dt": kickoff,
                "raw_object": obj,
            })

    return found


def market_flags(text):
    lower = text.lower()

    return {
        key: any(
            token in lower
            for token in tokens
        )
        for key, tokens
        in MARKET_TERMS.items()
    }


def main():
    print("=" * 108)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "LEGACY PREMATCH EVIDENCE AUDIT"
    )
    print("=" * 108)

    if not SOURCE.exists():
        print(f"Source missing: {SOURCE}")
        print("STATUS : SOURCE_NOT_FOUND")
        return

    files = sorted(
        p
        for p in SOURCE.rglob("*")
        if p.is_file()
        and p.suffix.lower() == ".har"
    )

    print(f"Source directory : {SOURCE}")
    print(f"HAR files        : {len(files)}")
    print("-" * 108)

    file_reports = []

    total_entries = 0
    json_entries = 0
    approved_event_observations = 0

    temporal_pass = 0
    temporal_fail = 0
    no_capture_time = 0
    no_kickoff_time = 0

    category_counts = Counter()
    endpoint_counts = Counter()

    market_counts = Counter()

    event_evidence = defaultdict(list)

    for path in files:
        try:
            har = json.loads(
                path.read_text(
                    encoding="utf-8",
                    errors="replace",
                )
            )
        except Exception as exc:
            file_reports.append({
                "file": path.name,
                "status": "UNREADABLE",
                "error": str(exc),
            })

            print(
                f"[FAIL] {path.name:<35} "
                f"UNREADABLE"
            )
            continue

        entries = (
            har.get("log", {})
            .get("entries", [])
        )

        file_events = 0
        file_temporal_pass = 0

        for entry_index, entry in enumerate(
            entries,
            start=1,
        ):
            total_entries += 1

            capture_dt = parse_iso(
                entry.get("startedDateTime")
            )

            req = entry.get("request", {})
            res = entry.get("response", {})

            url = req.get("url", "")
            endpoint = urlparse(url).path

            endpoint_counts[endpoint] += 1

            content = res.get("content", {})

            body, decode_mode = decode_content(
                content
            )

            if not body:
                continue

            try:
                payload = json.loads(body)
            except Exception:
                continue

            json_entries += 1

            flags = market_flags(body)

            for key, present in flags.items():
                if present:
                    market_counts[key] += 1

            candidates = find_event_candidates(
                payload
            )

            for candidate in candidates:
                category_id = candidate[
                    "category_id"
                ]

                if category_id not in APPROVED:
                    continue

                approved_event_observations += 1
                file_events += 1

                category_counts[
                    category_id
                ] += 1

                kickoff_dt = candidate[
                    "kickoff_dt"
                ]

                seconds_before = None
                temporal_ok = None

                if capture_dt is None:
                    no_capture_time += 1

                elif kickoff_dt is None:
                    no_kickoff_time += 1

                else:
                    seconds_before = (
                        kickoff_dt
                        - capture_dt
                    ).total_seconds()

                    temporal_ok = (
                        seconds_before > 0
                    )

                    if temporal_ok:
                        temporal_pass += 1
                        file_temporal_pass += 1
                    else:
                        temporal_fail += 1

                evidence = {
                    "file":
                        path.name,

                    "entry_index":
                        entry_index,

                    "endpoint":
                        endpoint,

                    "decode_mode":
                        decode_mode,

                    "event_id":
                        candidate["event_id"],

                    "category_id":
                        category_id,

                    "league_name":
                        APPROVED[category_id],

                    "captured_at_utc":
                        (
                            capture_dt
                            .isoformat()
                            .replace(
                                "+00:00",
                                "Z",
                            )
                            if capture_dt
                            else None
                        ),

                    "kickoff_utc":
                        (
                            kickoff_dt
                            .isoformat()
                            .replace(
                                "+00:00",
                                "Z",
                            )
                            if kickoff_dt
                            else None
                        ),

                    "seconds_before_kickoff":
                        seconds_before,

                    "temporal_ok":
                        temporal_ok,

                    "market_flags":
                        flags,
                }

                event_evidence[
                    candidate["event_id"]
                ].append(evidence)

        file_reports.append({
            "file": path.name,
            "status": "OK",
            "entries": len(entries),
            "approved_event_observations":
                file_events,
            "temporal_pass":
                file_temporal_pass,
        })

        print(
            f"[READ] {path.name:<35} "
            f"entries={len(entries):<5} "
            f"virtual_obs={file_events:<5} "
            f"pre_kickoff={file_temporal_pass}"
        )

    unique_events = len(
        event_evidence
    )

    temporally_proven_events = 0

    best_margin_by_event = {}

    for event_id, rows in event_evidence.items():
        good = [
            r
            for r in rows
            if r["temporal_ok"] is True
        ]

        if good:
            temporally_proven_events += 1

            best = max(
                good,
                key=lambda r:
                    r[
                        "seconds_before_kickoff"
                    ],
            )

            best_margin_by_event[
                event_id
            ] = best

    print()
    print("=" * 108)
    print("AUDIT SUMMARY")
    print("=" * 108)

    print(
        f"HAR files                    : "
        f"{len(files)}"
    )

    print(
        f"HAR entries                  : "
        f"{total_entries}"
    )

    print(
        f"JSON response entries        : "
        f"{json_entries}"
    )

    print(
        f"Approved virtual observations: "
        f"{approved_event_observations}"
    )

    print(
        f"Unique approved events       : "
        f"{unique_events}"
    )

    print(
        f"Pre-kickoff observations     : "
        f"{temporal_pass}"
    )

    print(
        f"Post/at-kickoff observations : "
        f"{temporal_fail}"
    )

    print(
        f"Missing capture timestamp    : "
        f"{no_capture_time}"
    )

    print(
        f"Missing kickoff timestamp    : "
        f"{no_kickoff_time}"
    )

    print(
        f"Events with proven prematch  : "
        f"{temporally_proven_events}"
    )

    print()
    print("BY LEAGUE")
    print("-" * 108)

    for category_id in sorted(
        category_counts
    ):
        print(
            f"{category_id:<28} "
            f"{APPROVED[category_id]:<10} "
            f"observations="
            f"{category_counts[category_id]}"
        )

    print()
    print("MARKET SIGNAL PRESENCE")
    print("-" * 108)

    for key in (
        "1x2",
        "totals",
        "btts",
    ):
        print(
            f"{key:<10} : "
            f"{market_counts[key]} "
            f"JSON entries"
        )

    print()
    print("TOP ENDPOINTS")
    print("-" * 108)

    for endpoint, count in endpoint_counts.most_common(
        20
    ):
        print(
            f"{count:6}  {endpoint}"
        )

    report = {
        "project_id":
            EXPECTED_PROJECT,

        "source_directory":
            str(SOURCE),

        "har_files":
            len(files),

        "total_entries":
            total_entries,

        "json_entries":
            json_entries,

        "approved_event_observations":
            approved_event_observations,

        "unique_approved_events":
            unique_events,

        "pre_kickoff_observations":
            temporal_pass,

        "post_or_at_kickoff_observations":
            temporal_fail,

        "missing_capture_time":
            no_capture_time,

        "missing_kickoff_time":
            no_kickoff_time,

        "temporally_proven_events":
            temporally_proven_events,

        "category_counts":
            dict(
                sorted(
                    category_counts.items()
                )
            ),

        "market_signal_counts":
            dict(market_counts),

        "endpoint_counts":
            dict(
                endpoint_counts.most_common()
            ),

        "files":
            file_reports,

        "best_proven_capture_by_event":
            best_margin_by_event,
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
    print("=" * 108)
    print("SAFETY")
    print("=" * 108)

    print("Old database read             : NO")
    print("Old code imported             : NO")
    print("Prematch freezes created      : 0")
    print("Market quotes created         : 0")
    print("SQLite writes                 : 0")
    print(f"Report                        : {REPORT}")
    print("STATUS                        : AUDIT_COMPLETE")
    print("=" * 108)


if __name__ == "__main__":
    main()
