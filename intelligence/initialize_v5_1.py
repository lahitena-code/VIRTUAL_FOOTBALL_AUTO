from intelligence.core import LIVE_DB
from intelligence.v5_stability_core import *
def main():
    load_policy(); c=ensure_shadow_db()
    try:
        integrity=c.execute("PRAGMA integrity_check").fetchone()[0]
        fks=c.execute("PRAGMA foreign_key_check").fetchall()
        counts={t:c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("v5_runs","v5_predictions","v5_settlement_audit")}
    finally:c.close()
    if integrity!="ok" or fks or any(counts.values()): raise RuntimeError("V5.1 initialization verification failed")
    print("="*112);print("VFA V5.1 — FROZEN GLOBAL STABILITY-GATE SHADOW CONTRACT");print("="*112)
    print("Model version       :",MODEL_VERSION);print("Policy SHA256       :",file_sha256(POLICY_PATH))
    print("Algorithm SHA256    :",file_sha256(ALGORITHM_PATH));print("Shadow database     :",SHADOW_DB)
    print("Initial counts      :",counts);print("Main DB path        :",LIVE_DB);print("Main DB writes      : 0")
    print("Authorization       : SHADOW_ONLY");print("Decision authority  : PASS_ONLY")
    print("STATUS              : V5_1_SHADOW_CONTRACT_FROZEN");print("="*112)
if __name__=="__main__":main()
