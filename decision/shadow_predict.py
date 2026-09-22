from __future__ import annotations
import json, sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DB=ROOT/'database'/'virtual_football_auto.db'; OUT=ROOT/'reports'/'latest_shadow_predictions.json'
def main():
 c=sqlite3.connect(f'file:{DB}?mode=ro',uri=True)
 rows=c.execute('''select f.event_id,f.league_key,f.kickoff_utc,t1.display_name,t2.display_name,pf.freeze_id,pf.captured_at_utc
 from fixtures f join teams t1 on t1.team_key=f.home_team_key join teams t2 on t2.team_key=f.away_team_key
 join prematch_freezes pf on pf.event_id=f.event_id where f.origin='PROSPECTIVE_PREMATCH' and not exists(select 1 from verified_results v where v.event_id=f.event_id)
 and pf.captured_at_utc=(select max(p2.captured_at_utc) from prematch_freezes p2 where p2.event_id=f.event_id) order by f.kickoff_utc''').fetchall()
 out=[]
 for eid,lg,ko,h,a,fid,cap in rows:
  q={(m,l,o):(float(p),float(od)) for m,l,o,p,od in c.execute('select market_code,line_key,outcome_code,source_probability,odds_decimal from market_quotes where freeze_id=?',(fid,))}
  p1={x:q[('1X2','',x)][0] for x in ['HOME','DRAW','AWAY']}; totals={line:q[('TOTALS',line,'OVER')][0] for line in ['1.5','2.5','3.5']}
  # Research policy: preserve bookmaker as calibrated baseline; no unvalidated correction.
  out.append({'event_id':eid,'league_key':lg,'kickoff_utc':ko,'home':h,'away':a,'freeze_id':fid,'captured_at_utc':cap,'probabilities':{'1X2':p1,'O1.5':totals['1.5'],'O2.5':totals['2.5'],'O3.5':totals['3.5']},'decision':'PASS','decision_reason':'RESEARCH_ONLY_UNTIL_PROSPECTIVE_VALIDATION'})
 c.close(); OUT.write_text(json.dumps({'policy':'BOOKMAKER_BASELINE_SHADOW_V1','predictions':out},indent=2),encoding='utf-8')
 print('='*92); print('VIRTUAL_FOOTBALL_AUTO — SHADOW PREDICTIONS'); print('='*92); print('Unsettled prospective events:',len(out));
 for x in out: print(f"{x['kickoff_utc']} {x['home']}-{x['away']} | H {x['probabilities']['1X2']['HOME']:.3f} D {x['probabilities']['1X2']['DRAW']:.3f} A {x['probabilities']['1X2']['AWAY']:.3f} | O1.5 {x['probabilities']['O1.5']:.3f} O2.5 {x['probabilities']['O2.5']:.3f} O3.5 {x['probabilities']['O3.5']:.3f} | PASS")
 print('Report:',OUT); print('SQLite writes: 0'); print('STATUS: SHADOW_PASS'); print('='*92)
if __name__=='__main__': main()
