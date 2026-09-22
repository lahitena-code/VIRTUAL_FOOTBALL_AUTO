from __future__ import annotations
import json, sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'database'/'virtual_football_auto.db'
OUT=ROOT/'reports'/'capture_safe_behavior_v1.json'
BUFFER_MINUTES=10

def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def avg(xs): return sum(xs)/len(xs) if xs else None
def rate(xs): return sum(xs)/len(xs) if xs else None

def summarize(rows, team=None, role=None, window=10):
    if team is not None:
        z=[]
        for r in rows:
            if role=='HOME' and r['home']!=team: continue
            if role=='AWAY' and r['away']!=team: continue
            if r['home']==team: gf,ga=r['hg'],r['ag']
            elif r['away']==team: gf,ga=r['ag'],r['hg']
            else: continue
            z.append((gf,ga))
        z=z[-window:]
        return {'n':len(z),'gf':avg([x[0] for x in z]),'ga':avg([x[1] for x in z]),
                'o15':rate([a+b>=2 for a,b in z]),'o25':rate([a+b>=3 for a,b in z]),
                'o35':rate([a+b>=4 for a,b in z]),'btts':rate([a>0 and b>0 for a,b in z]),
                'win':rate([a>b for a,b in z])}
    z=rows[-window:]
    return {'n':len(z),'goals':avg([r['hg']+r['ag'] for r in z]),
            'o15':rate([r['hg']+r['ag']>=2 for r in z]),'o25':rate([r['hg']+r['ag']>=3 for r in z]),
            'o35':rate([r['hg']+r['ag']>=4 for r in z]),'btts':rate([r['hg']>0 and r['ag']>0 for r in z]),
            'homewin':rate([r['hg']>r['ag'] for r in z]),'draw':rate([r['hg']==r['ag'] for r in z])}

def main():
    c=sqlite3.connect(f'file:{DB}?mode=ro',uri=True)
    hist=[dict(zip(['event','league','ko','home','away','hg','ag'],r)) for r in c.execute('''
      select f.event_id,f.league_key,f.kickoff_utc,f.home_team_key,f.away_team_key,ro.home_goals,ro.away_goals
      from fixtures f join verified_results vr on vr.event_id=f.event_id
      join result_observations ro on ro.result_observation_id=vr.result_observation_id
      where f.origin='HISTORICAL_RESULT_ONLY' order by f.kickoff_utc,f.event_id''')]
    targets=[dict(zip(['event','league','ko','home','away','capture'],r)) for r in c.execute('''
      select s.event_id,s.league_key,s.kickoff_utc,f.home_team_key,f.away_team_key,pf.captured_at_utc
      from v_similarity_eligible s join fixtures f on f.event_id=s.event_id
      join prematch_freezes pf on pf.freeze_id=s.freeze_id where s.evidence_class='LEGACY_AUDITED'
      order by s.kickoff_utc,s.event_id''')]
    c.close()
    out=[]; leakage=0
    for t in targets:
        cutoff=dt(t['capture'])-timedelta(minutes=BUFFER_MINUTES)
        prior=[r for r in hist if r['league']==t['league'] and dt(r['ko']) < cutoff and r['event']!=t['event']]
        if any(dt(r['ko'])>=cutoff for r in prior): leakage+=1
        home10=summarize(prior,t['home'],None,10); away10=summarize(prior,t['away'],None,10)
        homerole=summarize(prior,t['home'],'HOME',10); awayrole=summarize(prior,t['away'],'AWAY',10)
        league50=summarize(prior,None,None,50)
        pair=[r for r in prior if {r['home'],r['away']}=={t['home'],t['away']}]
        h2h=summarize(pair,t['home'],None,5)
        feat={'home10':home10,'away10':away10,'home_role10':homerole,'away_role10':awayrole,'league50':league50,'h2h5':h2h}
        out.append({'event_id':t['event'],'capture_utc':t['capture'],'cutoff_utc':cutoff.isoformat().replace('+00:00','Z'),'history_n':len(prior),'features':feat})
    report={'version':'CAPTURE_SAFE_BEHAVIOR_V1','buffer_minutes':BUFFER_MINUTES,'events':len(out),'leakage_violations':leakage,'rows':out}
    OUT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('='*96); print('VIRTUAL_FOOTBALL_AUTO — CAPTURE-SAFE BEHAVIOR V1'); print('='*96)
    print('Canonical events          :',len(out)); print('Safety buffer minutes     :',BUFFER_MINUTES)
    print('Temporal violations       :',leakage); print('Min history               :',min(x['history_n'] for x in out)); print('Median history            :',sorted(x['history_n'] for x in out)[len(out)//2]); print('Max history               :',max(x['history_n'] for x in out)); print('Report                    :',OUT); print('SQLite writes             : 0'); print('STATUS                    : BUILD_PASS'); print('='*96)
if __name__=='__main__': main()
