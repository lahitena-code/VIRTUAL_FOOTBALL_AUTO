from __future__ import annotations
import json, sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DB=ROOT/'database'/'virtual_football_auto.db'
def main():
 c=sqlite3.connect(f'file:{DB}?mode=ro',uri=True); meta=dict(c.execute('select key,value from project_meta'))
 q=lambda sql:c.execute(sql).fetchone()[0]
 print('='*88); print('VIRTUAL_FOOTBALL_AUTO — CONTROL CENTER'); print('='*88)
 print('Project                     :',meta.get('project_id')); print('Schema                      :',meta.get('schema_version'))
 print('Verified results            :',q('select count(*) from verified_results')); print('HBV1 snapshots              :',q('select count(*) from behavior_feature_snapshots'))
 print('Prematch freezes            :',q('select count(*) from prematch_freezes')); print('Market quotes               :',q('select count(*) from market_quotes')); print('Canonical odds/results      :',q('select count(*) from v_similarity_eligible'))
 print('Prospective fixtures        :',q("select count(*) from fixtures where origin='PROSPECTIVE_PREMATCH'")); print('Prospective unsettled       :',q("select count(*) from fixtures f where origin='PROSPECTIVE_PREMATCH' and not exists(select 1 from verified_results v where v.event_id=f.event_id)"))
 print('-'*88); print('Research verdict            : BOOKMAKER_BASELINE_STRONGEST'); print('Similarity V1               : NOT PROMOTED'); print('Market + behavior fusion V1 : RESEARCH_ONLY'); print('Decision policy             : PASS until prospective validation supports promotion'); print('='*88); c.close()
if __name__=='__main__': main()
