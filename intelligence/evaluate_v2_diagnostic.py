from __future__ import annotations

import sys
from pathlib import Path
ROOT_BOOT = Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path:
    sys.path.insert(0, str(ROOT_BOOT))

import json, math
from collections import defaultdict
from pathlib import Path

import numpy as np

from intelligence.core import ROOT, LIVE_DB, connect_ro, load_stack_model, read_freeze_quotes
from intelligence.v2_core import (
    HistoricalScoreEngine, blended_constraint_targets, load_v2_policy,
    market_probabilities_from_grid, maxent_calibrate, top_correct_scores,
    uncertainty_and_meta, score_index,
)

OUT = ROOT / "intelligence" / "v2_reports" / "v2_retrospective_diagnostic.json"


def binloss(y,p):
    p=max(1e-8,min(1-1e-8,float(p)))
    return -math.log(p if y else 1-p),(p-y)**2


def correct(key,hg,ag):
    total=hg+ag
    if key=='HOME': return int(hg>ag)
    if key=='DRAW': return int(hg==ag)
    if key=='AWAY': return int(hg<ag)
    if key=='GG': return int(hg>0 and ag>0)
    if key=='NG': return int(not(hg>0 and ag>0))
    if key.startswith('O'): return int(total>float(key[1:]))
    if key.startswith('U'): return int(total<float(key[1:]))
    raise ValueError(key)


def load_targets():
    c=connect_ro(LIVE_DB)
    try:
        rows=c.execute("""
            SELECT cf.freeze_id,pf.source_batch_id,pf.captured_at_utc,
                   f.event_id,f.kickoff_utc,f.league_key,vl.league_name league,
                   th.display_name home,ta.display_name away,
                   ro.home_goals,ro.away_goals
            FROM canonical_similarity_freezes cf
            JOIN prematch_freezes pf ON pf.freeze_id=cf.freeze_id
            JOIN fixtures f ON f.event_id=cf.event_id
            JOIN virtual_leagues vl ON vl.league_key=f.league_key
            JOIN teams th ON th.team_key=f.home_team_key
            JOIN teams ta ON ta.team_key=f.away_team_key
            JOIN verified_results vr ON vr.event_id=f.event_id
            JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id
            WHERE f.origin='PROSPECTIVE_PREMATCH'
            ORDER BY pf.captured_at_utc,f.event_id
        """).fetchall()
        out=[]
        for r in rows:
            x=dict(r); x.update(read_freeze_quotes(c,r['freeze_id'])); out.append(x)
        groups=defaultdict(list)
        for x in out:
            if 'p_o25' in x: groups[(x['source_batch_id'],x['league_key'],x['kickoff_utc'])].append(x)
        for g in groups.values():
            ordered=sorted(g,key=lambda z:(-z['p_o25'],z['event_id'])); n=len(ordered)
            for i,x in enumerate(ordered,1):
                x['o25_rank']=i; x['round_size']=n; x['o25_rank_pct']=(i-1)/(n-1) if n>1 else .5
        return out
    finally:c.close()


