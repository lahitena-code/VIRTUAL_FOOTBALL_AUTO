import json
import sys
from pathlib import Path

ROOT_PATH = Path(__file__).resolve().parents[1]
if str(ROOT_PATH) not in sys.path:
    sys.path.insert(0, str(ROOT_PATH))

from intelligence.core import (
    HIST_SCORE_DB,
    LIVE_DB,
    ROOT,
    STACK_MODEL,
    canonical_json,
    connect_ro,
    load_stack_model,
    sha256_file,
    sha256_text,
)


def test_intelligence_model_is_shadow_only_and_phase2_isolated():
    m = load_stack_model()
    assert m["project"] == "VIRTUAL_FOOTBALL_AUTO"
    assert m["authorization"] == "SHADOW_ONLY"
    assert m["status"] == "SEALED_SHADOW_CHALLENGER_NOT_PRODUCTION"
    assert m["phase2Changed"] is False
    assert m["historicalOddsReconstructed"] is False
    assert m["consensusPolicy"]["status"] == "NEW_SHADOW_CHALLENGER_REQUIRES_PROSPECTIVE_CONFIRMATION"


def test_model_payload_digest_and_source_hashes_are_reproducible():
    m = load_stack_model()
    payload = dict(m)
    expected = payload.pop("modelSha256")
    assert sha256_text(canonical_json(payload)) == expected
    # Source hashes are evidence seals from training time. The live database is
    # expected to grow after deployment, so tests must not require its current
    # hash to remain equal to the training snapshot.
    assert len(m["sourceHashes"]["liveDbSha256"]) == 64
    assert len(m["sourceHashes"]["historicalScoreWarehouseSha256"]) == 64
    c = connect_ro(LIVE_DB)
    try:
        current = c.execute(
            "SELECT COUNT(*) FROM canonical_similarity_freezes cf "
            "JOIN verified_results vr ON vr.event_id=cf.event_id"
        ).fetchone()[0]
    finally:
        c.close()
    assert current >= m["trainingRows"]


def test_routing_keeps_bookmaker_as_champion():
    m = load_stack_model()
    assert m["championRouting"]["1X2"] == "SPORTYBET_SOURCE_PROBABILITY"
    assert m["championRouting"]["O1.5"] == "SPORTYBET_SOURCE_PROBABILITY"
    assert m["championRouting"]["O2.5"] == "SPORTYBET_SOURCE_PROBABILITY"
    assert m["championRouting"]["O3.5"] == "SPORTYBET_SOURCE_PROBABILITY"
    assert set(m["stackModels"]) == {"O1.5", "O2.5"}


def test_learning_policy_forbids_unsafe_shortcuts():
    p = json.loads((ROOT / "intelligence" / "learning_policy_v1.json").read_text())
    assert p["mainDatabaseWriteAllowed"] is False
    assert p["historicalOddsReconstructionAllowed"] is False
    assert p["phase2ModificationAllowed"] is False
    assert p["automaticProductionPromotion"] is False
    assert p["retrainPolicy"]["chronologicalEvaluationRequired"] is True
    assert p["retrainPolicy"]["prospectiveConfirmationRequired"] is True


def test_shadow_schema_is_separate_and_authorization_locked():
    schema = (ROOT / "intelligence" / "shadow_schema_v1.sql").read_text()
    assert "authorization='SHADOW_ONLY'" in schema
    assert "result_known_at_prediction=0" in schema
    assert "virtual_football_auto.db" not in schema
    assert "ATTACH" not in schema.upper()


def test_historical_feature_path_is_read_only_and_large_warehouse_exists():
    c = connect_ro(HIST_SCORE_DB)
    try:
        assert c.execute("SELECT COUNT(*) FROM score_settlements").fetchone()[0] == 465448
    finally:
        c.close()
