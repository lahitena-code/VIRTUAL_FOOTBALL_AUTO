from intelligence.core import LIVE_DB
from intelligence.v4_shadow_core import (
    ALGORITHM_PATH, MODEL_VERSION, POLICY_PATH, SHADOW_DB, ensure_shadow_db,
    file_sha256, load_phase3_policy,
)


def main():
    load_phase3_policy()
    connection=ensure_shadow_db()
    try:
        integrity=connection.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys=connection.execute("PRAGMA foreign_key_check").fetchall()
        counts={table:connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("v4_runs","v4_predictions","v4_settlement_audit")}
        unauthorized=connection.execute("SELECT COUNT(*) FROM v4_predictions WHERE action<>'PASS'").fetchone()[0]
    finally:
        connection.close()
    if integrity != "ok" or foreign_keys or unauthorized:
        raise RuntimeError("V4 Phase 3 initialization verification failed")
    print("="*112); print("VFA V4 PHASE 3 — FROZEN PROSPECTIVE SHADOW CONTRACT"); print("="*112)
    print("Model version       :",MODEL_VERSION); print("Policy SHA256       :",file_sha256(POLICY_PATH))
    print("Algorithm SHA256    :",file_sha256(ALGORITHM_PATH)); print("Shadow database     :",SHADOW_DB)
    print("Shadow integrity    :",integrity); print("Initial counts      :",counts)
    print("Main DB path        :",LIVE_DB); print("Main DB writes      : 0")
    print("Authorization       : SHADOW_ONLY"); print("Decision authority  : PASS_ONLY")
    print("STATUS              : V4_PHASE3_SHADOW_CONTRACT_FROZEN"); print("="*112)


if __name__ == "__main__":
    main()
