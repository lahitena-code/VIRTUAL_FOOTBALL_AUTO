# VFA V4 Phase 1 — Full-Ladder Development Foundation

V4 is a separate development challenger. It does not modify, replace or score
the frozen V3 experiment.

## What Phase 1 does

- Opens the main SQLite database in read-only and `query_only` modes.
- Verifies project identity, integrity and foreign keys.
- Reads genuine canonical settled totals quotes for lines 0.5 through 9.5.
- Validates source probability normalization and ladder monotonicity.
- Treats displayed decimal odds of `1.00` as non-executable extreme-line
  placeholders while retaining their separate source probabilities.
- Computes proportional de-vig features only where both displayed prices are
  finite and greater than `1.00`.
- Converts cumulative Over probabilities into a coherent 0, 1, ..., 9, 10+
  total-goal probability distribution.
- Measures how much multi-snapshot price-movement evidence currently exists.
- Writes only a development CSV and JSON audit under
  `intelligence/v4_reports/`.

It creates no predictions, no plays and no main-database writes.

The complete source-probability ladder and executable-price ladder are kept as
separate evidence. A `1.00` placeholder can never become a betting candidate.

## Run

```bash
python -m unittest tests.test_intelligence_v4 -v
python -m intelligence.build_dataset_v4 --report-only
python -m intelligence.build_dataset_v4
```

The `--report-only` command performs all audits without writing the CSV.

## Controlled self-improvement

V4 may eventually retrain challenger models after new verified results arrive.
It may not change frozen V3, promote itself or authorize betting. A challenger
must beat the current champion in source-batch-grouped chronological testing
and then accumulate new prospective evidence before manual review.

## Phase 2 laboratory

Run `python -m intelligence.lab_full_ladder_v4` to perform expanding,
source-batch-grouped walk-forward testing. The challenger predicts one coherent
0..9/10+ goal distribution anchored to the complete SportyBet source ladder.
All totals lines are derived from that distribution, guaranteeing monotonicity.
Penalty selection occurs only within each training window. ROI is an
observation-only diagnostic and cannot authorize a PLAY decision.

Phase 2.1 runs `python -m intelligence.o15_tournament_v4`. It tests only
strongly-shrunk O1.5 residual corrections, compares five feature ablations,
and uses source-batch bootstrap confidence intervals. A candidate must improve
both scores, at least four folds, at least three leagues and both lower
confidence bounds. Passing remains research evidence only.

Phase 3 freezes that COMBINED algorithm for genuinely future batches. Use
`predict_matrix_v4`, `settle_matrix_v4` and `status_v4`. Training requires
recorded result availability before the prediction cutoff and excludes the
entire target source batch. Predictions are immutable, stored only in the V4
shadow database, and every action is constrained to PASS.
