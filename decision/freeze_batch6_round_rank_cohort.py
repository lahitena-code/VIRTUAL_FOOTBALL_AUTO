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
HAR = ROOT / "raw_data" / "prematch_har" / "v6.har"

OUT = (
    ROOT /
    "reports" /
    "batch6_round_rank_frozen_cohort_v1.json"
)

SOURCE_FILE = "v6.har"

SHADOW_POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"

PROTOCOL_CODE = "BATCH6_ROUND_RANK_PROTOCOL_V1"

EXPECTED_PROTOCOL_SHA = (
    "3d4f63cda1a9c21d30e88ca0a691c7d09758a15d88403cc824beabca0adc7a5c"
)

COHORT_CODE = "BATCH6_ROUND_RANK_COHORT_V1"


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
# Recover exact eventId -> short SportyBet gameId from v6.har.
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
            and
            gid is not None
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
        entry.get(
            "response",
            {},
        )
        .get(
            "content",
            {},
        )
    )

    text = content.get(
        "text"
    )

    if not isinstance(
        text,
        str,
    ):
        continue

    if content.get(
        "encoding"
    ) == "base64":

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
        payload = json.loads(
            text
        )

    except Exception:
        continue

    walk(payload)


con = sqlite3.connect(DB)

try:
    con.execute(
        "PRAGMA foreign_keys=ON"
    )

    # --------------------------------------------------------
    # Verify immutable Batch6 protocol.
    # --------------------------------------------------------

    protocol_rows = con.execute(
        """
        SELECT
            audit_id,
            details_json

        FROM audit_log

        WHERE component='research.protocol'
          AND code=?
        """,
        (PROTOCOL_CODE,),
    ).fetchall()

    if len(protocol_rows) != 1:
        raise RuntimeError(
            "Expected exactly one frozen "
            f"{PROTOCOL_CODE}, got "
            f"{len(protocol_rows)}"
        )

    protocol = json.loads(
        protocol_rows[0][1]
    )

    if (
        protocol.get(
            "protocol_sha256"
        )
        != EXPECTED_PROTOCOL_SHA
    ):
        raise RuntimeError(
            "Batch6 protocol SHA mismatch."
        )


    # --------------------------------------------------------
    # All 60 captured B6 events.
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
            f"Expected 60 B6 captures, got {len(captured)}"
        )


    # --------------------------------------------------------
    # Exact 50 immutable strict B6 shadows.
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

    if len(strict_rows) != 50:
        raise RuntimeError(
            "Expected 50 strict B6 shadows, "
            f"got {len(strict_rows)}"
        )

    strict_ids = {
        str(event_id)
        for event_id, _ in strict_rows
    }


    # --------------------------------------------------------
    # Genuine O2.5 source probabilities + displayed odds.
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
            AND ABS(
                mq.line_value - 2.5
            ) < 0.000001
            AND mq.outcome_code='OVER'
        """,
        (SOURCE_FILE,),
    ).fetchall()

    if len(qrows) != 60:
        raise RuntimeError(
            "Expected 60 B6 O2.5 OVER quotes, "
            f"got {len(qrows)}"
        )

    o25 = {
        str(event_id): {
            "source_probability":
                float(prob),

            "odds_decimal":
                float(odds),
        }
        for (
            event_id,
            prob,
            odds,
        ) in qrows
    }


    # --------------------------------------------------------
    # Reconstruct original captured comparison rounds using
    # the already-frozen Batch6 protocol:
    #
    # source filename + league + kickoff.
    #
    # Rank is calculated across ALL captured fixtures in the
    # original round, not only the surviving strict subset.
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
                str(event_id)
                in strict_ids,
        })


    event_geometry = {}

    for (
        league_key,
        league_name,
        kickoff_utc,
    ), vals in groups.items():

        round_size = len(
            vals
        )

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

            event_id = x[
                "event_id"
            ]

            prob = o25[
                event_id
            ][
                "source_probability"
            ]

            rank = (
                1
                +
                sum(
                    other > prob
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
                    prob,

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
    # Freeze all strict 50 events.
    # MAIN and CONTROL are flags derived mechanically from
    # the already-frozen protocol.
    # --------------------------------------------------------

    cohort = []

    for event_id, raw in strict_rows:

        event_id = str(
            event_id
        )

        d = json.loads(
            raw
        )

        g = event_geometry.get(
            event_id
        )

        if g is None:
            raise RuntimeError(
                "Missing round geometry for "
                f"{event_id}"
            )

        game_id = game_ids.get(
            event_id
        )

        if game_id is None:
            raise RuntimeError(
                "Missing SportyBet gameId for "
                f"{event_id}"
            )

        main = (
            g["round_eligible"]
            and
            g["o25_round_rank"]
            == 2
        )

        control = (
            g["round_eligible"]
            and
            g["o25_round_rank"]
            == 1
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
                g[
                    "o25_source_probability"
                ],

            "o25_odds_decimal":
                g[
                    "o25_odds_decimal"
                ],

            "o25_round_rank":
                g[
                    "o25_round_rank"
                ],

            "main_rank2":
                main,

            "control_rank1":
                control,
        })


    if len(cohort) != 50:
        raise RuntimeError(
            f"Expected 50 cohort events, got {len(cohort)}"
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

    if len(main) != 5:
        raise RuntimeError(
            f"Expected 5 MAIN Rank2 events, got {len(main)}"
        )

    if len(control) != 5:
        raise RuntimeError(
            f"Expected 5 CONTROL Rank1 events, got {len(control)}"
        )


    frozen = {
        "protocol_code":
            PROTOCOL_CODE,

        "protocol_sha256":
            EXPECTED_PROTOCOL_SHA,

        "cohort_code":
            COHORT_CODE,

        "source_file":
            SOURCE_FILE,

        "strict_events":
            len(cohort),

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
                "Duplicate Batch6 cohort records."
            )

        old = json.loads(
            existing[0][1]
        )

        if (
            old.get(
                "cohort_sha256"
            )
            != frozen_sha
        ):
            raise RuntimeError(
                "Existing Batch6 cohort differs "
                "from current calculation."
            )

        audit_id = existing[
            0
        ][0]

        action = (
            "ALREADY_FROZEN"
        )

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


    print("=" * 122)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH6 ROUND-RANK STRICT COHORT FREEZE"
    )
    print("=" * 122)

    print(
        f"Strict Batch6 events       : {len(cohort)}"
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
    print("-" * 122)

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
    print("-" * 122)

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
        "STATUS                     : "
        "BATCH6_ROUND_RANK_COHORT_FROZEN"
    )

    print("=" * 122)

finally:
    con.close()
