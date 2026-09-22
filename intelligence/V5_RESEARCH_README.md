# VFA V5 Phase 1 — champion-anchored research

V5 does not replace V3 or V4 and cannot authorize a bet. SportyBet's O1.5 source
probability is the immutable champion and is an explicit option in every inner
selection. A correction is considered only when it improves both log loss and
Brier score on the inner time-ordered validation block. Corrections are capped
at one percentage point.

Run from the project root:

```bash
python -m py_compile intelligence/v5_champion_tournament.py tests/test_intelligence_v5.py
python -m unittest tests.test_intelligence_v5 -v
python -m intelligence.v5_champion_tournament
```

The lab reads the main database in read-only/query-only mode. Its JSON report is
written to `intelligence/v5_reports/champion_anchored_tournament_v5.json`.
A prospective V5 challenger must not be frozen unless the printed research gate
passes. No automatic promotion exists.
