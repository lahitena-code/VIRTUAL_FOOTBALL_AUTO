# VFA INTELLIGENCE LAB V1

This is a **parallel champion/challenger prediction layer** for
`VIRTUAL_FOOTBALL_AUTO`.

It does **not** replace or modify the frozen Phase-2 O2.5 Rank #2 experiment.
It also does not manufacture historical odds.

## Why it exists

The project now contains three different forms of useful evidence:

1. **Genuine SportyBet prematch probabilities/odds** — the strongest validated
   general baseline.
2. **465k+ genuine historical score settlements** — useful for team, ordered
   fixture-pair and league identity behaviour.
3. **Prospective experimental signals** — including the frozen Phase-2 round
   rank study and the historical-identity shadow policy.

The Intelligence Lab keeps those signals separate, compares them, and creates
new **shadow-only** challengers without contaminating existing experiments.

## V1 market routing

- **1X2:** SportyBet source probability remains champion. A historical/stacked
  correction did not improve the independent prospective holdout.
- **O1.5:** SportyBet remains champion; odds+history logistic stack is retained
  as a shadow challenger because it produced a small holdout log-loss/Brier
  improvement.
- **O2.5:** SportyBet remains champion; odds+history logistic stack is retained
  as a shadow challenger. The separate Phase-2 Rank #2 test remains untouched.
- **O3.5:** SportyBet remains champion; the tested stack was worse and is not
  used.
- **GG/NG:** no genuine historical/live GG odds exist in the core capture, so
  the lab uses only historical identity probability as an experimental signal.
- **Consensus policy:** a new shadow challenger combines the frozen historical
  identity directions (O1.5 / U3.5) with the genuine bookmaker direction by
  requiring agreement and taking the lower confidence. It is not authorized
  for staking until new prospective confirmation is accumulated.

## Safe workflow

After importing a fresh prematch capture and **before kickoff**:

```bash
python intelligence/predict_matrix_v1.py --latest
```

After importing results:

```bash
python intelligence/settle_matrix_v1.py
python intelligence/status.py
```

To reproduce/refit the V1 stack model from the current evidence snapshot:

```bash
python intelligence/train_stack_v1.py
```

Training reads the live and historical databases in **read-only mode** and
writes only to `intelligence/models/` and `intelligence/reports/`.

## Hard rules

- Main live database is read-only to this subsystem.
- Historical odds are never reconstructed.
- Result-only history can influence identity probabilities but not pretend to be
  bookmaker prices.
- No prediction is created at/after kickoff.
- No prediction is created if a result is already known.
- Model versions are immutable once used prospectively.
- Historical discoveries cannot change the ongoing Phase-2 protocol.

# V2 — full score / regime / uncertainty / meta-selector

V2 builds on V1 without replacing it. It adds a coherent joint full-time score distribution, hierarchical recency learning, league regime detection, an uncertainty/PASS gate, and an accuracy-first meta-selector.

The primary command is:

```bash
python -m intelligence.predict_matrix_v2 --latest
```

After verified result import:

```bash
python -m intelligence.settle_matrix_v2
python -m intelligence.status_v2
```

V2 writes only to `intelligence/shadow/vfa_intelligence_shadow_v2.sqlite`. The main project database is opened read-only by the Intelligence subsystem. Phase-2 remains unchanged.

See `intelligence/V2_UPGRADE_SUMMARY.md` and `intelligence/learning_policy_v2.json`.
