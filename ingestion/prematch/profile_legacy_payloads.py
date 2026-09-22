from __future__ import annotations

import base64
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/"
    "raw_data/prematch/pc_events"
)

TARGET_ENDPOINTS = {
    "/api/ke/factsCenter/pcUpcomingEvents",
    "/api/ke/factsCenter/pcEvents",
}

INTERESTING_KEYS = {
    "eventid",
    "event_id",
    "gameid",
    "categoryid",
    "category_id",
    "categoryname",
    "category_name",
    "tournamentid",
    "tournamentname",
    "estimatemstarttime",
    "estimatestarttime",
    "starttime",
    "kickoff",
    "hometeamname",
    "awayteamname",
    "markets",
    "market",
    "marketid",
    "marketname",
    "outcomes",
    "outcome",
    "odds",
    "decimalodds",
    "specifier",
}


def decode_content(content):
    if not isinstance(content, dict):
        return None

    text = content.get("text")

    if not isinstance(text, str):
        return None

    if content.get("encoding") == "base64":
        try:
            text = base64.b64decode(
                text
            ).decode(
                "utf-8",
                errors="replace",
            )
        except Exception:
            return None

    return text


def show_structure(
    obj,
    path="$",
    depth=0,
    max_depth=5,
):
    if depth > max_depth:
        return

    indent = "  " * depth

    if isinstance(obj, dict):
        keys = list(obj.keys())

        print(
            f"{indent}{path} "
            f"dict[{len(keys)}] "
            f"keys={keys[:30]}"
        )

        for key, value in list(
            obj.items()
        )[:12]:
            show_structure(
                value,
                f"{path}.{key}",
                depth + 1,
                max_depth,
            )

    elif isinstance(obj, list):
        print(
            f"{indent}{path} "
            f"list[{len(obj)}]"
        )

        if obj:
            show_structure(
                obj[0],
                f"{path}[0]",
                depth + 1,
                max_depth,
            )


def walk_interesting(
    obj,
    path="$",
    found=None,
    keys=None,
):
    if found is None:
        found = []

    if keys is None:
        keys = Counter()

    if isinstance(obj, dict):
        for key, value in obj.items():
            key_text = str(key)
            key_low = key_text.lower()

            keys[key_text] += 1

            current = (
                f"{path}.{key_text}"
            )

            if (
                key_low in INTERESTING_KEYS
                or "market" in key_low
                or "odd" in key_low
                or "event" in key_low
                or "category" in key_low
                or "team" in key_low
                or "start" in key_low
            ):
                if isinstance(
                    value,
                    (
                        str,
                        int,
                        float,
                        bool,
                    ),
                ) or value is None:
                    preview = repr(value)[:180]
                elif isinstance(value, list):
                    preview = (
                        f"<list len={len(value)}>"
                    )
                else:
                    preview = (
                        f"<dict keys="
                        f"{list(value.keys())[:15]}>"
                    )

                found.append(
                    (
                        current,
                        preview,
                    )
                )

            walk_interesting(
                value,
                current,
                found,
                keys,
            )

    elif isinstance(obj, list):
        for i, value in enumerate(
            obj[:30]
        ):
            walk_interesting(
                value,
                f"{path}[{i}]",
                found,
                keys,
            )

    return found, keys


def main():
    print("=" * 110)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "LEGACY PREMATCH PAYLOAD PROFILER"
    )
    print("=" * 110)

    files = sorted(
        p
        for p in SOURCE.glob("*.har")
    )

    chosen = {}

    for path in files:
        try:
            har = json.loads(
                path.read_text(
                    encoding="utf-8",
                    errors="replace",
                )
            )
        except Exception:
            continue

        entries = (
            har.get("log", {})
            .get("entries", [])
        )

        for idx, entry in enumerate(
            entries,
            start=1,
        ):
            url = (
                entry.get("request", {})
                .get("url", "")
            )

            endpoint = urlparse(
                url
            ).path

            if (
                endpoint
                not in TARGET_ENDPOINTS
            ):
                continue

            if endpoint in chosen:
                continue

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

            body = decode_content(
                content
            )

            if not body:
                continue

            try:
                payload = json.loads(body)
            except Exception:
                continue

            chosen[endpoint] = {
                "file":
                    path.name,

                "entry_index":
                    idx,

                "started":
                    entry.get(
                        "startedDateTime"
                    ),

                "payload":
                    payload,
            }

    if not chosen:
        raise RuntimeError(
            "No target prematch JSON "
            "payloads were found."
        )

    for endpoint in sorted(chosen):
        item = chosen[endpoint]

        print()
        print("=" * 110)
        print(f"ENDPOINT : {endpoint}")
        print(f"FILE     : {item['file']}")
        print(f"ENTRY    : {item['entry_index']}")
        print(f"CAPTURE  : {item['started']}")
        print("=" * 110)

        payload = item[
            "payload"
        ]

        print()
        print(
            "----- STRUCTURE -----"
        )

        show_structure(
            payload
        )

        found, keys = (
            walk_interesting(
                payload
            )
        )

        print()
        print(
            "----- INTERESTING PATHS -----"
        )

        for path, preview in found[
            :250
        ]:
            print(
                f"{path:<90} "
                f"{preview}"
            )

        print()
        print(
            "----- COMMON KEYS -----"
        )

        for key, count in keys.most_common(
            60
        ):
            print(
                f"{key:<40} {count}"
            )

    print()
    print("=" * 110)
    print("READ ONLY")
    print("SQLite writes : 0")
    print("STATUS        : COMPLETE")
    print("=" * 110)


if __name__ == "__main__":
    main()
