from __future__ import annotations

import sys
from pathlib import Path
ROOT_BOOT=Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path: sys.path.insert(0,str(ROOT_BOOT))

import json

from intelligence.core import LIVE_DB, connect_ro
from intelligence.v2_core import HIST_SCORE_DB, V2_MODEL, V2_SHADOW_DB, load_v2_policy


def main():
    policy=load_v2_policy()
    live=connect_ro(LIVE_DB); hist=connect_ro(HIST_SCORE_DB)
    try:
        integrity=live.execute('pragma integrity_check').fetchone()[0]
        fk=live.execute('pragma foreign_key_check').fetchall()
        hist_n=hist.execute('select count(*) from score_settlements').fetchone()[0]
        phase2=live.execute("select audit_id,code from audit_log where code='O25_RANK2_PHASE2_PROSPECTIVE_V1' or audit_id=560 order by audit_id limit 1").fetchone()
        print('='*112)
        print('VFA INTELLIGENCE V2 — READ-ONLY SAFETY AUDIT')
        print('='*112)
        print('Project                       :',policy['project'])
        print('Model version                 :',policy['modelVersion'])
        print('Authorization                 :',policy['authorization'])
        print('Main DB integrity             :',integrity)
        print('Foreign-key violations        :',len(fk))
        print('Historical score rows         :',hist_n)
        print('Historical odds reconstructed :',policy['historicalOddsReconstructed'])
        print('Phase-2 changed               :',policy['phase2Changed'])
        print('Phase-2 protocol still present:',bool(phase2))
        print('Automatic production promotion:',policy['promotion']['automaticPromotion'])
        print('Automatic staking             :',policy['decision']['automaticStaking'])
        print('Shadow DB path                :',V2_SHADOW_DB.relative_to(ROOT_BOOT))
        print('Main DB writes by audit       : 0')
        ok=(integrity=='ok' and not fk and hist_n>=465448 and policy['authorization']=='SHADOW_ONLY' and policy['phase2Changed'] is False and bool(phase2))
        print('STATUS                        :','V2_AUDIT_PASS' if ok else 'V2_AUDIT_FAIL')
        print('='*112)
        if not ok: raise SystemExit(1)
    finally:
        live.close();hist.close()

if __name__=='__main__':main()
