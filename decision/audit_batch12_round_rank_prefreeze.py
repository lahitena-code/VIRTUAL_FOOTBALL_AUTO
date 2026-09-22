from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "database" / "virtual_football_auto.db"
HAR = ROOT / "raw_data" / "prematch_har" / "v12.har"

OUT = (
    ROOT /
    "reports" /
    "batch12_round_rank_frozen_cohort_v1.json"
)

SOURCE_FILE = "v12.har"
SHADOW_POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"

CONTINUATION_CODE = "O25_RANK2_PHASE2_PROSPECTIVE_V1"
COHORT_CODE = "BATCH12_ROUND_RANK_COHORT_V1"


def canonical_json(x):
    return json.dumps(
        x,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_text(x):
    return hashlib.sha256(
        x.encode("utf-8")
    ).hexdigest()


# ------------------------------------------------------------
# Recover eventId -> short SportyBet gameId from v12.har
# ------------------------------------------------------------

har = json.loads(
    HAR.read_text(
        encoding="utf-8",
        errors="replace",
    )
)

game_ids = {}


def walk(obj):
    if isinstance(obj, dict):

        eid = obj.get("eventId")
        gid = obj.get("gameId")

        if (
            eid is not None
            and gid is not None
        ):
            game_ids[
                str(eid)
            ] = str(gid)

        for v in obj.values():
            walk(v)

    elif isinstance(obj, list):

        for v in obj:
            walk(v)


for entry in har.get(
    "log",
    {},
).get(
    "entries",
    [],
):

    content = (
        entry.get("response", {})
        .get("content", {})
    )

    text = content.get("text")

    if not isinstance(text, str):
        continue

    if content.get("encoding") == "base64":
        try:
            text = base64.b64decode(
                text
            ).decode(
                "utf-8",
                errors="replace",
            )
        except Exception:
            continue

    try:
        payload = json.loads(text)
    except Exception:
        continue

    walk(payload)


con = sqlite3.connect(DB)

try:
    con.execute("PRAGMA foreign_keys=ON")

    # --------------------------------------------------------
    # Verify frozen Phase-2 protocol BEFORE BATCH12.
    # Audit ID 560 is the formal Phase-2 preregistration.
    # --------------------------------------------------------

    EXPECTED_PHASE2_AUDIT_ID = 560

    EXPECTED_PHASE2_SHA256 = (
        "4a2abc6d25393f3150c5e795571196914"
        "e497304b826095ce26ccbbfb6377064"
    )

    protocol_rows = con.execute(
        """
        SELECT
            audit_id,
            details_json

        FROM audit_log

        WHERE component='research.protocol'
          AND code=?
        """,
        (CONTINUATION_CODE,),
    ).fetchall()

    if len(protocol_rows) != 1:
        raise RuntimeError(
            "Expected exactly one Phase-2 protocol, "
            f"got {len(protocol_rows)}"
        )

    protocol_audit_id = int(
        protocol_rows[0][0]
    )

    if protocol_audit_id != EXPECTED_PHASE2_AUDIT_ID:
        raise RuntimeError(
            "Phase-2 protocol audit ID mismatch: "
            f"{protocol_audit_id}"
        )

    continuation = json.loads(
        protocol_rows[0][1]
    )

    if (
        continuation.get("version")
        != CONTINUATION_CODE
    ):
        raise RuntimeError(
            "Phase-2 protocol version mismatch."
        )

    if (
        continuation.get("phase")
        != "PHASE_2_PROSPECTIVE_VALIDATION"
    ):
        raise RuntimeError(
            "Phase-2 identity mismatch."
        )

    if (
        continuation.get("starts_with")
        != "BATCH12"
    ):
        raise RuntimeError(
            "Phase-2 does not start with BATCH12."
        )

    if (
        continuation.get("frozen_before_batch12")
        is not True
    ):
        raise RuntimeError(
            "Phase-2 was not marked frozen before BATCH12."
        )

    stored_protocol_sha = continuation.get(
        "protocol_sha256"
    )

    if stored_protocol_sha != EXPECTED_PHASE2_SHA256:
        raise RuntimeError(
            "Phase-2 protocol SHA mismatch."
        )

    # Independently recompute the preregistered SHA.
    protocol_base = {
        k: v
        for k, v in continuation.items()
        if k != "protocol_sha256"
    }

    recomputed_protocol_sha = sha256_text(
        canonical_json(
            protocol_base
        )
    )

    if (
        recomputed_protocol_sha
        != stored_protocol_sha
    ):
        raise RuntimeError(
            "Phase-2 protocol content hash failed."
        )

    main_rule = continuation.get(
        "main_rule",
        {},
    )

    if main_rule.get("market") != "O2.5":
        raise RuntimeError(
            "Phase-2 MAIN market changed."
        )

    if main_rule.get("side") != "OVER":
        raise RuntimeError(
            "Phase-2 MAIN side changed."
        )

    if main_rule.get("round_rank") != 2:
        raise RuntimeError(
            "Phase-2 MAIN Rank #2 rule changed."
        )

    if (
        main_rule.get("rank_metric")
        != "SPORTYBET_O2.5_SOURCE_PROBABILITY"
    ):
        raise RuntimeError(
            "Phase-2 MAIN ranking metric changed."
        )

    if (
        main_rule.get("rank_direction")
        != "DESCENDING"
    ):
        raise RuntimeError(
            "Phase-2 MAIN ranking direction changed."
        )

    control_rule = continuation.get(
        "control_rule",
        {},
    )

    if control_rule.get("market") != "O2.5":
        raise RuntimeError(
            "Phase-2 CONTROL market changed."
        )

    if control_rule.get("side") != "OVER":
        raise RuntimeError(
            "Phase-2 CONTROL side changed."
        )

    if control_rule.get("round_rank") != 1:
        raise RuntimeError(
            "Phase-2 CONTROL Rank #1 rule changed."
        )

    eligibility = continuation.get(
        "round_eligibility",
        {},
    )

    if eligibility.get(
        "minimum_round_size"
    ) != 9:
        raise RuntimeError(
            "Phase-2 minimum round size changed."
        )

    if eligibility.get(
        "official_selection_requires_strict_shadow"
    ) is not True:
        raise RuntimeError(
            "Strict-shadow requirement changed."
        )

    if eligibility.get(
        "prematch_capture_must_precede_kickoff"
    ) is not True:
        raise RuntimeError(
            "Prematch timing requirement changed."
        )

    filters = continuation.get(
        "selection_filters",
        {},
    )

    if filters.get("league_filter") is not None:
        raise RuntimeError(
            "Unexpected Phase-2 league filter."
        )

    if filters.get("odds_threshold") is not None:
        raise RuntimeError(
            "Unexpected Phase-2 odds threshold."
        )

    if filters.get(
        "source_probability_threshold"
    ) is not None:
        raise RuntimeError(
            "Unexpected Phase-2 probability threshold."
        )

    if filters.get("team_filter") is not None:
        raise RuntimeError(
            "Unexpected Phase-2 team filter."
        )

    if filters.get("manual_exclusions") is not False:
        raise RuntimeError(
            "Manual exclusions unexpectedly enabled."
        )

    if (
        filters.get("posthoc_odds_band_filter")
        is not False
    ):
        raise RuntimeError(
            "Post-hoc odds filter unexpectedly enabled."
        )

    if (
        filters.get("posthoc_league_filter")
        is not False
    ):
        raise RuntimeError(
            "Post-hoc league filter unexpectedly enabled."
        )

    interim = continuation.get(
        "interim_policy",
        {},
    )

    forbidden_changes = [
        "rule_changes_allowed",
        "threshold_tuning_allowed",
        "league_exclusions_allowed",
        "odds_filters_allowed",
        "rank_switch_allowed",
        "manual_selection_allowed",
        "production_promotion_allowed",
    ]

    for key in forbidden_changes:
        if interim.get(key) is not False:
            raise RuntimeError(
                f"Phase-2 interim policy changed: {key}"
            )

    target = continuation.get(
        "target",
        {},
    )

    if target.get(
        "minimum_additional_main_selections"
    ) != 50:
        raise RuntimeError(
            "Phase-2 sample target changed."
        )

    # Keep compatibility with the inherited cohort/report code.
    continuation_sha = stored_protocol_sha


    # --------------------------------------------------------
    # All captured B12 events.
    # --------------------------------------------------------

    captured = con.execute(
        """
        SELECT
            pf.event_id,
            pf.freeze_id,
            f.league_key,
            vl.league_name,
            f.kickoff_utc

        FROM prematch_freezes pf

        JOIN import_batches ib
          ON ib.batch_id =
             pf.source_batch_id

        JOIN fixtures f
          ON f.event_id =
             pf.event_id

        JOIN virtual_leagues vl
          ON vl.league_key =
             f.league_key

        WHERE ib.source_filename=?

        ORDER BY
            f.kickoff_utc,
            f.league_key,
            pf.event_id
        """,
        (SOURCE_FILE,),
    ).fetchall()

    if len(captured) != 60:
        raise RuntimeError(
            f"Expected 57 B7 captures, got {len(captured)}"
        )


    # --------------------------------------------------------
    # Exact immutable strict B7 shadows.
    # --------------------------------------------------------

    strict_rows = con.execute(
        """
        SELECT
            a.event_id,
            a.details_json

        FROM audit_log a

        JOIN prematch_freezes pf
          ON pf.freeze_id =
             json_extract(
                 a.details_json,
                 '$.freeze_id'
             )

        JOIN import_batches ib
          ON ib.batch_id =
             pf.source_batch_id

        WHERE
            a.component='decision.shadow'
            AND a.code=?
            AND ib.source_filename=?

        ORDER BY
            json_extract(
                a.details_json,
                '$.kickoff_utc'
            ),
            a.event_id
        """,
        (
            SHADOW_POLICY,
            SOURCE_FILE,
        ),
    ).fetchall()

    if len(strict_rows) != 60:
        raise RuntimeError(
            f"Expected 47 strict B7 shadows, got {len(strict_rows)}"
        )

    strict_ids = {
        str(event_id)
        for event_id, _ in strict_rows
    }


    # --------------------------------------------------------
    # O2.5 source probability + genuine displayed odds.
    # --------------------------------------------------------

    qrows = con.execute(
        """
        SELECT
            pf.event_id,
            mq.source_probability,
            mq.odds_decimal

        FROM prematch_freezes pf

        JOIN import_batches ib
          ON ib.batch_id =
             pf.source_batch_id

        JOIN market_quotes mq
          ON mq.freeze_id =
             pf.freeze_id

        WHERE
            ib.source_filename=?
            AND mq.market_code='TOTALS'
            AND ABS(mq.line_value - 2.5) < 0.000001
            AND mq.outcome_code='OVER'
        """,
        (SOURCE_FILE,),
    ).fetchall()

    if len(qrows) != 60:
        raise RuntimeError(
            f"Expected 60 O2.5 OVER quotes, got {len(qrows)}"
        )

    o25 = {
        str(event_id): {
            "source_probability":
                float(prob),

            "odds_decimal":
                float(odds),
        }
        for event_id, prob, odds in qrows
    }


    # --------------------------------------------------------
    # Reconstruct ORIGINAL captured rounds.
    #
    # Important:
    # rank is calculated across all captured members of the
    # round, not only strict survivors.
    # --------------------------------------------------------

    groups = defaultdict(list)

    for (
        event_id,
        freeze_id,
        league_key,
        league_name,
        kickoff_utc,
    ) in captured:

        groups[
            (
                league_key,
                league_name,
                kickoff_utc,
            )
        ].append({
            "event_id":
                str(event_id),

            "freeze_id":
                freeze_id,

            "strict":
                str(event_id) in strict_ids,
        })


    event_geometry = {}

    for (
        league_key,
        league_name,
        kickoff_utc,
    ), vals in groups.items():

        round_size = len(vals)

        round_eligible = (
            round_size >= 9
        )

        probs = [
            o25[
                x["event_id"]
            ][
                "source_probability"
            ]
            for x in vals
        ]

        for x in vals:

            event_id = x["event_id"]

            p = o25[
                event_id
            ][
                "source_probability"
            ]

            rank = (
                1
                +
                sum(
                    other > p
                    for other in probs
                )
            )

            event_geometry[
                event_id
            ] = {
                "league_key":
                    league_key,

                "league_name":
                    league_name,

                "kickoff_utc":
                    kickoff_utc,

                "round_size":
                    round_size,

                "round_eligible":
                    round_eligible,

                "o25_source_probability":
                    p,

                "o25_odds_decimal":
                    o25[
                        event_id
                    ][
                        "odds_decimal"
                    ],

                "o25_round_rank":
                    rank,
            }


    # --------------------------------------------------------
    # Freeze ALL strict B7 events.
    # Main/control flags are purely mechanical.
    # --------------------------------------------------------

    cohort = []

    for event_id, raw in strict_rows:

        event_id = str(event_id)

        d = json.loads(raw)

        g = event_geometry.get(
            event_id
        )

        if g is None:
            raise RuntimeError(
                f"Missing round geometry for {event_id}"
            )

        game_id = game_ids.get(
            event_id
        )

        if game_id is None:
            raise RuntimeError(
                f"Missing short gameId for {event_id}"
            )

        main = (
            g["round_eligible"]
            and
            g["o25_round_rank"] == 2
        )

        control = (
            g["round_eligible"]
            and
            g["o25_round_rank"] == 1
        )

        cohort.append({
            "event_id":
                event_id,

            "game_id":
                game_id,

            "freeze_id":
                d["freeze_id"],

            "kickoff_utc":
                d["kickoff_utc"],

            "home":
                d["home"],

            "away":
                d["away"],

            "league_key":
                g["league_key"],

            "league_name":
                g["league_name"],

            "round_size":
                g["round_size"],

            "round_eligible":
                g["round_eligible"],

            "o25_source_probability":
                g["o25_source_probability"],

            "o25_odds_decimal":
                g["o25_odds_decimal"],

            "o25_round_rank":
                g["o25_round_rank"],

            "main_rank2":
                main,

            "control_rank1":
                control,
        })


    if len(cohort) != 60:
        raise RuntimeError(
            f"Expected 60 cohort events, got {len(cohort)}"
        )

    main = [
        x
        for x in cohort
        if x["main_rank2"]
    ]

    control = [
        x
        for x in cohort
        if x["control_rank1"]
    ]

    if False:
        raise RuntimeError(
            f"B10 MAIN count discovered dynamically, got {len(main)}"
        )

    if False:
        raise RuntimeError(
            f"B10 CONTROL count discovered dynamically, got {len(control)}"
        )



    # ========================================================
    # BATCH12 READ-ONLY PRE-FREEZE AUDIT
    # ========================================================

    from collections import Counter

    size_dist = Counter(
        len(vals)
        for vals in groups.values()
    )

    eligible_groups = [
        (
            league_key,
            league_name,
            kickoff_utc,
            vals,
        )
        for (
            league_key,
            league_name,
            kickoff_utc,
        ), vals in groups.items()
        if len(vals) >= 9
    ]

    print("=" * 124)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH12 ROUND-RANK PRE-FREEZE AUDIT"
    )
    print("=" * 124)

    print(
        f"Captured Batch12 events     : {len(captured)}"
    )
    print(
        f"Strict Batch12 events       : {len(cohort)}"
    )
    print(
        f"Non-strict Batch12 events   : "
        f"{len(captured) - len(cohort)}"
    )
    print(
        f"Round groups                : {len(groups)}"
    )
    print(
        f"Group size distribution     : "
        f"{dict(sorted(size_dist.items()))}"
    )
    print(
        f"Eligible rounds N>=9        : "
        f"{len(eligible_groups)}"
    )
    print(
        f"Strict MAIN Rank #2         : {len(main)}"
    )
    print(
        f"Strict CONTROL Rank #1      : {len(control)}"
    )

    print()
    print(
        "ROUND STRUCTURE"
    )
    print("-" * 124)

    for (
        league_key,
        league_name,
        kickoff_utc,
    ), vals in sorted(
        groups.items(),
        key=lambda z: (
            z[0][2],
            z[0][1],
        ),
    ):

        n = len(vals)

        strict_n = sum(
            1
            for x in vals
            if x["strict"]
        )

        print(
            f"{league_name:<10} "
            f"{kickoff_utc:<22} "
            f"N={n:<2} "
            f"strict={strict_n:<2} "
            f"eligible={'YES' if n >= 9 else 'NO'}"
        )

    print()
    print(
        "MAIN TEST — O2.5 OVER ROUND RANK #2"
    )
    print("-" * 124)

    for x in main:
        print(
            f"{x['game_id']:<7} "
            f"{x['kickoff_utc']:<22} "
            f"{x['league_name']:<10} "
            f"{x['home']}-{x['away']:<12} "
            f"N={x['round_size']:<2} "
            f"P={x['o25_source_probability']:.6f} "
            f"odds={x['o25_odds_decimal']:.2f}"
        )

    print()
    print(
        "CONTROL — O2.5 OVER ROUND RANK #1"
    )
    print("-" * 124)

    for x in control:
        print(
            f"{x['game_id']:<7} "
            f"{x['kickoff_utc']:<22} "
            f"{x['league_name']:<10} "
            f"{x['home']}-{x['away']:<12} "
            f"N={x['round_size']:<2} "
            f"P={x['o25_source_probability']:.6f} "
            f"odds={x['o25_odds_decimal']:.2f}"
        )

    print()
    print(
        "Results queried            : NO"
    )
    print(
        "Rule changed               : NO"
    )
    print(
        "Threshold tuning           : NO"
    )
    print(
        "SQLite writes              : 0"
    )
    print(
        "STATUS                     : "
        "BATCH12_PREFREEZE_AUDIT_PASS"
    )
    print("=" * 124)

    raise SystemExit(0)

    frozen = {
        "continuation_protocol":
            CONTINUATION_CODE,

        "continuation_protocol_sha256":
            continuation_sha,

        "cohort_code":
            COHORT_CODE,

        "batch":
            "BATCH12",

        "source_file":
            SOURCE_FILE,

        "captured_events":
            len(captured),

        "strict_events":
            len(cohort),

        "non_strict_events":
            len(captured) - len(cohort),

        "round_rank_method":
            (
                "SOURCE_FILENAME + LEAGUE_KEY + "
                "KICKOFF_UTC; ROUND_SIZE>=9"
            ),

        "main_test":
            "O2.5_OVER_ROUND_RANK_2",

        "main_count":
            len(main),

        "control":
            "O2.5_OVER_ROUND_RANK_1",

        "control_count":
            len(control),

        "results_queried":
            False,

        "rules_changed":
            False,

        "threshold_tuning":
            False,

        "events":
            cohort,
    }


    frozen_sha = sha256_text(
        canonical_json(
            frozen
        )
    )


    existing = con.execute(
        """
        SELECT
            audit_id,
            details_json

        FROM audit_log

        WHERE component='research.cohort'
          AND code=?
        """,
        (COHORT_CODE,),
    ).fetchall()


    if existing:

        if len(existing) != 1:
            raise RuntimeError(
                "Duplicate Batch12 cohort records."
            )

        old = json.loads(
            existing[0][1]
        )

        if old.get(
            "cohort_sha256"
        ) != frozen_sha:
            raise RuntimeError(
                "Existing Batch12 cohort differs "
                "from current calculation."
            )

        audit_id = existing[0][0]
        action = "ALREADY_FROZEN"

    else:

        record = {
            **frozen,

            "cohort_sha256":
                frozen_sha,

            "frozen_at_utc":
                datetime.now(
                    timezone.utc
                ).isoformat().replace(
                    "+00:00",
                    "Z",
                ),
        }

        con.execute(
            """
            INSERT INTO audit_log
            (
                severity,
                component,
                event_id,
                code,
                details_json
            )
            VALUES
            (
                'INFO',
                'research.cohort',
                NULL,
                ?,
                ?
            )
            """,
            (
                COHORT_CODE,
                canonical_json(
                    record
                ),
            ),
        )

        audit_id = con.execute(
            "SELECT last_insert_rowid()"
        ).fetchone()[0]

        con.commit()

        action = "COMMITTED"


    OUT.write_text(
        json.dumps(
            {
                **frozen,

                "cohort_sha256":
                    frozen_sha,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


    print("=" * 124)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH12 ROUND-RANK STRICT COHORT FREEZE"
    )
    print("=" * 124)

    print(
        f"Captured Batch12 events     : {len(captured)}"
    )

    print(
        f"Strict Batch12 events       : {len(cohort)}"
    )

    print(
        f"MAIN O2.5 Rank #2          : {len(main)}"
    )

    print(
        f"CONTROL O2.5 Rank #1       : {len(control)}"
    )

    print(
        f"Audit ID                   : {audit_id}"
    )

    print(
        f"Cohort SHA256              : {frozen_sha}"
    )

    print(
        f"Action                     : {action}"
    )

    print()
    print(
        "MAIN TEST — O2.5 OVER ROUND RANK #2"
    )
    print("-" * 124)

    for x in main:
        print(
            f"{x['game_id']:<7} "
            f"{x['kickoff_utc']:<22} "
            f"{x['home']}-{x['away']:<12} "
            f"P={x['o25_source_probability']:.6f} "
            f"odds={x['o25_odds_decimal']:.2f}"
        )

    print()
    print(
        "CONTROL — O2.5 OVER ROUND RANK #1"
    )
    print("-" * 124)

    for x in control:
        print(
            f"{x['game_id']:<7} "
            f"{x['kickoff_utc']:<22} "
            f"{x['home']}-{x['away']:<12} "
            f"P={x['o25_source_probability']:.6f} "
            f"odds={x['o25_odds_decimal']:.2f}"
        )

    print()
    print(
        f"Report                     : {OUT}"
    )

    print(
        "Results queried            : NO"
    )

    print(
        "Rule changed               : NO"
    )

    print(
        "STATUS                     : "
        "BATCH12_ROUND_RANK_COHORT_FROZEN"
    )

    print("=" * 124)

finally:
    con.close()
