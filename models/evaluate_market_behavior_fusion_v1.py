from __future__ import annotations
import json, math, sqlite3
from collections import defaultdict
from pathlib import Path
import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

ROOT=Path(__file__).resolve().parents[1]; DB=ROOT/'database'/'virtual_football_auto.db'
BEHAV=ROOT/'reports'/'capture_safe_behavior_v1.json'; OUT=ROOT/'reports'/'market_behavior_fusion_v1.json'
MIN_HISTORY=120; C=0.10

def clip(p): return min(max(float(p),.01),.99)
def bll(p,y): p=clip(p); return -(y*math.log(p)+(1-y)*math.log(1-p))
def flat(d):
    order=[('home10',['gf','ga','o15','o25','o35','btts','win']),('away10',['gf','ga','o15','o25','o35','btts','win']),('home_role10',['gf','ga','o25','btts','win']),('away_role10',['gf','ga','o25','btts','win']),('league50',['goals','o15','o25','o35','btts','homewin','draw']),('h2h5',['gf','ga','o25','btts','win'])]
    return [d[a].get(k) for a,ks in order for k in ks]
def main():
    beh={r['event_id']:r for r in json.loads(BEHAV.read_text())['rows']}
    c=sqlite3.connect(f'file:{DB}?mode=ro',uri=True)
    rs=c.execute('''select s.event_id,s.league_key,s.kickoff_utc,s.home_goals,s.away_goals,q.market_code,q.line_key,q.outcome_code,q.source_probability
      from v_similarity_eligible s join market_quotes q on q.freeze_id=s.freeze_id
      where s.evidence_class='LEGACY_AUDITED' order by s.kickoff_utc,s.event_id''').fetchall(); c.close()
    ev={}
    for eid,lg,ko,hg,ag,m,l,o,p in rs:
        ev.setdefault(eid,{'event':eid,'league':lg,'ko':ko,'hg':hg,'ag':ag,'q':{}})['q'][(m,l,o)]=float(p)
    rows=[]
    for e in ev.values():
        q=e['q']; total=e['hg']+e['ag']; y1=0 if e['hg']>e['ag'] else 1 if e['hg']==e['ag'] else 2
        bp=np.array([q[('1X2','','HOME')],q[('1X2','','DRAW')],q[('1X2','','AWAY')]])
        market=[math.log(max(bp[0],1e-8)/max(bp[1],1e-8)),math.log(max(bp[2],1e-8)/max(bp[1],1e-8)),q[('TOTALS','1.5','OVER')],q[('TOTALS','2.5','OVER')],q[('TOTALS','3.5','OVER')]]
        rows.append({**e,'bp':bp,'market':market,'b':flat(beh[e['event']]['features']),'y1':y1,'yb':{'O1.5':int(total>1.5),'O2.5':int(total>2.5),'O3.5':int(total>3.5)}})
    groups=defaultdict(list)
    for r in rows: groups[r['ko']].append(r)
    hist=[]; metrics=defaultdict(list); n=0; temporal=0
    for ko in sorted(groups):
        for t in groups[ko]:
            if len(hist)<MIN_HISTORY: continue
            temporal+=sum(h['ko']>=t['ko'] for h in hist)
            X=np.array([h['market']+h['b'] for h in hist],dtype=object)
            xt=np.array([t['market']+t['b']],dtype=object)
            # 1X2 bookmaker
            metrics['book_1x2_ll'].append(-math.log(max(t['bp'][t['y1']],.01)))
            yy=np.zeros(3); yy[t['y1']]=1; metrics['book_1x2_br'].append(float(np.sum((t['bp']-yy)**2)))
            metrics['book_1x2_acc'].append(int(np.argmax(t['bp'])==t['y1']))
            # Fusion 1X2, fixed regularization, prior history only
            y=np.array([h['y1'] for h in hist])
            mdl=make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),LogisticRegression(C=C,max_iter=1000,solver='lbfgs'))
            mdl.fit(X,y); p=mdl.predict_proba(xt)[0]; classes=mdl[-1].classes_; pf=np.zeros(3)
            for cls,val in zip(classes,p): pf[int(cls)]=val
            pf=np.clip(pf,.01,None); pf/=pf.sum()
            metrics['fusion_1x2_ll'].append(-math.log(pf[t['y1']]))
            metrics['fusion_1x2_br'].append(float(np.sum((pf-yy)**2))); metrics['fusion_1x2_acc'].append(int(np.argmax(pf)==t['y1']))
            for market,line in [('O1.5','1.5'),('O2.5','2.5'),('O3.5','3.5')]:
                pb=t['q'][('TOTALS',line,'OVER')]; yv=t['yb'][market]
                metrics[f'book_{market}_ll'].append(bll(pb,yv)); metrics[f'book_{market}_br'].append((pb-yv)**2)
                ytrain=np.array([h['yb'][market] for h in hist])
                bm=make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),LogisticRegression(C=C,max_iter=1000,solver='lbfgs'))
                bm.fit(X,ytrain); pp=float(bm.predict_proba(xt)[0,1]); metrics[f'fusion_{market}_ll'].append(bll(pp,yv)); metrics[f'fusion_{market}_br'].append((pp-yv)**2)
            n+=1
        hist.extend(groups[ko])
    s={k:float(np.mean(v)) for k,v in metrics.items()}; gains={}
    for m in ['1x2','O1.5','O2.5','O3.5']:
        gains[m+'_ll']=s[f'book_{m}_ll']-s[f'fusion_{m}_ll']; gains[m+'_br']=s[f'book_{m}_br']-s[f'fusion_{m}_br']
    report={'version':'MARKET_BEHAVIOR_FUSION_V1','capture_safe_buffer_minutes':10,'min_history':MIN_HISTORY,'regularization_C':C,'evaluated':n,'temporal_violations':temporal,'metrics':s,'gains_vs_bookmaker':gains,'promotion':'RESEARCH_ONLY' if not all(gains[x+'_ll']>0 for x in ['1x2','O1.5','O2.5','O3.5']) else 'CANDIDATE'}
    OUT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('='*108); print('VIRTUAL_FOOTBALL_AUTO — MARKET + CAPTURE-SAFE BEHAVIOR FUSION V1'); print('='*108)
    print('Evaluated targets        :',n); print('Temporal violations      :',temporal); print('Fixed C                  :',C); print('\nMARKET       BOOK_LL   FUSION_LL   GAIN_LL    BOOK_BR   FUSION_BR   GAIN_BR')
    for m in ['1x2','O1.5','O2.5','O3.5']:
        print(f'{m:<10} {s[f"book_{m}_ll"]:8.4f} {s[f"fusion_{m}_ll"]:11.4f} {gains[m+"_ll"]:+9.5f} {s[f"book_{m}_br"]:10.4f} {s[f"fusion_{m}_br"]:11.4f} {gains[m+"_br"]:+9.5f}')
    print('\n1X2 accuracy bookmaker  :',f"{s['book_1x2_acc']:.4f}"); print('1X2 accuracy fusion     :',f"{s['fusion_1x2_acc']:.4f}"); print('Promotion status        :',report['promotion']); print('Report                  :',OUT); print('SQLite writes           : 0'); print('STATUS                  : EVALUATION_PASS'); print('='*108)
if __name__=='__main__': main()
