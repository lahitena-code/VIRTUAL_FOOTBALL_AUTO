import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]

DB = ROOT / "database" / "virtual_football_auto.db"

SOURCE = Path(
    "/teamspace/studios/this_studio/VirtualAI/v2/"
    "raw_data/prematch/pc_events"
)

REPORT = (
    ROOT
    / "reports"
    / "legacy_prematch_evidence_audit_v2.json"
)

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"

APPROVED = {
    "sv:category:202120001": "England",
    "sv:category:202120002": "Spain",
    "sv:category:202120003": "Italy",
    "sv:category:202120004": "Germany",
    "sv:category:202120005": "France",
}

SUPPORTED_ENDPOINTS = {
    "/api/ke/factsCenter/pcEvents",
    "/api/ke/factsCenter/pcUpcomingEvents",
}

TOTAL_RE = re.compile(
    r"(?:^|[;,\s])total=([0-9]+(?:\.[0-9]+)?)",
    re.I,
)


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

        return dt.astimezone(timezone.utc)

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


def iso(dt):
    if dt is None:
        return None

    return (
        dt.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def norm_team(value):
    if not isinstance(value, str):
        return None

    return value.strip().upper()


def get_parent_blocks(payload, endpoint):
    if not isinstance(payload, dict):
        return []

    data = payload.get("data")

    if endpoint.endswith("/pcEvents"):
        if isinstance(data, list):
            return [
                row
                for row in data
                if isinstance(row, dict)
            ]

        return []

    if endpoint.endswith("/pcUpcomingEvents"):
        if not isinstance(data, dict):
            return []

        tournaments = data.get(
            "tournaments",
            [],
        )

        if isinstance(tournaments, list):
            return [
                row
                for row in tournaments
                if isinstance(row, dict)
            ]

    return []


def embedded_category_id(event):
    try:
        category = (
            event.get("sport", {})
            .get("category", {})
        )

        value = category.get("id")

        if isinstance(value, str):
            return value

    except Exception:
        pass

    return None


def valid_decimal_odds(outcomes):
    valid = []

    if not isinstance(outcomes, list):
        return valid

    for outcome in outcomes:
        if not isinstance(outcome, dict):
            continue

        try:
            odds = float(
                outcome.get("odds")
            )
        except Exception:
            continue

        if odds >= 1.0:
            valid.append(odds)

    return valid


def market_text(market):
    fields = []

    for key in (
        "name",
        "title",
        "marketGuide",
        "group",
        "desc",
    ):
        value = market.get(key)

        if isinstance(value, str):
            fields.append(value)

    return " ".join(fields).lower()


def classify_markets(event):
    markets = event.get(
        "markets",
        [],
    )

    if not isinstance(markets, list):
        markets = []

    has_1x2 = False
    total_lines = set()
    has_btts = False

    valid_market_count = 0
    valid_quote_count = 0

    inventory = []

    for market in markets:
        if not isinstance(market, dict):
            continue

        outcomes = market.get(
            "outcomes",
            [],
        )

        odds = valid_decimal_odds(
            outcomes
        )

        if odds:
            valid_market_count += 1
            valid_quote_count += len(odds)

        guide = str(
            market.get(
                "marketGuide",
                "",
            )
            or ""
        ).lower()

        text = market_text(
            market
        )

        specifier = str(
            market.get(
                "specifier",
                "",
            )
            or ""
        )

        # ----------------------------------------------
        # 1X2
        # ----------------------------------------------

        if (
            "which team will win the match"
            in guide
            and len(odds) >= 3
        ):
            has_1x2 = True

        # ----------------------------------------------
        # TOTALS
        # ----------------------------------------------

        match = TOTAL_RE.search(
            specifier
        )

        if match and len(odds) >= 2:
            total_lines.add(
                round(
                    float(match.group(1)),
                    2,
                )
            )

        # ----------------------------------------------
        # BTTS / BOTH TEAMS TO SCORE
        #
        # IMPORTANT:
        # no raw "gg"/"ng" substring search.
        # ----------------------------------------------

        if (
            "both teams to score" in text
            or "both team to score" in text
            or "both teams score" in text
            or re.search(
                r"\bbtts\b",
                text,
            )
        ):
            if len(odds) >= 2:
                has_btts = True

        inventory.append({
            "id":
                market.get("id"),

            "name":
                market.get("name"),

            "title":
                market.get("title"),

            "specifier":
                specifier or None,

            "guide":
                market.get(
                    "marketGuide"
                ),

            "outcome_count":
                len(outcomes)
                if isinstance(
                    outcomes,
                    list,
                )
                else 0,

            "valid_odds_count":
                len(odds),
        })

    core_totals = {
        1.5,
        2.5,
        3.5,
    }

    return {
        "market_count":
            len(markets),

        "valid_market_count":
            valid_market_count,

        "valid_quote_count":
            valid_quote_count,

        "has_1x2":
            has_1x2,

        "total_lines":
            sorted(total_lines),

        "has_o15":
            1.5 in total_lines,

        "has_o25":
            2.5 in total_lines,

        "has_o35":
            3.5 in total_lines,

        "has_core_totals":
            core_totals.issubset(
                total_lines
            ),

        "has_btts":
            has_btts,

        "core_market_complete":
            (
                has_1x2
                and core_totals.issubset(
                    total_lines
                )
            ),

        "full_similarity_complete":
            (
                has_1x2
                and core_totals.issubset(
                    total_lines
                )
                and has_btts
            ),

        "inventory":
            inventory,
    }


def load_result_identity(con):
    rows = con.execute(
        """
        SELECT
            f.event_id,
            f.league_key,
            f.kickoff_utc,
            ht.display_name,
            at.display_name

        FROM fixtures f

        JOIN teams ht
          ON ht.team_key=
             f.home_team_key

        JOIN teams at
          ON at.team_key=
             f.away_team_key

        JOIN verified_results vr
          ON vr.event_id=
             f.event_id

        WHERE
            f.origin=
                'HISTORICAL_RESULT_ONLY'
        """
    ).fetchall()

    return {
        row[0]: {
            "league_key":
                row[1],

            "kickoff_utc":
                row[2],

            "home":
                norm_team(row[3]),

            "away":
                norm_team(row[4]),
        }
        for row in rows
    }


def percentile(values, q):
    if not values:
        return None

    data = sorted(values)

    if len(data) == 1:
        return data[0]

    pos = (
        len(data) - 1
    ) * q

    lo = int(pos)
    hi = min(
        lo + 1,
        len(data) - 1,
    )

    frac = pos - lo

    return (
        data[lo] * (1 - frac)
        + data[hi] * frac
    )


def main():
    con = sqlite3.connect(DB)

    try:
        project = con.execute(
            """
            SELECT value
            FROM project_meta
            WHERE key='project_id'
            """
        ).fetchone()

        if (
            not project
            or project[0]
            != EXPECTED_PROJECT
        ):
            raise RuntimeError(
                "Wrong database project identity."
            )

        historical = load_result_identity(
            con
        )

        files = sorted(
            p
            for p in SOURCE.rglob("*.har")
            if p.is_file()
        )

        observations = []

        endpoints = Counter()
        category_counts = Counter()

        unsupported_entries = 0
        unreadable_files = []

        parent_child_mismatches = 0

        for path in files:
            try:
                har = json.loads(
                    path.read_text(
                        encoding="utf-8",
                        errors="replace",
                    )
                )
            except Exception as exc:
                unreadable_files.append(
                    {
                        "file":
                            path.name,
                        "error":
                            str(exc),
                    }
                )
                continue

            entries = (
                har.get("log", {})
                .get("entries", [])
            )

            for entry_index, entry in enumerate(
                entries,
                start=1,
            ):
                request = entry.get(
                    "request",
                    {},
                )

                response = entry.get(
                    "response",
                    {},
                )

                endpoint = urlparse(
                    request.get(
                        "url",
                        "",
                    )
                ).path

                endpoints[
                    endpoint
                ] += 1

                if (
                    endpoint
                    not in SUPPORTED_ENDPOINTS
                ):
                    unsupported_entries += 1
                    continue

                started = parse_iso(
                    entry.get(
                        "startedDateTime"
                    )
                )

                duration_ms = (
                    entry.get("time")
                )

                completed = None

                if started is not None:
                    try:
                        completed = (
                            started
                            + timedelta(
                                milliseconds=
                                    float(
                                        duration_ms
                                    )
                            )
                        )
                    except Exception:
                        completed = None

                content = response.get(
                    "content",
                    {},
                )

                text = content.get(
                    "text"
                )

                if not isinstance(
                    text,
                    str,
                ):
                    continue

                # These staged legacy HARs are JSON text
                # in the captures profiled so far.
                # If a future file is encoded differently,
                # reject rather than guess.
                if content.get(
                    "encoding"
                ) == "base64":
                    import base64

                    try:
                        text = (
                            base64.b64decode(
                                text
                            )
                            .decode(
                                "utf-8",
                                errors="replace",
                            )
                        )
                    except Exception:
                        continue

                try:
                    payload = json.loads(
                        text
                    )
                except Exception:
                    continue

                blocks = get_parent_blocks(
                    payload,
                    endpoint,
                )

                for block_index, block in enumerate(
                    blocks
                ):
                    category_id = block.get(
                        "categoryId"
                    )

                    category_name = block.get(
                        "categoryName"
                    )

                    if category_id not in APPROVED:
                        continue

                    events = block.get(
                        "events",
                        [],
                    )

                    if not isinstance(
                        events,
                        list,
                    ):
                        continue

                    for event_index, event in enumerate(
                        events
                    ):
                        if not isinstance(
                            event,
                            dict,
                        ):
                            continue

                        event_id = event.get(
                            "eventId"
                        )

                        if not isinstance(
                            event_id,
                            str,
                        ):
                            continue

                        embedded_category = (
                            embedded_category_id(
                                event
                            )
                        )

                        child_mismatch = (
                            embedded_category
                            is not None
                            and embedded_category
                            != category_id
                        )

                        if child_mismatch:
                            parent_child_mismatches += 1

                        kickoff = ms_to_dt(
                            event.get(
                                "estimateStartTime"
                            )
                        )

                        request_pre = (
                            started is not None
                            and kickoff is not None
                            and started < kickoff
                        )

                        response_pre = (
                            completed is not None
                            and kickoff is not None
                            and completed < kickoff
                        )

                        seconds_before = (
                            (
                                kickoff
                                - completed
                            ).total_seconds()
                            if response_pre
                            else None
                        )

                        market = classify_markets(
                            event
                        )

                        known = historical.get(
                            event_id
                        )

                        result_found = (
                            known is not None
                        )

                        league_match = (
                            result_found
                            and known[
                                "league_key"
                            ] == category_id
                        )

                        kickoff_iso = iso(
                            kickoff
                        )

                        kickoff_match = (
                            result_found
                            and kickoff_iso
                            == known[
                                "kickoff_utc"
                            ]
                        )

                        home = norm_team(
                            event.get(
                                "homeTeamName"
                            )
                        )

                        away = norm_team(
                            event.get(
                                "awayTeamName"
                            )
                        )

                        home_match = (
                            result_found
                            and home
                            == known["home"]
                        )

                        away_match = (
                            result_found
                            and away
                            == known["away"]
                        )

                        identity_exact = (
                            result_found
                            and league_match
                            and kickoff_match
                            and home_match
                            and away_match
                            and not child_mismatch
                        )

                        legacy_core_candidate = (
                            response_pre
                            and identity_exact
                            and market[
                                "core_market_complete"
                            ]
                        )

                        legacy_full_candidate = (
                            legacy_core_candidate
                            and market[
                                "has_btts"
                            ]
                        )

                        category_counts[
                            category_id
                        ] += 1

                        observations.append({
                            "file":
                                path.name,

                            "entry_index":
                                entry_index,

                            "block_index":
                                block_index,

                            "event_index":
                                event_index,

                            "endpoint":
                                endpoint,

                            "category_id":
                                category_id,

                            "category_name":
                                category_name,

                            "embedded_category_id":
                                embedded_category,

                            "category_consistent":
                                not child_mismatch,

                            "event_id":
                                event_id,

                            "home":
                                home,

                            "away":
                                away,

                            "request_started_utc":
                                iso(started),

                            "response_completed_utc":
                                iso(completed),

                            "kickoff_utc":
                                kickoff_iso,

                            "request_pre_kickoff":
                                request_pre,

                            "response_pre_kickoff":
                                response_pre,

                            "seconds_before_kickoff":
                                seconds_before,

                            "result_found":
                                result_found,

                            "league_match":
                                league_match,

                            "kickoff_match":
                                kickoff_match,

                            "home_match":
                                home_match,

                            "away_match":
                                away_match,

                            "identity_exact":
                                identity_exact,

                            "markets":
                                market,

                            "legacy_core_candidate":
                                legacy_core_candidate,

                            "legacy_full_candidate":
                                legacy_full_candidate,
                        })

        unique_events = {
            row["event_id"]
            for row in observations
        }

        temporal_obs = [
            row
            for row in observations
            if row[
                "response_pre_kickoff"
            ]
        ]

        exact_obs = [
            row
            for row in observations
            if row["identity_exact"]
        ]

        core_obs = [
            row
            for row in observations
            if row[
                "legacy_core_candidate"
            ]
        ]

        full_obs = [
            row
            for row in observations
            if row[
                "legacy_full_candidate"
            ]
        ]

        core_events = {
            row["event_id"]
            for row in core_obs
        }

        full_events = {
            row["event_id"]
            for row in full_obs
        }

        result_events = {
            row["event_id"]
            for row in observations
            if row["result_found"]
        }

        exact_events = {
            row["event_id"]
            for row in exact_obs
        }

        one_x_two_events = {
            row["event_id"]
            for row in observations
            if row[
                "markets"
            ]["has_1x2"]
        }

        o15_events = {
            row["event_id"]
            for row in observations
            if row[
                "markets"
            ]["has_o15"]
        }

        o25_events = {
            row["event_id"]
            for row in observations
            if row[
                "markets"
            ]["has_o25"]
        }

        o35_events = {
            row["event_id"]
            for row in observations
            if row[
                "markets"
            ]["has_o35"]
        }

        btts_events = {
            row["event_id"]
            for row in observations
            if row[
                "markets"
            ]["has_btts"]
        }

        margins = [
            row[
                "seconds_before_kickoff"
            ]
            for row in temporal_obs
            if row[
                "seconds_before_kickoff"
            ] is not None
        ]

        by_league = defaultdict(
            lambda: {
                "observations": 0,
                "unique_events": set(),
                "temporal_events": set(),
                "exact_events": set(),
                "core_events": set(),
                "full_events": set(),
            }
        )

        for row in observations:
            bucket = by_league[
                row["category_id"]
            ]

            bucket[
                "observations"
            ] += 1

            bucket[
                "unique_events"
            ].add(
                row["event_id"]
            )

            if row[
                "response_pre_kickoff"
            ]:
                bucket[
                    "temporal_events"
                ].add(
                    row["event_id"]
                )

            if row[
                "identity_exact"
            ]:
                bucket[
                    "exact_events"
                ].add(
                    row["event_id"]
                )

            if row[
                "legacy_core_candidate"
            ]:
                bucket[
                    "core_events"
                ].add(
                    row["event_id"]
                )

            if row[
                "legacy_full_candidate"
            ]:
                bucket[
                    "full_events"
                ].add(
                    row["event_id"]
                )

        print("=" * 100)
        print(
            "VIRTUAL_FOOTBALL_AUTO — "
            "LEGACY PREMATCH EVIDENCE AUDIT V2"
        )
        print("=" * 100)

        print(
            f"HAR files                         : "
            f"{len(files)}"
        )

        print(
            f"Approved event observations       : "
            f"{len(observations)}"
        )

        print(
            f"Unique approved events            : "
            f"{len(unique_events)}"
        )

        print(
            f"Response-complete pre-kickoff obs : "
            f"{len(temporal_obs)}"
        )

        print(
            f"Events found in result corpus     : "
            f"{len(result_events)}"
        )

        print(
            f"Exact result identity events      : "
            f"{len(exact_events)}"
        )

        print(
            f"Parent/child category mismatches  : "
            f"{parent_child_mismatches}"
        )

        print()
        print("MARKET COVERAGE")
        print("-" * 100)

        print(
            f"Events with 1X2                   : "
            f"{len(one_x_two_events)}"
        )

        print(
            f"Events with O/U 1.5               : "
            f"{len(o15_events)}"
        )

        print(
            f"Events with O/U 2.5               : "
            f"{len(o25_events)}"
        )

        print(
            f"Events with O/U 3.5               : "
            f"{len(o35_events)}"
        )

        print(
            f"Events with semantic BTTS         : "
            f"{len(btts_events)}"
        )

        print()
        print("LEGACY TRAINING CANDIDATES")
        print("-" * 100)

        print(
            "CORE = pre-kickoff response + exact result identity "
            "+ 1X2 + O/U 1.5/2.5/3.5"
        )

        print(
            "FULL = CORE + semantic BTTS/GG-NG"
        )

        print()

        print(
            f"CORE candidate observations       : "
            f"{len(core_obs)}"
        )

        print(
            f"CORE candidate unique events      : "
            f"{len(core_events)}"
        )

        print(
            f"FULL candidate observations       : "
            f"{len(full_obs)}"
        )

        print(
            f"FULL candidate unique events      : "
            f"{len(full_events)}"
        )

        print()
        print("BY LEAGUE")
        print("-" * 100)

        for key in sorted(
            by_league
        ):
            b = by_league[key]

            print(
                f"{key:<28} "
                f"{APPROVED[key]:<10} "
                f"obs={b['observations']:<5} "
                f"events={len(b['unique_events']):<5} "
                f"pre={len(b['temporal_events']):<5} "
                f"exact={len(b['exact_events']):<5} "
                f"core={len(b['core_events']):<5} "
                f"full={len(b['full_events'])}"
            )

        print()
        print("CAPTURE MARGIN — RESPONSE COMPLETION TO KICKOFF")
        print("-" * 100)

        if margins:
            print(
                f"Minimum seconds : "
                f"{min(margins):.3f}"
            )

            print(
                f"P10 seconds     : "
                f"{percentile(margins, 0.10):.3f}"
            )

            print(
                f"Median seconds  : "
                f"{median(margins):.3f}"
            )

            print(
                f"P90 seconds     : "
                f"{percentile(margins, 0.90):.3f}"
            )

            print(
                f"Maximum seconds : "
                f"{max(margins):.3f}"
            )

        else:
            print("No proven prematch margins.")

        report = {
            "project_id":
                EXPECTED_PROJECT,

            "source_directory":
                str(SOURCE),

            "har_files":
                len(files),

            "approved_observations":
                len(observations),

            "unique_approved_events":
                len(unique_events),

            "response_complete_pre_kickoff_observations":
                len(temporal_obs),

            "result_corpus_events":
                len(result_events),

            "exact_identity_events":
                len(exact_events),

            "parent_child_category_mismatches":
                parent_child_mismatches,

            "market_coverage": {
                "1x2_events":
                    len(one_x_two_events),

                "o15_events":
                    len(o15_events),

                "o25_events":
                    len(o25_events),

                "o35_events":
                    len(o35_events),

                "btts_events":
                    len(btts_events),
            },

            "legacy_candidates": {
                "core_observations":
                    len(core_obs),

                "core_unique_events":
                    len(core_events),

                "full_observations":
                    len(full_obs),

                "full_unique_events":
                    len(full_events),
            },

            "observations":
                observations,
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
        print("=" * 100)
        print("SAFETY")
        print("=" * 100)

        print("Old SQLite database used : NO")
        print("Old code imported        : NO")
        print("New SQLite writes        : 0")
        print("Prematch freezes created : 0")
        print("Market quotes created    : 0")
        print(f"Report                   : {REPORT}")
        print("STATUS                   : AUDIT_COMPLETE")
        print("=" * 100)

    finally:
        con.close()


if __name__ == "__main__":
    main()
