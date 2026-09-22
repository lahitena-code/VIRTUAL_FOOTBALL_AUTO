from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/Archivedhar"
)

SV_RE = re.compile(r"sv:category:\d+")

RESULT_WORDS = (
    "result",
    "results",
    "finished",
    "finish",
    "complete",
    "completed",
    "score",
)

PREMATCH_WORDS = (
    "prematch",
    "upcoming",
    "upcomin",
    "pc-event",
    "pcevent",
    "pc_event",
    "fixture",
)


def safe_text(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    try:
        return json.dumps(content, ensure_ascii=False)
    except Exception:
        return str(content)


def classify(path: Path):
    try:
        data = json.loads(
            path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        )
    except Exception as exc:
        return {
            "file": path.name,
            "status": "UNREADABLE",
            "error": str(exc),
        }

    entries = (
        data.get("log", {}).get("entries", [])
        if isinstance(data, dict)
        else []
    )

    result_hits = 0
    prematch_hits = 0
    score_hits = 0
    virtual_ids = set()
    urls = set()

    for entry in entries:
        req = entry.get("request", {})
        res = entry.get("response", {})

        url = safe_text(req.get("url", ""))
        urls.add(url)

        content = (
            res.get("content", {})
            if isinstance(res, dict)
            else {}
        )

        body = safe_text(
            content.get("text", "")
            if isinstance(content, dict)
            else content
        )

        joined = f"{url}\n{body}".lower()

        for cid in SV_RE.findall(
            f"{url}\n{body}"
        ):
            virtual_ids.add(cid)

        if any(word in joined for word in RESULT_WORDS):
            result_hits += 1

        if any(word in joined for word in PREMATCH_WORDS):
            prematch_hits += 1

        score_tokens = (
            '"homeScore"',
            '"awayScore"',
            '"home_score"',
            '"away_score"',
            '"score"',
            '"status":"finished"',
            '"status":"completed"',
            '"matchStatus":"finished"',
        )

        if any(
            token.lower() in joined
            for token in score_tokens
        ):
            score_hits += 1

    filename = path.name.lower()

    filename_result_hint = any(
        x in filename
        for x in (
            "result",
            "rez",
            "finresult",
            "finished",
        )
    )

    filename_prematch_hint = any(
        x in filename
        for x in (
            "upcom",
            "pcevent",
            "pcgame",
            "newmatch",
            "newmat",
            "ticket",
        )
    )

    if score_hits > 0 and result_hits >= prematch_hits:
        classification = "LIKELY_RESULTS"
    elif prematch_hits > result_hits or filename_prematch_hint:
        classification = "LIKELY_PREMATCH"
    elif filename_result_hint and result_hits > 0:
        classification = "LIKELY_RESULTS"
    else:
        classification = "AMBIGUOUS"

    return {
        "file": path.name,
        "entries": len(entries),
        "classification": classification,
        "result_hits": result_hits,
        "prematch_hits": prematch_hits,
        "score_hits": score_hits,
        "virtual_ids": sorted(virtual_ids),
    }


def main():
    print("=" * 110)
    print("VIRTUAL_FOOTBALL_AUTO — LEGACY HAR CLASSIFICATION")
    print("=" * 110)
    print(f"Source: {SOURCE}")
    print()

    files = sorted(SOURCE.glob("*.har"))

    if not files:
        print("No HAR files found.")
        return

    results = [classify(p) for p in files]

    for r in results:
        if r.get("status") == "UNREADABLE":
            print(
                f"{r['file']:<28} "
                f"UNREADABLE  {r['error']}"
            )
            continue

        ids = ",".join(r["virtual_ids"]) or "-"

        print(
            f"{r['file']:<28} "
            f"{r['classification']:<17} "
            f"entries={r['entries']:<5} "
            f"result={r['result_hits']:<5} "
            f"prematch={r['prematch_hits']:<5} "
            f"score={r['score_hits']:<5} "
            f"ids={ids}"
        )

    print()
    print("=" * 110)

    counts = {}

    for r in results:
        k = r.get(
            "classification",
            r.get("status", "UNKNOWN"),
        )
        counts[k] = counts.get(k, 0) + 1

    print("SUMMARY")

    for key in sorted(counts):
        print(f"{key:20} : {counts[key]}")

    print()
    print("Nothing copied.")
    print("Nothing imported.")
    print("Nothing written to SQLite.")
    print("=" * 110)


if __name__ == "__main__":
    main()
