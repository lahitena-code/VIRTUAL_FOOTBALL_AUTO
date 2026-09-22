import sqlite3
import unittest

from intelligence.sportybet_1x2_benchmark import (
    actual_outcome,
    favorite,
    favorite_profit,
    log_loss,
    multiclass_brier,
    odds_band,
    probability_band,
    build_report,
)


class SportyBet1X2BenchmarkTests(unittest.TestCase):
    def test_actual_outcomes(self):
        self.assertEqual(actual_outcome(2, 1), "HOME")
        self.assertEqual(actual_outcome(1, 1), "DRAW")
        self.assertEqual(actual_outcome(0, 3), "AWAY")

    def test_favorite(self):
        self.assertEqual(favorite({"HOME": .55, "DRAW": .25, "AWAY": .20}), "HOME")
        self.assertEqual(favorite({"HOME": .40, "DRAW": .20, "AWAY": .40}), "TIE")

    def test_scores_reward_correct_confidence(self):
        good = {"HOME": .70, "DRAW": .20, "AWAY": .10}
        bad = {"HOME": .10, "DRAW": .20, "AWAY": .70}
        self.assertLess(log_loss(good, "HOME"), log_loss(bad, "HOME"))
        self.assertLess(multiclass_brier(good, "HOME"), multiclass_brier(bad, "HOME"))

    def test_flat_stake_profit(self):
        self.assertAlmostEqual(favorite_profit("HOME", "HOME", 1.75), .75)
        self.assertAlmostEqual(favorite_profit("HOME", "AWAY", 1.75), -1.0)
        self.assertIsNone(favorite_profit("TIE", "HOME", None))

    def test_bands(self):
        self.assertEqual(odds_band(1.49), "1.00-1.49")
        self.assertEqual(odds_band(1.50), "1.50-1.79")
        self.assertEqual(probability_band(.70), "70%+")

    def test_unsettled_latest_sealed_freeze_is_pending(self):
        c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        c.executescript("""
        CREATE TABLE canonical_similarity_freezes(event_id TEXT,freeze_id TEXT);
        CREATE TABLE import_batches(batch_id TEXT,batch_type TEXT,source_filename TEXT,
          imported_at_utc TEXT,rows_accepted INTEGER,status TEXT);
        CREATE TABLE prematch_freezes(freeze_id TEXT,event_id TEXT,source_batch_id TEXT,captured_at_utc TEXT);
        CREATE TABLE freeze_seals(freeze_id TEXT);
        CREATE TABLE fixtures(event_id TEXT,league_key TEXT,kickoff_utc TEXT,home_team_key TEXT,away_team_key TEXT);
        CREATE TABLE virtual_leagues(league_key TEXT,league_name TEXT);
        CREATE TABLE teams(team_key TEXT,display_name TEXT);
        CREATE TABLE verified_results(event_id TEXT,result_observation_id TEXT);
        CREATE TABLE result_observations(result_observation_id TEXT,home_goals INTEGER,away_goals INTEGER);
        CREATE TABLE market_quotes(freeze_id TEXT,market_code TEXT,outcome_name TEXT,outcome_code TEXT,
          odds_decimal REAL,source_probability REAL,raw_implied_prob REAL);
        INSERT INTO virtual_leagues VALUES('L','Germany');
        INSERT INTO teams VALUES('H','HOME_TEAM'),('A','AWAY_TEAM');
        INSERT INTO fixtures VALUES('E','L','2026-09-20T00:00:00Z','H','A');
        INSERT INTO import_batches VALUES
          ('B1','PREMATCH_HAR','old.json','2026-09-19T20:00:01Z',1,'COMPLETED'),
          ('B2','PREMATCH_HAR','current.json','2026-09-19T21:00:01Z',1,'COMPLETED');
        INSERT INTO prematch_freezes VALUES('OLD','E','B1','2026-09-19T20:00:00Z');
        INSERT INTO prematch_freezes VALUES('NEW','E','B2','2026-09-19T21:00:00Z');
        INSERT INTO freeze_seals VALUES('OLD'),('NEW');
        INSERT INTO market_quotes VALUES
          ('OLD','1X2','Home','1',2.00,.48,.50),
          ('OLD','1X2','Draw','X',4.00,.24,.25),
          ('OLD','1X2','Away','2',3.50,.28,.29),
          ('NEW','1X2','Home','1',1.80,.54,.56),
          ('NEW','1X2','Draw','X',4.20,.23,.24),
          ('NEW','1X2','Away','2',4.30,.23,.23);
        """)
        report = build_report(c)
        self.assertEqual(len(report["pendingEvents"]), 1)
        self.assertEqual(report["pendingEvents"][0]["freezeId"], "NEW")
        self.assertEqual(report["pendingEvents"][0]["sportyBetPick"], "HOME")
        self.assertEqual(report["pendingSourceBatch"]["batch_id"], "B2")

    def test_old_unresolved_batches_are_excluded(self):
        c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        c.executescript("""
        CREATE TABLE canonical_similarity_freezes(event_id TEXT,freeze_id TEXT);
        CREATE TABLE import_batches(batch_id TEXT,batch_type TEXT,source_filename TEXT,
          imported_at_utc TEXT,rows_accepted INTEGER,status TEXT);
        CREATE TABLE prematch_freezes(freeze_id TEXT,event_id TEXT,source_batch_id TEXT,captured_at_utc TEXT);
        CREATE TABLE freeze_seals(freeze_id TEXT);
        CREATE TABLE fixtures(event_id TEXT,league_key TEXT,kickoff_utc TEXT,home_team_key TEXT,away_team_key TEXT);
        CREATE TABLE virtual_leagues(league_key TEXT,league_name TEXT);
        CREATE TABLE teams(team_key TEXT,display_name TEXT);
        CREATE TABLE verified_results(event_id TEXT,result_observation_id TEXT);
        CREATE TABLE result_observations(result_observation_id TEXT,home_goals INTEGER,away_goals INTEGER);
        CREATE TABLE market_quotes(freeze_id TEXT,market_code TEXT,outcome_name TEXT,outcome_code TEXT,
          odds_decimal REAL,source_probability REAL,raw_implied_prob REAL);
        INSERT INTO virtual_leagues VALUES('L','Germany');
        INSERT INTO teams VALUES('H','HOME_TEAM'),('A','AWAY_TEAM');
        INSERT INTO import_batches VALUES
          ('STALE','PREMATCH_HAR','stale.json','2026-09-18T20:00:00Z',1,'COMPLETED'),
          ('CURRENT','PREMATCH_HAR','current.json','2026-09-19T20:00:00Z',1,'COMPLETED');
        INSERT INTO fixtures VALUES
          ('OLD_EVENT','L','2026-09-18T21:00:00Z','H','A'),
          ('NEW_EVENT','L','2026-09-19T21:00:00Z','H','A');
        INSERT INTO prematch_freezes VALUES
          ('OLD_FREEZE','OLD_EVENT','STALE','2026-09-18T20:00:00Z'),
          ('NEW_FREEZE','NEW_EVENT','CURRENT','2026-09-19T20:00:00Z');
        INSERT INTO freeze_seals VALUES('OLD_FREEZE'),('NEW_FREEZE');
        INSERT INTO market_quotes VALUES
          ('OLD_FREEZE','1X2','Home','1',2.00,.48,.50),
          ('OLD_FREEZE','1X2','Draw','X',4.00,.24,.25),
          ('OLD_FREEZE','1X2','Away','2',3.50,.28,.29),
          ('NEW_FREEZE','1X2','Home','1',1.80,.54,.56),
          ('NEW_FREEZE','1X2','Draw','X',4.20,.23,.24),
          ('NEW_FREEZE','1X2','Away','2',4.30,.23,.23);
        """)
        report = build_report(c)
        self.assertEqual(report["pendingSourceBatch"]["batch_id"], "CURRENT")
        self.assertEqual([item["eventId"] for item in report["pendingEvents"]], ["NEW_EVENT"])


if __name__ == "__main__":
    unittest.main()
