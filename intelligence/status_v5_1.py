import sqlite3
from collections import defaultdict
from intelligence.v5_stability_core import SHADOW_DB,MODEL_VERSION,load_policy
def main():
 policy=load_policy();gate=policy["phase2ProspectiveShadow"]
 if not SHADOW_DB.exists():print("STATUS: V5_1_NOT_INITIALIZED");return
 c=sqlite3.connect(f"file:{SHADOW_DB}?mode=ro",uri=True);c.row_factory=sqlite3.Row
 rows=c.execute("SELECT * FROM v5_predictions WHERE settled=1 ORDER BY information_cutoff_utc,event_id").fetchall();runs=c.execute("SELECT * FROM v5_runs").fetchall()
 groups=defaultdict(list)
 for r in rows:groups[r["source_batch_id"]].append(r)
 complete=[x for x in runs if len(groups[x["source_batch_id"]])==x["event_count"]]
 def gain(xs,key):return sum(r["source_"+key]-r["model_"+key] for r in xs)/len(xs) if xs else None
 ll=gain(rows,"log_loss");br=gain(rows,"brier");activated=[r for r in rows if r["selection_mode"]=="GLOBAL_CORRECTION"]
 records=[]
 for run in complete[:12]:
  g=gain(groups[run["source_batch_id"]],"log_loss");records.append("W" if g>1e-12 else "L" if g< -1e-12 else "T")
 nonlosing=records.count("W")+records.count("T");minimum=len(complete)>=gate["minimumFutureBatches"] and len(rows)>=gate["minimumFutureSettledEvents"] and len(activated)>=gate["minimumActivatedPredictions"]
 print("="*112);print("VFA V5.1 — GLOBAL STABILITY-GATE SHADOW STATUS");print("="*112);print("Model version              :",MODEL_VERSION)
 print("Runs / predictions         :",len(runs),"/",sum(r["event_count"] for r in runs));print("Settled                    :",len(rows));print("Activated corrections      :",len(activated))
 print("Source fallbacks           :",len(rows)-len(activated));print("Complete settled batches   :",len(complete))
 if rows:print(f"LL_GAIN={ll:+.6f} BR_GAIN={br:+.6f}")
 print(f"Locked first-12 record     : {records.count('W')}W/{records.count('L')}L/{records.count('T')}T")
 print("Minimum evidence reached   :","YES" if minimum else "NOT YET");print("Required non-losing batches:",f"{nonlosing}/{gate['minimumNonLosingBatches']}")
 print("Production ready           : NO");print("Automatic staking          : NO");print("Main DB writes             : 0");print("STATUS                     : V5_1_EVIDENCE_ACCUMULATING" if rows else "V5_1_WAITING_FOR_FUTURE_BATCHES");print("="*112);c.close()
if __name__=="__main__":main()
