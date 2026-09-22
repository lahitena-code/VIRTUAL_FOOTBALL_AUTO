from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "database" / "virtual_football_auto.db"
REPORT = ROOT / "reports" / "batch3_protocol_v1.json"

COMPONENT = "research.protocol"
CODE = "BATCH3_PROTOCOL_V1"


def canonical_json(obj):
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_text(text):
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


protocol = {
    "protocol_id":
        CODE,

    "derived_from":
        "STRICT_PROSPECTIVE_BATCHES_1_AND_2",

    "development_sample":
        79,

    "purpose":
        "INDEPENDENT_BATCH3_VALIDATION",

    "candidate_A": {
        "name":
            "PRIMARY_O1.5",

        "rule":
            (
                "Calculate the same frozen mechanical PRIMARY selector "
                "used in Batches 1 and 2. Candidate A qualifies only "
                "when that PRIMARY selection is exactly O1.5."
            ),

        "development_record":
            "32-4",

        "development_roi":
            0.0894,

        "status":
            "CANDIDATE_VALIDATION_ONLY",
    },

    "control": {
        "name":
            "ALL_O1.5_DIRECTION",

        "rule":
            (
                "Track the O/U1.5 direction for every strict "
                "Batch3 shadow event regardless of PRIMARY."
            ),

        "development_record":
            "61-18",

        "development_roi":
            0.0171,

        "status":
            "CONTROL",
    },

    "research_only": {
        "O2.5_OVER":
            (
                "Track prospectively but do not promote based "
                "on Batches 1+2."
            ),
    },

    "not_eligible_for_play": [
        "PRIMARY_U3.5",
        "U2.5",
        "1X2",
    ],

    "decision_policy":
        "PASS_RESEARCH_ONLY",

    "staking_policy":
        "NO_PRODUCTION_STAKING",

    "anti_overfit_contract": [
        "Do not alter thresholds during Batch3.",
        "Do not remove losing selections after results.",
        "Do not add filters discovered from Batch3 results.",
        "Do not redefine PRIMARY during Batch3.",
        "Score every qualifying selection exactly as frozen.",
        "Batch3 must be evaluated separately before combining with Batches1+2.",
    ],
}

payload = canonical_json(protocol)
protocol_sha = sha256_text(payload)

con = sqlite3.connect(DB)

try:
    con.execute("PRAGMA foreign_keys=ON")

    existing = con.execute(
        """
        SELECT audit_id, details_json
        FROM audit_log
        WHERE component=?
          AND code=?
        ORDER BY audit_id
        """,
        (COMPONENT, CODE),
    ).fetchall()

    if existing:
        if len(existing) != 1:
            raise RuntimeError(
                f"Expected one frozen protocol, found {len(existing)}"
            )

        saved = json.loads(
            existing[0][1]
        )

        if saved.get("protocol_sha256") != protocol_sha:
            raise RuntimeError(
                "BATCH3 protocol already exists with different contents."
            )

        action = "ALREADY_FROZEN"
        audit_id = existing[0][0]

    else:
        record = {
            **protocol,
            "protocol_sha256":
                protocol_sha,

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
                ?,
                NULL,
                ?,
                ?
            )
            """,
            (
                COMPONENT,
                CODE,
                canonical_json(record),
            ),
        )

        audit_id = con.execute(
            "SELECT last_insert_rowid()"
        ).fetchone()[0]

        con.commit()
        action = "COMMITTED"

    saved = con.execute(
        """
        SELECT details_json
        FROM audit_log
        WHERE audit_id=?
        """,
        (audit_id,),
    ).fetchone()

    if not saved:
        raise RuntimeError(
            "Frozen protocol could not be read back."
        )

    saved_obj = json.loads(
        saved[0]
    )

    REPORT.write_text(
        json.dumps(
            saved_obj,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 100)
    print(
        "VIRTUAL_FOOTBALL_AUTO — "
        "BATCH 3 PROTOCOL FREEZE"
    )
    print("=" * 100)

    print(f"Audit ID              : {audit_id}")
    print(f"Protocol              : {CODE}")
    print(f"Protocol SHA256       : {protocol_sha}")
    print(f"Action                : {action}")
    print()
    print("MAIN TEST              : PRIMARY -> O1.5")
    print("CONTROL                : ALL O/U1.5")
    print("RESEARCH ONLY          : O2.5 OVER")
    print("EXCLUDED FROM PLAY     : PRIMARY U3.5 / U2.5 / 1X2")
    print("Decision policy        : PASS / RESEARCH_ONLY")
    print()
    print(f"Report                : {REPORT}")
    print("STATUS                : BATCH3_PROTOCOL_FROZEN")
    print("=" * 100)

finally:
    con.close()
