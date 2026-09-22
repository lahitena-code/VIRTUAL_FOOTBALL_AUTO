from __future__ import annotations
import argparse, hashlib, json, sqlite3, sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from ingestion.prematch.preflight_legacy_prematch_import import (APPROVED,SUPPORTED_ENDPOINTS,canonical_json,decode_content,parent_blocks,parse_iso,parse_float,ms_to_dt,iso,norm_team,parse_markets,sha256_file,sha256_text)
DB=ROOT/'database'/'virtual_football_auto.db'
def sid(prefix,*parts): return f'{prefix}::{sha256_text(chr(31).join(str(x) for x in parts))[:32]}'
def main():
 ap=argparse.ArgumentParser(description='Import a genuine current SportyBet prematch HAR.'); ap.add_argument('har',type=Path); ap.add_argument('--dry-run',action='store_true'); a=ap.parse_args(); path=a.har.resolve()
 if not path.exists(): raise SystemExit(f'Missing HAR: {path}')
 fsha=sha256_file(path); har=json.loads(path.read_text(encoding='utf-8',errors='replace')); candidates=[]

 # ------------------------------------------------------------
 # Browser prematch collector JSON compatibility
 # ------------------------------------------------------------
 if (
  isinstance(har,dict)
  and isinstance(har.get('canonicalEvents'),list)
 ):
  if har.get('project')!='VIRTUAL_FOOTBALL_AUTO':
   raise RuntimeError('Collector project identity mismatch')

  if har.get('source')!='SPORTYBET_BROWSER_PCUPCOMINGEVENTS':
   raise RuntimeError('Unexpected prematch collector source')

  canonical_events=har.get('canonicalEvents',[])
  declared=har.get('canonicalPrematchCount')

  if declared is not None and int(declared)!=len(canonical_events):
   raise RuntimeError(
    f'Collector canonical count mismatch: declared={declared} actual={len(canonical_events)}'
   )

  completed=parse_iso(har.get('capturedAtUTC'))
  if completed is None:
   raise RuntimeError('Collector missing/invalid capturedAtUTC')

  for ei,item in enumerate(canonical_events):
   if not isinstance(item,dict):
    continue

   event=item.get('event')
   if not isinstance(event,dict):
    continue

   wrapper_eid=item.get('eventId')
   event_eid=event.get('eventId')

   if (
    not isinstance(wrapper_eid,str)
    or not isinstance(event_eid,str)
    or wrapper_eid!=event_eid
   ):
    raise RuntimeError(
     f'Collector wrapper/event identity mismatch at index {ei}'
    )

   wrapper_gid=item.get('gameId')
   event_gid=event.get('gameId')

   if (
    wrapper_gid is not None
    and event_gid is not None
    and str(wrapper_gid)!=str(event_gid)
   ):
    raise RuntimeError(
     f'Collector wrapper/event gameId mismatch for {event_eid}'
    )

   sport=event.get('sport')
   if not isinstance(sport,dict):
    continue

   if sport.get('id')!='sr:sport:202120001':
    continue

   category=sport.get('category')
   if not isinstance(category,dict):
    continue

   league=category.get('id')
   if league not in APPROVED:
    continue

   eid=event_eid
   kickoff=ms_to_dt(event.get('estimateStartTime'))
   home=norm_team(event.get('homeTeamName'))
   away=norm_team(event.get('awayTeamName'))
   parsed=parse_markets(event)

   if not all([isinstance(eid,str),kickoff,home,away]):
    continue

   if completed>=kickoff:
    continue

   if not parsed['core_complete']:
    continue

   rawsha=sha256_text(canonical_json(event))
   msha=sha256_text(canonical_json(parsed['quote_hash_rows']))

   snap=sha256_text(canonical_json({
    'event_id':eid,
    'league_key':league,
    'kickoff_utc':iso(kickoff),
    'captured_at_utc':iso(completed),
    'raw_event_sha256':rawsha,
    'market_state_sha256':msha
   }))

   candidates.append({
    'event':event,
    'event_id':eid,
    'league':league,
    'kickoff':iso(kickoff),
    'captured':iso(completed),
    'home':home,
    'away':away,
    'endpoint':'BROWSER_PCUPCOMINGEVENTS',
    'parsed':parsed,
    'snapshot':snap,
    'market_state_sha':msha
   })

 # ------------------------------------------------------------
 # Existing HAR path preserved
 # ------------------------------------------------------------
 for ei,entry in enumerate(har.get('log',{}).get('entries',[])):
  endpoint=urlparse(entry.get('request',{}).get('url','')).path
  if endpoint not in SUPPORTED_ENDPOINTS: continue
  started=parse_iso(entry.get('startedDateTime')); dur=parse_float(entry.get('time')); completed=started+timedelta(milliseconds=dur) if started and dur is not None and dur>=0 else None
  body=decode_content(entry.get('response',{}).get('content',{}));
  if not body or completed is None: continue
  try: payload=json.loads(body)
  except Exception: continue
  for block in parent_blocks(payload,endpoint):
   league=block.get('categoryId')
   if league not in APPROVED: continue
   for event in block.get('events',[]) if isinstance(block.get('events',[]),list) else []:
    if not isinstance(event,dict): continue
    eid=event.get('eventId'); kickoff=ms_to_dt(event.get('estimateStartTime')); home=norm_team(event.get('homeTeamName')); away=norm_team(event.get('awayTeamName')); parsed=parse_markets(event)
    if not all([isinstance(eid,str),kickoff,home,away]) or completed>=kickoff or not parsed['core_complete']: continue
    rawsha=sha256_text(canonical_json(event)); msha=sha256_text(canonical_json(parsed['quote_hash_rows'])); snap=sha256_text(canonical_json({'event_id':eid,'league_key':league,'kickoff_utc':iso(kickoff),'captured_at_utc':iso(completed),'raw_event_sha256':rawsha,'market_state_sha256':msha}))
    candidates.append({'event':event,'event_id':eid,'league':league,'kickoff':iso(kickoff),'captured':iso(completed),'home':home,'away':away,'endpoint':endpoint,'parsed':parsed,'snapshot':snap,'market_state_sha':msha})
 # exact dedup
 uniq={}
 for x in candidates: uniq[(x['event_id'],x['captured'],x['snapshot'])]=x
 rows=list(uniq.values()); batch=sid('LIVE_PREMATCH_BATCH',fsha); c=sqlite3.connect(DB); c.execute('pragma foreign_keys=on')
 try:
  meta=dict(c.execute('select key,value from project_meta')); assert meta.get('project_id')=='VIRTUAL_FOOTBALL_AUTO'
  existing=c.execute("select batch_id from import_batches where batch_type='PREMATCH_HAR' and file_sha256=?",(fsha,)).fetchone()
  if existing:
   print(f'Already imported safely: {existing[0]}'); return
  c.execute('begin immediate'); c.execute('''insert into import_batches(batch_id,batch_type,source_filename,file_sha256,status,rows_seen,rows_accepted,rows_rejected,parser_version,notes) values(?,?,?,?,?,?,?,?,?,?)''',(batch,'PREMATCH_HAR',path.name,fsha,'COMPLETED',len(candidates),len(rows),len(candidates)-len(rows),'live_prematch_v1.0','GENUINE_PROSPECTIVE_PREMATCH_HAR'))
  inserted=quotes=duplicate_existing=0
  for x in rows:
   old=c.execute('select league_key,kickoff_utc,home_team_key,away_team_key,origin from fixtures where event_id=?',(x['event_id'],)).fetchone()
   hk=sid('TEAM',x['league'],x['home']); ak=sid('TEAM',x['league'],x['away'])
   if old and old[4]=='HISTORICAL_RESULT_ONLY': continue
   c.execute('insert or ignore into teams(team_key,league_key,display_name) values(?,?,?)',(hk,x['league'],x['home'])); c.execute('insert or ignore into teams(team_key,league_key,display_name) values(?,?,?)',(ak,x['league'],x['away']))
   if old:
    if old[:4]!=(x['league'],x['kickoff'],hk,ak): raise RuntimeError(f'Prospective identity conflict: {x["event_id"]}')
   else: c.execute("insert into fixtures(event_id,league_key,kickoff_utc,home_team_key,away_team_key,origin) values(?,?,?,?,?,'PROSPECTIVE_PREMATCH')",(x['event_id'],x['league'],x['kickoff'],hk,ak))
   same=c.execute(
    '''select pf.freeze_id,fs.quote_count,fs.canonical_sha256
       from prematch_freezes pf
       left join freeze_seals fs on fs.freeze_id=pf.freeze_id
       where pf.event_id=? and pf.captured_at_utc=?''',
    (x['event_id'],x['captured'])
   ).fetchone()
   if same:
    if same[1] != x['parsed']['quote_count'] or same[2] != x['market_state_sha']:
     raise RuntimeError(
      f'Conflicting market state at identical capture time: '
      f'{x["event_id"]} {x["captured"]}'
     )
    duplicate_existing+=1
    continue
   freeze=sid('LIVE_FREEZE',x['event_id'],x['captured'],x['snapshot'])
   if c.execute('select 1 from prematch_freezes where freeze_id=?',(freeze,)).fetchone():
    duplicate_existing+=1
    continue
   c.execute('insert into prematch_freezes(freeze_id,event_id,source_batch_id,captured_at_utc,parser_version,snapshot_sha256,raw_market_json) values(?,?,?,?,?,?,?)',(freeze,x['event_id'],batch,x['captured'],'live_prematch_v1.0',x['snapshot'],canonical_json(x['event'].get('markets',[]))))
   for q in x['parsed']['quotes']:
    c.execute('''insert into market_quotes(freeze_id,market_code,market_name,line_key,line_value,outcome_code,outcome_name,odds_decimal,raw_implied_prob,raw_market_id,raw_outcome_id,quote_payload_json,source_probability) values(?,?,?,?,?,?,?,?,?,?,?,?,?)''',(freeze,q['market_code'],q['market_name'],q['line_key'],q['line_value'],q['outcome_code'],q['outcome_name'],q['odds_decimal'],q['raw_implied_prob'],q['raw_market_id'],q['raw_outcome_id'],canonical_json(q['raw_outcome']),q['source_probability'])); quotes+=1
   sealsha=x['market_state_sha']; c.execute("insert into freeze_seals(freeze_id,sealed_at_utc,quote_count,canonical_sha256) values(?,strftime('%Y-%m-%dT%H:%M:%fZ','now'),?,?)",(freeze,x['parsed']['quote_count'],sealsha)); inserted+=1
  if a.dry_run: c.rollback(); action='ROLLED BACK'
  else: c.commit(); action='COMMITTED'
  print('='*92); print('VIRTUAL_FOOTBALL_AUTO — LIVE PREMATCH HAR IMPORT'); print('='*92); print('HAR:',path); print('Eligible captures:',len(rows)); print('New freezes:',inserted); print('Existing capture duplicates:',duplicate_existing); print('Quotes:',quotes); print('Action:',action); print('STATUS:','DRY_RUN_PASS' if a.dry_run else 'IMPORT_PASS'); print('='*92)
 except Exception: c.rollback(); raise
 finally: c.close()
if __name__=='__main__': main()
