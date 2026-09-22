from __future__ import annotations

import base64
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/Archivedhar"
)

FILES = [
    "Result001.har",
    "resultsnew2.har",
    "FINISEDREZ4har.har",
    "finresults2.har",
]

INTERESTING = (
    "score",
    "result",
    "status",
    "event",
    "match",
    "category",
    "league",
    "home",
    "away",
    "team",
    "competitor",
    "participant",
    "start",
    "time",
    "date",
)


def decode_content(content):
    text = content.get("text")

    if text is None:
        return None, "NO_TEXT"

    encoding = content.get("encoding")

    if encoding == "base64":
        try:
            raw = base64.b64decode(text)
            return raw.decode(
                "utf-8",
                errors="replace",
            ), "BASE64"
        except Exception as exc:
            return None, f"BASE64_FAIL:{exc}"

    return text, "PLAIN"


def walk(obj, path="$", out=None, key_counter=None):
    if out is None:
        out = []

    if key_counter is None:
        key_counter = Counter()

    if isinstance(obj, dict):
        for key, value in obj.items():
            key_counter[str(key)] += 1

            new_path = f"{path}.{key}"

            key_low = str(key).lower()

            if any(
                token in key_low
                for token in INTERESTING
            ):
                if isinstance(
                    value,
                    (str, int, float, bool),
                ) or value is None:
                    preview = repr(value)
                else:
                    preview = (
                        f"<{type(value).__name__}>"
                    )

                out.append(
                    (new_path, preview)
                )

            walk(
                value,
                new_path,
                out,
                key_counter,
            )

    elif isinstance(obj, list):
        for i, value in enumerate(obj[:20]):
            walk(
                value,
                f"{path}[{i}]",
                out,
                key_counter,
            )

    return out, key_counter


def structure(obj, depth=0, max_depth=3):
    indent = "  " * depth

    if depth > max_depth:
        return [indent + "..."]

    if isinstance(obj, dict):
        lines = [
            indent
            + f"dict[{len(obj)}] keys="
            + repr(list(obj.keys())[:20])
        ]

        for key, value in list(obj.items())[:5]:
            lines.append(
                indent + f"  {key}:"
            )
            lines.extend(
                structure(
                    value,
                    depth + 2,
                    max_depth,
                )
            )

        return lines

    if isinstance(obj, list):
        lines = [
            indent + f"list[{len(obj)}]"
        ]

        if obj:
            lines.extend(
                structure(
                    obj[0],
                    depth + 1,
                    max_depth,
                )
            )

        return lines

    return [
        indent
        + f"{type(obj).__name__}: "
        + repr(obj)[:160]
    ]


def inspect_file(path):
    data = json.loads(
        path.read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    entries = data.get(
        "log",
        {},
    ).get(
        "entries",
        [],
    )

    print()
    print("=" * 110)
    print(path.name)
    print("=" * 110)
    print(f"HAR entries : {len(entries)}")

    shown_payload = False

    for idx, entry in enumerate(entries):
        request = entry.get(
            "request",
            {},
        )

        response = entry.get(
            "response",
            {},
        )

        url = request.get(
            "url",
            "",
        )

        content = response.get(
            "content",
            {},
        )

        body, mode = decode_content(
            content
        )

        parsed = None

        if body:
            try:
                parsed = json.loads(body)
            except Exception:
                pass

        parsed_url = urlparse(url)

        print()
        print(
            f"ENTRY {idx + 1:02d}"
            f" | HTTP={response.get('status')}"
            f" | decode={mode}"
            f" | json={'YES' if parsed is not None else 'NO'}"
        )

        print(
            "URL:",
            parsed_url.path,
        )

        if parsed is None:
            continue

        if not shown_payload:
            shown_payload = True

            print()
            print("----- STRUCTURE SAMPLE -----")

            for line in structure(parsed):
                print(line)

            paths, keys = walk(parsed)

            print()
            print("----- INTERESTING FIELD PATHS -----")

            for p, value in paths[:80]:
                print(
                    f"{p:<75} {value}"
                )

            print()
            print("----- MOST COMMON KEYS -----")

            for key, count in keys.most_common(40):
                print(
                    f"{key:<35} {count}"
                )

    if not shown_payload:
        print()
        print(
            "WARNING: no JSON response payload "
            "was successfully decoded."
        )


def main():
    print("=" * 110)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "DECODED RESULT PAYLOAD PROFILER"
    )
    print("=" * 110)

    for name in FILES:
        path = SOURCE / name

        if not path.exists():
            print(
                f"[MISSING] {path}"
            )
            continue

        inspect_file(path)

    print()
    print("=" * 110)
    print("READ ONLY")
    print("Nothing copied.")
    print("Nothing imported.")
    print("Nothing written to SQLite.")
    print("STATUS : COMPLETE")
    print("=" * 110)


if __name__ == "__main__":
    main()
