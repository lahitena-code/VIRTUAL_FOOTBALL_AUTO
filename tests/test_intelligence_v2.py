import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from intelligence.v2_core import (
    GRID_CELLS,
    HIST_SCORE_DB,
    V2_MODEL,
    V2_SHADOW_SCHEMA,
    RegimeState,
    bookmaker_market_probs,
    load_v2_policy,
    market_probabilities_from_grid,
    maxent_calibrate,
    normalize,
    uncertainty_and_meta,
)
from intelligence.core import canonical_json, connect_ro, sha256_text


def synthetic_target():
    t={
        'p_1x2_home':.48,'p_1x2_draw':.27,'p_1x2_away':.25,
        'odds_1x2_home':2.00,'odds_1x2_draw':3.50,'odds_1x2_away':3.80,
        'p_hist_o15':.79,'p_hist_o25':.56,'p_hist_o35':.31,'p_hist_gg':.57,
        'hist_pair_n':150,'o25_rank_pct':.2,
    }
    overs=[.94,.78,.55,.31,.15,.06,.02,.006,.0015,.0003]
    for x,p in enumerate(overs):
        code=5+x*10
        t[f'p_o{code:02d}']=p; t[f'p_u{code:02d}']=1-p
        # plausible decimal odds with overround, enough for selector tests
        t[f'odds_o{code:02d}']=max(1.01, .96/p)
        t[f'odds_u{code:02d}']=max(1.01, .96/(1-p))
    return t


def test_v2_policy_digest_and_safety_flags():
    d=load_v2_policy()
    payload=dict(d); expected=payload.pop('modelSha256')
    assert sha256_text(canonical_json(payload))==expected
    assert d['project']=='VIRTUAL_FOOTBALL_AUTO'
    assert d['authorization']=='SHADOW_ONLY'
    assert d['phase2Changed'] is False
    assert d['historicalOddsReconstructed'] is False
    assert d['promotion']['automaticPromotion'] is False
    assert d['decision']['automaticStaking'] is False
    assert d['decision']['metaSelectorMode']=='ACCURACY_FIRST_CONSENSUS_OR_PASS'


def test_v2_shadow_schema_is_separate_and_locked():
    s=V2_SHADOW_SCHEMA.read_text()
    assert "authorization='SHADOW_ONLY'" in s
    assert 'result_known_at_prediction=0' in s
    assert 'virtual_football_auto.db' not in s
    assert 'ATTACH' not in s.upper()
    assert 'selection_source' in s


def test_score_distribution_is_coherent():
    # nonuniform synthetic prior over 11x11 grid
    x=np.arange(1,GRID_CELLS+1,dtype=float)
    p=normalize(x)
    m=market_probabilities_from_grid(p)
    assert abs(sum(p)-1)<1e-12
    assert abs(m['HOME']+m['DRAW']+m['AWAY']-1)<1e-12
    assert abs(m['GG']+m['NG']-1)<1e-12
    for k in range(9):
        assert m[f'O{k}.5'] >= m[f'O{k+1}.5']
        assert abs(m[f'O{k}.5']+m[f'U{k}.5']-1)<1e-12
    for side in ('HOME','AWAY'):
        for k in range(4):
            assert m[f'{side}_O{k}.5'] >= m[f'{side}_O{k+1}.5']
            assert abs(m[f'{side}_O{k}.5']+m[f'{side}_U{k}.5']-1)<1e-12


def test_maxent_calibration_returns_valid_grid():
    d=load_v2_policy(); prior=np.full(GRID_CELLS,1/GRID_CELLS)
    # home, draw, then O0.5..O9.5
    targets=np.array([.45,.27,.94,.78,.55,.31,.15,.06,.02,.006,.0015,.0003])
    p,res=maxent_calibrate(prior,targets,d)
    assert len(p)==GRID_CELLS
    assert np.all(p>=0)
    assert abs(float(p.sum())-1)<1e-10
    assert math.isfinite(res)
    assert res < .08


def test_meta_selector_is_consensus_or_pass_not_forced_generic():
    d=load_v2_policy(); t=synthetic_target(); p=np.full(GRID_CELLS,1/GRID_CELLS)
    evidence={'rawPairN':150,'regime':RegimeState(.05,'STABLE',0,0,0,2000,8000)}
    out=uncertainty_and_meta(t,p,evidence,d)
    if out['selection'] is not None:
        assert out['selection']['source']=='BOOKMAKER_IDENTITY_CONSENSUS'
        assert out['selection']['market'] in ('O1.5','U3.5')


def test_historical_score_warehouse_is_present_and_large():
    c=connect_ro(HIST_SCORE_DB)
    try:
        n=c.execute('select count(*) from score_settlements').fetchone()[0]
        assert n>=465448
    finally:
        c.close()
