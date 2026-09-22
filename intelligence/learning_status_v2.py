from __future__ import annotations

import sys
from pathlib import Path
ROOT_BOOT=Path(__file__).resolve().parents[1]
if str(ROOT_BOOT) not in sys.path: sys.path.insert(0,str(ROOT_BOOT))

from intelligence.v2_core import ensure_v2_shadow_db, load_v2_policy


def main():
    policy=load_v2_policy(); c=ensure_v2_shadow_db()
    try:
        settled=int(c.execute("select count(*) from v2_predictions where settled=1").fetchone()[0])
        total=int(c.execute("select count(*) from v2_predictions").fetchone()[0])
        new_needed=int(policy['learning']['minimumNewSettlementsBeforeHyperparameterReview'])
        print('='*108)
        print('VFA INTELLIGENCE V2 — LEARNING STATUS')
        print('='*108)
        print('Frozen predictions                  :',total)
        print('Settled predictions                 :',settled)
        print('Online evidence update              : AUTOMATIC, FIXED METHOD')
        print('Hyperparameters frozen              :',policy['learning']['modelHyperparametersFrozen'])
        print('Settlements before parameter review :',new_needed)
        print('Automatic retuning                  : NO')
        print('Automatic promotion                 : NO')
        print('Main DB writes                      : 0')
        print('Phase-2 changed                     : NO')
        print('STATUS                              :', 'REVIEW_WINDOW_AVAILABLE' if settled>=new_needed else 'KEEP_ACCUMULATING_FRESH_EVIDENCE')
        print('='*108)
    finally:c.close()

if __name__=='__main__':main()
