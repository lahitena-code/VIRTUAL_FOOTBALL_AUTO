# VFA V6 Multi-Market Research

V6 is a separate, read-only research tournament. It does not replace or edit
V3, V4, or V5.1 and cannot authorize PLAY or staking.

It evaluates two probability tasks:

- Over/Under 1.5, represented by the coherent O1.5 probability and its inverse.
- Full 1X2 HOME/DRAW/AWAY probabilities.

The SportyBet source probability is always an explicit selectable champion.
Corrections are capped, regularized, selected only on earlier grouped batches,
and tested on later untouched batches. Result availability must precede each
test batch's prematch capture. Confidence intervals resample whole source
batches rather than treating simultaneous events as independent.

Run from the project root:

```bash
python -m py_compile intelligence/v6_multimarket_tournament.py tests/test_intelligence_v6.py
python -m unittest tests.test_intelligence_v6 -v
python -m intelligence.v6_multimarket_tournament
```
