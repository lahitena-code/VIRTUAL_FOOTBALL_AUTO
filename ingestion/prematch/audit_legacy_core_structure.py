import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]

REPORT_IN = (
    ROOT
    / "reports"
    / "legacy_prematch_evidence_audit_v2.json"
)

REPORT_OUT = (
    ROOT
    / "reports"
    / "legacy_core_structure_audit.json"
)

TOTAL_RE = re.compile(
    r"(?:^|[;,\s])total=([0-9]+(?:\.[0-9]+)?)",
    re.I,
)


def market_text(market):
    parts = []

    for key in (
        "id",
        "name",
        "title",
        "desc",
        "group",
        "marketGuide",
        "specifier",
    ):
        value = market.get(key)

        if value is not None:
            parts.append(str(value))

    return " | ".join(parts)


def outcome_summary(outcome):
    if not isinstance(outcome, dict):
        return None

    return {
        "id": outcome.get("id"),
        "name": outcome.get("name"),
        "desc": outcome.get("desc"),
        "odds": outcome.get("odds"),
        "probability": outcome.get("probability"),
        "voidProbability": outcome.get("voidProbability"),
        "isActive": outcome.get("isActive"),
    }


def load_raw_event(observation):
    source_dir = Path(
        "/teamspace/studios/this_studio/"
        "VirtualAI/v2/raw_data/prematch/pc_events"
    )

    path = source_dir / observation["file"]

    har = json.loads(
        path.read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    entry = (
        har["log"]["entries"][
            observation["entry_index"] - 1
        ]
    )

    content = entry[
        "response"
    ]["content"]

    text = content.get("text")

    if content.get("encoding") == "base64":
        import base64

        text = (
            base64.b64decode(text)
            .decode(
                "utf-8",
                errors="replace",
            )
        )

    payload = json.loads(text)

    endpoint = observation["endpoint"]

    if endpoint.endswith("/pcEvents"):
        blocks = payload["data"]

    elif endpoint.endswith(
        "/pcUpcomingEvents"
    ):
        blocks = payload[
            "data"
        ]["tournaments"]

    else:
        raise RuntimeError(
            f"Unsupported endpoint: {endpoint}"
        )

    block = blocks[
        observation["block_index"]
    ]

    event = block[
        "events"
    ][
        observation["event_index"]
    ]

    if (
        event.get("eventId")
        != observation["event_id"]
    ):
        raise RuntimeError(
            "Raw event lookup identity mismatch."
        )

    return event


def main():
    audit = json.loads(
        REPORT_IN.read_text(
            encoding="utf-8"
        )
    )

    candidates = [
        row
        for row in audit[
            "observations"
        ]
        if row[
            "legacy_core_candidate"
        ]
    ]

    if not candidates:
        raise RuntimeError(
            "No CORE candidates found."
        )

    by_event = defaultdict(list)

    for row in candidates:
        by_event[
            row["event_id"]
        ].append(row)

    capture_count_distribution = Counter(
        len(rows)
        for rows in by_event.values()
    )

    margins = defaultdict(list)

    for event_id, rows in by_event.items():
        for row in rows:
            margins[event_id].append(
                row[
                    "seconds_before_kickoff"
                ]
            )

    # --------------------------------------------------------
    # DETERMINE A CANONICAL LEGACY SNAPSHOT POLICY
    #
    # For supervised historical similarity:
    # use the latest response-complete capture still before
    # kickoff. Preserve all others as raw observations later.
    # --------------------------------------------------------

    canonical = {}

    for event_id, rows in by_event.items():
        canonical[event_id] = min(
            rows,
            key=lambda r: (
                r[
                    "seconds_before_kickoff"
                ],
                r["file"],
                r["entry_index"],
            ),
        )

    # --------------------------------------------------------
    # READ MARKET/OUTCOME SEMANTICS FROM RAW HAR
    # --------------------------------------------------------

    market_signatures = Counter()
    outcome_signatures = Counter()

    one_x_two_samples = []
    total_samples = []

    canonical_market_counts = []

    malformed = []

    for event_id in sorted(canonical):
        obs = canonical[event_id]

        event = load_raw_event(obs)

        markets = event.get(
            "markets",
            []
        )

        canonical_market_counts.append(
            len(markets)
        )

        found_1x2 = False

        totals_found = set()

        for market in markets:
            if not isinstance(
                market,
                dict,
            ):
                continue

            outcomes = market.get(
                "outcomes",
                [],
            )

            text = market_text(
                market
            )

            market_signatures[
                text
            ] += 1

            signature = tuple(
                (
                    str(
                        out.get("id")
                    ),
                    str(
                        out.get("name")
                    ),
                    str(
                        out.get("desc")
                    ),
                )
                for out in outcomes
                if isinstance(
                    out,
                    dict,
                )
            )

            outcome_signatures[
                signature
            ] += 1

            guide = str(
                market.get(
                    "marketGuide",
                    "",
                )
            ).lower()

            if (
                "which team will win the match"
                in guide
            ):
                found_1x2 = True

                if len(
                    one_x_two_samples
                ) < 15:
                    one_x_two_samples.append({
                        "event_id":
                            event_id,

                        "home":
                            event.get(
                                "homeTeamName"
                            ),

                        "away":
                            event.get(
                                "awayTeamName"
                            ),

                        "market": {
                            "id":
                                market.get("id"),

                            "name":
                                market.get(
                                    "name"
                                ),

                            "title":
                                market.get(
                                    "title"
                                ),

                            "desc":
                                market.get(
                                    "desc"
                                ),

                            "group":
                                market.get(
                                    "group"
                                ),

                            "specifier":
                                market.get(
                                    "specifier"
                                ),
                        },

                        "outcomes": [
                            outcome_summary(x)
                            for x in outcomes
                        ],
                    })

            match = TOTAL_RE.search(
                str(
                    market.get(
                        "specifier",
                        "",
                    )
                )
            )

            if match:
                line = float(
                    match.group(1)
                )

                totals_found.add(
                    line
                )

                if (
                    line in {
                        1.5,
                        2.5,
                        3.5,
                    }
                    and
                    len(total_samples)
                    < 30
                ):
                    total_samples.append({
                        "event_id":
                            event_id,

                        "line":
                            line,

                        "market": {
                            "id":
                                market.get("id"),

                            "name":
                                market.get(
                                    "name"
                                ),

                            "title":
                                market.get(
                                    "title"
                                ),

                            "desc":
                                market.get(
                                    "desc"
                                ),

                            "group":
                                market.get(
                                    "group"
                                ),

                            "specifier":
                                market.get(
                                    "specifier"
                                ),
                        },

                        "outcomes": [
                            outcome_summary(x)
                            for x in outcomes
                        ],
                    })

        if not found_1x2:
            malformed.append(
                (
                    event_id,
                    "MISSING_1X2",
                )
            )

        for line in (
            1.5,
            2.5,
            3.5,
        ):
            if line not in totals_found:
                malformed.append(
                    (
                        event_id,
                        f"MISSING_TOTAL_{line}",
                    )
                )

    print("=" * 104)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "LEGACY CORE STRUCTURE AUDIT"
    )
    print("=" * 104)

    print(
        f"CORE observations           : "
        f"{len(candidates)}"
    )

    print(
        f"Unique CORE events          : "
        f"{len(by_event)}"
    )

    print(
        f"Canonical legacy snapshots  : "
        f"{len(canonical)}"
    )

    print(
        f"Malformed canonical events  : "
        f"{len(malformed)}"
    )

    print()
    print("CAPTURE COUNT PER EVENT")
    print("-" * 104)

    for count, events in sorted(
        capture_count_distribution.items()
    ):
        print(
            f"{count:2} capture(s) : "
            f"{events:5} events"
        )

    multi = sum(
        count
        for captures, count
        in capture_count_distribution.items()
        if captures > 1
    )

    print()
    print(
        f"Events with >1 capture      : "
        f"{multi}"
    )

    print()
    print("CANONICAL SNAPSHOT POLICY")
    print("-" * 104)

    print(
        "Policy : LATEST_RESPONSE_COMPLETE_BEFORE_KICKOFF"
    )

    canonical_margins = [
        row[
            "seconds_before_kickoff"
        ]
        for row in canonical.values()
    ]

    print(
        f"Minimum margin seconds      : "
        f"{min(canonical_margins):.3f}"
    )

    print(
        f"Median margin seconds       : "
        f"{median(canonical_margins):.3f}"
    )

    print(
        f"Maximum margin seconds      : "
        f"{max(canonical_margins):.3f}"
    )

    print()
    print("MARKET COUNT PER CANONICAL EVENT")
    print("-" * 104)

    market_count_dist = Counter(
        canonical_market_counts
    )

    for count, events in sorted(
        market_count_dist.items()
    ):
        print(
            f"{count:2} markets : "
            f"{events:5} events"
        )

    print()
    print("1X2 RAW SEMANTIC SAMPLES")
    print("-" * 104)

    for sample in one_x_two_samples[:8]:
        print(
            f"{sample['event_id']} "
            f"| {sample['home']} - "
            f"{sample['away']}"
        )

        print(
            "  market:",
            json.dumps(
                sample["market"],
                ensure_ascii=False,
            )
        )

        for index, outcome in enumerate(
            sample["outcomes"]
        ):
            print(
                f"  outcome[{index}]: "
                f"{json.dumps(outcome, ensure_ascii=False)}"
            )

    print()
    print("TOTALS RAW SEMANTIC SAMPLES")
    print("-" * 104)

    shown = 0

    for sample in total_samples:
        if shown >= 12:
            break

        print(
            f"{sample['event_id']} "
            f"| line={sample['line']}"
        )

        print(
            "  market:",
            json.dumps(
                sample["market"],
                ensure_ascii=False,
            )
        )

        for index, outcome in enumerate(
            sample["outcomes"]
        ):
            print(
                f"  outcome[{index}]: "
                f"{json.dumps(outcome, ensure_ascii=False)}"
            )

        shown += 1

    report = {
        "project_id":
            "VIRTUAL_FOOTBALL_AUTO",

        "core_observations":
            len(candidates),

        "unique_core_events":
            len(by_event),

        "capture_count_distribution": {
            str(k): v
            for k, v in sorted(
                capture_count_distribution.items()
            )
        },

        "canonical_policy":
            "LATEST_RESPONSE_COMPLETE_BEFORE_KICKOFF",

        "canonical_snapshots":
            canonical,

        "canonical_margin_seconds": {
            "min":
                min(canonical_margins),

            "median":
                median(canonical_margins),

            "max":
                max(canonical_margins),
        },

        "market_count_distribution": {
            str(k): v
            for k, v in sorted(
                market_count_dist.items()
            )
        },

        "malformed":
            malformed,

        "one_x_two_samples":
            one_x_two_samples,

        "total_samples":
            total_samples,

        "market_signature_counts": [
            {
                "signature": sig,
                "count": count,
            }
            for sig, count
            in market_signatures.most_common()
        ],

        "outcome_signature_counts": [
            {
                "signature": [
                    list(x)
                    for x in sig
                ],
                "count": count,
            }
            for sig, count
            in outcome_signatures.most_common()
        ],
    }

    REPORT_OUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print()
    print("=" * 104)
    print("SAFETY")
    print("=" * 104)

    print("SQLite writes              : 0")
    print("Prematch freezes created   : 0")
    print("Market quotes created      : 0")
    print(
        f"Report                     : "
        f"{REPORT_OUT}"
    )

    if malformed:
        print(
            "STATUS                     : "
            "REVIEW_REQUIRED"
        )
    else:
        print(
            "STATUS                     : PASS"
        )

    print("=" * 104)


if __name__ == "__main__":
    main()
