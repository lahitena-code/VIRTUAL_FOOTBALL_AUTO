from __future__ import annotations

import json
from pathlib import Path

from intelligence.core import LIVE_DB, SHADOW_DB, STACK_MODEL, connect_ro, ensure_shadow_db, load_stack_model

MIN_NEW = 500


def canonical_settled_count() -> int:
    c = connect_ro(LIVE_DB)
    try:
        return int(c.execute(
            """
            SELECT COUNT(*)
            FROM canonical_similarity_freezes cf
            JOIN verified_results vr ON vr.event_id=cf.event_id
            """
        ).fetchone()[0])
    finally:
        c.close()


def main():
    model = load_stack_model()
    trained = int(model.get("trainingRows", 0))
    current = canonical_settled_count()
    new_rows = max(0, current - trained)
    gate = new_rows >= MIN_NEW

    shadow = ensure_shadow_db()
    try:
        pred = int(shadow.execute("SELECT COUNT(*) FROM intelligence_predictions").fetchone()[0])
        settled = int(shadow.execute("SELECT COUNT(*) FROM intelligence_predictions WHERE settled=1").fetchone()[0])
    finally:
        shadow.close()

    print("=" * 96)
    print("VFA INTELLIGENCE — LEARNING / RETRAIN GATE")
    print("=" * 96)
    print("Model version                 :", model["modelVersion"])
    print("Training canonical rows       :", trained)
    print("Current canonical settlements :", current)
    print("New canonical settlements     :", new_rows)
    print("Suggested minimum new rows    :", MIN_NEW)
    print("Retrain gate open             :", "YES" if gate else "NO")
    print("Shadow predictions            :", pred)
    print("Shadow settled                :", settled)
    print("Automatic promotion           : NO")
    print("Phase-2 modification          : NO")
    print("Main DB writes                : 0")
    print("STATUS                        :", "RETRAIN_REVIEW_ELIGIBLE" if gate else "KEEP_CURRENT_MODEL_FROZEN")
    print("=" * 96)


if __name__ == "__main__":
    main()
