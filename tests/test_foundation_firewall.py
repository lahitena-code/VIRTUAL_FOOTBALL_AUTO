from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCHEMA_V1 = ROOT / "database" / "schema_v1.sql"
SCHEMA_V2 = ROOT / "database" / "schema_v2_origin_firewall.sql"


def expect_rejected(con, name, fn, expected_text=None):
    try:
        fn()
    except sqlite3.IntegrityError as exc:
        message = str(exc)

        if expected_text and expected_text not in message:
            raise AssertionError(
                f"{name}: rejected for wrong reason:\n"
                f"  expected: {expected_text}\n"
                f"  actual  : {message}"
            )

        print(f"[PASS] REJECTED — {name}")
        print(f"       reason: {message}")
        return

    raise AssertionError(
        f"{name}: database incorrectly ACCEPTED operation"
    )


def main():
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")

    # --------------------------------------------------------
    # LOAD EXACT CURRENT PRODUCTION SCHEMA
    # --------------------------------------------------------

    con.executescript(
        SCHEMA_V1.read_text(encoding="utf-8")
    )

    con.executescript(
        SCHEMA_V2.read_text(encoding="utf-8")
    )

    # --------------------------------------------------------
    # TEST LEAGUES
    # --------------------------------------------------------

    con.execute(
        """
        INSERT INTO virtual_leagues
            (league_key, league_name, approved, enabled)
        VALUES
            ('sv:category:TEST_APPROVED',
             'TEST VIRTUAL LEAGUE',
             1,
             1)
        """
    )

    con.execute(
        """
        INSERT INTO virtual_leagues
            (league_key, league_name, approved, enabled)
        VALUES
            ('sv:category:TEST_BLOCKED',
             'TEST BLOCKED LEAGUE',
             0,
             1)
        """
    )

    # --------------------------------------------------------
    # TEAMS
    # --------------------------------------------------------

    teams = [
        (
            "TEAM::A",
            "sv:category:TEST_APPROVED",
            "A",
            "TEAM A",
        ),
        (
            "TEAM::B",
            "sv:category:TEST_APPROVED",
            "B",
            "TEAM B",
        ),
        (
            "TEAM::C",
            "sv:category:TEST_APPROVED",
            "C",
            "TEAM C",
        ),
        (
            "TEAM::D",
            "sv:category:TEST_APPROVED",
            "D",
            "TEAM D",
        ),
        (
            "TEAM::X",
            "sv:category:TEST_BLOCKED",
            "X",
            "TEAM X",
        ),
        (
            "TEAM::Y",
            "sv:category:TEST_BLOCKED",
            "Y",
            "TEAM Y",
        ),
    ]

    con.executemany(
        """
        INSERT INTO teams
            (
                team_key,
                league_key,
                source_team_id,
                display_name
            )
        VALUES (?, ?, ?, ?)
        """,
        teams,
    )

    # --------------------------------------------------------
    # IMPORT BATCHES
    # --------------------------------------------------------

    con.execute(
        """
        INSERT INTO import_batches
        (
            batch_id,
            batch_type,
            source_filename,
            file_sha256,
            status,
            parser_version
        )
        VALUES
        (
            'BATCH::PREMATCH',
            'PREMATCH_HAR',
            'test_prematch.har',
            'sha_prematch',
            'COMPLETED',
            'TEST'
        )
        """
    )

    con.execute(
        """
        INSERT INTO import_batches
        (
            batch_id,
            batch_type,
            source_filename,
            file_sha256,
            status,
            parser_version
        )
        VALUES
        (
            'BATCH::HISTORY',
            'HISTORICAL_RESULTS',
            'test_history.har',
            'sha_history',
            'COMPLETED',
            'TEST'
        )
        """
    )

    con.execute(
        """
        INSERT INTO import_batches
        (
            batch_id,
            batch_type,
            source_filename,
            file_sha256,
            status,
            parser_version
        )
        VALUES
        (
            'BATCH::RESULTS',
            'RESULTS_HAR',
            'test_results.har',
            'sha_results',
            'COMPLETED',
            'TEST'
        )
        """
    )

    # --------------------------------------------------------
    # FIXTURES
    # --------------------------------------------------------

    con.execute(
        """
        INSERT INTO fixtures
        (
            event_id,
            league_key,
            kickoff_utc,
            home_team_key,
            away_team_key,
            origin
        )
        VALUES
        (
            'EVENT::HISTORICAL',
            'sv:category:TEST_APPROVED',
            '2026-01-01T12:00:00Z',
            'TEAM::A',
            'TEAM::B',
            'HISTORICAL_RESULT_ONLY'
        )
        """
    )

    con.execute(
        """
        INSERT INTO fixtures
        (
            event_id,
            league_key,
            kickoff_utc,
            home_team_key,
            away_team_key,
            origin
        )
        VALUES
        (
            'EVENT::VALID',
            'sv:category:TEST_APPROVED',
            '2030-01-01T12:00:00Z',
            'TEAM::A',
            'TEAM::B',
            'PROSPECTIVE_PREMATCH'
        )
        """
    )

    con.execute(
        """
        INSERT INTO fixtures
        (
            event_id,
            league_key,
            kickoff_utc,
            home_team_key,
            away_team_key,
            origin
        )
        VALUES
        (
            'EVENT::POSTKICK',
            'sv:category:TEST_APPROVED',
            '2030-01-01T12:00:00Z',
            'TEAM::C',
            'TEAM::D',
            'PROSPECTIVE_PREMATCH'
        )
        """
    )

    con.execute(
        """
        INSERT INTO fixtures
        (
            event_id,
            league_key,
            kickoff_utc,
            home_team_key,
            away_team_key,
            origin
        )
        VALUES
        (
            'EVENT::BLOCKED_LEAGUE',
            'sv:category:TEST_BLOCKED',
            '2030-01-01T12:00:00Z',
            'TEAM::X',
            'TEAM::Y',
            'PROSPECTIVE_PREMATCH'
        )
        """
    )

    con.execute(
        """
        INSERT INTO fixtures
        (
            event_id,
            league_key,
            kickoff_utc,
            home_team_key,
            away_team_key,
            origin
        )
        VALUES
        (
            'EVENT::KNOWN_RESULT',
            'sv:category:TEST_APPROVED',
            '2026-01-02T12:00:00Z',
            'TEAM::C',
            'TEAM::D',
            'PROSPECTIVE_PREMATCH'
        )
        """
    )

    # ========================================================
    # ATTACK 1
    # Historical result-only fixture must never receive odds
    # ========================================================

    expect_rejected(
        con,
        "historical RESULT_ONLY freeze",
        lambda: con.execute(
            """
            INSERT INTO prematch_freezes
            (
                freeze_id,
                event_id,
                source_batch_id,
                captured_at_utc,
                parser_version,
                snapshot_sha256,
                raw_market_json
            )
            VALUES
            (
                'FREEZE::FAKE_HISTORY',
                'EVENT::HISTORICAL',
                'BATCH::PREMATCH',
                '2026-01-01T11:55:00Z',
                'TEST',
                'fake_history_sha',
                '{}'
            )
            """
        ),
        "fixture is not prospective prematch",
    )

    # ========================================================
    # ATTACK 2
    # Non-approved virtual population must be rejected
    # ========================================================

    expect_rejected(
        con,
        "unapproved virtual league freeze",
        lambda: con.execute(
            """
            INSERT INTO prematch_freezes
            (
                freeze_id,
                event_id,
                source_batch_id,
                captured_at_utc,
                parser_version,
                snapshot_sha256,
                raw_market_json
            )
            VALUES
            (
                'FREEZE::BLOCKED',
                'EVENT::BLOCKED_LEAGUE',
                'BATCH::PREMATCH',
                '2029-12-31T11:55:00Z',
                'TEST',
                'blocked_sha',
                '{}'
            )
            """
        ),
        "league not approved virtual population",
    )

    # ========================================================
    # ATTACK 3
    # Historical-results batch cannot masquerade as prematch HAR
    # ========================================================

    expect_rejected(
        con,
        "wrong source batch for prematch freeze",
        lambda: con.execute(
            """
            INSERT INTO prematch_freezes
            (
                freeze_id,
                event_id,
                source_batch_id,
                captured_at_utc,
                parser_version,
                snapshot_sha256,
                raw_market_json
            )
            VALUES
            (
                'FREEZE::WRONG_BATCH',
                'EVENT::VALID',
                'BATCH::HISTORY',
                '2030-01-01T11:50:00Z',
                'TEST',
                'wrong_batch_sha',
                '{}'
            )
            """
        ),
        "source is not PREMATCH_HAR",
    )

    # ========================================================
    # ATTACK 4
    # Freeze at/after kickoff must be rejected
    # ========================================================

    expect_rejected(
        con,
        "post-kickoff freeze",
        lambda: con.execute(
            """
            INSERT INTO prematch_freezes
            (
                freeze_id,
                event_id,
                source_batch_id,
                captured_at_utc,
                parser_version,
                snapshot_sha256,
                raw_market_json
            )
            VALUES
            (
                'FREEZE::POSTKICK',
                'EVENT::POSTKICK',
                'BATCH::PREMATCH',
                '2030-01-01T12:00:01Z',
                'TEST',
                'postkick_sha',
                '{}'
            )
            """
        ),
        "capture is not before kickoff",
    )

    # ========================================================
    # CREATE KNOWN RESULT
    # ========================================================

    con.execute(
        """
        INSERT INTO result_observations
        (
            result_observation_id,
            event_id,
            source_batch_id,
            observed_at_utc,
            home_goals,
            away_goals,
            payload_sha256,
            raw_result_json
        )
        VALUES
        (
            'RESULTOBS::KNOWN',
            'EVENT::KNOWN_RESULT',
            'BATCH::RESULTS',
            '2026-01-02T12:05:00Z',
            2,
            1,
            'known_result_sha',
            '{"home":2,"away":1}'
        )
        """
    )

    con.execute(
        """
        INSERT INTO verified_results
        (
            event_id,
            result_observation_id,
            verified_at_utc,
            verification_method,
            result_signature
        )
        VALUES
        (
            'EVENT::KNOWN_RESULT',
            'RESULTOBS::KNOWN',
            '2026-01-02T12:06:00Z',
            'TEST',
            'known_signature'
        )
        """
    )

    # ========================================================
    # ATTACK 5
    # Cannot create "prematch" after result already known
    # ========================================================

    expect_rejected(
        con,
        "freeze after verified result",
        lambda: con.execute(
            """
            INSERT INTO prematch_freezes
            (
                freeze_id,
                event_id,
                source_batch_id,
                captured_at_utc,
                parser_version,
                snapshot_sha256,
                raw_market_json
            )
            VALUES
            (
                'FREEZE::AFTER_RESULT',
                'EVENT::KNOWN_RESULT',
                'BATCH::PREMATCH',
                '2026-01-02T11:50:00Z',
                'TEST',
                'after_result_sha',
                '{}'
            )
            """
        ),
        "verified result already exists",
    )

    # ========================================================
    # ATTACK 6
    # Fixture identity cannot be rewritten later
    # ========================================================

    expect_rejected(
        con,
        "fixture origin mutation",
        lambda: con.execute(
            """
            UPDATE fixtures
            SET origin='HISTORICAL_RESULT_ONLY'
            WHERE event_id='EVENT::VALID'
            """
        ),
        "immutable fixture identity",
    )

    # ========================================================
    # VALID PATH
    # Genuine prospective freeze before kickoff
    # ========================================================

    con.execute(
        """
        INSERT INTO prematch_freezes
        (
            freeze_id,
            event_id,
            source_batch_id,
            captured_at_utc,
            parser_version,
            snapshot_sha256,
            raw_market_json
        )
        VALUES
        (
            'FREEZE::VALID',
            'EVENT::VALID',
            'BATCH::PREMATCH',
            '2030-01-01T11:55:00Z',
            'TEST',
            'valid_snapshot_sha',
            '{"market":"test"}'
        )
        """
    )

    print("[PASS] ACCEPTED — legitimate pre-kickoff freeze")

    # --------------------------------------------------------
    # NORMALIZED MARKET QUOTES
    # --------------------------------------------------------

    quotes = [
        (
            "FREEZE::VALID",
            "1X2",
            "1X2",
            "",
            None,
            "HOME",
            "Home",
            1.80,
            1 / 1.80,
        ),
        (
            "FREEZE::VALID",
            "1X2",
            "1X2",
            "",
            None,
            "DRAW",
            "Draw",
            4.20,
            1 / 4.20,
        ),
        (
            "FREEZE::VALID",
            "1X2",
            "1X2",
            "",
            None,
            "AWAY",
            "Away",
            4.50,
            1 / 4.50,
        ),
        (
            "FREEZE::VALID",
            "TOTALS",
            "O/U",
            "2.5",
            2.5,
            "OVER",
            "Over 2.5",
            1.70,
            1 / 1.70,
        ),
        (
            "FREEZE::VALID",
            "TOTALS",
            "O/U",
            "2.5",
            2.5,
            "UNDER",
            "Under 2.5",
            2.05,
            1 / 2.05,
        ),
        (
            "FREEZE::VALID",
            "BTTS",
            "GG/NG",
            "",
            None,
            "GG",
            "GG",
            1.65,
            1 / 1.65,
        ),
        (
            "FREEZE::VALID",
            "BTTS",
            "GG/NG",
            "",
            None,
            "NG",
            "NG",
            2.10,
            1 / 2.10,
        ),
    ]

    con.executemany(
        """
        INSERT INTO market_quotes
        (
            freeze_id,
            market_code,
            market_name,
            line_key,
            line_value,
            outcome_code,
            outcome_name,
            odds_decimal,
            raw_implied_prob
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        quotes,
    )

    quote_count = con.execute(
        """
        SELECT COUNT(*)
        FROM market_quotes
        WHERE freeze_id='FREEZE::VALID'
        """
    ).fetchone()[0]

    assert quote_count == 7

    con.execute(
        """
        INSERT INTO freeze_seals
        (
            freeze_id,
            sealed_at_utc,
            quote_count,
            canonical_sha256
        )
        VALUES
        (
            'FREEZE::VALID',
            '2030-01-01T11:55:01Z',
            7,
            'canonical_test_sha'
        )
        """
    )

    print("[PASS] ACCEPTED — market snapshot sealed")

    # ========================================================
    # ATTACK 7
    # Cannot add odds after seal
    # ========================================================

    expect_rejected(
        con,
        "append quote after seal",
        lambda: con.execute(
            """
            INSERT INTO market_quotes
            (
                freeze_id,
                market_code,
                market_name,
                line_key,
                line_value,
                outcome_code,
                outcome_name,
                odds_decimal,
                raw_implied_prob
            )
            VALUES
            (
                'FREEZE::VALID',
                'TOTALS',
                'O/U',
                '3.5',
                3.5,
                'OVER',
                'Over 3.5',
                2.50,
                0.40
            )
            """
        ),
        "sealed freeze",
    )

    # ========================================================
    # ATTACK 8
    # Existing odds cannot be edited
    # ========================================================

    expect_rejected(
        con,
        "modify frozen odds",
        lambda: con.execute(
            """
            UPDATE market_quotes
            SET odds_decimal=9.99
            WHERE freeze_id='FREEZE::VALID'
              AND market_code='1X2'
              AND outcome_code='HOME'
            """
        ),
        "immutable market quote",
    )

    # ========================================================
    # ATTACK 9
    # Existing odds cannot be deleted
    # ========================================================

    expect_rejected(
        con,
        "delete frozen odds",
        lambda: con.execute(
            """
            DELETE FROM market_quotes
            WHERE freeze_id='FREEZE::VALID'
              AND market_code='1X2'
              AND outcome_code='HOME'
            """
        ),
        "immutable market quote",
    )

    # ========================================================
    # HISTORICAL RESULT-ONLY RECORD
    # ========================================================

    con.execute(
        """
        INSERT INTO result_observations
        (
            result_observation_id,
            event_id,
            source_batch_id,
            observed_at_utc,
            home_goals,
            away_goals,
            payload_sha256,
            raw_result_json
        )
        VALUES
        (
            'RESULTOBS::HISTORY',
            'EVENT::HISTORICAL',
            'BATCH::HISTORY',
            '2026-01-01T12:05:00Z',
            1,
            1,
            'history_result_sha',
            '{"home":1,"away":1}'
        )
        """
    )

    con.execute(
        """
        INSERT INTO verified_results
        (
            event_id,
            result_observation_id,
            verified_at_utc,
            verification_method,
            result_signature
        )
        VALUES
        (
            'EVENT::HISTORICAL',
            'RESULTOBS::HISTORY',
            '2026-01-01T12:06:00Z',
            'TEST',
            'history_signature'
        )
        """
    )

    # ========================================================
    # GENUINE LATER RESULT FOR VALID FROZEN FIXTURE
    # ========================================================

    con.execute(
        """
        INSERT INTO result_observations
        (
            result_observation_id,
            event_id,
            source_batch_id,
            observed_at_utc,
            home_goals,
            away_goals,
            payload_sha256,
            raw_result_json
        )
        VALUES
        (
            'RESULTOBS::VALID',
            'EVENT::VALID',
            'BATCH::RESULTS',
            '2030-01-01T12:05:00Z',
            3,
            1,
            'valid_result_sha',
            '{"home":3,"away":1}'
        )
        """
    )

    con.execute(
        """
        INSERT INTO verified_results
        (
            event_id,
            result_observation_id,
            verified_at_utc,
            verification_method,
            result_signature
        )
        VALUES
        (
            'EVENT::VALID',
            'RESULTOBS::VALID',
            '2030-01-01T12:06:00Z',
            'TEST',
            'valid_result_signature'
        )
        """
    )

    con.execute(
        """
        INSERT INTO odds_result_pairs
        (
            pair_id,
            freeze_id,
            result_observation_id,
            paired_at_utc
        )
        VALUES
        (
            'PAIR::VALID',
            'FREEZE::VALID',
            'RESULTOBS::VALID',
            '2030-01-01T12:07:00Z'
        )
        """
    )

    print(
        "[PASS] ACCEPTED — genuine frozen odds paired "
        "with later verified result"
    )

    # ========================================================
    # FINAL RESEARCH-CORPUS ASSERTIONS
    # ========================================================

    historical_count = con.execute(
        """
        SELECT COUNT(*)
        FROM v_result_only_history
        WHERE event_id='EVENT::HISTORICAL'
        """
    ).fetchone()[0]

    historical_similarity = con.execute(
        """
        SELECT COUNT(*)
        FROM v_similarity_eligible
        WHERE event_id='EVENT::HISTORICAL'
        """
    ).fetchone()[0]

    valid_similarity = con.execute(
        """
        SELECT COUNT(*)
        FROM v_similarity_eligible
        WHERE event_id='EVENT::VALID'
        """
    ).fetchone()[0]

    if historical_count != 1:
        raise AssertionError(
            "Historical fixture missing from result-only corpus."
        )

    if historical_similarity != 0:
        raise AssertionError(
            "CRITICAL: historical RESULT_ONLY leaked into "
            "similarity corpus."
        )

    if valid_similarity != 1:
        raise AssertionError(
            "Valid prospective pair missing from similarity corpus."
        )

    print(
        "[PASS] RESULT_ONLY history available for "
        "behaviour learning"
    )

    print(
        "[PASS] RESULT_ONLY history excluded from "
        "odds similarity"
    )

    print(
        "[PASS] genuine prospective odds-result pair "
        "is similarity eligible"
    )

    # --------------------------------------------------------
    # DATABASE HEALTH
    # --------------------------------------------------------

    integrity = con.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0]

    fk = con.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()

    if integrity != "ok":
        raise AssertionError(
            f"Integrity failure: {integrity}"
        )

    if fk:
        raise AssertionError(
            f"Foreign-key failures: {fk}"
        )

    print()
    print("=" * 76)
    print("VIRTUAL_FOOTBALL_AUTO — FOUNDATION FIREWALL TEST")
    print("=" * 76)
    print(f"Integrity check       : {integrity}")
    print(f"Foreign-key errors    : {len(fk)}")
    print("Historical odds leak  : BLOCKED")
    print("Post-kickoff freeze   : BLOCKED")
    print("Wrong-source freeze   : BLOCKED")
    print("Unapproved league     : BLOCKED")
    print("Known-result freeze   : BLOCKED")
    print("Frozen odds mutation  : BLOCKED")
    print("Similarity firewall   : VERIFIED")
    print("STATUS                : PASS")
    print("=" * 76)

    con.close()


if __name__ == "__main__":
    main()
