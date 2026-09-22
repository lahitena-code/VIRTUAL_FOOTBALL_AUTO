#!/usr/bin/env python3
from __future__ import annotations
import json, sqlite3, sys
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
sys.path.insert(0,str(ROOT))
from intelligence import v6_1_selective_tournament as v61

DB=ROOT/"database"/"virtual_football_auto.db"
REPORT=ROOT/"intelligence"/"v6_reports"/"v6_1_diagnostic_audit.json"
FIXED=v61.Config("O15_ONLY",1.35,3.0,3)

def pct(x): return "NA" if x is None else f"{100*x:.2f}%"
def spct(x): return "NA" if x is None else f"{100*x:+.2f}%"

def stats(xs):
    n=len(xs); w=sum(int(x["won"]) for x in xs)
    p=sum((x["odds"]-1) if x["won"] else -1 for x in xs)
    return {"n":n,"wins":w,"losses":n-w,"accuracy":w/n if n else None,
            "profit":p,"roi":p/n if n else None,
            "wilson95Lower":v61.wilson_lower(w,n) if n else 0.0,
            "avgOdds":sum(x["odds"] for x in xs)/n if n else None,
            "avgProbability":sum(x["sourceProbability"] for x in xs)/n if n else None}

def ps(label,s):
    ao="NA" if s["avgOdds"] is None else f'{s["avgOdds"]:.3f}'
    print(f"{label:<28} N={s['n']:<4} W={s['wins']:<4} ACC={pct(s['accuracy']):>8} "
          f"ROI={spct(s['roi']):>9} P/L={s['profit']:+7.2f}u "
          f"WLOW={pct(s['wilson95Lower']):>8} AVG_ODDS={ao}")

def groups(xs,fn):
    d=defaultdict(list)
    for x in xs: d[str(fn(x))].append(x)
    return d

def section(title,xs,fn,order=None):
    print("\n"+"="*118+"\n"+title+"\n"+"="*118)
    d=groups(xs,fn); out={}
    keys=sorted(d, key=order) if order else sorted(d)
    for k in keys:
        out[k]=stats(d[k]); ps(k,out[k])
    return out

def oband(o):
    if o<1.20:return "1.00-1.19"
    if o<1.35:return "1.20-1.34"
    if o<1.40:return "1.35-1.39"
    if o<1.50:return "1.40-1.49"
    if o<1.75:return "1.50-1.74"
    if o<2.00:return "1.75-1.99"
    return "2.00-3.00"
OO={"1.00-1.19":0,"1.20-1.34":1,"1.35-1.39":2,"1.40-1.49":3,
    "1.50-1.74":4,"1.75-1.99":5,"2.00-3.00":6}

def pband(p):
    if p>=.75:return "0.75+"
    if p>=.70:return "0.70-0.749"
    if p>=.65:return "0.65-0.699"
    if p>=.60:return "0.60-0.649"
    if p>=.55:return "0.55-0.599"
    return "<0.55"
PO={"0.75+":0,"0.70-0.749":1,"0.65-0.699":2,"0.60-0.649":3,"0.55-0.599":4,"<0.55":5}

def mlabel(x):
    return f'{x["selection"]}_{x["line"]}' if x["market"]=="TOTALS" else f'{x["market"]}_{x["selection"]}'

def oos_top10(bl):
    allp=[]; fr=[]
    for no,(tr,te) in enumerate(v61.outer_folds(bl,requested=5),1):
        cfg,inner=v61.choose_config(tr,10); fp=[]; complete=0
        for b in te:
            pp=v61.pick_batch(b,cfg,10)
            if len(pp)!=10: continue
            complete+=1; cap=min(str(x["capturedAtUTC"]) for x in b)
            for rank,x in enumerate(pp,1):
                y={**x,"rank":rank,"group":"TOP5_A" if rank<=5 else "TOP5_B",
                   "fold":no,"batchCapturedAtUTC":cap,"selectedConfig":asdict(cfg)}
                allp.append(y); fp.append(y)
        fr.append({"fold":no,"trainingBatches":len(tr),"testBatches":len(te),
                   "completeSelectedBatches":complete,"selectedConfig":asdict(cfg),
                   "innerValidation":inner,"performance":stats(fp)})
    return allp,fr

