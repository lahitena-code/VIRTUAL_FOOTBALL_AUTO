import sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DB=ROOT/'database'/'virtual_football_auto.db'
def ro(): return sqlite3.connect(f'file:{DB}?mode=ro',uri=True)
def test_identity_and_schema():
 c=ro(); d=dict(c.execute('select key,value from project_meta')); c.close(); assert d['project_id']=='VIRTUAL_FOOTBALL_AUTO'; assert d['schema_version']=='7'
def test_sqlite_integrity_and_foreign_keys():
 c=ro(); assert c.execute('pragma integrity_check').fetchone()[0]=='ok'; assert c.execute('pragma foreign_key_check').fetchall()==[]; c.close()
def test_core_corpus_counts():
 c=ro()
 try:
  assert c.execute("""
   select count(*)
   from verified_results vr
   join fixtures f on f.event_id=vr.event_id
   where f.origin='HISTORICAL_RESULT_ONLY'
  """).fetchone()[0]==9052

  assert c.execute(
   'select count(*) from behavior_feature_snapshots'
  ).fetchone()[0]==9052

  assert c.execute("""
   select count(*)
   from prematch_freezes pf
   join fixtures f on f.event_id=pf.event_id
   where f.origin='HISTORICAL_RESULT_ONLY'
  """).fetchone()[0]==789

  assert c.execute("""
   select count(*)
   from market_quotes mq
   join prematch_freezes pf on pf.freeze_id=mq.freeze_id
   join fixtures f on f.event_id=pf.event_id
   where f.origin='HISTORICAL_RESULT_ONLY'
  """).fetchone()[0]==18147

  assert c.execute(
   'select count(*) from legacy_prematch_authorizations'
  ).fetchone()[0]==789

 finally:
  c.close()
def test_legacy_similarity_is_one_canonical_per_event():
 c=ro(); assert c.execute("select count(*),count(distinct event_id) from v_similarity_eligible where evidence_class='LEGACY_AUDITED'").fetchone()==(769,769); c.close()
def test_every_freeze_is_pre_kickoff_and_sealed():
 c=ro(); assert c.execute('select count(*) from prematch_freezes pf join fixtures f on f.event_id=pf.event_id where julianday(pf.captured_at_utc)>=julianday(f.kickoff_utc)').fetchone()[0]==0; assert c.execute('select count(*) from prematch_freezes pf left join freeze_seals s on s.freeze_id=pf.freeze_id where s.freeze_id is null').fetchone()[0]==0; c.close()
def test_no_historical_odds_fabrication():
 c=ro(); n=c.execute("select count(*) from prematch_freezes pf join fixtures f on f.event_id=pf.event_id where f.origin='HISTORICAL_RESULT_ONLY' and not exists(select 1 from legacy_prematch_authorizations a where a.event_id=pf.event_id and a.snapshot_sha256=pf.snapshot_sha256 and a.response_completed_at_utc=pf.captured_at_utc)").fetchone()[0]; c.close(); assert n==0