def main():
    policy=load_v2_policy(); stack=load_stack_model(); targets=load_targets(); engine=HistoricalScoreEngine(policy)
    market_acc={m:{'model_ll':0.,'book_ll':0.,'model_br':0.,'book_br':0.,'n':0} for m in ('O1.5','O2.5','O3.5')}
    one={'model_ll':0.,'book_ll':0.,'n':0,'model_acc':0,'book_acc':0}
    exact={'n':0,'nll':0.,'top1':0,'top3':0}
    plays=[]; regimes=defaultdict(lambda:{'n':0,'plays':0,'wins':0})
    for ix,t in enumerate(sorted(targets,key=lambda z:(z['captured_at_utc'],z['event_id'])),1):
        cutoff_ms=int(__import__('datetime').datetime.fromisoformat(t['captured_at_utc'].replace('Z','+00:00')).timestamp()*1000)
        prior,evidence=engine.score_prior(t['league'],t['home'],t['away'],cutoff_ms)
        hp=market_probabilities_from_grid(prior)
        ident,supp=engine.identity_market_probabilities(t['league'],t['home'],t['away'],stack['marketAlphas'],cutoff_ms)
        t['p_hist_o15']=ident['O1.5']; t['p_hist_o25']=ident['O2.5']; t['p_hist_o35']=ident['O3.5']; t['p_hist_gg']=ident['GG']
        t['hist_pair_n']=int(supp['pair_n']); t['hist_home_n']=int(supp['home_n']); t['hist_away_n']=int(supp['away_n'])
        constraints,book,_=blended_constraint_targets(t,prior,policy,stack)
        grid,res=maxent_calibrate(prior,constraints,policy); probs=market_probabilities_from_grid(grid)
        meta=uncertainty_and_meta(t,grid,evidence,policy)
        hg,ag=int(t['home_goals']),int(t['away_goals']); total=hg+ag
        for m,key,y in [('O1.5','O1.5',int(total>=2)),('O2.5','O2.5',int(total>=3)),('O3.5','O3.5',int(total>=4))]:
            ml,mb=binloss(y,probs[key]),binloss(y,book[key]); a=market_acc[m]; a['model_ll']+=ml[0];a['model_br']+=ml[1];a['book_ll']+=mb[0];a['book_br']+=mb[1];a['n']+=1
        actual=0 if hg>ag else 1 if hg==ag else 2
        mp=np.array([probs['HOME'],probs['DRAW'],probs['AWAY']]); bp=np.array([book['HOME'],book['DRAW'],book['AWAY']]); mp/=mp.sum();bp/=bp.sum()
        one['model_ll']+=-math.log(max(1e-8,mp[actual]));one['book_ll']+=-math.log(max(1e-8,bp[actual]));one['model_acc']+=int(np.argmax(mp)==actual);one['book_acc']+=int(np.argmax(bp)==actual);one['n']+=1
        ai=score_index(hg,ag); exact['nll']+=-math.log(max(1e-12,float(grid[ai]))); exact['n']+=1
        order=np.argsort(-grid); exact['top1']+=int(int(order[0])==ai); exact['top3']+=int(ai in set(map(int,order[:3])))
        reg=evidence['regime'].state; regimes[reg]['n']+=1
        sel=meta['selection']
        if sel:
            y=correct(sel['market'],hg,ag); pnl=(sel['odds']-1.) if y else -1.; plays.append({**sel,'correct':y,'pnl':pnl,'league':t['league'],'regime':reg});regimes[reg]['plays']+=1;regimes[reg]['wins']+=y
        if ix%100==0: print('evaluated',ix,'/',len(targets))
    market_report={}
    for m,a in market_acc.items():
        n=a['n']; market_report[m]={k:(v/n if k!='n' else n) for k,v in a.items()}
    one_report={'n':one['n'],'modelLogLoss':one['model_ll']/one['n'],'bookLogLoss':one['book_ll']/one['n'],'modelAccuracy':one['model_acc']/one['n'],'bookAccuracy':one['book_acc']/one['n']}
    play_report={'n':len(plays),'wins':sum(x['correct'] for x in plays),'hitRate':sum(x['correct'] for x in plays)/len(plays) if plays else None,'profitUnits':sum(x['pnl'] for x in plays),'roi':sum(x['pnl'] for x in plays)/len(plays) if plays else None,'avgOdds':sum(x['odds'] for x in plays)/len(plays) if plays else None}
    ladder={}
    for th in (0.68,0.70,0.72,0.75,0.78,0.80):
        xs=[x for x in plays if x['probability']>=th]
        ladder[str(th)]={'n':len(xs),'wins':sum(x['correct'] for x in xs),'hitRate':sum(x['correct'] for x in xs)/len(xs) if xs else None,'roi':sum(x['pnl'] for x in xs)/len(xs) if xs else None,'avgOdds':sum(x['odds'] for x in xs)/len(xs) if xs else None}
    play_report['probabilityThresholdLadder']=ladder
    report={
      'reportVersion':'VFA_INTELLIGENCE_V2_RETROSPECTIVE_DIAGNOSTIC_V1',
      'warning':'RETROSPECTIVE_DIAGNOSTIC_ONLY_NOT_INDEPENDENT_PROSPECTIVE_PROOF_DO_NOT_TUNE_ON_THIS_REPORT',
      'prospectiveOriginRows':len(targets),'markets':market_report,'oneXtwo':one_report,
      'exactScore':{'n':exact['n'],'meanLogLoss':exact['nll']/exact['n'],'top1Accuracy':exact['top1']/exact['n'],'top3Accuracy':exact['top3']/exact['n']},
      'metaSelector':play_report,'regimes':regimes,'phase2Changed':False,'mainDatabaseWrites':0,
      'policyModelSha256':policy['modelSha256']
    }
    OUT.parent.mkdir(parents=True,exist_ok=True);OUT.write_text(json.dumps(report,indent=2,default=dict)+"\n")
    print(json.dumps(report,indent=2,default=dict))
    print('REPORT',OUT)

if __name__=='__main__':main()