def fixed_top10(bl):
    out=[]
    for b in bl:
        pp=v61.pick_batch(b,FIXED,10)
        if len(pp)!=10: continue
        cap=min(str(x["capturedAtUTC"]) for x in b)
        for rank,x in enumerate(pp,1):
            out.append({**x,"rank":rank,"group":"TOP5_A" if rank<=5 else "TOP5_B",
                        "batchCapturedAtUTC":cap})
    return out

def batch_rows(xs):
    d=groups(xs,lambda x:x["sourceBatchId"]); out=[]
    for bid,yy in d.items():
        out.append({"sourceBatchId":bid,"capturedAtUTC":min(x["batchCapturedAtUTC"] for x in yy),**stats(yy)})
    return sorted(out,key=lambda x:(x["capturedAtUTC"],x["sourceBatchId"]))

print("="*118)
print("VFA V6.1 — PERMANENT DIAGNOSTIC AUDIT")
print("="*118)
print("MODE                 : READ_ONLY / RESEARCH_ONLY / PASS_ONLY")
print("MAIN DATABASE WRITES : 0")

con=sqlite3.connect(f"file:{DB}?mode=ro",uri=True); con.row_factory=sqlite3.Row
con.execute("PRAGMA query_only=ON")
try:
    integ=[r[0] for r in con.execute("PRAGMA integrity_check")]
    fk=con.execute("PRAGMA foreign_key_check").fetchall()
    if integ!=["ok"]: raise RuntimeError(f"integrity={integ}")
    if fk: raise RuntimeError(f"foreign keys={len(fk)}")
    rows=v61.load_rows(con)
finally:
    con.close()

events=v61.assemble(rows); bl=v61.batches(events); tour=v61.run(events,requested_folds=5)
print("DB integrity         :",integ)
print("FK violations        :",len(fk))
print("Paired events        :",len(events))
print("Chronological batches:",len(bl))

print("\n"+"="*118+"\nCURRENT V6.1 LEAKAGE-SAFE TOURNAMENT\n"+"="*118)
for n in v61.TOP_NS:
    x=tour["topN"][str(n)]
    print(f"TOP {n:<2} N={x['selections']:<4} W={x['wins']:<4} ACC={pct(x['accuracy']):>8} "
          f"ROI={spct(x['roi']):>9} WLOW={pct(x['wilson95Lower']):>8} "
          f"POS_FOLDS={x['positiveOuterFolds']}/5 70%_FOLDS={x['foldsAtLeast70Percent']}/5 "
          f"GATE={'PASS' if v61.gate(x) else 'FAIL'}")

oos,folds=oos_top10(bl)
if len(oos)!=tour["topN"]["10"]["selections"]:
    raise RuntimeError("Top10 OOS reconstruction mismatch")

print("\n"+"="*118+"\nOUTER FOLD DIAGNOSTIC\n"+"="*118)
for f in folds:
    c=f["selectedConfig"]
    ps(f'FOLD {f["fold"]} {c["family"]} MIN={c["min_odds"]:.2f} CAP={c["max_per_league"]}',f["performance"])

byrank=section("OOS TOP10 — EXACT RANK",oos,lambda x:x["rank"],lambda x:int(x))
bygroup=section("OOS TOP10 — TOP5_A VS TOP5_B",oos,lambda x:x["group"])
byleague=section("OOS TOP10 — LEAGUE",oos,lambda x:x["league"])
bymarket=section("OOS TOP10 — MARKET / THRESHOLD",oos,mlabel)
byodds=section("OOS TOP10 — ODDS BAND",oos,lambda x:oband(x["odds"]),lambda x:OO[x])
byprob=section("OOS TOP10 — SOURCE PROBABILITY BAND",oos,lambda x:pband(x["sourceProbability"]),lambda x:PO[x])

