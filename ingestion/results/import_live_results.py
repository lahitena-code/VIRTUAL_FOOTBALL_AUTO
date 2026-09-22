from __future__ import annotations
import argparse, sqlite3, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
 sys.path.insert(0,str(ROOT))
from historical.import_historical_results import parse_source_file,sha256_file,sha256_text,canonical_json,stable_id
DB=ROOT/'database'/'virtual_football_auto.db'
def main():
 ap=argparse.ArgumentParser(description='Settle prospective virtual fixtures from a genuine results HAR.'); ap.add_argument('har',type=Path); ap.add_argument('--dry-run',action='store_true'); a=ap.parse_args(); p=a.har.resolve(); fsha=sha256_file(p); occ=parse_source_file(p)
 c=sqlite3.connect(DB); c.execute('pragma foreign_keys=on')
 try:
  meta=dict(c.execute('select key,value from project_meta')); assert meta.get('project_id')=='VIRTUAL_FOOTBALL_AUTO'
  old=c.execute("select batch_id from import_batches where batch_type='RESULTS_HAR' and file_sha256=?",(fsha,)).fetchone()
  if old: print('Already imported safely:',old[0]); return
  eligible=[]
  for r in occ:
   if r['home_goals'] is None or r['away_goals'] is None or not r['event_id'] or r['status_id'] != 3 or str(r['match_status']).lower() != 'end': continue
   f=c.execute('''select f.league_key,f.kickoff_utc,th.display_name,ta.display_name from fixtures f join teams th on th.team_key=f.home_team_key join teams ta on ta.team_key=f.away_team_key where f.event_id=? and f.origin='PROSPECTIVE_PREMATCH' ''',(r['event_id'],)).fetchone()
   if not f: continue
   if (r['category_id'],r['kickoff_utc'],str(r['home_team']).strip().upper(),str(r['away_team']).strip().upper()) != (f[0],f[1],f[2].upper(),f[3].upper()): raise RuntimeError(f'Result identity conflict: {r["event_id"]}')
   latest=c.execute('select max(captured_at_utc) from prematch_freezes where event_id=?',(r['event_id'],)).fetchone()[0]
   if not latest or not r['observed_at_utc']: continue
   if r['observed_at_utc'] <= f[1]:
    raise RuntimeError(
     f'Result observed at/before kickoff: {r["event_id"]} '
     f'observed={r["observed_at_utc"]} kickoff={f[1]}'
    )
   if r['observed_at_utc'] <= latest:
    raise RuntimeError(
     f'Result observed at/before latest prematch freeze: {r["event_id"]} '
     f'observed={r["observed_at_utc"]} freeze={latest}'
    )
   eligible.append(r)
  # one canonical occurrence/event: latest observation; conflicting scores abort
  by={}
  for r in eligible:
   eid=r['event_id']; prev=by.get(eid)
   if prev and (prev['home_goals'],prev['away_goals'])!=(r['home_goals'],r['away_goals']): raise RuntimeError(f'Conflicting scores in HAR: {eid}')
   if not prev or r['observed_at_utc']>prev['observed_at_utc']: by[eid]=r
  batch=stable_id('LIVE_RESULTS_BATCH',fsha); c.execute('begin immediate'); c.execute('''insert into import_batches(batch_id,batch_type,source_filename,file_sha256,status,rows_seen,rows_accepted,rows_rejected,parser_version,notes) values(?,?,?,?,?,?,?,?,?,?)''',(batch,'RESULTS_HAR',p.name,fsha,'COMPLETED',len(occ),len(by),len(occ)-len(by),'live_results_v1.0','GENUINE_PROSPECTIVE_RESULTS_HAR'))
  settled=pairs=duplicate_existing=0
  for eid,r in by.items():
   existing=c.execute(
    '''select ro.home_goals,ro.away_goals,ro.observed_at_utc
       from verified_results vr
       join result_observations ro
         on ro.result_observation_id=vr.result_observation_id
       where vr.event_id=?''',
    (eid,)
   ).fetchone()
   if existing:
    if (existing[0],existing[1]) != (r['home_goals'],r['away_goals']):
     raise RuntimeError(
      f'Conflicting result against already verified settlement: {eid} '
      f'existing={existing[0]}-{existing[1]} '
      f'incoming={r["home_goals"]}-{r["away_goals"]}'
     )
    duplicate_existing+=1
    continue
   payload_sha=r['source_event_sha256']; rid=stable_id('LIVE_RESULT',eid,payload_sha)
   c.execute('''insert into result_observations(result_observation_id,event_id,source_batch_id,observed_at_utc,home_goals,away_goals,payload_sha256,raw_result_json) values(?,?,?,?,?,?,?,?)''',(rid,eid,batch,r['observed_at_utc'],r['home_goals'],r['away_goals'],payload_sha,r['raw_event_json']))
   sig=sha256_text(canonical_json({'event_id':eid,'home_goals':r['home_goals'],'away_goals':r['away_goals']})); c.execute('insert into verified_results(event_id,result_observation_id,verified_at_utc,verification_method,result_signature) values(?,?,?,?,?)',(eid,rid,r['observed_at_utc'],'PROSPECTIVE_RESULTS_HAR_EXACT_IDENTITY',sig))
   freezes=c.execute('select freeze_id from prematch_freezes where event_id=? order by captured_at_utc',(eid,)).fetchall()
   for (fid,) in freezes:
    pid=stable_id('LIVE_PAIR',fid,rid); c.execute("insert into odds_result_pairs(pair_id,freeze_id,result_observation_id,paired_at_utc,eligibility_reason) values(?,?,?,?,?)",(pid,fid,rid,r['observed_at_utc'],'GENUINE_PROSPECTIVE_FROZEN_ODDS_PLUS_LATER_VERIFIED_RESULT')); pairs+=1
   latest=c.execute('select freeze_id from prematch_freezes where event_id=? order by captured_at_utc desc limit 1',(eid,)).fetchone()[0]
   c.execute("insert into canonical_similarity_freezes(event_id,freeze_id,selection_policy) values(?,?,'LIVE_DESIGNATED_PREMATCH')",(eid,latest)); settled+=1
  if a.dry_run: c.rollback(); action='ROLLED BACK'
  else: c.commit(); action='COMMITTED'
  print('='*92); print('VIRTUAL_FOOTBALL_AUTO — LIVE RESULTS SETTLEMENT'); print('='*92); print('Eligible events:',len(by)); print('Settled:',settled); print('Already-settled duplicates:',duplicate_existing); print('Paired freezes:',pairs); print('Action:',action); print('STATUS:','DRY_RUN_PASS' if a.dry_run else 'SETTLEMENT_PASS'); print('='*92)
 except Exception: c.rollback(); raise
 finally: c.close()
if __name__=='__main__': main()
