from __future__ import annotations
import json, math, sqlite3
from pathlib import Path
from statistics import mean
ROOT=Path(__file__).resolve().parents[1]; DB=ROOT/'database'/'virtual_football_auto.db'; OUT=ROOT/'reports'/'prospective_scorecard.json'
def ll(p,y): p=min(max(float(p),.01),.99); return -(y*math.log(p)+(1-y)*math.log(1-p))
def main():
 c=sqlite3.connect(f'file:{DB}?mode=ro',uri=True); ev=c.execute("select event_id,home_goals,away_goals,freeze_id from v_similarity_eligible where evidence_class='PROSPECTIVE_LIVE' order by kickoff_utc").fetchall(); vals={'1X2_ll':[],'1X2_acc':[],'O1.5_ll':[],'O2.5_ll':[],'O3.5_ll':[]}
 for eid,hg,ag,fid in ev:
  q={(m,l,o):float(p) for m,l,o,p in c.execute('select market_code,line_key,outcome_code,source_probability from market_quotes where freeze_id=?',(fid,))}; p=[q[('1X2','','HOME')],q[('1X2','','DRAW')],q[('1X2','','AWAY')]]; y=0 if hg>ag else 1 if hg==ag else 2; vals['1X2_ll'].append(-math.log(max(p[y],.01))); vals['1X2_acc'].append(int(max(range(3),key=lambda i:p[i])==y)); total=hg+ag
  for name,line in [('O1.5','1.5'),('O2.5','2.5'),('O3.5','3.5')]: vals[name+'_ll'].append(ll(q[('TOTALS',line,'OVER')],int(total>float(line))))
 c.close(); metrics={k:(mean(v) if v else None) for k,v in vals.items()}; status='COLLECTING' if len(ev)<200 else 'REVIEW_READY'; report={'prospective_settled':len(ev),'minimum_review_sample':200,'status':status,'bookmaker_baseline_metrics':metrics}; OUT.write_text(json.dumps(report,indent=2),encoding='utf-8'); print('='*88); print('VIRTUAL_FOOTBALL_AUTO — PROSPECTIVE SCORECARD'); print('='*88); print('Settled prospective:',len(ev)); print('Review threshold   : 200'); print('Status             :',status); print('Metrics            :',metrics); print('Report             :',OUT); print('='*88)
if __name__=='__main__': main()
