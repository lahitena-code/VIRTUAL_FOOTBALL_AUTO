import math
from intelligence.core import LIVE_DB,connect_ro,parse_utc,utc_now
from intelligence.v5_stability_core import ensure_shadow_db,load_policy
def losses(y,p):p=max(1e-12,min(1-1e-12,float(p)));return -math.log(p if y else 1-p),(p-y)**2
def main():
 load_policy();live=connect_ro(LIVE_DB);c=ensure_shadow_db();done=waiting=0
 try:
  ready=[]
  for p in c.execute("SELECT * FROM v5_predictions WHERE settled=0").fetchall():
   r=live.execute("""SELECT ro.home_goals,ro.away_goals,ro.observed_at_utc,vr.verified_at_utc FROM verified_results vr
    JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id WHERE vr.event_id=?""",(p["event_id"],)).fetchone()
   if r is None:waiting+=1;continue
   if max(parse_utc(r["observed_at_utc"]),parse_utc(r["verified_at_utc"]))<=parse_utc(p["information_cutoff_utc"]):raise RuntimeError("V5.1 temporal violation")
   ready.append((p,r))
  if ready:
   now=utc_now();c.execute("BEGIN IMMEDIATE")
   for p,r in ready:
    total=int(r["home_goals"])+int(r["away_goals"]);y=int(total>1.5);ml,mb=losses(y,p["model_o15"]);sl,sb=losses(y,p["source_o15"])
    c.execute("UPDATE v5_predictions SET settled=1,total_goals=?,o15_correct=?,model_log_loss=?,source_log_loss=?,model_brier=?,source_brier=?,settled_at_utc=? WHERE prediction_id=?",(total,y,ml,sl,mb,sb,now,p["prediction_id"]))
    c.execute("INSERT INTO v5_settlement_audit(prediction_id,event_id,settled_at_utc,home_goals,away_goals,result_source) VALUES(?,?,?,?,?,?)",(p["prediction_id"],p["event_id"],now,r["home_goals"],r["away_goals"],"MAIN_DB_VERIFIED_RESULT_READ_ONLY"));done+=1
   c.commit()
 finally:live.close();c.close()
 print("VFA V5.1 — SHADOW SETTLEMENT");print("Settled now        :",done);print("Awaiting results   :",waiting);print("Main DB writes     : 0");print("Decision authority : PASS_ONLY");print("STATUS             :","V5_1_SETTLEMENTS_UPDATED" if done else "NO_NEW_V5_1_RESULTS")
if __name__=="__main__":main()
