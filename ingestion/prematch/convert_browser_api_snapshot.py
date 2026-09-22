from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path


APPROVED = {
    "sv:category:202120001": "England",
    "sv:category:202120002": "Spain",
    "sv:category:202120003": "Italy",
    "sv:category:202120004": "Germany",
    "sv:category:202120005": "France",
}

TOTAL_LINES = {
    "0.5", "1.5", "2.5", "3.5", "4.5",
    "5.5", "6.5", "7.5", "8.5", "9.5",
}


def main():
    ap = argparse.ArgumentParser(
        description=(
            "Convert a genuine SportyBet browser "
            "pcUpcomingEvents snapshot into a HAR "
            "accepted by the live prematch importer."
        )
    )

    ap.add_argument(
        "json_snapshot",
        type=Path,
    )

    ap.add_argument(
        "output_har",
        type=Path,
    )

    args = ap.parse_args()

    src = args.json_snapshot.resolve()
    out = args.output_har.resolve()

    if not src.exists():
        raise SystemExit(f"Missing snapshot: {src}")

    d = json.loads(
        src.read_text(encoding="utf-8")
    )

    if d.get("project") != "VIRTUAL_FOOTBALL_AUTO":
        raise RuntimeError("Wrong project identity")

    if d.get("source") != (
        "SPORTYBET_BROWSER_PCUPCOMINGEVENTS"
    ):
        raise RuntimeError(
            f"Unsupported source: {d.get('source')}"
        )

    capture_ms = int(
        d["capturedAtEpochMs"]
    )

    capture_utc = str(
        d["capturedAtUTC"]
    )

    events = (
        d.get("canonicalEvents")
        or []
    )

    if not events:
        raise RuntimeError(
            "No canonical prematch events found"
        )

    seen = set()

    groups = defaultdict(list)

    total_quotes = 0

    for row in events:

        event = row.get("event")

        if not isinstance(event, dict):
            raise RuntimeError(
                "Missing raw event object"
            )

        event_id = str(
            event.get("eventId", "")
        )

        if not event_id:
            raise RuntimeError(
                "Missing eventId"
            )

        if event_id in seen:
            raise RuntimeError(
                f"Duplicate eventId: {event_id}"
            )

        seen.add(event_id)

        kickoff_ms = int(
            event["estimateStartTime"]
        )

        if not capture_ms < kickoff_ms:
            raise RuntimeError(
                f"{event_id}: capture is not "
                f"strictly before kickoff"
            )

        if int(event.get("status", -1)) != 0:
            raise RuntimeError(
                f"{event_id}: "
                f"status={event.get('status')}"
            )

        markets = (
            event.get("markets")
            or []
        )

        if len(markets) != 11:
            raise RuntimeError(
                f"{event_id}: expected 11 "
                f"markets, got {len(markets)}"
            )

        quote_count = sum(
            len(m.get("outcomes") or [])
            for m in markets
        )

        if quote_count != 23:
            raise RuntimeError(
                f"{event_id}: expected 23 "
                f"quotes, got {quote_count}"
            )

        total_quotes += quote_count

        one_x_two = [
            m
            for m in markets
            if str(m.get("id")) == "1"
        ]

        if (
            len(one_x_two) != 1
            or len(
                one_x_two[0].get(
                    "outcomes"
                ) or []
            ) != 3
        ):
            raise RuntimeError(
                f"{event_id}: "
                "invalid 1X2 structure"
            )

        lines = set()

        for market in markets:

            if str(
                market.get("id")
            ) != "18":
                continue

            specifier = str(
                market.get(
                    "specifier",
                    "",
                )
            )

            if specifier.startswith(
                "total="
            ):
                lines.add(
                    specifier.split(
                        "=",
                        1,
                    )[1]
                )

        if lines != TOTAL_LINES:
            raise RuntimeError(
                f"{event_id}: "
                f"totals ladder mismatch"
            )

        category = (
            event.get("sport", {})
            .get("category", {})
        )

        category_id = str(
            category.get("id", "")
        )

        category_name = str(
            category.get("name", "")
        )

        if category_id not in APPROVED:
            raise RuntimeError(
                f"{event_id}: "
                f"unapproved category "
                f"{category_id}"
            )

        if (
            APPROVED[category_id]
            != category_name
        ):
            raise RuntimeError(
                f"{event_id}: category "
                f"name mismatch"
            )

        groups[
            (category_id, category_name)
        ].append(event)

    tournaments = []

    for (
        category_id,
        category_name,
    ), block_events in sorted(
        groups.items(),
        key=lambda x: x[0][1],
    ):

        tournaments.append({
            "id": category_id,
            "name": category_name,

            # Required by the existing
            # live prematch importer.
            "categoryId":
                category_id,

            "categoryName":
                category_name,

            "events":
                block_events,
        })

    payload = {
        "bizCode": 10000,
        "message": "0#0",
        "data": {
            "totalNum": len(events),
            "tournaments": tournaments,
        },
    }

    payload_text = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    request_url = (
        "https://www.sportybet.com/"
        "api/ke/factsCenter/"
        "pcUpcomingEvents"
        "?sportId=sr%3Asport%3A202120001"
        "&marketId=1%2C18"
        "&pageSize=100"
        "&pageNum=1"
        "&option=1"
        "&timeline=2"
        f"&_t={capture_ms}"
    )

    har = {
        "log": {
            "version": "1.2",
            "creator": {
                "name":
                    "VIRTUAL_FOOTBALL_AUTO_"
                    "API_BRIDGE",
                "version": "1.0",
            },
            "entries": [
                {
                    "startedDateTime":
                        capture_utc,

                    "time": 0,

                    "request": {
                        "method": "GET",
                        "url": request_url,
                        "httpVersion":
                            "HTTP/2",
                        "headers": [],
                        "queryString": [],
                        "cookies": [],
                        "headersSize": -1,
                        "bodySize": 0,
                    },

                    "response": {
                        "status": 200,
                        "statusText": "OK",
                        "httpVersion":
                            "HTTP/2",
                        "headers": [
                            {
                                "name":
                                    "content-type",
                                "value":
                                    "application/json",
                            }
                        ],
                        "cookies": [],
                        "content": {
                            "size": len(
                                payload_text.encode(
                                    "utf-8"
                                )
                            ),
                            "mimeType":
                                "application/json",
                            "text":
                                payload_text,
                        },
                        "redirectURL": "",
                        "headersSize": -1,
                        "bodySize": len(
                            payload_text.encode(
                                "utf-8"
                            )
                        ),
                    },

                    "cache": {},

                    "timings": {
                        "send": 0,
                        "wait": 0,
                        "receive": 0,
                    },
                }
            ],
        }
    }

    out.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    out.write_text(
        json.dumps(
            har,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    min_kickoff = min(
        int(
            x["event"][
                "estimateStartTime"
            ]
        )
        for x in events
    )

    margin = (
        min_kickoff
        - capture_ms
    ) / 1000.0

    print("=" * 100)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BROWSER API PREMATCH CONVERTER"
    )
    print("=" * 100)

    print(
        f"Canonical events       : "
        f"{len(events)}"
    )

    print(
        f"Unique eventIds        : "
        f"{len(seen)}"
    )

    print(
        f"League groups          : "
        f"{len(groups)}"
    )

    print(
        f"Total quotes           : "
        f"{total_quotes}"
    )

    print(
        f"Capture UTC            : "
        f"{capture_utc}"
    )

    print(
        f"Earliest kickoff margin: "
        f"{margin:.1f} seconds"
    )

    print(
        f"Output                 : "
        f"{out}"
    )

    print(
        "SQLite writes          : 0"
    )

    print(
        "STATUS                 : "
        "BROWSER_API_CONVERSION_PASS"
    )

    print("=" * 100)


if __name__ == "__main__":
    main()
