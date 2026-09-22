from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
HAR = ROOT / "raw_data" / "prematch_har" / "v3.har"
OUT = ROOT / "reports" / "batch3_frozen_cohort_v1.json"

SHADOW_POLICY = "BOOKMAKER_BASELINE_SHADOW_V1"
PROTOCOL_CODE = "BATCH3_PROTOCOL_V1"
COHORT_CODE = "BATCH3_COHORT_V1"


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
# Recover eventId -> short SportyBet gameId from v3.har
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

        if eid is not None and gid is not None:
            game_ids[str(eid)] = str(gid)

        for v in obj.values():
            walk(v)

    elif isinstance(obj, list):
        for v in obj:
            walk(v)


for entry in har.get("log", {}).get("entries", []):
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

    # Protocol must already exist.
    protocol = con.execute(
        """
        SELECT audit_id
        FROM audit_log
        WHERE component='research.protocol'
          AND code=?
        """,
        (PROTOCOL_CODE,),
    ).fetchall()

    if len(protocol) != 1:
        raise RuntimeError(
            f"Expected exactly one frozen Batch3 protocol, got {len(protocol)}"
        )

    rows = con.execute(
        """
        SELECT
            a.event_id,
            a.details_json

        FROM audit_log a

        JOIN prematch_freezes pf
          ON pf.freeze_id=
             json_extract(
                 a.details_json,
                 '$.freeze_id'
             )

        JOIN import_batches ib
          ON ib.batch_id=
             pf.source_batch_id

        WHERE
            a.component='decision.shadow'
            AND a.code=?
            AND ib.source_filename='v3.har'

        ORDER BY
            json_extract(
                a.details_json,
                '$.kickoff_utc'
            ),
            a.event_id
        """,
        (SHADOW_POLICY,),
    ).fetchall()

    if len(rows) != 60:
        raise RuntimeError(
            f"Expected 60 strict Batch3 shadows, got {len(rows)}"
        )

    cohort = []

    for event_id, raw in rows:
        d = json.loads(raw)
        p = d["probabilities"]

        p1 = p["1X2"]

        one = max(
            [
                ("HOME", float(p1["HOME"])),
                ("DRAW", float(p1["DRAW"])),
                ("AWAY", float(p1["AWAY"])),
            ],
            key=lambda x: x[1],
        )

        candidates = [
            ("1X2 " + one[0], one[1]),
        ]

        for label in (
            "O1.5",
            "O2.5",
            "O3.5",
        ):
            po = float(p[label])

            if po >= 0.5:
                pick = label
                conf = po
            else:
                pick = "U" + label[1:]
                conf = 1.0 - po

            candidates.append(
                (pick, conf)
            )

        primary = max(
            candidates,
            key=lambda x: x[1],
        )

        o15_p = float(
            p["O1.5"]
        )

        o15_pick = (
            "O1.5"
            if o15_p >= 0.5
            else "U1.5"
        )

        o25_p = float(
            p["O2.5"]
        )

        cohort.append({
            "event_id":
                str(event_id),

            "game_id":
                game_ids.get(
                    str(event_id)
                ),

            "kickoff_utc":
                d["kickoff_utc"],

            "home":
                d["home"],

            "away":
                d["away"],

            "primary_pick":
                primary[0],

            "primary_confidence":
                primary[1],

            "main_test_primary_o15":
                primary[0] == "O1.5",

            "control_o15_pick":
                o15_pick,

            "control_o15_probability":
                (
                    o15_p
                    if o15_pick == "O1.5"
                    else 1.0 - o15_p
                ),

            "research_o25_over":
                o25_p >= 0.5,

            "p_over_2_5":
                o25_p,
        })

    missing_ids = [
        x["event_id"]
        for x in cohort
        if x["game_id"] is None
    ]

    if missing_ids:
        raise RuntimeError(
            f"Missing short game IDs for {len(missing_ids)} events."
        )

    main = [
        x
        for x in cohort
        if x["main_test_primary_o15"]
    ]

    research_o25 = [
        x
        for x in cohort
        if x["research_o25_over"]
    ]

    frozen = {
        "protocol_code":
            PROTOCOL_CODE,

        "cohort_code":
            COHORT_CODE,

        "source_file":
            "v3.har",

        "strict_batch3_events":
            len(cohort),

        "main_test":
            "PRIMARY_O1.5",

        "main_test_count":
            len(main),

        "control":
            "ALL_OU1.5",

        "control_count":
            len(cohort),

        "research_o25_over_count":
            len(research_o25),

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
        SELECT audit_id,details_json
        FROM audit_log
        WHERE component='research.cohort'
          AND code=?
        """,
        (COHORT_CODE,),
    ).fetchall()

    if existing:
        if len(existing) != 1:
            raise RuntimeError(
                "Duplicate Batch3 cohort records."
            )

        old = json.loads(
            existing[0][1]
        )

        if old.get("cohort_sha256") != frozen_sha:
            raise RuntimeError(
                "Existing Batch3 cohort differs from current calculation."
            )

        action = "ALREADY_FROZEN"
        audit_id = existing[0][0]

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
                canonical_json(record),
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

    print("=" * 118)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH 3 STRICT COHORT FREEZE"
    )
    print("=" * 118)

    print(
        f"Strict Batch3 events       : {len(cohort)}"
    )

    print(
        f"MAIN TEST PRIMARY->O1.5    : {len(main)}"
    )

    print(
        f"CONTROL all O/U1.5         : {len(cohort)}"
    )

    print(
        f"RESEARCH O2.5 OVER         : {len(research_o25)}"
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
        "MAIN TEST SHORT GAME IDs"
    )
    print("-" * 118)

    print(
        ", ".join(
            x["game_id"]
            for x in main
        )
    )

    print()
    print("MAIN TEST MATCHES")
    print("-" * 118)

    for x in main:
        print(
            f"{x['game_id']:<7} "
            f"{x['kickoff_utc']:<22} "
            f"{x['home']}-{x['away']:<12} "
            f"O1.5 "
            f"conf={x['primary_confidence']:.3f}"
        )

    print()
    print(
        f"Report                     : {OUT}"
    )

    print(
        "Results queried            : NO"
    )

    print(
        "STATUS                     : BATCH3_COHORT_FROZEN"
    )

    print("=" * 118)

finally:
    con.close()
