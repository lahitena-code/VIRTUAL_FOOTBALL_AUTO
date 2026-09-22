# VFA V5.1 — Global Stability-Gate Prospective Shadow

V5.1 is separate from V3 and V4. It has `SHADOW_ONLY / PASS_ONLY` authority.
SportyBet remains the champion. Before each new target batch, V5.1 evaluates a
global recalibration over two consecutive recent validation blocks. It applies
a correction only when both blocks are non-negative on log loss and Brier and
their combined gains meet the frozen thresholds. Otherwise it records the exact
SportyBet source probability as `SOURCE_FALLBACK`.

The absolute probability correction is capped at 0.5 percentage points. Target
batch rows and results unavailable at the information cutoff are excluded from
training. Predictions are immutable after insertion.

Typical operation:

```bash
python -m intelligence.initialize_v5_1
python -m intelligence.predict_matrix_v5_1 --self-test
python -m intelligence.predict_matrix_v5_1 --latest
python -m intelligence.settle_matrix_v5_1
python -m intelligence.status_v5_1
```

Initialize exactly once. Run `predict_matrix_v5_1 --latest` after importing a
new prematch batch and before kickoff. After verified results are imported, run
the settlement and status commands. Nothing can authorize a bet or write to the
main database.