br=batch_rows(oos)
print("\n"+"="*118+"\nOOS TOP10 — CHRONOLOGICAL BATCHES\n"+"="*118)
for r in br:
    print(f'{r["capturedAtUTC"]:<28} W={r["wins"]}/{r["n"]} ACC={pct(r["accuracy"]):>8} ROI={spct(r["roi"]):>9} {r["sourceBatchId"]}')

recent_ids={x["sourceBatchId"] for x in br[-10:]}
recent=[x for x in oos if x["sourceBatchId"] in recent_ids]
older=[x for x in oos if x["sourceBatchId"] not in recent_ids]
print("\n"+"="*118+"\nOOS TOP10 — RECENT 10 BATCHES VS OLDER\n"+"="*118)
ps("OLDER",stats(older)); ps("RECENT 10",stats(recent))

fixed=fixed_top10(bl)
print("\n"+"="*118+"\nFIXED CURRENT O1.5 5+5 POLICY — DESCRIPTIVE ONLY\n"+"="*118)
print("Policy               : O1.5 / odds 1.35-3.00 / max 3 per league")
print("Evidence class       : DESCRIPTIVE, NOT OOS / NOT PROSPECTIVE")
print("Complete Top10 batches:",len(fixed)//10)
ps("FIXED POLICY TOTAL",stats(fixed))
fgroup=section("FIXED O1.5 — TOP5_A VS TOP5_B",fixed,lambda x:x["group"])
frank=section("FIXED O1.5 — EXACT RANK",fixed,lambda x:x["rank"],lambda x:int(x))

fbr=batch_rows(fixed)
print("\n"+"="*118+"\nFIXED O1.5 — LATEST 10 COMPLETE BATCHES\n"+"="*118)
for r in fbr[-10:]:
    print(f'{r["capturedAtUTC"]:<28} W={r["wins"]}/{r["n"]} ACC={pct(r["accuracy"]):>8} ROI={spct(r["roi"]):>9} {r["sourceBatchId"]}')

report={
 "project":"VIRTUAL_FOOTBALL_AUTO","reportVersion":"V6_1_DIAGNOSTIC_AUDIT_1.0",
 "createdAtUTC":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
 "mode":"READ_ONLY_RESEARCH_ONLY_PASS_ONLY","mainDatabaseWrites":0,
 "integrity":{"integrityCheck":integ,"foreignKeyViolations":len(fk)},
 "dataset":{"events":len(events),"batches":len(bl),"outerFolds":5},
 "tournament":tour,
 "oosTop10Diagnostic":{"overall":stats(oos),"folds":folds,"byRank":byrank,"byGroup":bygroup,
   "byLeague":byleague,"byMarket":bymarket,"byOddsBand":byodds,"byProbabilityBand":byprob,
   "chronologicalBatches":br,"recentVsOlder":{"older":stats(older),"recent10":stats(recent)}},
 "fixedCurrentPolicyDescriptive":{"policy":asdict(FIXED),"overall":stats(fixed),
   "byGroup":fgroup,"byRank":frank,"latest10Batches":fbr[-10:],
   "warning":"Descriptive only; not leakage-safe OOS and not prospective evidence."}
}
REPORT.parent.mkdir(parents=True,exist_ok=True)
REPORT.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")

print("\n"+"="*118)
print("FINAL")
print("="*118)
print("MAIN DB WRITES       : 0")
print("DATABASE INTEGRITY   : PASS")
print("OOS RECONSTRUCTION   : PASS")
print("DECISION AUTHORITY   : PASS_ONLY")
print("REPORT               :",REPORT)
print("STATUS               : V6_1_DIAGNOSTIC_AUDIT_PASS")
print("="*118)
